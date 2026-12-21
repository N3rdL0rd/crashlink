"""Builds the value graph a function is summarised as: its terms, and their construction from lifted ops."""

from __future__ import annotations

import struct
import sys
from typing import Dict, List, Optional, Set, Tuple, Union, cast

from ..core import Bytecode, Enum, Fun, Function, Opcode, Ref, Type
from .lift import Block, Lifted, Unsupported, liveness, uses_defs
from .names import FLOAT_KINDS, INT_KINDS, VOID_KIND, Namer, is_closure_ctx_name

# ============================================================================
# terms
#
# The value graph a function is summarised as.
#
# A node is either a pure value (equal operands give an equal node, so they are shared), an effect
# (unique: it happens once, in order, and carries the effect before it), or a phi (the value a
# variable has on entry to a join). Nothing here knows about opcodes.
# ============================================================================

Var = Union[int, str]
"""A register number, or "mem" for the chain of effects."""

COMMUTATIVE = frozenset({"Add", "Mul", "And", "Or", "Xor", "eq"})


class Node:
    __slots__ = ("id", "kind", "attrs", "args", "nonnull", "ty", "block", "var")

    def __init__(
        self,
        id: int,
        kind: str,
        attrs: Tuple[object, ...],
        args: List["Node"],
        nonnull: bool,
        ty: str,
    ) -> None:
        self.id = id
        self.kind = kind
        self.attrs = attrs
        self.args = args
        self.nonnull = nonnull
        self.ty = ty
        self.block = -1
        self.var: Optional[Var] = None

    def __repr__(self) -> str:
        if self.kind == "phi":
            return f"<phi#{self.id} b{self.block} {self.var}>"
        inner = ",".join(f"#{a.id}" for a in self.args)
        return f"<{self.kind}#{self.id} {self.attrs} ({inner})>"


class Graph:
    def __init__(self) -> None:
        self.nodes: List[Node] = []
        self._consed: Dict[Tuple[object, ...], Node] = {}
        self._alias: Dict[int, Node] = {}
        self._pure_kinds: set[str] = set()

    def strip_nullchecks_from_pure(self) -> None:
        """Replace, inside every pure node's argument list, references to
        `nullcheck`/`nullchecks` effect nodes by the memory chain those effects
        were appended to. Null checks are not memory effects: a pure node's
        memory argument only orders it against stores and calls, so which side
        of a pending check it was built on carries no behaviour."""
        for node in self.nodes:
            if node.kind != "phi" and node.kind not in self._pure_kinds:
                continue
            for j, arg in enumerate(node.args):
                a = self.find(arg)
                while a.kind in ("nullcheck", "nullchecks"):
                    a = self.find(a.args[0])
                node.args[j] = a

    def _new(self, kind: str, attrs: Tuple[object, ...], args: List[Node], nonnull: bool, ty: str) -> Node:
        node = Node(len(self.nodes), kind, attrs, args, nonnull, ty)
        self.nodes.append(node)
        return node

    def pure(
        self, kind: str, attrs: Tuple[object, ...], *args: Node, nonnull: bool = False, ty: str = ""
    ) -> Node:
        key = (kind, attrs, tuple(self.find(a).id for a in args))
        found = self._consed.get(key)
        if found is not None:
            return found
        self._pure_kinds.add(kind)
        node = self._new(kind, attrs, list(args), nonnull, ty)
        self._consed[key] = node
        return node

    def effect(
        self, kind: str, attrs: Tuple[object, ...], *args: Node, nonnull: bool = False, ty: str = ""
    ) -> Node:
        return self._new(kind, attrs, list(args), nonnull, ty)

    def phi(self, block: int, var: Var, ty: str) -> Node:
        node = self._new("phi", (), [], False, ty)
        node.block = block
        node.var = var
        return node

    # -- aliases (a phi that always takes one value *is* that value) ---------------------------

    def find(self, node: Node) -> Node:
        while node.id in self._alias:
            node = self._alias[node.id]
        return node

    def alias(self, node: Node, target: Node) -> None:
        self._alias[node.id] = target

    def simplify_phis(self) -> None:
        """Replace phis whose operands all come down to one other value."""
        phis = [n for n in self.nodes if n.kind == "phi"]
        while True:
            # Resolve every phi's operands once per outer pass: `_alias` is constant while
            # the source sets below are computed, so `find` cannot change its answer inside
            # the fixpoint. `direct[p]` are the non-phi operand ids, `via[p]` the phi operand
            # ids whose source sets p absorbs.
            direct: Dict[int, Set[int]] = {}
            via: Dict[int, List[int]] = {}
            users: Dict[int, List[int]] = {}
            single: Dict[int, Node] = {}
            for p in phis:
                if p.id in self._alias:
                    continue
                resolved = [self.find(operand) for operand in p.args]
                # A phi whose operands are all the same node is that node, whatever
                # the node's own provenance: the source-set rule below only sees
                # through to non-phi leaves and misses this case.
                if resolved and resolved[0] is not p and all(a is resolved[0] for a in resolved):
                    single[p.id] = resolved[0]
                d: Set[int] = set()
                v: List[int] = []
                for operand in resolved:
                    if operand.kind == "phi":
                        v.append(operand.id)
                    else:
                        d.add(operand.id)
                direct[p.id] = d
                via[p.id] = v
                for src in v:
                    users.setdefault(src, []).append(p.id)
            # `sets[p]` = the non-phi values reachable through chains of phi operands. Sets
            # only grow; a phi's set can only change when one of its phi operands' sets did,
            # so a worklist over `users` reaches the same fixpoint as rescanning every phi
            # until quiet.
            sets: Dict[int, set] = {pid: set(d) for pid, d in direct.items()}
            # Every phi with phi-users must push its (initially direct) set once: a phi
            # whose own operands are all non-phi still has a set others absorb.
            worklist = [pid for pid in sets if users.get(pid)]
            in_work = {pid: bool(users.get(pid)) for pid in sets}
            while worklist:
                src = worklist.pop()
                in_work[src] = False
                add = sets[src]
                if not add:
                    continue
                for pid in users.get(src, ()):
                    if pid in self._alias or pid not in sets:
                        continue
                    acc = sets[pid]
                    before = len(acc)
                    acc |= add
                    if len(acc) != before and not in_work[pid]:
                        in_work[pid] = True
                        worklist.append(pid)
            done = True
            for p in phis:
                if p.id in self._alias:
                    continue
                if p.id in single:
                    self.alias(p, single[p.id])
                    done = False
                elif len(sets[p.id]) == 1:
                    (only,) = sets[p.id]
                    self.alias(p, self.nodes[only])
                    done = False
            if done:
                return


# ============================================================================
# build
#
# Execute a lifted function symbolically into a value graph.
#
# Registers become SSA values (phis at joins, built on demand), memory is a single chain of effects,
# and each opcode is classified:
#
# - pure values (constants, arithmetic, conversions, loads) are shared by structure, so a `Mov`, a
#   re-materialised constant or the order of independent pure computations leaves no trace;
# - effects (calls, stores, allocations, and the checks that may throw) are ordered along the chain;
# - loads read the chain as it stands, so they never move across a store.
#
# Loads and stores dereference their object, which faults on null. That is an observable effect, so
# it is recorded as a `nullcheck` guard unless the object is already known to be non-null on every
# path (it was allocated, is a constant, or was checked before). `relaxed` mode drops the guards,
# asserting equivalence only for executions in which no check fails.
# ============================================================================


MEM: Var = "mem"
START = -1
WIDTH = {3: 32, 4: 64}
"""Integer kinds whose arithmetic is folded, by bit width."""
OUT_ONLY = {("native", "std.itos"), ("native", "std.ftos")}
"""Natives whose second argument is an out-parameter."""

_DEFAULT_CONST_OPS = ("Bool", "Int", "Float", "Null", "String")
"""The constant opcodes a defaulted by-ref parameter's prologue can materialise."""


def _default_value_key(op, code: Bytecode, namer: Namer, regs: List[Type]) -> Optional[Tuple[str, Tuple[object, ...]]]:
    """The value-graph node `(kind, attrs)` the constant op produces, or None for other ops."""
    name = op.op
    df = op.df
    dst = df["dst"].value
    desc = namer.type_index(regs[dst].value)
    if name == "Bool":
        return "int", (desc, int(df["value"].value))
    if name == "Int":
        value = df["ptr"].resolve(code).value
        return "int", (desc, _normal_int(int(value), namer.kind_of(regs[dst].value)))
    if name == "Float":
        return "float", (desc, repr(float(df["ptr"].resolve(code).value)))
    if name == "Null":
        return "null", ()
    if name == "String":
        return "str", (df["ptr"].resolve(code),)
    return None
COMMUTES = {"Add", "Mul", "And", "Or", "Xor"}
ARITH = {"Add", "Sub", "Mul", "SDiv", "UDiv", "SMod", "UMod", "Shl", "SShr", "UShr", "And", "Or", "Xor"}
ARRAY_LENGTH_FIELDS = ("obj:hl.types.ArrayObj",)
"""Wrapper types whose `length` field is the array length, beside the `ArrayBytes_` ones."""
LOAD_GUARDED = {
    "Field",
    "EnumField",
    "EnumIndex",
    "GetArray",
    "ArraySize",
    "GetI8",
    "GetI16",
    "GetMem",
    "DynGet",
    "Unref",
}


def _is_pos_infos(desc: str) -> bool:
    """A `haxe.PosInfos` value, as the compiler builds it for an omitted `?pos` argument."""
    return (
        desc.startswith("virt{") and "fileName:" in desc and "lineNumber:" in desc and "methodName:" in desc
    )


_POS_FIELDS = frozenset({"fileName", "lineNumber", "className", "methodName"})

_DYNAMIC_KINDS = frozenset({9, 10, 11, 12, 15, 16, 17, 18, 19})
"""Kinds `hl_is_dynamic` accepts (plus `HNULL`, kind 19): pointer/vdynamic values for
which a null check short-circuits before any type test."""

_NUM_DESCS = frozenset({"I32", "I64", "U8", "U16", "F32", "F64", "Bool"})


def _is_dynamic_kind(kind: int) -> bool:
    return kind in _DYNAMIC_KINDS


def _null_num_to_num(sdesc: str, dst_kind: int) -> bool:
    """`sdesc` is `Null(<num>)` and `dst_kind` is numeric: the `SafeCast` cannot throw."""
    if dst_kind not in INT_KINDS and dst_kind not in FLOAT_KINDS:
        return False
    if not (sdesc.startswith("Null(") and sdesc.endswith(")")):
        return False
    return sdesc[5:-1] in _NUM_DESCS


def _is_dynamic_pos_infos(fields: Dict[Tuple[str, object], Node]) -> bool:
    """A dynamic object with exactly the fields of a `haxe.PosInfos` (and nothing else but its extras)."""
    names = {key for how, key in fields if how == "dyn"}
    return all(how == "dyn" for how, _ in fields) and _POS_FIELDS <= names <= _POS_FIELDS | {"customParams"}


def _normal_int(value: int, kind: int) -> int:
    """An integer constant as the register holds it: -16 and 4294967280 are one I32 value."""
    if kind in WIDTH:
        return _wrap(value, WIDTH[kind])
    if kind == 1:
        return value & 0xFF
    if kind == 2:
        return value & 0xFFFF
    return value


def _wrap(value: int, width: int) -> int:
    value &= (1 << width) - 1
    return value - (1 << width) if value >> (width - 1) else value


class _Pending:
    """An object that has been allocated and filled in but not yet used."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.fields: Dict[Tuple[str, object], Node] = {}
        self.arity: Optional[int] = None
        """For an enum allocation: how many fields its construct takes, when known."""


class Built:
    """The result of building one function."""

    def __init__(self, graph: Graph, lifted: Lifted) -> None:
        self.graph = graph
        self.lifted = lifted
        self.exit_mem: List[Node] = []
        self.term_nodes: List[List[Node]] = []
        self.unstable = False


class Builder:
    def __init__(
        self,
        code: Bytecode,
        func: Function,
        lifted: Lifted,
        namer: Namer,
        strict: bool,
        ignore_positions: bool,
    ) -> None:
        self.code = code
        self.func = func
        self.lifted = lifted
        self.namer = namer
        self.strict = strict
        self.ignore_positions = ignore_positions
        self.g = Graph()
        self.nblocks = len(lifted.blocks)
        self.reg_desc = [namer.type_index(t.value) for t in func.regs]
        self.reg_kind = [namer.kind_of(t.value) for t in func.regs]
        self.cur: Dict[int, Dict[Var, Node]] = {START: {}}
        self.preds: List[List[int]] = [list(p) for p in lifted.preds]
        self.preds[0] = [START] + self.preds[0]
        self.sealed: Set[int] = set()
        self.incomplete: Dict[int, Dict[Var, Node]] = {}
        self.unprocessed_preds: List[int] = [len(p) for p in self.preds]
        self.facts_out: Dict[int, Set[int]] = {}
        self.edge_facts: Dict[Tuple[int, int], Set[int]] = {}
        self.facts: Set[int] = set()
        self.overrides: Dict[int, Dict[Var, Node]] = {}
        self.has_setglobal = any(op.op == "SetGlobal" for b in lifted.blocks for op in b.ops)
        self.cells: Dict[int, int] = {}
        self.pending: Dict[int, _Pending] = {}
        self.cell_pending: Dict[int, Node] = {}
        self.live_out = liveness(lifted)[1]
        self.exit_mem: List[Optional[Node]] = [None] * self.nblocks
        self.term_nodes: List[List[Node]] = [[] for _ in range(self.nblocks)]
        self.undef = self.g.pure("undef", ())
        self.enclosing: Dict[int, List[int]] = {}
        for trap_id, info in lifted.traps.items():
            for member in info.region:
                self.enclosing.setdefault(member, []).append(trap_id)
        self.trap_mems: Dict[int, List[Node]] = {trap_id: [] for trap_id in lifted.traps}
        self.trap_writes: Dict[int, Dict[int, List[Tuple[Node, Node]]]] = {
            trap_id: {r: [] for r in info.needed} for trap_id, info in lifted.traps.items()
        }
        self.processed: Set[int] = set()
        self.handler_of: Dict[int, int] = {
            block.term.succs[1]: trap_id
            for trap_id, block in enumerate(lifted.blocks)
            if block.term.kind == "trap"
        }
        self._opt_defaults: Dict[int, Dict[int, Optional[Tuple[str, Tuple[object, ...]]]]] = {}
        """findex -> param index -> the default value a by-ref optional parameter stands for."""
        self._const_cache: Dict[Tuple[object, ...], Optional[Tuple[str, Tuple[object, ...]]]] = {}
        """Memoised `_reg_const_at` results, keyed by (var, block, upto, at_entry).

        The propagation is a pure function of the lifted ops, so entries stay valid for the
        whole build; `None` results are cached too."""
        self._last_write_idx: List[Dict[int, List[Tuple[int, int]]]] = self._build_const_index()
        """Per (block, reg): ops that define `reg` with a constant or `Mov`, as
        (op index, src reg for Mov, -1 for a plain constant). Other defs of a register are
        not indexed; `_reg_const_at_inner` checks for them on the fly."""
        self.cellwrite_nodes: Dict[Tuple[int, int], Node] = {}
        """(block, cell register) -> the cellwrite node most recently emitted for it."""
        self.deferred_calls: List[Tuple[Node, int, int, List[int], Dict[int, object], int, Node, Node]] = []
        """(call node, block, op index, positions, expected keys, cell register, pending node, ref node)."""
        self._normalise_optional_refs()
        self._find_cells()
        self._find_ref_reach()
        self._find_handlers()

    # -- setup -------------------------------------------------------------------------------

    def _build_const_index(self) -> List[Dict[int, List[Tuple[int, int]]]]:
        """Index, per block and register, the ops that can produce a constant or move value
        for it, so `_reg_const_at` does not rescan every op of a block for every query.
        Entries are `(op index, src)` where `src` is the `Mov` source register, or `-1` for a
        plain constant opcode."""
        out: List[Dict[int, List[Tuple[int, int]]]] = []
        for block in self.lifted.blocks:
            m: Dict[int, List[Tuple[int, int]]] = {}
            for j, op in enumerate(block.ops):
                if op.op in _DEFAULT_CONST_OPS and "dst" in op.df:
                    m.setdefault(op.df["dst"].value, []).append((j, -1))
                elif op.op == "Mov" and "dst" in op.df and "src" in op.df:
                    m.setdefault(op.df["dst"].value, []).append((j, op.df["src"].value))
            out.append(m)
        return out

    def _find_cells(self) -> None:
        """Registers whose address is taken live in memory, not in SSA values."""
        for block in self.lifted.blocks:
            for op in block.ops:
                if op.op == "Ref":
                    reg = op.df["src"].value
                    if reg not in self.cells:
                        self.cells[reg] = len(self.cells)

    def _find_ref_reach(self) -> None:
        """For each block, the cells whose address was taken in it or in a block that reaches it:
        a reference to such a cell may exist, so what is stored in the cell is observable."""
        here: List[Set[int]] = [set() for _ in range(self.nblocks)]
        for i, block in enumerate(self.lifted.blocks):
            for op in block.ops:
                if op.op == "Ref":
                    here[i].add(self.cells[op.df["src"].value])
        reach = [set(s) for s in here]
        # Worklist fixpoint: `reach[i]` flows forward along edges i -> s (a block's set is
        # the cells taken in it or in any block that reaches it), sets only grow, and a
        # block's outgoing propagation is stale only when its own set grew — so a changed
        # successor is re-enqueued to push its new cells onward. Reaches the same least
        # fixed point as rescanning every block until quiet, without the quadratic rescan
        # on long acyclic chains.
        worklist = [i for i in range(self.nblocks) if here[i]]
        in_work = [bool(here[i]) for i in range(self.nblocks)]
        while worklist:
            i = worklist.pop()
            in_work[i] = False
            ri = reach[i]
            if not ri:
                continue
            for s in self.lifted.blocks[i].term.succs:
                before = len(reach[s])
                reach[s] |= ri
                if len(reach[s]) != before and not in_work[s]:
                    in_work[s] = True
                    worklist.append(s)
        self.ref_reach = reach
        self.cell_reg = {cell: reg for reg, cell in self.cells.items()}

    def _find_handlers(self) -> None:
        for i, block in enumerate(self.lifted.blocks):
            if block.term.kind == "trap":
                handler = block.term.succs[1]
                if len(self.preds[handler]) != 1:
                    raise Unsupported("a catch handler with several entries")

    # -- SSA variable access (Braun et al., "Simple and Efficient Construction of SSA Form") ----

    def write(self, var: Var, block: int, node: Node) -> None:
        self.cur[block][var] = node

    def read(self, var: Var, block: int) -> Node:
        local = self.cur[block].get(var)
        if local is not None:
            return local
        return self._read_rec(var, block)

    def _var_ty(self, var: Var) -> str:
        return var if isinstance(var, str) else self.reg_desc[var]

    def _read_rec(self, var: Var, block: int) -> Node:
        if block == START:
            value = self.undef
        elif block not in self.sealed:
            phi = self.g.phi(block, var, self._var_ty(var))
            self.incomplete.setdefault(block, {})[var] = phi
            value = phi
        elif len(self.preds[block]) == 1:
            value = self.read(var, self.preds[block][0])
        else:
            phi = self.g.phi(block, var, self._var_ty(var))
            self.write(var, block, phi)
            self._fill(phi, var, block)
            value = phi
        self.write(var, block, value)
        return value

    def _fill(self, phi: Node, var: Var, block: int) -> None:
        phi.args = [self.read(var, p) for p in self.preds[block]]
        self._tag_bool_phi(phi, var, block)

    def _tag_bool_phi(self, phi: Node, var: Var, block: int) -> None:
        """A phi of opposite Bool constants from the two arms of one comparison is that
        comparison as a value, however the arms spelled it (`JSLt` with a `Not`, or
        `JNotLt` storing false on the true arm, for floats). Alias it to a `predbool`
        node over the comparison's operands; the polarity records which arm stored
        true. A register whose address is taken, or any join that is not exactly this
        diamond, keeps its phi."""
        if not isinstance(var, int) or var in self.cells:
            return
        preds = self.preds[block]
        if len(preds) != 2 or any(0 > p for p in preds):
            return
        values: Dict[int, bool] = {}
        cond: Optional[int] = None
        for p in preds:
            arm = self.lifted.blocks[p]
            if len(arm.ops) != 1:
                return
            op = arm.ops[0]
            if op.op != "Bool" or op.df["dst"].value != var:
                return
            values[p] = bool(op.df["value"].value)
            pp = self.preds[p]
            if len(pp) != 1 or 0 > pp[0]:
                return
            if cond is None:
                cond = pp[0]
            elif cond != pp[0]:
                return
        if cond is None or values[preds[0]] == values[preds[1]]:
            return
        cterm = self.lifted.blocks[cond].term
        if cterm.kind != "cond" or len(cterm.succs) != 2 or set(cterm.succs) != set(preds):
            return
        operands = self.term_nodes[cond]
        if len(operands) != len(cterm.regs) or not operands:
            return
        negated = not values[cterm.succs[0]]
        node = self.g.pure("predbool", (cterm.pred, negated), *operands, ty=phi.ty)
        self.g.alias(phi, node)

    def seal(self, block: int) -> None:
        self.sealed.add(block)
        for var, phi in self.incomplete.pop(block, {}).items():
            self._fill(phi, var, block)

    # -- helpers used by opcode semantics ----------------------------------------------------------

    def reg(self, r: int, b: int, lazy_ok: bool = False) -> Node:
        if r in self.cells:
            if r in self.cell_pending:
                return self.cell_pending[r]
            return self.g.pure(
                "cellread", (self.cells[r], self.reg_desc[r]), self.read(MEM, b), ty=self.reg_desc[r]
            )
        node = self.g.find(self.read(r, b))
        if node.id in self.pending and not lazy_ok:
            return self.materialise(node, b)
        return node

    # -- objects that nothing has seen yet -------------------------------------------------------
    #
    # An allocation followed by stores into it is one value until something else uses it: when
    # the compiler allocates it, and in what order it fills it in, does not matter. So it is held
    # back (as a `lazy` node) and only emitted, as an allocation plus its stores, at its first use.
    # One that is never used again is dropped.

    def lazy(self, kind: str, attrs: Tuple[object, ...], ty: str) -> Node:
        node = self.g.effect("lazy", attrs, nonnull=True, ty=ty)
        self.pending[node.id] = _Pending(kind)
        return node

    def materialise(self, lazy: Node, b: int) -> Node:
        info = self.pending.pop(lazy.id)
        fields = dict(info.fields)
        if self.ignore_positions and _is_dynamic_pos_infos(fields):
            # `trace` builds its position as a dynamic object: where in the source it was written is
            # not behaviour, exactly as for a structured `haxe.PosInfos`.
            marker = self.g.pure("position", ())
            for key in (("dyn", "fileName"), ("dyn", "lineNumber")):
                fields[key] = marker
        if info.kind == "enumalloc" and info.arity is not None:
            # An allocation whose every field was set is the enum constructor applied
            # to those fields: `EnumAlloc` with stores, and `MakeEnum`, are one value
            # (the closure-context spelling and the constructor spelling). A partly
            # filled allocation stays an allocation with stores.
            enum_fields = {k[1]: v for k, v in fields.items() if k[0] == "enum"}
            if len(fields) == len(enum_fields) and set(enum_fields) == set(range(info.arity)):
                real = self.effect(
                    b,
                    "makeenum",
                    lazy.attrs,
                    *[enum_fields[i] for i in range(info.arity)],
                    nonnull=True,
                    ty=lazy.ty,
                )
                self.g.alias(lazy, real)
                self.facts.add(real.id)
                return real
        real = self.effect(b, info.kind, lazy.attrs, nonnull=True, ty=lazy.ty)
        self.g.alias(lazy, real)
        self.facts.add(real.id)
        for (how, key), value in sorted(
            fields.items(),
            key=lambda kv: (kv[0][0], 0, kv[0][1], "")
            if isinstance(kv[0][1], int)
            else (kv[0][0], 1, 0, str(kv[0][1])),
        ):
            attrs: Tuple[object, ...] = (key,) if how == "enum" or how == "dyn" else (key, lazy.ty)
            effect = {"enum": "SetEnumField", "dyn": "DynSet", "field": "SetField"}[how]
            self.effect(b, effect, attrs, real, value)
        return real

    def flush(self, b: int) -> None:
        """At the end of a block, emit the held-back objects and cell writes a later block can still see."""
        leaves = self.lifted.blocks[b].term.kind in ("ret", "throw", "rethrow")
        for r in sorted(self.cell_pending):
            # A reference to a register cannot outlive the function (it points into the stack), so a
            # value left in one as the function returns is never seen.
            if not leaves and (r in self.live_out[b] or self.cells[r] in self.ref_reach[b]):
                self.flush_cell(r, b)
        self.cell_pending.clear()
        live = self.live_out[b] | set(self.lifted.blocks[b].term.regs)
        for node_id in list(self.pending):
            node = self.g.nodes[node_id]
            holders = [r for r, v in self.cur[b].items() if isinstance(r, int) and self.g.find(v) is node]
            if any(r in live for r in holders):
                self.materialise(node, b)
            else:
                del self.pending[node_id]

    def put(self, r: int, b: int, node: Node) -> None:
        if r in self.cells:
            node = self.g.find(node)
            if node.id in self.pending:
                node = self.materialise(node, b)
            self.cell_pending[r] = node  # held back: only a reference to the cell can observe it
        else:
            enclosing = [t for t in self.enclosing.get(b, ()) if r in self.trap_writes[t]]
            if enclosing and self.g.find(node).id in self.pending:
                node = self.materialise(self.g.find(node), b)
            self.write(r, b, node)
            for trap_id in enclosing:
                self.trap_writes[trap_id][r].append((self.read(MEM, b), node))

    def effect(
        self, b: int, kind: str, attrs: Tuple[object, ...], *args: Node, nonnull: bool = False, ty: str = ""
    ) -> Node:
        if self.cell_pending and kind != "cellwrite":
            for arg in args:
                found = self.g.find(arg)
                if found.kind == "ref":
                    self.flush_cell(self.cell_reg[cast(int, found.attrs[0])], b)
        for trap_id in self.enclosing.get(b, ()):
            self.trap_mems[trap_id].append(self.read(MEM, b))  # an exception here is raised with this history
        node = self.g.effect(kind, attrs, self.read(MEM, b), *args, nonnull=nonnull, ty=ty)
        self.write(MEM, b, node)
        return node

    def flush_cell(self, r: int, b: int) -> None:
        pending = self.cell_pending.pop(r, None)
        if pending is not None:
            node = self.effect(b, "cellwrite", (self.cells[r],), pending)
            self.cellwrite_nodes[(b, r)] = node

    # -- optional by-ref parameters -------------------------------------------------------------
    #
    # A parameter declared with a default (`x:Bool = false`) is passed as a `Ref` cell: a caller
    # that omits it passes `Null`, one that passes the literal default passes a fresh cell holding
    # the constant. The callee's prologue is `JNotNull rP,+2; <const> rX; JAlways +1; Unref rX,rP`.
    # When the incoming reference is read nowhere else, both spellings leave the same value in the
    # callee's value register, so passing `Null` is equivalent to passing a reference to a cell
    # holding exactly the default.
    #
    # Two normalisations apply that fact, both conservative:
    #
    # - `_normalise_optional_refs` rewrites, before cells are traced, a `Ref` whose destination is
    #   used only as the argument of one direct call into a `Null`, when the cell's last write is
    #   the callee's default. The reference register then holds null and the source register is no
    #   longer address-taken, so both spellings build the same graph.
    # - `_normalise_optional_args` does the same at build time for references whose cell write is
    #   still pending, replacing the argument node by `null` and dropping the write when nothing
    #   can observe the cell.

    def _const_key_of(self, op, regs: List[Type]) -> Optional[Tuple[str, Tuple[object, ...]]]:
        return _default_value_key(op, self.code, self.namer, regs)

    def _normalise_optional_refs(self) -> None:
        """Rewrite `Ref dst=rR, src=rC` to `Null dst=rR` when `rR` is used only as arguments of one
        direct call whose every position it fills is a defaulted optional parameter equal to the
        constant last written to `rC`. Runs before `_find_cells`, so a source register left with no
        references stays an ordinary SSA register."""
        lifted = self.lifted
        # Every definition and use of every register, for the single-def/single-use checks.
        defs_of: Dict[int, List[Tuple[int, int]]] = {}
        uses_of: Dict[int, List[Tuple[int, int, int]]] = {}
        for b, block in enumerate(lifted.blocks):
            for j, op in enumerate(block.ops):
                u, d = uses_defs(op)
                for r in d:
                    defs_of.setdefault(r, []).append((b, j))
                for r in u:
                    uses_of.setdefault(r, []).append((b, j, -1))
            for r in block.term.regs:
                uses_of.setdefault(r, []).append((b, -1, -1))
        for b, block in enumerate(lifted.blocks):
            for j, op in enumerate(block.ops):
                if op.op != "Ref" or "dst" not in op.df or "src" not in op.df:
                    continue
                rR, rC = op.df["dst"].value, op.df["src"].value
                if rR == rC or len(defs_of.get(rR, ())) != 1:
                    continue
                # The reference must be consumed by exactly one call in this block.
                call_pos: List[Tuple[int, int]] = []  # (op index, arg position)
                ok = True
                for bu, ju, _ in uses_of.get(rR, ()):
                    if bu != b or ju < 0:
                        ok = False
                        break
                    cop = lifted.blocks[b].ops[ju]
                    if cop.op not in ("Call0", "Call1", "Call2", "Call3", "Call4", "CallN"):
                        ok = False
                        break
                    regs = self._call_arg_regs(cop.df)
                    positions = [k for k, r in enumerate(regs) if r == rR]
                    if not positions:
                        ok = False
                        break
                    call_pos.extend((ju, k) for k in positions)
                if not ok or len({ju for ju, _ in call_pos}) != 1:
                    continue
                ju, _ = call_pos[0]
                call_op = lifted.blocks[b].ops[ju]
                if ju <= j:
                    continue
                findex = call_op.df["fun"].value
                defaults = self._optional_defaults(findex)
                if not defaults:
                    continue
                positions = sorted(k for cj, k in call_pos if cj == ju)
                if any(k not in defaults for k in positions):
                    continue
                # The cell's content is the last write to rC before the Ref, in this block.
                const_op = None
                for jj in range(j - 1, -1, -1):
                    _u, d = uses_defs(lifted.blocks[b].ops[jj])
                    if rC in d:
                        const_op = lifted.blocks[b].ops[jj]
                        break
                if const_op is None or const_op.op not in _DEFAULT_CONST_OPS or "dst" not in const_op.df:
                    continue
                if const_op.df["dst"].value != rC:
                    continue
                key = self._const_key_of(const_op, self.func.regs)
                if key is None or any(defaults[k] != key for k in positions):
                    continue
                # Every use of the reference register is an argument of this call; rewrite the
                # reference into a null so the call spells the omitted argument.
                new_op = Opcode()
                new_op.op = "Null"
                new_op.df = {"dst": op.df["dst"]}
                block.ops[j] = new_op

    def _optional_defaults(self, findex: int) -> Dict[int, Optional[Tuple[str, Tuple[object, ...]]]]:
        """Per parameter index, the `(kind, attrs)` of the default constant, when the callee's
        prologue for it is exactly the optional-argument shape and the ref register is used nowhere
        else. Memoized per callee."""
        cached = self._opt_defaults.get(findex)
        if cached is not None:
            return cached
        result: Dict[int, Optional[Tuple[str, Tuple[object, ...]]]] = {}
        target = self.code.get_findex_map().get(findex)
        if isinstance(target, Function):
            ops = target.ops
            signature = target.type.resolve(self.code).definition
            nparams = len(signature.args) if isinstance(signature, Fun) else 0
            regs = target.regs
            op_uses: List[Tuple[List[int], List[int]]] = [uses_defs(op) for op in ops]
            for k in range(nparams):
                if k >= len(regs):
                    break
                ty = regs[k].resolve(self.code).definition
                if not isinstance(ty, Ref):
                    continue
                for i in range(len(ops) - 3):
                    jn, const, ja, un = ops[i], ops[i + 1], ops[i + 2], ops[i + 3]
                    if not (
                        jn.op == "JNotNull"
                        and jn.df["reg"].value == k
                        and jn.df["offset"].value == 2
                        and const.op in _DEFAULT_CONST_OPS
                        and "dst" in const.df
                        and ja.op == "JAlways"
                        and ja.df["offset"].value == 1
                        and un.op == "Unref"
                        and un.df["src"].value == k
                        and un.df["dst"].value == const.df["dst"].value
                    ):
                        continue
                    # The incoming reference may be read only by the guard and the unref. A later
                    # definition of the register kills the parameter (the compiler reuses it, e.g.
                    # to pass a fresh reference on), after which its uses are of the new value.
                    live = True
                    sound = True
                    for j, (uses, defs) in enumerate(op_uses):
                        if live and k in uses and j not in (i, i + 3):
                            sound = False
                            break
                        if k in defs:
                            if j <= i + 3:
                                sound = False  # the prologue registers must be distinct from the ref
                                break
                            live = False
                    if sound:
                        result[k] = _default_value_key(const, self.code, self.namer, regs)
                    break
        self._opt_defaults[findex] = result
        return result

    def _pending_const(self, node: Node, _seen: Optional[Set[int]] = None) -> Optional[Tuple[str, Tuple[object, ...]]]:
        node = self.g.find(node)
        if node.kind == "phi":
            # A phi whose operands all resolve to one constant is that constant; a phi that
            # mentions itself (a loop) or whose operands disagree is not provable. When the SSA
            # operands cannot be resolved yet (an unsealed block), fall back to a raw
            # constant-propagation over the lifted ops.
            seen = _seen if _seen is not None else set()
            if node.id in seen:
                return None
            seen.add(node.id)
            keys = [self._pending_const(a, set(seen)) for a in node.args] if node.args else []
            if keys and not any(k is None for k in keys):
                distinct = {k for k in keys if k is not None}
                if len(distinct) == 1:
                    return keys[0]
            return self._phi_reg_const(node, seen)
        if node.args or node.kind not in ("int", "float", "str", "null"):
            return None
        if node.kind == "int" and not (len(node.attrs) == 2 and isinstance(node.attrs[1], int)):
            return None
        return node.kind, node.attrs

    def _phi_reg_const(self, phi: Node, seen: Set[int]) -> Optional[Tuple[str, Tuple[object, ...]]]:
        """Constant value of a phi's register on entry to its block, by raw-op constant
        propagation. The phi merges the values at the end of its predecessors, so only the
        predecessor join applies: a write to the register inside the phi's own block comes
        after the phi and says nothing about it."""
        return (
            self._reg_const_at(phi.var, phi.block, seen, at_entry=True)
            if isinstance(phi.var, int)
            else None
        )

    def _reg_const_at(
        self,
        var,
        block: int,
        seen: Set[Tuple[str, int, int]],
        upto: Optional[int] = None,
        at_entry: bool = False,
    ) -> Optional[Tuple[str, Tuple[object, ...]]]:
        """Constant value of `var` at the end of `block` (or just before op `upto`), by raw-op
        constant propagation: the last write (a constant or a `Mov` chain), or a join of
        predecessor values that all agree. `at_entry` asks for the value on entry to `block`,
        which is the join of the predecessors and ignores the block's own writes. Anything
        else is not a provable constant.

        Results are memoised in `_const_cache` (the propagation is a pure function of the
        lifted ops), and the per-block op scan uses `_last_write_idx`, so repeated queries
        over the same function are cheap. `seen` is shared down the recursion: it only
        guards against re-entering the same (var, block, upto) key, which a cache hit
        already covers."""
        if not isinstance(var, int) or block < 0 or block >= len(self.preds):
            return None
        ck = (var, block, upto, at_entry)
        hit = self._const_cache.get(ck)
        if hit is not None or ck in self._const_cache:
            return hit
        skey = ("reg", block, var, upto, at_entry)
        if skey in seen:
            return None
        seen = set(seen)
        seen.add(skey)
        result = self._reg_const_at_inner(var, block, seen, upto, at_entry)
        self._const_cache[ck] = result
        return result

    def _reg_const_at_inner(
        self,
        var: int,
        block: int,
        seen: Set[Tuple[str, int, int]],
        upto: Optional[int],
        at_entry: bool,
    ) -> Optional[Tuple[str, Tuple[object, ...]]]:
        """Uncached body of `_reg_const_at`; see it for semantics."""
        ops = self.lifted.blocks[block].ops
        if at_entry:
            # Value on entry to `block`: the join of the predecessors, ignoring
            # this block's own writes.
            return self._reg_const_at_preds(var, block, seen)
        # Scan candidate writes newest-first via the index: only constant-producing
        # ops and Movs can satisfy the query; any other def of `var` ends the scan
        # as `None`, exactly like the old full scan.
        writes = self._last_write_idx[block].get(var)
        if writes is None:
            # No constant/Mov def exists; but another op may still define `var`
            # (a call result, etc.), which the old scan would hit and return None
            # for — falling through to the predecessor join instead would change
            # the result. Check for any other def.
            if any(var in uses_defs(op)[1] for op in ops):
                return None
            return self._reg_const_at_preds(var, block, seen)
        for j, src in reversed(writes):
            if upto is not None and j >= upto:
                continue
            if src < 0:
                return self._const_key_of(ops[j], self.func.regs)
            return self._reg_const_at(src, block, seen, j)
        # No indexed write is visible before `upto` (or none exists at all): every
        # indexed def of `var` sits at or after `upto`. A non-indexed def of `var`
        # before `upto` — e.g. a call result — makes the value non-constant, exactly
        # like the old full scan's `return None`.
        if upto is not None and any(
            j < upto
            and var in uses_defs(ops[j])[1]
            and not (
                ops[j].op in _DEFAULT_CONST_OPS
                and "dst" in ops[j].df
                and ops[j].df["dst"].value == var
            )
            and not (
                ops[j].op == "Mov"
                and "dst" in ops[j].df
                and ops[j].df["dst"].value == var
            )
            for j in range(len(ops))
        ):
            return None
        return self._reg_const_at_preds(var, block, seen)

    def _reg_const_at_preds(
        self,
        var: int,
        block: int,
        seen: Set[Tuple[str, int, int]],
    ) -> Optional[Tuple[str, Tuple[object, ...]]]:
        """Predecessor join for `_reg_const_at_inner` when no local write applies."""
        preds = self.preds[block]
        if not preds or any(p < 0 for p in preds):
            return None
        keys = [self._reg_const_at(var, p, seen) for p in preds]
        if not keys or any(k is None for k in keys):
            return None
        distinct = {k for k in keys if k is not None}
        if len(distinct) != 1:
            return None
        return keys[0]

    def _reaches(self, node: Node, target: Node, depth: int = 12) -> bool:
        """Whether `target` occurs in `node`'s argument tree (phis included, bounded)."""
        node = self.g.find(node)
        if node is target:
            return True
        seen = {node.id}
        stack = [(node, depth)]
        while stack:
            n, d = stack.pop()
            if d <= 0:
                continue
            for a in n.args:
                a = self.g.find(a)
                if a is target:
                    return True
                if a.id not in seen:
                    seen.add(a.id)
                    stack.append((a, d - 1))
        return False

    def _cell_dead_after(self, b: int, op_index: int, ref_node: Node, cell_reg: int) -> bool:
        """Whether nothing after `op_index` in block `b` can observe the cell behind `ref_node`:
        no register that can still carry the reference is read, live out, or returned, the cell
        register itself is not read again, and the block is not inside a trap region."""
        if self.enclosing.get(b):
            return False
        block = self.lifted.blocks[b]
        danger: Set[int] = set(self.live_out[b]) | set(block.term.regs)
        for op in block.ops[op_index + 1 :]:
            uses, _ = uses_defs(op)
            danger.update(uses)
        for r in danger:
            if r == cell_reg:
                return False
            if r in self.cells:
                pending = self.cell_pending.get(r)
                if pending is not None and self._reaches(pending, ref_node):
                    return False
                continue
            if self._reaches(self.read(r, b), ref_node):
                return False
        return True

    def _call_arg_regs(self, df) -> List[int]:
        if "args" in df:
            return [r.value for r in df["args"].value]
        return [df[f"arg{i}"].value for i in range(5) if f"arg{i}" in df]

    def _normalise_optional_args(
        self, b: int, op_index: int, findex: int, args: List[Node], arg_regs: List[int]
    ) -> Tuple[List[Node], List[Tuple[List[int], Dict[int, object], int, Node, Node]]]:
        """Replace `ref` arguments that pass exactly a callee's defaulted optional parameter by the
        `null` an omitted argument produces, and drop cell writes nothing can observe.

        Returns the (possibly rewritten) arguments and a list of deferred candidates: cells whose
        pending write could not be proven constant yet (an unsealed phi). Those are revisited by
        `finish_optional_args` once every block has been built and all phis resolved."""
        return self._normalise_optional_args_with(b, op_index, args, arg_regs, self._optional_defaults(findex))

    def _normalise_optional_args_with(
        self,
        b: int,
        op_index: int,
        args: List[Node],
        arg_regs: List[int],
        defaults: Dict[int, object],
    ) -> Tuple[List[Node], List[Tuple[List[int], Dict[int, object], int, Node, Node]]]:
        """`_normalise_optional_args` against an already-resolved defaults map
        (argument position -> default constant key), so virtual calls can pass the merge of
        every implementation's prologue."""
        deferred: List[Tuple[List[int], Dict[int, object], int, Node, Node]] = []
        if not arg_regs or len(arg_regs) != len(args) or not defaults:
            return args, deferred
        # cell index -> [register, ref node, pending node, positions, {position: expected key}]
        cells: Dict[int, List] = {}
        for k, (arg, reg) in enumerate(zip(args, arg_regs)):
            if k not in defaults:
                continue
            found = self.g.find(arg)
            if found.kind != "ref":
                continue
            cell = cast(int, found.attrs[0])
            cell_reg = self.cell_reg.get(cell)
            if cell_reg is None:
                continue
            pending = self.cell_pending.get(cell_reg)
            if pending is None:
                continue
            expected = defaults.get(k)
            if expected is None:
                continue
            actual = self._pending_const(pending)
            entry = cells.get(cell)
            if entry is None:
                cells[cell] = [cell_reg, found, pending, [k], {k: expected}]
            else:
                entry[3].append(k)
                entry[4][k] = expected
        if not cells:
            return args, deferred
        out = list(args)
        null_node = self.g.pure("null", ())
        for cell, (cell_reg, ref_node, pending_node, positions, expected_keys) in cells.items():
            # Every argument position that references this cell must qualify, or the reference
            # still flows into the call and the write must stay.
            all_positions = [
                k for k, (arg, _) in enumerate(zip(args, arg_regs)) if self.g.find(arg) is ref_node
            ]
            if sorted(all_positions) != sorted(positions):
                continue
            if any(self._pending_const(pending_node) != expected_keys[k] for k in positions):
                # Not provably the default yet: revisit after the whole function is built.
                deferred.append((positions, expected_keys, cell_reg, pending_node, ref_node))
                continue
            for k in positions:
                out[k] = null_node
            if self._cell_dead_after(b, op_index, ref_node, cell_reg):
                self.cell_pending.pop(cell_reg, None)
        return out, deferred

    def _defer_optional_args(self, call_node: Node, b: int, op_index: int, deferred: list) -> None:
        for positions, expected_keys, cell_reg, pending_node, ref_node in deferred:
            self.deferred_calls.append((call_node, b, op_index, positions, expected_keys, cell_reg, pending_node, ref_node))

    def finish_optional_args(self) -> None:
        """Second chance for optional-argument normalisation whose cell value was an unsealed phi
        at the call site: with every block built, phis are resolved, so the pending write's value
        can be compared to the callee's default for real. Rewrites the call argument to `null`
        and splices the cell write out of the memory chain when nothing observes the cell."""
        if not self.deferred_calls:
            return
        null_node = self.g.pure("null", ())
        for call_node, b, _op_index, positions, expected_keys, cell_reg, pending_node, ref_node in self.deferred_calls:
            actual = self._pending_const(pending_node)
            if actual is None or any(actual != expected_keys[k] for k in positions):
                continue
            cell = cast(int, self.g.find(ref_node).attrs[0])
            write = self.cellwrite_nodes.get((b, cell_reg))
            if write is None:
                continue
            write = self.g.find(write)
            if write.kind != "cellwrite" or self.g.find(write.args[1]) is not self.g.find(pending_node):
                continue
            # The cell must have no other observer: no cellread of it anywhere, and the
            # reference node may feed only this call's argument positions.
            if any(
                n.kind == "cellread" and n.attrs and n.attrs[0] == cell
                for n in self.g.nodes
            ):
                continue
            ref_found = self.g.find(ref_node)
            users = [n for n in self.g.nodes if any(self.g.find(a) is ref_found for a in n.args)]
            if len(users) != 1 or users[0] is not call_node:
                continue
            # Rewrite the argument positions (args[0] is the memory chain).
            for k in positions:
                call_node.args[1 + k] = null_node
            # Splice the cell write out of the memory chain: everywhere the write node is
            # referenced, the memory before the write takes its place.
            mem_in = write.args[0]
            for n in self.g.nodes:
                for i, a in enumerate(n.args):
                    if self.g.find(a) is write:
                        n.args[i] = mem_in
            self.exit_mem = [
                mem_in if m is not None and self.g.find(m) is write else m for m in self.exit_mem
            ]
            self.term_nodes = [
                [mem_in if self.g.find(nd) is write else nd for nd in nodes]
                for nodes in self.term_nodes
            ]
            for trap_id, mems in self.trap_mems.items():
                self.trap_mems[trap_id] = [
                    mem_in if self.g.find(m) is write else m for m in mems
                ]

    # -- dead cell writes -----------------------------------------------------------------
    #
    # A `cellwrite` is observable only through a later read of the same cell: a `cellread`,
    # an `Unref` load, or a `ref` handed to a call (the callee may read the cell). For every
    # observer, the first write of its cell on each memory path is what it sees; a write no
    # observer can see is spliced out of the memory chain, and a `cellread`/`Unref` load
    # whose every path sees one single write reads that write's value directly — the same
    # value a function that kept the cell in a register produces.
    #
    # A `ref` node used by anything but a call-like effect (`call`, `callmethod`,
    # `callclosure`) or an `Unref` load escapes the cell — stored into an object, returned,
    # merged by a phi, written through by `Setref` — and keeps every write of that cell.
    # Writes are only dropped, never reordered, and reads are only aliased when the written
    # value is a real (materialised) node.

    def _first_cell_writes(self, mem: Node, writes: Set[int]) -> Tuple[Set[int], bool]:
        """The cell writes a read at `mem` can observe: walk the memory chain backwards,
        stopping at the first member of `writes` on each path. Returns the found write node
        ids plus whether a history root can be reached before any write (the read may see
        the cell's initial content). Each node is visited once: the first-write set of a
        node is a pure function of the node, and a cycle contributes nothing new."""
        found: Set[int] = set()
        initial = False
        seen: Set[int] = set()
        stack = [mem]
        while stack:
            f = self.g.find(stack.pop())
            if f.id in seen:
                continue
            seen.add(f.id)
            if f.id in writes:
                found.add(f.id)
                continue
            if f.kind in ("entrymem", "excmem", "catchmem", "undef"):
                initial = True
            elif f.kind == "phi":
                if f.var == MEM:
                    stack.extend(f.args)
                else:
                    initial = True
            elif not f.args:
                initial = True
            else:
                stack.append(f.args[0])
        return found, initial

    def _splice_mem_nodes(self, drops: Dict[int, Node]) -> None:
        """Splice memory-chain nodes out: everywhere `drops` maps a node to the memory
        before it, that memory takes its place. A dropped node's own input may be another
        dropped node, so inputs are chased first."""
        if not drops:
            return
        final_mem: Dict[int, Node] = {}
        for w, mem_in in drops.items():
            write = self.g.nodes[w]
            m = self.g.find(write.args[0]) if write.args else mem_in
            guard = 0
            while m.id in drops and guard <= len(drops):
                prev = self.g.nodes[m.id]
                m = self.g.find(prev.args[0]) if prev.args else m
                guard += 1
            final_mem[w] = m
        for n in self.g.nodes:
            for i, a in enumerate(n.args):
                fa = self.g.find(a)
                if fa.id in final_mem:
                    n.args[i] = final_mem[fa.id]
        self.exit_mem = [
            final_mem[self.g.find(m).id] if m is not None and self.g.find(m).id in final_mem else m
            for m in self.exit_mem
        ]
        self.term_nodes = [
            [final_mem[self.g.find(nd).id] if self.g.find(nd).id in final_mem else nd for nd in nodes]
            for nodes in self.term_nodes
        ]
        for trap_id, mems in self.trap_mems.items():
            self.trap_mems[trap_id] = [
                final_mem[self.g.find(m).id] if self.g.find(m).id in final_mem else m for m in mems
            ]

    def normalise_dead_cells(self) -> None:
        g = self.g
        # Pass 1: index writes, reads, refs and unref loads per cell.
        writes: Dict[int, List[int]] = {}
        cell_reads: Dict[int, List[Tuple[int, Node]]] = {}
        unref_loads: List[Tuple[int, int, Node]] = []  # (node id, cell, mem)
        ref_cells: Dict[int, int] = {}  # ref node id -> cell
        for n in g.nodes:
            if n.kind in ("cellwrite", "cellread", "ref") and n.attrs:
                cell = n.attrs[0]
                if not isinstance(cell, int):
                    continue
                if n.kind == "cellwrite":
                    writes.setdefault(cell, []).append(n.id)
                elif n.kind == "cellread":
                    cell_reads.setdefault(cell, []).append((n.id, n.args[0] if n.args else None))
                else:
                    ref_cells[n.id] = cell
            elif n.kind == "load" and len(n.args) >= 2 and n.attrs and n.attrs[0] == "Unref":
                rv = g.find(n.args[0])
                if rv.kind == "ref" and rv.attrs and isinstance(rv.attrs[0], int):
                    unref_loads.append((n.id, rv.attrs[0], n.args[1]))
        if not writes:
            return
        # Pass 2: users of each `ref` node. Call-like users observe the cell at
        # their memory input; anything else escapes the cell entirely.
        unref_set = {nid for nid, _, _ in unref_loads}
        ref_users: Dict[int, List[int]] = {}
        ref_in_roots: Set[int] = set()
        for n in g.nodes:
            for a in n.args:
                fa = g.find(a)
                if fa.id in ref_cells:
                    ref_users.setdefault(fa.id, []).append(n.id)
        for m in self.exit_mem:
            if m is not None and g.find(m).id in ref_cells:
                ref_in_roots.add(g.find(m).id)
        for nodes in self.term_nodes:
            for nd in nodes:
                if g.find(nd).id in ref_cells:
                    ref_in_roots.add(g.find(nd).id)
        for mems in self.trap_mems.values():
            for m in mems:
                if g.find(m).id in ref_cells:
                    ref_in_roots.add(g.find(m).id)
        call_obs: Dict[int, List[Node]] = {}
        escape: Set[int] = set()
        for rn, cell in ref_cells.items():
            if rn in ref_in_roots:
                escape.add(cell)
                continue
            for u in ref_users.get(rn, ()):
                if u in unref_set:
                    continue  # handled as an Unref observer below
                un = g.nodes[u]
                if un.kind in ("call", "callmethod", "callclosure") and un.args:
                    call_obs.setdefault(cell, []).append(un.args[0])
                else:
                    escape.add(cell)
        # Pass 3: per cell, find dead writes and collapsible reads.
        aliases: List[Tuple[int, Node]] = []
        drops: Dict[int, Node] = {}
        pending = self.pending
        for cell, wlist in writes.items():
            if cell in escape:
                continue
            wc = set(wlist)
            alive: Set[int] = set()

            def usable(w: int) -> Optional[Node]:
                v = g.find(g.nodes[w].args[1])
                return None if v.id in pending else v

            for rnode, mem in cell_reads.get(cell, ()):
                if mem is None:
                    continue
                found, initial = self._first_cell_writes(mem, wc)
                if not initial and len(found) == 1:
                    w = next(iter(found))
                    v = usable(w)
                    if v is not None:
                        aliases.append((rnode, v))
                        continue
                alive |= found
            for unode, c, mem in unref_loads:
                if c != cell:
                    continue
                found, initial = self._first_cell_writes(mem, wc)
                if not initial and len(found) == 1:
                    w = next(iter(found))
                    v = usable(w)
                    if v is not None:
                        aliases.append((unode, v))
                        continue
                alive |= found
            for m in call_obs.get(cell, ()):
                found, _ = self._first_cell_writes(m, wc)
                alive |= found
            for w in wlist:
                if w not in alive:
                    write = g.nodes[w]
                    drops[w] = write.args[0] if write.args else g.pure("entrymem", ())
        for rnode, v in aliases:
            g.alias(g.nodes[rnode], v)
        self._splice_mem_nodes(drops)

    def merge_nullcheck_runs(self) -> None:
        """Merge each maximal run of consecutive `nullcheck` effects on a block's
        memory chain into one `nullchecks` effect.

        Every check only throws the same null-access error and has no other
        effect, so a run throws iff any checked value is null, regardless of
        order; the digest ignores the operand order of `nullchecks`. Runs must
        be truly adjacent on the chain — an effect between two checks keeps
        them apart, because that effect may observe or throw first.

        Must run after `strip_nullchecks_from_pure`, so the only remaining
        references to the run's nodes are the chain itself, `exit_mem` and
        `trap_mems`.
        """
        g = self.g
        for b in range(self.nblocks):
            tail = self.exit_mem[b]
            if tail is None:
                continue
            chain: List[Node] = []
            cur = tail
            while True:
                node = g.find(cur)
                chain.append(node)
                kind = node.kind
                if kind in ("entrymem", "phi") or kind in g._pure_kinds or not node.args:
                    break
                cur = node.args[0]
            chain.reverse()
            i = 0
            while i < len(chain):
                if chain[i].kind != "nullcheck":
                    i += 1
                    continue
                j = i
                while j < len(chain) and chain[j].kind == "nullcheck":
                    j += 1
                if j - i > 1:
                    run = chain[i:j]
                    pre = run[0].args[0]
                    margs: List[Node] = [pre]
                    for n in run:
                        margs.extend(n.args[1:])
                    merged = g.effect("nullchecks", (), *margs)
                    if j < len(chain):
                        succ = chain[j]
                        succ.args = [merged if g.find(a) is run[-1] else a for a in succ.args]
                    else:
                        self.exit_mem[b] = merged
                    for mems in self.trap_mems.values():
                        for k, m in enumerate(mems):
                            if g.find(m) is run[-1]:
                                mems[k] = merged
                i = j

    def known_nonnull(self, node: Node) -> bool:
        node = self.g.find(node)
        if node.nonnull or node.id in self.facts:
            return True
        if node.kind == "phi":
            return self._phi_nonnull(node, set())
        return False

    def _phi_nonnull(self, phi: Node, seen: Set[int]) -> bool:
        """A join value is known non-null when the value arriving from every predecessor
        was known non-null on that predecessor's exit facts (its edge facts when the
        predecessor branches on it). A phi over itself, or over a predecessor that has
        not been processed yet (a loop back edge), is not known."""
        if phi.id in seen or not phi.args:
            return False
        if 0 > phi.block or phi.block >= self.nblocks:
            return False
        preds = self.preds[phi.block]
        if len(preds) != len(phi.args):
            return False
        seen.add(phi.id)
        return all(self._known_on_edge(p, phi.block, a, seen) for p, a in zip(preds, phi.args))

    def _known_on_edge(self, pred: int, succ: int, node: Node, seen: Set[int]) -> bool:
        node = self.g.find(node)
        if node.nonnull:
            return True
        facts = self.edge_facts.get((pred, succ), self.facts_out.get(pred, set()))
        if node.id in facts:
            return True
        if node.kind == "phi":
            return self._phi_nonnull(node, seen)
        return False

    def guard(self, b: int, node: Node) -> None:
        if not self.strict or self.known_nonnull(node):
            return
        self.effect(b, "nullcheck", (), node)
        self.facts.add(self.g.find(node).id)

    def const_int(self, node: Node) -> Optional[int]:
        node = self.g.find(node)
        if node.kind == "int":
            value = node.attrs[1]
            return value if isinstance(value, int) else None
        return None

    def arith(self, name: str, kind: int, desc: str, a: Node, b: Node) -> Node:
        ca, cb = self.const_int(a), self.const_int(b)
        width = WIDTH.get(kind)
        if width is not None:
            linear = self.linear_arith(name, desc, width, a, b, ca, cb)
            if linear is not None:
                return linear
            if ca is not None and cb is not None:
                folded = self._fold(name, ca, cb, width)
                if folded is not None:
                    return self.g.pure("int", (desc, folded), ty=desc)
            zero_right = {"Add", "Sub", "Or", "Xor", "Shl", "SShr", "UShr"}
            if cb == 0 and name in zero_right:
                return a
            if ca == 0 and name in {"Add", "Or", "Xor"}:
                return b
            if cb == 1 and name == "Mul":
                return a
            if ca == 1 and name == "Mul":
                return b
        elif kind in INT_KINDS:
            if cb == 0 and name in {"Add", "Sub", "Or", "Xor"}:
                return a
        elif kind in FLOAT_KINDS:
            folded = self.fold_float(name, kind, desc, a, b)
            if folded is not None:
                return folded
        return self.g.pure(name, (desc,), a, b, ty=desc)

    def convert_const(
        self, name: str, src: Node, src_kind: int, dst_kind: int, dst_desc: str
    ) -> Optional[Node]:
        """Numeric conversions of constants."""
        if name in ("ToSFloat", "ToUFloat") and dst_kind in FLOAT_KINDS:
            value = self.const_int(src)
            if value is None:
                return None
            if name == "ToUFloat":
                value &= (1 << WIDTH.get(src_kind, 32)) - 1
            number = float(value)
            if dst_kind == 5:
                number = struct.unpack("f", struct.pack("f", number))[0]
            return self.g.pure("float", (dst_desc, repr(number)), ty=dst_desc)
        if name == "ToInt" and src_kind in FLOAT_KINDS and dst_kind in WIDTH:
            number = self.const_float(src)
            if number is not None and abs(number) < 2**31 and number == number:
                return self.g.pure("int", (dst_desc, int(number)), ty=dst_desc)
        return None

    def const_float(self, node: Node) -> Optional[float]:
        node = self.g.find(node)
        if node.kind == "float":
            return float(str(node.attrs[1]))
        return None

    def fold_float(self, name: str, kind: int, desc: str, a: Node, b: Optional[Node]) -> Optional[Node]:
        """Arithmetic on float constants, computed as the machine would (IEEE double, or single)."""
        x = self.const_float(a)
        y = self.const_float(b) if b is not None else None
        if x is None or (b is not None and y is None):
            return None
        try:
            if name == "Neg":
                value = -x
            elif y is None:
                return None
            elif name == "Add":
                value = x + y
            elif name == "Sub":
                value = x - y
            elif name == "Mul":
                value = x * y
            elif name == "SDiv":
                value = x / y
            else:
                return None
        except (ZeroDivisionError, OverflowError):
            return None
        if kind == 5:  # single precision rounds after every operation
            value = struct.unpack("f", struct.pack("f", value))[0]
        return self.g.pure("float", (desc, repr(float(value))), ty=desc)

    def _lin(self, node: Node, width: int) -> Tuple[int, Dict[int, int], Dict[int, Node]]:
        """`node` as constant + sum of coefficient * atom, in wrapping integer arithmetic."""
        node = self.g.find(node)
        const = self.const_int(node)
        if const is not None:
            return const, {}, {}
        if node.kind == "lin":
            base, coeffs = node.attrs[1], node.attrs[2]
            assert isinstance(base, int) and isinstance(coeffs, tuple)
            atoms = [self.g.find(x) for x in node.args]
            return base, {x.id: cast(int, c) for x, c in zip(atoms, coeffs)}, {x.id: x for x in atoms}
        return 0, {node.id: 1}, {node.id: node}

    def linear_arith(
        self, name: str, desc: str, width: int, a: Node, b: Node, ca: Optional[int], cb: Optional[int]
    ) -> Optional[Node]:
        """Add, Sub and multiplication or shift by a constant keep a value in the form
        `c + k1*x1 + k2*x2 ...`, so that `(x + 1 + 1) - (x + 1)` and `1` are the same value."""
        if name not in ("Add", "Sub", "Mul", "Shl"):
            return None
        if name == "Mul" and ca is None and cb is None:
            return None
        if name == "Shl" and not (cb is not None and 0 <= cb < width):
            return None
        const_a, coeffs_a, atoms_a = self._lin(a, width)
        const_b, coeffs_b, atoms_b = self._lin(b, width)
        if name == "Mul":
            scale, (const, coeffs, atoms) = (
                (ca, (const_b, coeffs_b, atoms_b)) if ca is not None else (cb, (const_a, coeffs_a, atoms_a))
            )
            assert scale is not None
            const, coeffs, atoms = const * scale, {k: v * scale for k, v in coeffs.items()}, dict(atoms)
        elif name == "Shl":
            assert cb is not None
            scale = 1 << cb
            const, coeffs, atoms = const_a * scale, {k: v * scale for k, v in coeffs_a.items()}, dict(atoms_a)
        else:
            sign = 1 if name == "Add" else -1
            const = const_a + sign * const_b
            coeffs = dict(coeffs_a)
            atoms = dict(atoms_a)
            for key, value in coeffs_b.items():
                coeffs[key] = coeffs.get(key, 0) + sign * value
                atoms[key] = atoms_b[key]
        const = _wrap(const, width)
        coeffs = {k: _wrap(v, width) for k, v in coeffs.items()}
        coeffs = {k: v for k, v in coeffs.items() if v != 0}
        if not coeffs:
            return self.g.pure("int", (desc, const), ty=desc)
        ordered = sorted(coeffs)
        if len(ordered) == 1 and const == 0 and coeffs[ordered[0]] == 1:
            return atoms[ordered[0]]
        return self.g.pure(
            "lin", (desc, const, tuple(coeffs[k] for k in ordered)), *(atoms[k] for k in ordered), ty=desc
        )

    @staticmethod
    def _fold(name: str, a: int, b: int, width: int) -> Optional[int]:
        if name == "Add":
            return _wrap(a + b, width)
        if name == "Sub":
            return _wrap(a - b, width)
        if name == "Mul":
            return _wrap(a * b, width)
        if name == "And":
            return _wrap(a & b, width)
        if name == "Or":
            return _wrap(a | b, width)
        if name == "Xor":
            return _wrap(a ^ b, width)
        if name in ("SDiv", "SMod", "UDiv", "UMod"):
            # HashLink defines division by zero (and the overflowing -1 case): the result is 0 / a * b
            if name in ("UDiv", "UMod"):
                x, y = a & ((1 << width) - 1), b & ((1 << width) - 1)
                if y == 0:
                    return 0
                return _wrap(x // y if name == "UDiv" else x % y, width)
            if b == 0:
                return 0
            if b == -1:
                return _wrap(a * b, width) if name == "SDiv" else 0
            quotient = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
            return _wrap(quotient if name == "SDiv" else a - quotient * b, width)
        if 0 <= b < width:
            if name == "Shl":
                return _wrap(a << b, width)
            if name == "SShr":
                return _wrap(a >> b, width)
            if name == "UShr":
                return _wrap((a & ((1 << width) - 1)) >> b, width)
        return None

    def _boxed_int(self, node: Node) -> Optional[Node]:
        """The int inside a value boxed from an I32 register."""
        found = self.g.find(node)
        if found.kind == "ToDyn" and found.attrs[0] == "I32":
            return found.args[0]
        return None

    def _text_of(self, text: Node, length: Node, desc: str) -> Optional[Node]:
        """`String.__alloc__(itos(n), len)`: the decimal text of `n`."""
        raw, size = self.g.find(text), self.g.find(length)
        if (
            raw.kind in ("itos", "ftos")
            and size.kind == raw.kind + "len"
            and self.g.find(raw.args[0]) is self.g.find(size.args[0])
        ):
            return self.to_text(raw.args[0], "int" if raw.kind == "itos" else "float", desc)
        return None

    def to_text(self, number: Node, kind: str, desc: str) -> Node:
        value = self.const_int(number) if kind == "int" else None
        if value is not None:
            return self.g.pure("str", (str(value),), nonnull=True, ty=desc)
        return self.g.pure("tostring", (kind,), number, nonnull=True, ty=desc)

    def concat(self, a: Node, b: Node, desc: str) -> Node:
        """`String.__add__` is a pure function that prints null as "null", so a chain of them is
        the concatenation of its parts and empty parts vanish (unless that would leave a bare
        operand, which still has to be turned into a string)."""
        parts: List[Node] = []
        for operand in (a, b):
            operand = self.g.find(operand)
            if operand.kind == "concat":
                parts.extend(operand.args)
            else:
                parts.append(operand)
        merged: List[Node] = []
        for part in parts:
            if merged and merged[-1].kind == "str" and part.kind == "str":
                joined = str(merged[-1].attrs[0]) + str(part.attrs[0])
                merged[-1] = self.g.pure("str", (joined,), nonnull=True, ty=desc)
            else:
                merged.append(part)
        kept = [p for p in merged if not (p.kind == "str" and p.attrs[0] == "")]
        if len(kept) == 0:
            return self.g.pure("str", ("",), nonnull=True, ty=desc)
        if len(kept) == 1:
            only = kept[0]
            if only.nonnull and only.ty == desc:
                return only
            return self.g.pure("concat", (), only, ty=desc)
        return self.g.pure("concat", (), *kept, ty=desc, nonnull=True)

    # -- one opcode ------------------------------------------------------------------------------

    def run_op(self, op, b: int, op_index: int = -1) -> None:  # noqa: C901 - one case per opcode family
        g = self.g
        name = op.op
        df = op.df
        code = self.code
        regs = self.func.regs

        def R(field: str) -> Node:
            return self.reg(df[field].value, b)

        def dst_desc() -> str:
            return self.reg_desc[df["dst"].value]

        def set_dst(node: Node) -> None:
            self.put(df["dst"].value, b, node)

        def type_of(reg: int) -> Type:
            return regs[reg].resolve(code)

        if name == "Mov":
            set_dst(self.reg(df["src"].value, b, lazy_ok=True))
        elif name == "Int":
            value = _normal_int(df["ptr"].resolve(code).value, self.reg_kind[df["dst"].value])
            set_dst(g.pure("int", (dst_desc(), value), ty=dst_desc()))
        elif name == "Bool":
            set_dst(g.pure("int", (dst_desc(), int(df["value"].value)), ty=dst_desc()))
        elif name == "Float":
            value = df["ptr"].resolve(code).value
            set_dst(g.pure("float", (dst_desc(), repr(float(value))), ty=dst_desc()))
        elif name == "String":
            set_dst(g.pure("str", (df["ptr"].resolve(code),), nonnull=True, ty=dst_desc()))
        elif name == "Bytes":
            set_dst(g.pure("bytes", (df["ptr"].resolve(code),), nonnull=True, ty=dst_desc()))
        elif name == "Null":
            set_dst(g.pure("null", ()))
        elif name in ARITH:
            dst = df["dst"].value
            set_dst(self.arith(name, self.reg_kind[dst], self.reg_desc[dst], R("a"), R("b")))
        elif name in ("Incr", "Decr"):
            dst = df["dst"].value
            kind, desc = self.reg_kind[dst], self.reg_desc[dst]
            one = g.pure("int", (desc, 1), ty=desc)
            self.put(
                dst, b, self.arith("Add" if name == "Incr" else "Sub", kind, desc, self.reg(dst, b), one)
            )
        elif name == "Neg":
            dst = df["dst"].value
            kind, desc = self.reg_kind[dst], self.reg_desc[dst]
            src = R("src")
            if kind in WIDTH:
                set_dst(self.arith("Sub", kind, desc, g.pure("int", (desc, 0), ty=desc), src))
            else:
                folded = self.fold_float("Neg", kind, desc, src, None)
                set_dst(folded if folded is not None else g.pure("Neg", (desc,), src, ty=desc))
        elif name == "Not":
            src = R("src")
            src_f = g.find(src)
            if src_f.kind == "predbool" and self.reg_kind[df["dst"].value] == 7:
                # Negating a materialized comparison flips its polarity, which is
                # the other arm's spelling of the same value.
                set_dst(
                    g.pure(
                        "predbool",
                        (src_f.attrs[0], not src_f.attrs[1]),
                        *src_f.args,
                        ty=dst_desc(),
                    )
                )
            elif src_f.kind == "Not" and self.reg_kind[df["dst"].value] == 7:
                set_dst(src_f.args[0])
            else:
                set_dst(g.pure("Not", (), src, ty=dst_desc()))
        elif name in ("ToDyn", "ToSFloat", "ToUFloat", "ToInt", "ToVirtual"):
            src_reg = df["src"].value
            # Boxing gives the same dynamic value whether it is then typed Dyn or Null<T>.
            attrs = (self.reg_desc[src_reg],) if name == "ToDyn" else (self.reg_desc[src_reg], dst_desc())
            src_node = R("src")
            converted = self.convert_const(
                name, src_node, self.reg_kind[src_reg], self.reg_kind[df["dst"].value], dst_desc()
            )
            boxes_value = name == "ToDyn" and self.reg_kind[src_reg] in (1, 2, 3, 4, 5, 6, 7)
            set_dst(
                converted
                if converted is not None
                else g.pure(name, attrs, src_node, nonnull=boxes_value, ty=dst_desc())
            )
        elif name in ("SafeCast", "UnsafeCast"):
            src_reg = df["src"].value
            src, sdesc, ddesc = R("src"), self.reg_desc[src_reg], dst_desc()
            inner = g.find(src)
            if name == "UnsafeCast":
                # `UnsafeCast` compiles to a bare register move in the JIT
                # (`case OUnsafeCast: op_mov`): it never checks and never
                # converts, so the destination register holds the source
                # value unchanged.
                set_dst(src)
            elif sdesc == ddesc:
                set_dst(src)
            elif inner.kind == "ToDyn" and inner.attrs[0] == ddesc:
                set_dst(inner.args[0])  # boxed and unboxed again
            elif inner.kind == "null" and _is_dynamic_kind(self.reg_kind[src_reg]) and _is_dynamic_kind(
                self.reg_kind[df["dst"].value]
            ):
                # `SafeCast` of the null constant yields null for every
                # (dynamic) source and target type: `hl_dyn_cast*` returns
                # the null result before any type check.
                set_dst(src)
            elif name == "SafeCast" and _null_num_to_num(sdesc, self.reg_kind[df["dst"].value]):
                # `SafeCast` from `Null(<num>)` to a numeric type cannot
                # throw: `hl_dyn_cast*` recurse on the static nullable
                # payload type and never reach `invalid_cast`. Pure and
                # consed, so two spellings of the same check merge.
                set_dst(g.pure("safecast", (sdesc, ddesc), src, ty=ddesc))
            elif not self.strict:
                set_dst(g.pure("cast", (name, sdesc, ddesc), src, ty=ddesc))
            else:
                set_dst(self.effect(b, "safecast", (sdesc, ddesc), src, ty=ddesc))
        elif name == "Type":
            set_dst(g.pure("type", (self.namer.type_index(df["ty"].value),), nonnull=True, ty=dst_desc()))
        elif name in ("GetType", "GetTID"):
            set_dst(g.pure(name, (), R("src"), ty=dst_desc()))
        elif name == "GetGlobal":
            ref = self.namer.global_(df["global"].value)
            if ref[0] == "str":
                set_dst(g.pure("str", (ref[1],), nonnull=True, ty=dst_desc()))
            elif self.has_setglobal:
                set_dst(g.pure("global", ref, self.read(MEM, b), ty=dst_desc()))
            else:
                set_dst(g.pure("global", ref, nonnull=True, ty=dst_desc()))
        elif name == "SetGlobal":
            self.effect(b, "SetGlobal", self.namer.global_(df["global"].value), R("src"))
        elif name in ("Field", "GetThis"):
            obj_reg = df["obj"].value if name == "Field" else 0
            obj = self.reg(obj_reg, b)
            if (
                name == "Field"
            ):  # `this` of an instance method is never null: its callers checked the receiver
                self.guard(b, obj)
            fname = self.namer.field(type_of(obj_reg), df["field"].value)
            known = g.find(obj)
            if known.kind == "str" and fname == "length" and self.reg_desc[obj_reg] == "obj:String":
                # the length of a constant string, in UTF-16 units as HashLink counts them
                text = str(known.attrs[0])
                set_dst(
                    g.pure(
                        "int",
                        (dst_desc(), len(text.encode("utf-16-le", "surrogatepass")) // 2),
                        ty=dst_desc(),
                    )
                )
                return
            if fname == "length" and (
                self.reg_desc[obj_reg] in ARRAY_LENGTH_FIELDS
                or self.reg_desc[obj_reg].startswith("obj:hl.types.ArrayBytes_")
            ):
                # The std wrappers' length field is the backing array's size, which
                # the ArraySize opcode and ArrayDyn.get_length also read.
                set_dst(
                    g.pure(
                        "load",
                        ("ArraySize", dst_desc()),
                        obj,
                        self.read(MEM, b),
                        ty=dst_desc(),
                    )
                )
            else:
                set_dst(
                    g.pure(
                        "load",
                        ("Field", fname, self.reg_desc[obj_reg], dst_desc()),
                        obj,
                        self.read(MEM, b),
                        ty=dst_desc(),
                    )
                )
        elif name in ("SetField", "SetThis"):
            obj_reg = df["obj"].value if name == "SetField" else 0
            obj = self.reg(obj_reg, b, lazy_ok=True)
            if obj.id not in self.pending and name == "SetField":
                self.guard(b, obj)
            fname = self.namer.field(type_of(obj_reg), df["field"].value)
            value = R("src")
            if (
                self.ignore_positions
                and fname in ("fileName", "lineNumber")
                and _is_pos_infos(self.reg_desc[obj_reg])
            ):
                value = g.pure("position", ())  # where in the source it was written is not behaviour
            if obj.id in self.pending:
                self.pending[obj.id].fields[("field", fname)] = value
            else:
                self.effect(b, "SetField", (fname, self.reg_desc[obj_reg]), obj, value)
        elif name == "DynGet":
            obj = R("obj")
            self.guard(b, obj)
            set_dst(
                g.pure(
                    "load",
                    ("DynGet", df["field"].resolve(code), dst_desc()),
                    obj,
                    self.read(MEM, b),
                    ty=dst_desc(),
                )
            )
        elif name == "DynSet":
            obj = self.reg(df["obj"].value, b, lazy_ok=True)
            if obj.id in self.pending:
                self.pending[obj.id].fields[("dyn", df["field"].resolve(code))] = R("src")
            else:
                self.guard(b, obj)
                self.effect(b, "DynSet", (df["field"].resolve(code),), obj, R("src"))
        elif name in ("EnumField", "EnumIndex"):
            value = R("value")
            self.guard(b, value)
            attrs: Tuple[object, ...] = (name, dst_desc())
            if name == "EnumField":
                attrs += (self._construct(df["value"].value, df["construct"].value), df["field"].value)
            set_dst(g.pure("load", attrs, value, self.read(MEM, b), ty=dst_desc()))
        elif name == "SetEnumField":
            value = self.reg(df["value"].value, b, lazy_ok=True)
            if value.id in self.pending:
                self.pending[value.id].fields[("enum", df["field"].value)] = R("src")
            else:
                self.guard(b, value)
                self.effect(b, "SetEnumField", (df["field"].value,), value, R("src"))
        elif name in ("GetArray", "GetI8", "GetI16", "GetMem"):
            base = R("array") if name == "GetArray" else R("bytes")
            self.guard(b, base)
            set_dst(g.pure("load", (name, dst_desc()), base, R("index"), self.read(MEM, b), ty=dst_desc()))
        elif name in ("SetArray", "SetI8", "SetI16", "SetMem"):
            base = R("array") if name == "SetArray" else R("bytes")
            self.guard(b, base)
            self.effect(b, name, (), base, R("index"), R("src"))
        elif name == "ArraySize":
            array = R("array")
            self.guard(b, array)
            set_dst(g.pure("load", ("ArraySize", dst_desc()), array, self.read(MEM, b), ty=dst_desc()))
        elif name == "Ref":
            set_dst(g.pure("ref", (self.cells[df["src"].value],), nonnull=True, ty=dst_desc()))
        elif name == "Unref":
            ref = R("src")
            self.guard(b, ref)
            if g.find(ref).kind == "ref":
                self.flush_cell(self.cell_reg[cast(int, g.find(ref).attrs[0])], b)
            set_dst(g.pure("load", ("Unref", dst_desc()), ref, self.read(MEM, b), ty=dst_desc()))
        elif name == "Setref":
            ref = R("dst")
            self.guard(b, ref)
            self.effect(b, "Setref", (), ref, R("value"))
        elif name == "New":
            set_dst(self.lazy("new", (dst_desc(),), dst_desc()))
        elif name == "EnumAlloc":
            construct = self._construct(df["dst"].value, df["construct"].value)
            node = self.lazy("enumalloc", (construct,), dst_desc())
            self.pending[node.id].arity = self._construct_arity(df["dst"].value, df["construct"].value)
            set_dst(node)
        elif name == "MakeEnum":
            construct = self._construct(df["dst"].value, df["construct"].value)
            args = [self.reg(r.value, b) for r in df["args"].value]
            # Held back like an allocation filled by stores, so the two spellings of
            # one enum value materialise the same way (see `materialise`).
            node = self.lazy("enumalloc", (construct,), dst_desc())
            pending = self.pending[node.id]
            pending.arity = len(args)
            for index, arg in enumerate(args):
                pending.fields[("enum", index)] = arg
            set_dst(node)
        elif name in ("Call0", "Call1", "Call2", "Call3", "Call4", "CallN"):
            args = self._call_args(df, b)
            callee = self.namer.function(df["fun"].value)
            args, deferred = self._normalise_optional_args(
                b, op_index, df["fun"].value, args, self._call_arg_regs(df)
            )
            out = self.g.find(args[1]) if len(args) == 2 else None
            if callee in OUT_ONLY and out is not None and out.kind == "ref":
                # The number-to-text natives only write through the reference (the length of the text
                # they produced) and have no other effect, so the text and its length are values of the
                # number: the pair `itos` + `String.__alloc__` is one pure conversion.
                cell = self.cell_reg[cast(int, out.attrs[0])]
                shape = "itos" if callee[1] == "std.itos" else "ftos"
                number = args[0]
                self.cell_pending[cell] = self.g.pure(shape + "len", (), number, ty=self.reg_desc[cell])
                set_dst(self.g.pure(shape, (), number, nonnull=True, ty=dst_desc()))
            elif (
                callee == ("fn", "$String.__alloc__")
                and len(args) == 2
                and (text := self._text_of(args[0], args[1], dst_desc())) is not None
            ):
                set_dst(text)
            elif (
                callee == ("fn", "$Std.string")
                and len(args) == 1
                and (boxed := self._boxed_int(args[0])) is not None
            ):
                set_dst(self.to_text(boxed, "int", dst_desc()))
            elif callee == ("fn", "$String.__add__") and len(args) == 2:
                set_dst(self.concat(args[0], args[1], dst_desc()))
            elif callee == ("fn", "hl.types.ArrayDyn.get_length") and len(args) == 1:
                # The erased array's length getter reads the backing array's size,
                # exactly what ArraySize and the wrappers' length fields read. Only
                # this std callee, on its ArrayDyn receiver, is folded.
                arg_regs = (
                    [r.value for r in df["args"].value]
                    if "args" in df
                    else [df[f"arg{i}"].value for i in range(5) if f"arg{i}" in df]
                )
                if arg_regs and self.reg_desc[arg_regs[0]] in (
                    "obj:hl.types.ArrayDyn",
                    "Null(obj:hl.types.ArrayDyn)",
                ):
                    self.guard(b, args[0])
                    set_dst(
                        g.pure(
                            "load",
                            ("ArraySize", dst_desc()),
                            args[0],
                            self.read(MEM, b),
                            ty=dst_desc(),
                        )
                    )
                else:
                    node = self.effect(b, "call", (callee,), *args, ty=dst_desc())
                    self._defer_optional_args(node, b, op_index, deferred)
                    set_dst(node)
            else:
                node = self.effect(b, "call", (callee,), *args, ty=dst_desc())
                self._defer_optional_args(node, b, op_index, deferred)
                set_dst(node)
        elif name in ("CallMethod", "CallThis"):
            args = self._call_args(df, b)
            arg_regs = [r.value for r in df["args"].value] if "args" in df else [
                df[f"arg{i}"].value for i in range(5) if f"arg{i}" in df
            ]
            if name == "CallThis":
                args = [self.reg(0, b)] + args
                arg_regs = [0] + arg_regs
            obj_reg = df["args"].value[0].value if name == "CallMethod" else 0
            if name == "CallMethod":
                self.guard(b, args[0])
            oty = type_of(obj_reg)
            direct = self.namer.devirtualise(oty, df["field"].value)
            # Parameter index == argument position for both spellings: CallMethod's args
            # already include the receiver as argument 0 (parameter `this`), CallThis's
            # prepend it.
            deferred: List = []
            if direct is not None:
                impls = self.namer.method_impls(oty, df["field"].value)
                if impls:
                    defaults = self._optional_defaults(impls[0])
                    args, deferred = self._normalise_optional_args_with(
                        b, op_index, args, arg_regs, defaults
                    )
                node = self.effect(b, "call", (direct,), *args, ty=dst_desc())
                self._defer_optional_args(node, b, op_index, deferred)
                set_dst(node)
            else:
                merged = self._virtual_optional_defaults(oty, df["field"].value, name == "CallThis")
                args, deferred = self._normalise_optional_args_with(
                    b, op_index, args, arg_regs, merged
                )
                method = self.namer.method(oty, df["field"].value)
                node = self.effect(b, "callmethod", (method, self.reg_desc[obj_reg]), *args, ty=dst_desc())
                self._defer_optional_args(node, b, op_index, deferred)
                set_dst(node)
        elif name == "CallClosure":
            fun = R("fun")
            args = [self.reg(r.value, b) for r in df["args"].value]
            known = g.find(fun)
            if known.kind == "sclosure":  # calling a closure over a known function is calling it
                set_dst(self.effect(b, "call", (known.attrs[0],), *args, ty=dst_desc()))
            elif known.kind == "iclosure":
                set_dst(self.effect(b, "call", (known.attrs[0],), known.args[0], *args, ty=dst_desc()))
            else:
                target = self._closure_call_target(known)
                if target is not None:
                    callee, leading = target
                    set_dst(self.effect(b, "call", (callee,), *leading, *args, ty=dst_desc()))
                else:
                    self.guard(b, fun)
                    set_dst(self.effect(b, "callclosure", (), fun, *args, ty=dst_desc()))
        elif name == "StaticClosure":
            set_dst(g.pure("sclosure", (self.namer.function(df["fun"].value),), nonnull=True, ty=dst_desc()))
        elif name == "InstanceClosure":
            set_dst(
                g.pure(
                    "iclosure", (self.namer.function(df["fun"].value),), R("obj"), nonnull=True, ty=dst_desc()
                )
            )
        elif name == "VirtualClosure":
            obj_reg = df["obj"].value
            obj = R("obj")
            self.guard(b, obj)
            method = self.namer.method(type_of(obj_reg), df["field"].value)
            set_dst(g.pure("vclosure", (method, self.reg_desc[obj_reg]), obj, nonnull=True, ty=dst_desc()))
        elif name == "NullCheck":
            self.guard(b, R("reg"))
        elif name == "Assert":
            self.effect(b, "assert", ())
        elif name in ("Throw", "Rethrow", "Ret", "Trap", "EndTrap", "Switch"):
            raise Unsupported(f"terminator {name} inside a block")
        else:
            raise Unsupported(f"opcode {name}")

    def _virtual_optional_defaults(self, oty: Type, field: int, _is_this: bool) -> Dict[int, object]:
        """Merged optional-arg defaults for a virtual call: every implementation the
        receiver's dynamic type can have must guard the parameter identically. Parameter
        indices are already argument positions (CallMethod args include the receiver)."""
        maps = [self._optional_defaults(fi) for fi in self.namer.method_impls(oty, field)]
        if not maps:
            return {}
        out: Dict[int, object] = {}
        for k in set().union(*maps):
            vals = [m.get(k) for m in maps]
            if vals[0] is not None and all(v == vals[0] for v in vals):
                out[k] = vals[0]
        return out

    def _call_args(self, df, b: int) -> List[Node]:
        if "args" in df:
            return [self.reg(r.value, b) for r in df["args"].value]
        return [self.reg(df[f"arg{i}"].value, b) for i in range(5) if f"arg{i}" in df]

    def _construct_arity(self, enum_reg: int, construct: int) -> Optional[int]:
        defn = self.func.regs[enum_reg].resolve(self.code).definition
        if isinstance(defn, Enum) and construct >= 0 and len(defn.constructs) > construct:
            return len(defn.constructs[construct].params)
        return None

    def _construct(self, enum_reg: int, construct: int) -> Tuple[str, str]:
        enum_type = self.func.regs[enum_reg].resolve(self.code).definition
        if isinstance(enum_type, Enum):
            construct_name = enum_type.constructs[construct].name.resolve(self.code)
            if enum_type.name.value == 0 or is_closure_ctx_name(enum_type.name.resolve(self.code)):
                # The one constructor of a capture context: unnamed in the original
                # (its name index reads the table's first string), `Ctx` in the
                # renderer's spelling. Compare the fields, not the spelling.
                construct_name = "Ctx"
            return (
                self.namer.type(self.func.regs[enum_reg].resolve(self.code)),
                construct_name,
            )
        self.namer.unstable = True
        return ("?", str(construct))

    def _closure_call_target(self, node: Node, depth: int = 0) -> Optional[Tuple[object, Tuple[Node, ...]]]:
        """The call a `callclosure` on `node` performs, when every value `node` can be
        denotes a closure with the same callee and the same bound arguments: a phi whose
        arms are all closures over one function is a direct call, not an indirect one.
        Returns (callee attrs, leading argument nodes) or None."""
        if depth > 8:
            return None
        node = self.g.find(node)
        if node.kind == "sclosure":
            return (node.attrs[0], ())
        if node.kind == "iclosure":
            return (node.attrs[0], (node.args[0],))
        if node.kind != "phi" or not node.args:
            return None
        seen: Set[Tuple[object, Tuple[int, ...]]] = set()
        spec: Optional[Tuple[object, Tuple[Node, ...]]] = None
        for arg in node.args:
            sub = self._closure_call_target(arg, depth + 1)
            if sub is None:
                return None
            callee, leading = sub
            key = (callee, tuple(self.g.find(a).id for a in leading))
            seen.add(key)
            if spec is None:
                spec = sub
        if len(seen) != 1 or spec is None:
            return None
        return spec

    def _handler_state(self, trap_id: int) -> Dict[Var, Node]:
        """What the handler of a trap sees on entry: the exception, a history that is one of those
        the protected region can have when something is raised, and for each register the region
        writes that the handler reads, the value last written before that point."""
        info = self.lifted.traps[trap_id]
        if not info.region <= self.processed:
            raise Unsupported("a catch handler that runs before its protected block")
        g = self.g
        exc_reg = self.lifted.blocks[trap_id].term.regs[0]
        state: Dict[Var, Node] = {exc_reg: g.pure("exc", (trap_id,), nonnull=True, ty=self.reg_desc[exc_reg])}
        mems = list({g.find(m).id: g.find(m) for m in self.trap_mems[trap_id]}.values())
        state[MEM] = g.pure("catchmem", (trap_id,), *mems) if mems else g.pure("excmem", (trap_id,))
        for r in sorted(info.needed):
            pairs: List[Node] = []
            for mem, value in [(self.read(MEM, trap_id), self.read(r, trap_id))] + self.trap_writes[trap_id][
                r
            ]:
                pairs.extend((mem, value))
            state[r] = g.pure("catchval", (self.reg_desc[r],), *pairs, ty=self.reg_desc[r])
        return state

    # -- driving ----------------------------------------------------------------------------------

    def process(self, b: int) -> None:
        block: Block = self.lifted.blocks[b]
        if b in self.handler_of:
            self.overrides[b] = self._handler_state(self.handler_of[b])
        self.cur[b] = dict(self.overrides.get(b, {}))
        # A value that was non-null at the end of every predecessor already processed is non-null
        # here; the ones not processed yet are back edges, which only add to what the loop entry knew.
        # A predecessor that branches on a value refines what its edge to this block knows: the
        # not-null edge of a null test carries that value as non-null, the null edge does not.
        # Redefinition needs no explicit kill: facts name SSA nodes, so a rewritten register's
        # new node is simply absent until something proves it again.
        known = [self.edge_facts.get((p, b), self.facts_out[p]) for p in self.preds[b] if p in self.facts_out]
        self.facts = set.intersection(*known) if known else set()
        self.cell_pending = {}
        if b == 0:
            start = self.cur[START]
            for r in sorted(self.cells, key=lambda reg: self.cells[reg]):
                if r in start:
                    self.cell_pending[r] = start[r]
        for op_index, op in enumerate(block.ops):
            self.run_op(op, b, op_index)
        term = block.term
        nodes: List[Node] = []
        if term.kind in ("ret", "throw", "rethrow"):
            reg = term.regs[0]
            if term.kind != "ret" or self.reg_kind[reg] != VOID_KIND:
                nodes.append(self.reg(reg, b))
        elif term.kind == "cond":
            nodes.extend(self.reg(r, b) for r in term.regs)
        elif term.kind == "switch":
            nodes.append(self.reg(term.regs[0], b))
        self.flush(b)
        self.exit_mem[b] = self.read(MEM, b)
        if term.kind in ("throw", "rethrow"):
            for trap_id in self.enclosing.get(b, ()):
                self.trap_mems[trap_id].append(self.read(MEM, b))
        self.processed.add(b)
        self.term_nodes[b] = nodes
        self.facts_out[b] = set(self.facts)
        if term.kind == "cond" and len(term.succs) == 2 and term.succs[0] != term.succs[1]:
            tested: List[Node] = []
            if term.pred == "null" and nodes:
                tested = [nodes[0]]
            elif term.pred == "eq" and len(nodes) == 2:
                tested = [nodes[1 - i] for i, nd in enumerate(nodes) if self.g.find(nd).kind == "null"]
            for nd in tested:
                nid = self.g.find(nd).id
                self.edge_facts[(b, term.succs[0])] = self.facts - {nid}
                self.edge_facts[(b, term.succs[1])] = self.facts | {nid}
        for s in dict.fromkeys(term.succs):
            self.unprocessed_preds[s] -= 1
            if self.unprocessed_preds[s] == 0:
                self.seal(s)


def rpo(lifted: Lifted) -> List[int]:
    n = len(lifted.blocks)
    seen: Set[int] = set()
    post: List[int] = []
    stack: List[Tuple[int, int]] = [(0, 0)]
    seen.add(0)
    while stack:
        node, i = stack.pop()
        succs = lifted.blocks[node].term.succs
        if i < len(succs):
            stack.append((node, i + 1))
            s = succs[i]
            if s not in seen:
                seen.add(s)
                stack.append((s, 0))
        else:
            post.append(node)
    assert len(seen) <= n
    return post[::-1]


def processing_order(lifted: Lifted, order: List[int]) -> List[int]:
    """Blocks in an order where every block follows the predecessors that do not reach it by a back
    edge, and a catch handler follows every block of the region it protects."""
    position = {b: i for i, b in enumerate(order)}
    edges: Dict[int, Set[int]] = {b: set() for b in order}
    for b in order:
        for s in lifted.blocks[b].term.succs:
            if position[s] > position[b]:  # forward edges only
                edges[b].add(s)
    for trap_id, info in lifted.traps.items():
        handler = lifted.blocks[trap_id].term.succs[1]
        for member in info.region:
            if member != handler:
                edges[member].add(handler)
    indegree = {b: 0 for b in order}
    for b in order:
        for s in edges[b]:
            indegree[s] += 1
    ready = sorted((b for b in order if indegree[b] == 0), key=lambda x: position[x])
    result: List[int] = []
    while ready:
        b = ready.pop(0)
        result.append(b)
        for s in sorted(edges[b], key=lambda x: position[x]):  # type: ignore[arg-type]
            indegree[s] -= 1
            if indegree[s] == 0:
                ready.append(s)
                ready.sort(key=lambda x: position[x])
    if len(result) != len(order):
        raise Unsupported("a catch handler entangled with the block it protects")
    return result


def check_reducible(lifted: Lifted, order: List[int]) -> None:
    """Every edge that goes back in reverse post-order must lead to a block that dominates its
    source. The facts carried into a loop header (what is known non-null) are only valid then."""
    position = {b: i for i, b in enumerate(order)}
    idom: Dict[int, int] = {order[0]: order[0]}

    def intersect(a: int, b: int) -> int:
        while a != b:
            while position[a] > position[b]:
                a = idom[a]
            while position[b] > position[a]:
                b = idom[b]
        return a

    changed = True
    while changed:
        changed = False
        for b in order[1:]:
            done = [p for p in lifted.preds[b] if p in idom]
            if not done:
                continue
            new = done[0]
            for p in done[1:]:
                new = intersect(p, new)
            if idom.get(b) != new:
                idom[b] = new
                changed = True
    for b in order:
        for s in lifted.blocks[b].term.succs:
            if position[s] <= position[b]:
                walk = b
                while walk != s and walk != idom[walk]:
                    walk = idom[walk]
                if walk != s:
                    raise Unsupported("irreducible control flow")


def build(
    code: Bytecode, func: Function, lifted: Lifted, namer: Namer, strict: bool, ignore_positions: bool = True
) -> Built:
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, 20000))
    try:
        builder = Builder(code, func, lifted, namer, strict, ignore_positions)
        g = builder.g
        # Entry state: parameters, then the memory chain.
        start = builder.cur[START]
        signature = func.type.resolve(code).definition
        nparams = len(signature.args) if isinstance(signature, Fun) else 0
        for i in range(nparams):
            start[i] = g.pure("param", (i, builder.reg_desc[i]), ty=builder.reg_desc[i])
        start[MEM] = g.pure("entrymem", ())
        builder.unprocessed_preds[0] -= 1  # the virtual start edge
        builder.facts_out[START] = set()
        if builder.unprocessed_preds[0] == 0:
            builder.seal(0)
        order = rpo(lifted)
        check_reducible(lifted, order)
        for b in processing_order(lifted, order):
            builder.process(b)
        g.simplify_phis()
        builder.finish_optional_args()
        builder.normalise_dead_cells()
        g.strip_nullchecks_from_pure()
        builder.merge_nullcheck_runs()
        # `normalise_dead_cells` aliases cell reads and dead writes after the first
        # `simplify_phis` pass; a phi whose operands only became equal through those
        # aliases is still single-valued, so simplify once more.
        g.simplify_phis()
        # Sparse conditional constant propagation over the finished SSA graph: fold branches
        # whose condition is a constant value, drop the edges and blocks that leaves dead,
        # re-thread phi operands and renumber blocks canonically. Runs last so every
        # per-block table the earlier passes consult is still indexed by the original ids.
        from .sccp import canonicalise

        canonicalise(builder)
        built = Built(g, lifted)
        built.exit_mem = [m for m in builder.exit_mem if m is not None]
        built.term_nodes = builder.term_nodes
        built.unstable = namer.unstable
        return built
    except RecursionError as exc:
        raise Unsupported("function too deeply nested") from exc
    finally:
        sys.setrecursionlimit(old)
