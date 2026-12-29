"""Builds the value graph a function is summarised as: its terms, and their construction from lifted ops."""

from __future__ import annotations

import struct
import sys
from typing import Dict, List, Optional, Set, Tuple, Union, cast

from ..core import Bytecode, Enum, Fun, Function, Opcode, Ref, Type, tIndex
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

    def strip_nullchecks_from_pure(self) -> None:
        """A load is ordered against writes, not against null checks. Only strip its
        memory input: a memory phi or catch history still records the checks, and
        `safecast` can be either a pure conversion or a throwing effect."""
        for node in self.nodes:
            if node.kind not in ("load", "cellread", "global") or not node.args:
                continue
            mem = self.find(node.args[-1])
            while mem.kind in ("nullcheck", "nullchecks"):
                mem = self.find(mem.args[0])
            node.args[-1] = mem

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


def _float_literal(value: float, kind: int) -> str:
    """Round on every register write, including loads from the double-precision pool."""
    if kind == 5:
        value = struct.unpack("f", struct.pack("f", value))[0]
    return repr(float(value))


def _pool_float(value: float, kind: int) -> str:
    # The JIT loads literal -0 as +0; repr also loses NaN payloads.
    if value != value or (value == 0 and struct.pack(">d", value)[0]):
        raise Unsupported("backend-dependent floating-point literal")
    return _float_literal(value, kind)


def _default_value_key(
    op, code: Bytecode, namer: Namer, regs: List[tIndex]
) -> Optional[Tuple[str, Tuple[object, ...]]]:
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
        return "float", (desc, _pool_float(df["ptr"].resolve(code).value, namer.kind_of(regs[dst].value)))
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
        self.reducible = False
        self.has_setglobal = any(op.op == "SetGlobal" for b in lifted.blocks for op in b.ops)
        self.cells: Dict[int, int] = {}
        self.pending: Dict[int, _Pending] = {}
        self.cell_pending: Dict[int, Node] = {}
        self.addressed: Set[int] = set()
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
        self.deferred_calls: List[Tuple[Node, int, Node, object]] = []
        """Call, argument index, pending cell value at the call, and expected default."""
        self._normalise_optional_refs()
        self._find_cells()
        self._find_ref_reach()
        self._find_handlers()

    # -- setup -------------------------------------------------------------------------------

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
        if cterm.pred.startswith("effect:"):
            return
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
        term = self.lifted.blocks[b].term.kind
        leaves = term == "ret" or (term in ("throw", "rethrow") and b not in self.enclosing)
        for r in self.pending_cells():
            # A reference to a register cannot outlive the function (it points into the stack), so a
            # value left in one as the function returns is never seen.
            if not leaves and (
                self.lifted.traps or r in self.live_out[b] or self.cells[r] in self.ref_reach[b]
            ):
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
            self.cell_pending[r] = node
            if self.enclosing.get(b):
                # A handler may read the cell through an alias, even when the
                # register itself isn't live on entry to the handler.
                self.flush_cell(r, b)
        else:
            enclosing = [t for t in self.enclosing.get(b, ()) if r in self.trap_writes[t]]
            if enclosing and self.g.find(node).id in self.pending:
                node = self.materialise(self.g.find(node), b)
            self.write(r, b, node)
            for trap_id in enclosing:
                # Pure writes on different branches (or successive writes on one
                # branch) can have identical memory histories. Keep the site and
                # order when the digest groups a handler's possible values.
                writes = self.trap_writes[trap_id][r]
                site = self.g.pure("catchwrite", (b, len(writes)), self.read(MEM, b))
                writes.append((site, node))

    def effect(
        self, b: int, kind: str, attrs: Tuple[object, ...], *args: Node, nonnull: bool = False, ty: str = ""
    ) -> Node:
        if kind != "cellwrite":
            if self.cell_pending:
                # Calls and indirect stores may reach a cell through a phi or an escaped
                # reference. A handler can also read it if this instruction throws.
                if b in self.enclosing or kind in ("call", "callmethod", "callclosure", "Setref", "compare"):
                    for r in self.pending_cells():
                        if self.lifted.traps or self.cells[r] in self.addressed:
                            self.flush_cell(r, b)
                else:
                    for arg in args:
                        found = self.g.find(arg)
                        if found.kind == "ref":
                            self.flush_cell(self.cell_reg[cast(int, found.attrs[0])], b)
            for trap_id in self.enclosing.get(b, ()):
                self.trap_mems[trap_id].append(self.read(MEM, b))
        node = self.g.effect(kind, attrs, self.read(MEM, b), *args, nonnull=nonnull, ty=ty)
        node.block = b
        self.write(MEM, b, node)
        return node

    def pending_cells(self) -> List[int]:
        """Registers with a held-back write, by cell: writes to distinct cells commute, and
        register numbers are an allocation detail."""
        return sorted(self.cell_pending, key=lambda r: self.cells[r])

    def flush_cell(self, r: int, b: int) -> None:
        pending = self.cell_pending.pop(r, None)
        if pending is not None:
            self.effect(b, "cellwrite", (self.cells[r],), pending)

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
    # - `finish_optional_args` uses the cell's SSA value at the call, once phis are sealed.
    #   Only the dead-cell pass can then remove writes, after it has seen all observers.

    def _normalise_optional_refs(self) -> None:
        """Rewrite `Ref dst=rR, src=rC` to `Null dst=rR` when `rR` is used only as arguments of one
        direct call whose every position it fills is a defaulted optional parameter equal to the
        constant last written to `rC`. Runs before `_find_cells`, so a source register left with no
        references stays an ordinary SSA register."""
        lifted = self.lifted
        # Every definition and use of every register, for the single-def/single-use checks.
        defs_of: Dict[int, List[Tuple[int, int]]] = {}
        uses_of: Dict[int, List[Tuple[int, int, int]]] = {}
        refs: Dict[int, int] = {}
        for b, block in enumerate(lifted.blocks):
            for j, op in enumerate(block.ops):
                if op.op == "Ref":
                    cell = op.df["src"].value
                    refs[cell] = refs.get(cell, 0) + 1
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
                if rR == rC or refs[rC] != 1 or len(defs_of.get(rR, ())) != 1:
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
                # Ref takes the address, not a snapshot. The unique reference cannot
                # escape before this call, but a direct write still changes its input.
                if ju <= j or any(bd == b and j < jd < ju for bd, jd in defs_of.get(rC, ())):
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
                key = _default_value_key(const_op, self.code, self.namer, self.func.regs)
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
            # Only a leading sequence of default diamonds is independent of earlier
            # effects. A branch into an Unref could bypass its null guard.
            for i in range(0, len(ops) - 3, 4):
                jn, const, ja, un = ops[i : i + 4]
                if not (
                    jn.op == "JNotNull"
                    and jn.df["offset"].value == 2
                    and const.op in _DEFAULT_CONST_OPS
                    and ja.op == "JAlways"
                    and ja.df["offset"].value == 1
                    and un.op == "Unref"
                    and un.df["src"].value == jn.df["reg"].value
                    and un.df["dst"].value == const.df["dst"].value
                ):
                    break
                k = jn.df["reg"].value
                if k >= nparams or not isinstance(regs[k].resolve(self.code).definition, Ref):
                    break
                for j, op in enumerate(ops):
                    uses, defs = uses_defs(op)
                    # A later definition need not dominate later uses. Do not mistake
                    # a conditional register reuse for a kill on every path.
                    if (k in uses and j not in (i, i + 3)) or (k in defs and j <= i + 3):
                        break
                    if j > i + 3:
                        if "offset" in op.df and j + 1 + op.df["offset"].value <= i + 3:
                            break
                        if op.op == "Switch" and any(
                            j + 1 + o.value <= i + 3 for o in op.df["offsets"].value
                        ):
                            break
                else:
                    result[k] = _default_value_key(const, self.code, self.namer, regs)
        self._opt_defaults[findex] = result
        return result

    def _call_arg_regs(self, df) -> List[int]:
        if "args" in df:
            return [r.value for r in df["args"].value]
        return [df[f"arg{i}"].value for i in range(5) if f"arg{i}" in df]

    def _call(
        self, b: int, kind: str, attrs: Tuple[object, ...], args: List[Node], ty: str, impls: List[int]
    ) -> Node:
        """Capture the SSA value actually passed, before the call flushes pending cells."""
        if not self.cell_pending or not impls:
            return self.effect(b, kind, attrs, *args, ty=ty)
        candidates = []
        for k, arg in enumerate(args):
            ref = self.g.find(arg)
            if ref.kind != "ref":
                continue
            pending = self.cell_pending.get(self.cell_reg[cast(int, ref.attrs[0])])
            if pending is None:
                continue
            expected = self._optional_defaults(impls[0]).get(k)
            if expected is not None and all(self._optional_defaults(fi).get(k) == expected for fi in impls):
                candidates.append((k, pending, expected))
        call = self.effect(b, kind, attrs, *args, ty=ty)
        for k, pending, expected in candidates:
            self.deferred_calls.append((call, k, pending, expected))
        return call

    def finish_optional_args(self) -> None:
        """A sealed, single-valued phi aliases its constant. Never fall back to scanning
        raw constant writes: a later nonconstant definition or alias may supersede them."""
        for call, k, pending, expected in self.deferred_calls:
            value = self.g.find(pending)
            if not value.args and (value.kind, value.attrs) == expected:
                call.args[1 + k] = self.g.pure("null", ())

    # -- dead cell writes -----------------------------------------------------------------
    #
    # A `cellwrite` is observable only through a later read of the same cell: a `cellread`,
    # an `Unref` load, or a `ref` handed to a call (the callee may read the cell). For every
    # observer, the first write of its cell on each memory path is what it sees; a write no
    # observer can see is spliced out of the memory chain, and a `cellread`/`Unref` load
    # whose every path sees one single write reads that write's value directly — the same
    # value a function that kept the cell in a register produces.
    #
    # Any use of a `ref` except an `Unref` load can expose or mutate the cell. In
    # particular, a callee can write through it, invalidating the pre-call value.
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
            if f.kind == "catchmem":
                # A handler may see any protected history, including a partial
                # effect. Retain the writes but do not forward through this join.
                initial = True
                stack.extend(f.args)
            elif f.kind in ("entrymem", "excmem", "undef"):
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
                    cell_reads.setdefault(cell, []).append((n.id, n.args[0]))
                else:
                    ref_cells[n.id] = cell
            elif n.kind == "load" and len(n.args) >= 2 and n.attrs and n.attrs[0] == "Unref":
                rv = g.find(n.args[0])
                if rv.kind == "ref" and rv.attrs and isinstance(rv.attrs[0], int):
                    unref_loads.append((n.id, rv.attrs[0], n.args[1]))
        if not writes:
            return
        # Pass 2: only direct Unref loads are known not to mutate or retain a ref.
        unref_set = {nid for nid, _, _ in unref_loads}
        escape: Set[int] = set()
        for n in g.nodes:
            if n.id not in unref_set:
                for arg in n.args:
                    cell = ref_cells.get(g.find(arg).id)
                    if cell is not None:
                        escape.add(cell)
        for nodes in self.term_nodes:
            for nd in nodes:
                cell = ref_cells.get(g.find(nd).id)
                if cell is not None:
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

        Stay inside the block and outside protected regions: a handler can see
        different register values at successive checks, even with no store.
        """
        g = self.g
        for b in range(self.nblocks):
            tail = self.exit_mem[b]
            if tail is None or b in self.enclosing:
                continue
            chain: List[Node] = []
            cur = tail
            while True:
                node = g.find(cur)
                if node.block != b or node.kind == "phi":
                    break
                chain.append(node)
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
                    # A block's tail can also feed successor effects and memory phis.
                    g.alias(run[-1], g.effect("nullchecks", (), *margs))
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
        if kind in FLOAT_KINDS:
            folded = self.fold_float(name, kind, desc, a, b)
            return folded if folded is not None else self.g.pure(name, (desc,), a, b, ty=desc)
        a_ty, b_ty = self.g.find(a).ty, self.g.find(b).ty
        ca = self.const_int(a) if a_ty == desc else None
        shift_i32 = b_ty == "I32" and name in ("Shl", "SShr", "UShr")
        cb = self.const_int(b) if b_ty == desc or shift_i32 else None
        width = WIDTH.get(kind)
        if width is not None:
            if ca is not None and cb is not None:
                folded = self._fold(name, ca, cb, width)
                if folded is not None:
                    return self.g.pure("int", (desc, folded), ty=desc)
            linear = self.linear_arith(name, desc, width, a, b, ca, cb)
            if linear is not None:
                return linear
            if a_ty == desc and cb == 0 and name in ("Or", "Xor", "SShr", "UShr"):
                return a
            if b_ty == desc and ca == 0 and name in ("Or", "Xor"):
                return b
        elif kind in INT_KINDS and a_ty == desc and cb == 0 and name in ("Add", "Sub", "Or", "Xor"):
            return a
        return self.g.pure(name, (desc,), a, b, ty=desc)

    def convert_const(
        self, name: str, src: Node, src_kind: int, dst_kind: int, dst_desc: str
    ) -> Optional[Node]:
        """Numeric conversions of constants."""
        if name == "ToInt" and src_kind in FLOAT_KINDS and dst_kind in WIDTH:
            number = self.const_float(src)
            # The JIT uses a 32-bit conversion even for an I64 destination.
            lower = -(2**31) - 1 if dst_kind == 3 else -1
            if number is not None and lower < number < 2**31:
                return self.g.pure("int", (dst_desc, int(number)), ty=dst_desc)
            return None
        if name not in ("ToSFloat", "ToUFloat"):
            return None
        value = self.const_int(src)
        if value is None:
            return None
        if name == "ToSFloat" and src_kind in (1, 2, 3, 4) and dst_kind in FLOAT_KINDS:
            if dst_kind == 5:
                # Round the integer to F32 precision before converting to a Python float.
                shift = abs(value).bit_length() - 24
                if shift > 0:
                    halfway = 1 << (shift - 1)
                    odd = (value >> shift) & 1
                    value = ((value + halfway - 1 + odd) >> shift) << shift
        elif name == "ToUFloat" and src_kind in (1, 2, 3) and dst_kind == 6:
            # In the JIT this opcode calls uint_to_double(unsigned int).
            value &= 0xFFFFFFFF
        else:
            return None
        return self.g.pure("float", (dst_desc, _float_literal(float(value), dst_kind)), ty=dst_desc)

    def const_float(self, node: Node) -> Optional[float]:
        node = self.g.find(node)
        if node.kind == "float":
            return float(str(node.attrs[1]))
        return None

    def fold_float(self, name: str, kind: int, desc: str, a: Node, b: Optional[Node]) -> Optional[Node]:
        """Arithmetic on float constants, computed as the machine would (IEEE double, or single)."""
        if (
            kind not in FLOAT_KINDS
            or self.g.find(a).ty != desc
            or (b is not None and self.g.find(b).ty != desc)
        ):
            return None
        x = self.const_float(a)
        y = self.const_float(b) if b is not None else None
        if x is None or (b is not None and y is None):
            return None
        try:
            if name == "Neg" and b is None and x != 0:
                # The JIT subtracts from +0; HLC uses unary minus. They disagree for +0.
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
            # The literal spelling loses the NaN payload and sign.
            if value != value:
                return None
            literal = _float_literal(value, kind)
        except (ZeroDivisionError, OverflowError):
            return None
        return self.g.pure("float", (desc, literal), ty=desc)

    def _lin(self, node: Node, desc: str, constant: Optional[int]) -> Tuple[int, Dict[Node, int]]:
        """`node` as constant + sum of coefficient * atom, in wrapping integer arithmetic."""
        if constant is not None:
            return constant, {}
        node = self.g.find(node)
        if node.kind == "lin" and node.ty == desc:
            base, items = node.attrs[1], node.attrs[2]
            assert isinstance(base, int) and isinstance(items, tuple)
            coeffs: Dict[Node, int] = {}
            for atom, coefficient in zip(node.args, items):
                atom = self.g.find(atom)
                # Distinct atoms may have since aliased to the same value.
                coeffs[atom] = coeffs.get(atom, 0) + cast(int, coefficient)
            return base, coeffs
        return 0, {node: 1}

    def linear_arith(
        self, name: str, desc: str, width: int, a: Node, b: Node, ca: Optional[int], cb: Optional[int]
    ) -> Optional[Node]:
        """Add, Sub and multiplication or shift by a constant keep a value in the form
        `c + k1*x1 + k2*x2 ...`, so that `(x + 1 + 1) - (x + 1)` and `1` are the same value."""
        if name in ("Mul", "Shl"):
            if name == "Shl":
                if cb is None or not 0 <= cb < width:
                    return None
                atom, constant, scale = a, ca, 1 << cb
            elif ca is not None:
                atom, constant, scale = b, cb, ca
            elif cb is not None:
                atom, constant, scale = a, ca, cb
            else:
                return None
            const, coeffs = self._lin(atom, desc, constant)
            const *= scale
            for atom in coeffs:
                coeffs[atom] *= scale
        elif name in ("Add", "Sub"):
            sign = 1 if name == "Add" else -1
            const, coeffs = self._lin(a, desc, ca)
            const_b, coeffs_b = self._lin(b, desc, cb)
            const += sign * const_b
            for atom, coefficient in coeffs_b.items():
                coeffs[atom] = coeffs.get(atom, 0) + sign * coefficient
        else:
            return None
        const = _wrap(const, width)
        ordered = sorted(
            ((atom, w) for atom, coefficient in coeffs.items() if (w := _wrap(coefficient, width))),
            key=lambda item: item[0].id,
        )
        if not ordered:
            return self.g.pure("int", (desc, const), ty=desc)
        if len(ordered) == 1 and const == 0:
            atom, coefficient = ordered[0]
            if coefficient == 1 and atom.ty == desc:
                return atom
        return self.g.pure(
            "lin", (desc, const, tuple(c for _, c in ordered)), *(a for a, _ in ordered), ty=desc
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
                # HLC casts to unsigned int even for I64; the JIT uses the register width.
                if width != 32:
                    return None
                x, y = a & 0xFFFFFFFF, b & 0xFFFFFFFF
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

    def run_op(self, op, b: int) -> None:  # noqa: C901 - one case per opcode family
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
            value = _pool_float(df["ptr"].resolve(code).value, self.reg_kind[df["dst"].value])
            set_dst(g.pure("float", (dst_desc(), value), ty=dst_desc()))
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
            # The JIT increments a 32-bit word, not a full I64.
            if kind != 3:
                set_dst(g.pure(name, (desc,), self.reg(dst, b), ty=desc))
                return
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
            if name == "ToVirtual" and g.find(src_node).kind == "null":
                # `hl_to_virtual` returns null for null before it looks at any type.
                set_dst(src_node)
                return
            if self.strict and name == "ToVirtual":
                set_dst(self.effect(b, name, attrs, src_node, ty=dst_desc()))
                return
            converted = None
            if g.find(src_node).ty == self.reg_desc[src_reg]:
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
            elif (
                inner.kind == "null"
                and _is_dynamic_kind(self.reg_kind[src_reg])
                and _is_dynamic_kind(self.reg_kind[df["dst"].value])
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
            source = R("src")
            if name == "GetTID":
                self.guard(b, source)
            set_dst(g.pure(name, (), source, ty=dst_desc()))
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
            cell = self.cells[df["src"].value]
            self.addressed.add(cell)
            set_dst(g.pure("ref", (cell,), nonnull=True, ty=dst_desc()))
        elif name == "Unref":
            ref = R("src")
            self.guard(b, ref)
            if g.find(ref).kind == "ref":
                self.flush_cell(self.cell_reg[cast(int, g.find(ref).attrs[0])], b)
            elif self.cell_pending:
                for r in self.pending_cells():
                    self.flush_cell(r, b)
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
                arg_regs = self._call_arg_regs(df)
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
                    set_dst(self.effect(b, "call", (callee,), *args, ty=dst_desc()))
            else:
                set_dst(self._call(b, "call", (callee,), args, dst_desc(), [df["fun"].value]))
        elif name in ("CallMethod", "CallThis"):
            args = self._call_args(df, b)
            if name == "CallThis":
                args = [self.reg(0, b)] + args
                obj_reg = 0
            else:
                self.guard(b, args[0])
                obj_reg = df["args"].value[0].value
            oty = type_of(obj_reg)
            field = df["field"].value
            # Dispatch is by slot. A subclass can replace that slot with a
            # differently named proto; name-based devirtualisation alone misses it.
            impls = self.namer.method_impls(oty, field)
            direct = self.namer.devirtualise(oty, field) if len(impls) == 1 else None
            if direct is not None:
                set_dst(self._call(b, "call", (direct,), args, dst_desc(), impls))
            else:
                method = self.namer.method(oty, field)
                attrs = (method, self.reg_desc[obj_reg])
                set_dst(self._call(b, "callmethod", attrs, args, dst_desc(), impls))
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
        """The histories and register values visible before assigning the caught exception."""
        info = self.lifted.traps[trap_id]
        if not info.region <= self.processed:
            raise Unsupported("a catch handler that runs before its protected block")
        g = self.g
        mems = list({g.find(m).id: g.find(m) for m in self.trap_mems[trap_id]}.values())
        state: Dict[Var, Node] = {
            MEM: g.pure("catchmem", (trap_id,), *mems) if mems else g.pure("excmem", (trap_id,))
        }
        for r in sorted(info.needed):
            if r in self.cells:
                continue  # recovered from the memory history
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
        trap_id = self.handler_of.get(b)
        self.cur[b] = self._handler_state(trap_id) if trap_id is not None else {}
        # A value that was non-null at the end of every predecessor already processed is non-null
        # here; the ones not processed yet are back edges, which only add to what the loop entry knew.
        # A predecessor that branches on a value refines what its edge to this block knows: the
        # not-null edge of a null test carries that value as non-null, the null edge does not.
        # Redefinition needs no explicit kill: facts name SSA nodes, so a rewritten register's
        # new node is simply absent until something proves it again.
        known = [self.edge_facts.get((p, b), self.facts_out[p]) for p in self.preds[b] if p in self.facts_out]
        # A cycle with multiple entries can arrive via an unprocessed edge
        # without ever taking a known incoming path. Keep the check in that
        # case. SSA values still use all predecessors when the block seals.
        complete = self.reducible or len(known) == len(self.preds[b])
        self.facts = set.intersection(*known) if known and complete else set()
        self.cell_pending = {}
        # A reused temporary cannot be observed through an alias before its
        # first Ref. Include back edges; exceptional paths bypass normal preds.
        self.addressed.clear()
        if self.cells and not self.lifted.traps:
            for pred in self.lifted.preds[b]:
                self.addressed.update(self.ref_reach[pred])
        if trap_id is not None:
            # An enclosing handler or a reference to the register can observe
            # this assignment just like an explicit write in the handler.
            exc = self.lifted.blocks[trap_id].term.regs[0]
            self.put(exc, b, self.g.pure("exc", (trap_id,), nonnull=True, ty=self.reg_desc[exc]))
        if b == 0:
            start = self.cur[START]
            for r in sorted(self.cells, key=lambda reg: self.cells[reg]):
                if r in start:
                    self.cell_pending[r] = start[r]
        for op in block.ops:
            self.run_op(op, b)
        term = block.term
        nodes: List[Node] = []
        if term.kind in ("ret", "throw", "rethrow"):
            reg = term.regs[0]
            if term.kind != "ret" or self.reg_kind[reg] != VOID_KIND:
                nodes.append(self.reg(reg, b))
        elif term.kind == "cond":
            nodes.extend(self.reg(r, b) for r in term.regs)
            if term.pred.startswith("effect:"):
                # Runtime comparators can mutate memory or enter a handler.
                self.effect(b, "compare", (term.pred,), *nodes)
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


def is_reducible(lifted: Lifted, order: List[int]) -> bool:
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
                    return False
    return True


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
        builder.reducible = is_reducible(lifted, order)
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
