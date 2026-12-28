"""Position-independent canonicalisation of the lifted CFG and its SSA value graph.

The lifter already removes layout noise (empty jumps, twin blocks, constant branches it can
decide from one block's own opcodes, and the exact bool-diamond). What remains are differences
that only become visible once SSA values and constants are known across block boundaries:

- a branch whose condition is a constant SSA value (a phi of one constant, a folded comparison,
  a `null` literal tested by `JNull`) but which the per-block opcode facts could not see;
- the dead edges and blocks such a branch leaves behind, whose phis then collapse further.

All of it is sparse conditional constant propagation over the value graph: constants are
properties of SSA values, not of the block a register happens to be read in, so the result does
not depend on how the original spelled the control flow. Dead edges are removed, phi operands
are re-aligned to the surviving predecessors in canonical order, trivial phis collapse, and the
blocks are renumbered by a canonical walk; the passes iterate to a fixpoint. Canonicalising an
already canonical graph is a no-op.
"""

from __future__ import annotations

import math
import struct
from typing import Dict, List, Literal, Optional, Set, Tuple, Union

from .build import ARITH, Builder, Graph, Node, _wrap
from .lift import Term, Unsupported

# Store floats by spelling so NaNs converge and opposite signed zeros stay distinct
# at a phi. Compare them as numbers only when evaluating a predicate.
Const = Union[Tuple[Literal["i"], object, int], Tuple[Literal["f"], object, str], Tuple[Literal["n"]]]

_INT_DESCS = {"I32": 32, "I64": 64, "U8": 8, "U16": 16, "Bool": 1}
_FLOAT_DESCS = {"F32", "F64"}
_FLOAT_ARITH = {"Add", "Sub", "Mul", "SDiv", "Neg"}
_FOLDABLE = ARITH | _FLOAT_ARITH | {"Not", "lin"}


def _float_const(desc: object, value: float) -> Const:
    if desc == "F32":
        try:
            value = struct.unpack("f", struct.pack("f", value))[0]
        except OverflowError:
            value = math.copysign(math.inf, value)
    return ("f", desc, repr(value))


def _leaf_const(node: Node) -> Optional[Const]:
    kind = node.kind
    if kind == "int":
        desc, value = node.attrs
        width = _int_width(desc)
        if isinstance(value, int) and width is not None:
            if width == 1 and value not in (0, 1):
                return None
            value = value & ((1 << width) - 1) if width < 32 else _wrap(value, width)
            return ("i", desc, value)
    elif kind == "float":
        desc, text = node.attrs
        if desc in _FLOAT_DESCS:
            return _float_const(desc, float(str(text)))
    elif kind == "null":
        return ("n",)
    # A string, bytes or type node can prove non-nullness, but its canonical
    # spelling does not tell us whether two references are the same pointer.
    return None


def _int_width(desc: object) -> Optional[int]:
    return _INT_DESCS.get(desc) if isinstance(desc, str) else None


def _eval_arith(name: str, desc: object, args: List[Const]) -> Optional[Const]:
    # Only I32/I64 arithmetic has the builder's signed-width wrap semantics.
    width = _int_width(desc)
    a, b = args
    if width not in (32, 64) or a[0] != "i" or b[0] != "i" or a[1] != desc:
        return None
    if b[1] != desc:
        if b[1] not in ("I32", "I64") or name not in ("Shl", "SShr", "UShr"):
            return None
    value = Builder._fold(name, a[2], b[2], width)
    return None if value is None else ("i", desc, value)


def _eval_float(name: str, desc: object, args: List[Const]) -> Optional[Const]:
    """Constant-fold one pure float node; mirrors `Builder.fold_float`."""
    vals = []
    for arg in args:
        if arg[0] != "f" or arg[1] != desc:
            return None
        vals.append(float(arg[2]))
    try:
        if name == "Neg":
            # HashLink's JIT can implement negation as subtraction from +0.
            if vals[0] == 0.0:
                return None
            value = -vals[0]
        elif name == "Add":
            value = vals[0] + vals[1]
        elif name == "Sub":
            value = vals[0] - vals[1]
        elif name == "Mul":
            value = vals[0] * vals[1]
        elif name == "SDiv":
            value = vals[0] / vals[1]
        else:
            return None
    except (ZeroDivisionError, OverflowError):
        return None
    return None if math.isnan(value) else _float_const(desc, value)


def _eval_pred(pred: str, operands: List[Optional[Const]], nonnull: List[bool]) -> Optional[bool]:
    """Whether a normalised conditional predicate holds for constant operands.

    The lifted `cond` successors are ordered [true-edge, false-edge] for the normalised
    predicate, so the result maps directly onto `term.succs`. `nonnull[i]` marks an operand
    proven not to be null even when it is not a constant. Integer comparisons use the
    operands' own widths; float `lt`/`lte` are evaluated with IEEE semantics (a constant
    NaN simply makes them false), which is exact — the NaN hazard only concerns *rewriting*
    one predicate as the negated dual of another, not evaluating constants."""
    if len(operands) == 1:
        (a,) = operands
        if pred == "true" and a is not None and a[0] == "i":
            return a[2] != 0
        if pred == "null":
            if a == ("n",):
                return True
            return False if nonnull[0] else None
        return None
    if len(operands) != 2:
        return None
    a, b = operands
    if pred == "eq":
        if a == ("n",):
            return True if b == ("n",) else False if nonnull[1] else None
        if b == ("n",):
            return False if nonnull[0] else None
    if a is None or b is None:
        return None
    if a[0] == "i" and b[0] == "i" and a[1] == b[1]:
        if pred == "eq":
            return a[2] == b[2]
        width = _int_width(a[1])
        if pred == "slt" and width in (32, 64):
            # The JIT uses signed CMP8/CMP16 for narrow comparisons, whereas
            # generated C can compare the unsigned storage directly.
            return a[2] < b[2]
        # hl2c's unsigned comparison casts to 32 bits, unlike the I64 JIT.
        if pred == "ult" and width is not None and width <= 32:
            mask = (1 << width) - 1
            return (a[2] & mask) < (b[2] & mask)
    if a[0] == "f" and b[0] == "f" and a[1] == b[1]:
        x, y = float(str(a[2])), float(str(b[2]))
        if pred == "eq":
            return x == y
        if pred == "lt":
            return x < y
        if pred == "lte":
            return x <= y
    return None


def _eval_pure(node: Node, args: List[Const]) -> Optional[Const]:
    kind = node.kind
    desc = node.attrs[0] if node.attrs else None
    if kind == "Not":
        a = args[0]
        if node.ty == "Bool" and a[0] == "i" and a[1] == "Bool":
            return ("i", "Bool", 0 if a[2] else 1)
        return None
    if desc in _FLOAT_DESCS and kind in _FLOAT_ARITH:
        return _eval_float(kind, desc, args)
    if kind in ARITH:
        return _eval_arith(kind, desc, args)
    if kind == "lin":
        # attrs = (desc, base, coeffs); args are the atoms
        _desc, base, coeffs = node.attrs
        width = _int_width(_desc)
        if width not in (32, 64) or not isinstance(base, int) or not isinstance(coeffs, tuple):
            return None
        if len(coeffs) != len(args):
            return None
        total = base
        for coeff, atom in zip(coeffs, args):
            if atom[0] != "i" or atom[1] != _desc or not isinstance(coeff, int):
                return None
            total += coeff * atom[2]
        return ("i", _desc, _wrap(total, width))
    return None


class Canon:
    """One function's canonicalisation state: the graph plus the builder's per-block tables."""

    def __init__(self, builder) -> None:  # noqa: ANN001
        self.builder = builder
        self.g: Graph = builder.g
        self.lifted = builder.lifted
        self.n = len(self.lifted.blocks)

    # -- constants ---------------------------------------------------------------------

    def constants(self) -> Tuple[Dict[int, Const], Set[int]]:
        """(constant value, proven-nonnull set) of every node, as least fixed points.

        A phi is constant only when every operand is the same constant, and non-null only when
        every operand is non-null; an operand that is non-constant (or not yet known) spoils
        both. Within this fixed point, facts only grow; purely cyclic phis cannot
        prove anything by themselves."""
        g = self.g
        consts: Dict[int, Optional[Const]] = {n.id: _leaf_const(n) for n in g.nodes}
        nonnull = {n.id: bool(n.nonnull) for n in g.nodes}
        changed = True
        while changed:
            changed = False
            for node in g.nodes:
                if g.find(node) is not node:
                    continue
                if consts[node.id] is None:
                    c = self._node_const(node, consts, nonnull)
                    if c is not None:
                        consts[node.id] = c
                        changed = True
                if not nonnull[node.id] and node.kind == "phi" and node.args:
                    if all(nonnull[g.find(a).id] for a in node.args):
                        nonnull[node.id] = True
                        changed = True
        return (
            {i: c for i, c in consts.items() if c is not None},
            {i for i, v in nonnull.items() if v},
        )

    def _node_const(
        self, node: Node, consts: Dict[int, Optional[Const]], nonnull: Dict[int, bool]
    ) -> Optional[Const]:
        kind = node.kind
        if kind == "predbool":
            pred, negated = node.attrs
            args = [self.g.find(a).id for a in node.args]
            result = _eval_pred(str(pred), [consts[a] for a in args], [nonnull[a] for a in args])
            return None if result is None else ("i", "Bool", int(result != negated))
        if kind == "phi":
            if not node.args:
                return None
            vals = [consts.get(self.g.find(a).id) for a in node.args]
            first = vals[0]
            if first is None or any(v != first for v in vals):
                return None
            return first
        if kind not in _FOLDABLE or not node.args:
            return None
        args = [consts.get(self.g.find(a).id) for a in node.args]
        if any(v is None for v in args):
            return None
        return _eval_pure(node, [v for v in args if v is not None])

    # -- one pass ------------------------------------------------------------------------

    def _edge_value(self, node: Node, b: int, slot: int) -> Optional[Node]:
        """A phi at `b` selects the incoming slot; other definitions are shared."""
        node = self.g.find(node)
        if node.kind == "phi" and node.block == b:
            return self.g.find(node.args[slot]) if slot < len(node.args) else None
        return node

    def _decide(
        self,
        b: int,
        pred: str,
        nodes: List[Node],
        consts: Dict[int, Const],
        nonnull: Set[int],
    ) -> Optional[bool]:
        """The branch outcome when every live predecessor edge decides it the same way.

        Stronger than evaluating the merged operands once: a phi whose per-edge operands differ
        can still decide the same predicate on every edge (a phi of two non-zero ints under
        `true`, a phi of non-null values under `null`), which is a constant branch the merged
        value cannot see. Returns None unless *every* predecessor yields the same decision."""
        # Every predecessor edge must decide identically, including block 0's virtual -1 entry
        # edge (whose operands are the parameters): the branch is only constant if no entry,
        # initial or back-edge, can take the other side.
        result: Optional[bool] = None
        for slot in range(len(self.builder.preds[b])):
            operands = []
            nn = []
            for nd in nodes:
                v = self._edge_value(nd, b, slot)
                if v is None:
                    return None
                operands.append(consts.get(v.id))
                nn.append(v.id in nonnull)
            d = _eval_pred(pred, operands, nn)
            if d is None:
                return None
            if result is None:
                result = d
            elif d != result:
                return None
        return result

    def pass_once(self) -> bool:
        """Fold constant branches, drop unreachable blocks, re-thread phi operands, renumber.

        Returns True when anything changed."""
        lifted = self.lifted
        changed = False
        conditional = [
            b
            for b, block in enumerate(lifted.blocks)
            if block.term.kind == "cond"
            and len(block.term.succs) == 2
            and block.term.succs[0] != block.term.succs[1]
        ]
        if conditional:
            consts, nonnull = self.constants()
            for b in conditional:
                block = lifted.blocks[b]
                term = block.term
                decided = self._decide(b, term.pred, self.builder.term_nodes[b], consts, nonnull)
                if decided is None:
                    continue
                taken = term.succs[0] if decided != term.negated else term.succs[1]
                block.term = Term("jump", succs=(taken,))
                self.builder.term_nodes[b] = []
                changed = True

        # Walk live edges in canonical order, merging empty single-entry targets.
        # An edge forwarded from a target retains the target's original phi slot.
        origin = list(range(self.n))
        anchored = {p.block for p in self.g.nodes if p.kind == "phi" and self.g.find(p) is p}
        order: List[int] = []
        seen: Set[int] = set()
        stack = [0]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            order.append(cur)
            block = lifted.blocks[cur]
            while block.term.kind == "jump" and len(block.term.succs) == 1:
                (t,) = block.term.succs
                nxt = lifted.blocks[t]
                if t in seen or self.builder.preds[t] != [origin[cur]] or nxt.ops or t in anchored:
                    break
                block.term = nxt.term
                self.builder.term_nodes[cur] = self.builder.term_nodes[t]
                # Even without body ops, reading the terminator can materialise
                # a value or flush a write and thus extend the memory chain.
                self.builder.exit_mem[cur] = self.builder.exit_mem[t]
                origin[cur] = t
                changed = True
            stack.extend(reversed(block.term.succs))
        if changed or len(order) != self.n:
            self._rebuild(order, origin)
            return True
        return False

    def _rebuild(self, order: List[int], origin: List[int]) -> None:
        """Remove dead blocks and realign phi inputs to the surviving incoming edges."""
        lifted = self.lifted
        new_id = {old: i for i, old in enumerate(order)}
        blocks = [lifted.blocks[old] for old in order]
        for block in blocks:
            block.term = Term(
                block.term.kind,
                block.term.regs,
                block.term.pred,
                block.term.negated,
                tuple(new_id[s] for s in block.term.succs),
            )
        # New predecessor lists (canonical block ids, ascending; block 0 keeps the -1 entry edge
        # only in the builder's view, not in lifted.preds).
        preds_list: List[List[int]] = [[] for _ in blocks]
        for i, block in enumerate(blocks):
            for s in block.term.succs:
                if i not in preds_list[s]:
                    preds_list[s].append(i)
        lifted.preds = preds_list
        # Phi arguments are indexed by the OLD predecessors, not the new DFS
        # numbers. Translate through both renumbering and terminator forwarding.
        positions: Dict[int, List[int]] = {}
        for node in self.g.nodes:
            if node.kind != "phi" or node.block == -1:
                continue
            old = node.block
            node.block = new_id.get(old, -1)
            if node.block == -1:
                node.args.clear()
                continue
            old_preds = self.builder.preds[old]
            if len(node.args) != len(old_preds):
                raise Unsupported("SCCP phi has inconsistent predecessor slots")
            if old not in positions:
                slots = {p: i for i, p in enumerate(old_preds)}
                indices = [slots[-1]] if old == 0 else []
                for p in lifted.preds[node.block]:
                    previous = origin[order[p]]
                    if previous not in slots:
                        raise Unsupported("SCCP edge has no original phi input")
                    indices.append(slots[previous])
                positions[old] = indices
            node.args = [node.args[i] for i in positions[old]]
        lifted.blocks = blocks
        # Compact the builder's per-block tables the same way.
        self.builder.exit_mem = [self.builder.exit_mem[old] for old in order]
        self.builder.term_nodes = [self.builder.term_nodes[old] for old in order]
        self.builder.preds = [([-1] + list(p)) if i == 0 else list(p) for i, p in enumerate(lifted.preds)]
        self.n = len(blocks)


def canonicalise(builder) -> None:  # noqa: ANN001
    """Run SCCP + dead-branch elimination + phi simplification to a fixpoint.

    Call after every block has been processed and all builder-side normalisations that consult
    per-block indices (`_last_write_idx`, `cellwrite_nodes`, trap tables) have run, so no stale
    block numbering is ever read. Functions with exception handlers are left alone: their trap
    regions are keyed by block id and remapping them is not worth the risk."""
    lifted = builder.lifted
    if lifted.traps or any(b.ends_trap or b.term.kind == "trap" for b in lifted.blocks):
        return
    canon = Canon(builder)
    g = builder.g
    g.simplify_phis()
    while canon.pass_once():
        g.simplify_phis()
