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

import struct
from typing import Dict, List, Literal, Optional, Set, Tuple, Union

from .build import ARITH, Builder, Graph, Node, _wrap
from .lift import Term

# Store floats by spelling so NaNs converge and opposite signed zeros stay distinct
# at a phi. Compare them as numbers only when evaluating a predicate.
Const = Union[Tuple[Literal["i"], object, int], Tuple[Literal["f"], object, str], Tuple[Literal["n"]]]

_INT_DESCS = {"I32": 32, "I64": 64, "U8": 8, "U16": 16, "Bool": 1}
_FLOAT_DESCS = {"F32", "F64"}
_FLOAT_ARITH = {"Add", "Sub", "Mul", "SDiv", "Neg"}
_FOLDABLE = ARITH | _FLOAT_ARITH | {"Not", "lin", "predbool"}


def _float_const(desc: object, value: float) -> Const:
    if desc == "F32":
        value = struct.unpack("f", struct.pack("f", value))[0]
    return ("f", desc, repr(value))


def _leaf_const(node: Node) -> Optional[Const]:
    kind = node.kind
    if kind == "int":
        desc, value = node.attrs
        if isinstance(value, int):
            return ("i", desc, value)
    elif kind == "float":
        desc, text = node.attrs
        return _float_const(desc, float(str(text)))
    elif kind == "null":
        return ("n",)
    # A string, bytes or type node can prove non-nullness, but its canonical
    # spelling does not tell us whether two references are the same pointer.
    return None


def _int_width(desc: object) -> Optional[int]:
    return _INT_DESCS.get(desc) if isinstance(desc, str) else None


def _eval_arith(name: str, desc: object, args: List[Const]) -> Optional[Const]:
    # Match the builder's signed-width arithmetic. A U8/U16 result with its high
    # bit set is positive, not a sign-extended negative value.
    width = _int_width(desc)
    a, b = args
    if width not in (32, 64) or a[0] != "i" or b[0] != "i":
        return None
    value = Builder._fold(name, a[2], b[2], width)
    return None if value is None else ("i", desc, value)


def _eval_float(name: str, desc: object, args: List[Const]) -> Optional[Const]:
    """Constant-fold one pure float node; mirrors `Builder.fold_float`."""
    vals = []
    for arg in args:
        if arg[0] != "f":
            return None
        vals.append(float(arg[2]))
    try:
        if name == "Neg":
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
    return _float_const(desc, value)


def _eval_pred(
    pred: str, operands: List[Optional[Const]], nonnull: Optional[List[bool]] = None
) -> Optional[bool]:
    """Whether a normalised conditional predicate holds for constant operands.

    The lifted `cond` successors are ordered [true-edge, false-edge] for the normalised
    predicate, so the result maps directly onto `term.succs`. `nonnull[i]` marks an operand
    proven not to be null even when it is not a constant. Integer comparisons use the
    operands' own widths; float `lt`/`lte` are evaluated with IEEE semantics (a constant
    NaN simply makes them false), which is exact — the NaN hazard only concerns *rewriting*
    one predicate as the negated dual of another, not evaluating constants."""
    if nonnull is None:
        nonnull = [c is not None and c[0] != "n" for c in operands]
    if pred == "true":
        v = operands[0]
        if v is None:
            return None
        if v[0] == "i":
            return v[2] != 0
        if v[0] == "f":
            return float(str(v[2])) != 0.0
        return None
    if pred == "null":
        c = operands[0]
        if c is not None:
            return c[0] == "n"
        return False if nonnull[0] else None
    if pred == "eq":
        a, b = operands
        if a is not None and b is not None:
            return _const_eq(a, b)
        # null == a proven-nonnull value is false; anything else needs both values.
        if (a is not None and a[0] == "n" and nonnull[1]) or (b is not None and b[0] == "n" and nonnull[0]):
            return False
        return None
    if pred in ("slt", "ult", "lt", "lte"):
        a, b = operands
        if a is None or b is None:
            return None
    if pred in ("slt", "ult"):
        a, b = operands[0], operands[1]
        assert a is not None and b is not None
        if a[0] != "i" or b[0] != "i":
            return None
        if pred == "slt":
            return a[2] < b[2]
        width = _int_width(a[1]) or 32
        mask = (1 << width) - 1
        return (a[2] & mask) < (b[2] & mask)
    if pred in ("lt", "lte"):
        a, b = operands[0], operands[1]
        assert a is not None and b is not None
        if a[0] == "f" and b[0] == "f":
            x, y = float(str(a[2])), float(str(b[2]))
            return x < y if pred == "lt" else x <= y
        return None
    # ugt e and anything unrecognised stays undecided.
    return None


def _const_eq(a: Const, b: Const) -> Optional[bool]:
    if a[0] == "n" or b[0] == "n":
        return a[0] == "n" and b[0] == "n"
    if a[0] == "i" and b[0] == "i":
        return a[2] == b[2]
    if a[0] == "f" and b[0] == "f":
        return float(str(a[2])) == float(str(b[2]))
    return None


def _eval_pure(node: Node, args: List[Const]) -> Optional[Const]:
    kind = node.kind
    desc = node.attrs[0] if node.attrs else None
    if kind == "Not":
        # `Not` carries no attrs; its result has the operand's integer description.
        a = args[0]
        if a[0] != "i":
            return None
        return ("i", a[1], 0 if a[2] else 1)
    if desc in _FLOAT_DESCS and kind in _FLOAT_ARITH:
        return _eval_float(kind, desc, args)
    if kind in ARITH:
        return _eval_arith(kind, desc, args)
    if kind == "lin":
        # attrs = (desc, base, coeffs); args are the atoms
        _desc, base, coeffs = node.attrs
        width = _int_width(_desc)
        if width is None or not isinstance(base, int) or not isinstance(coeffs, tuple):
            return None
        total = base
        for coeff, atom in zip(coeffs, args):
            if atom[0] != "i" or not isinstance(coeff, int):
                return None
            total += coeff * atom[2]
        return ("i", _desc, _wrap(total, width))
    if kind == "predbool":
        # attrs = (pred, negated): the materialised comparison's value is the predicate
        # result flipped when `negated` (the arm storing true sits on the false edge).
        pred, negated = node.attrs
        # All operands are constants here, so non-nullness is read off the constant kind.
        nn = [a[0] != "n" for a in args]
        decided = _eval_pred(str(pred), list(args), nn)
        if decided is None:
            return None
        value = decided != bool(negated)
        return ("i", "Bool", 1 if value else 0)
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
        both. Effects and unknown nodes are never constant. Values only move unknown ->
        constant/non-null or back as dead operands are removed between passes, so iterating
        reaches a fixed point."""
        g = self.g
        consts: Dict[int, Optional[Const]] = {n.id: _leaf_const(n) for n in g.nodes}
        nonnull: Dict[int, bool] = {}
        for node in g.nodes:
            c = consts[node.id]
            nonnull[node.id] = bool(node.nonnull) or (c is not None and c[0] != "n")
        changed = True
        rounds = 0
        while changed and rounds < len(g.nodes) + 2:
            changed = False
            rounds += 1
            for node in g.nodes:
                c = self._node_const(node, consts)
                if c != consts.get(node.id):
                    consts[node.id] = c
                    changed = True
                nn = self._node_nonnull(node, consts, nonnull)
                if nn != nonnull.get(node.id):
                    nonnull[node.id] = nn
                    changed = True
        return (
            {i: c for i, c in consts.items() if c is not None},
            {i for i, v in nonnull.items() if v},
        )

    def _node_nonnull(
        self,
        node: Node,
        consts: Dict[int, Optional[Const]],
        nonnull: Dict[int, bool],
    ) -> bool:
        if node.nonnull:
            return True
        c = consts.get(node.id)
        if c is not None:
            return c[0] != "n"
        if node.kind == "phi":
            return bool(node.args) and all(nonnull.get(self.g.find(a).id, False) for a in node.args)
        # A pure node's result is non-null only when the node says so (node.nonnull,
        # handled above) — its operands being non-null says nothing about the result.
        return False

    def _node_const(self, node: Node, consts: Dict[int, Optional[Const]]) -> Optional[Const]:
        kind = node.kind
        leaf = _leaf_const(node)
        if leaf is not None:
            return leaf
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

    def _edge_value(self, node: Node, b: int, pred: int) -> Node:
        """The SSA value `node` has on entry to block `b` when arrived from `pred`.

        A phi at `b` resolves to the operand belonging to `pred`; every other node is a single
        SSA value shared by all entries."""
        node = self.g.find(node)
        if node.kind == "phi" and node.block == b and node.args:
            preds = self.builder.preds[b]
            try:
                idx = preds.index(pred)
            except ValueError:
                return node
            if idx < len(node.args):
                return self.g.find(node.args[idx])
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
        preds = list(self.builder.preds[b])
        if not preds:
            return None
        result: Optional[bool] = None
        for p in preds:
            operands = []
            nn = []
            for nd in nodes:
                v = self._edge_value(nd, b, p)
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
        consts, nonnull = self.constants()
        lifted = self.lifted
        n = self.n
        changed = False
        for b in range(n):
            block = lifted.blocks[b]
            term = block.term
            if term.kind != "cond" or len(term.succs) != 2 or term.succs[0] == term.succs[1]:
                continue
            nodes = self.builder.term_nodes[b]
            decided = self._decide(b, term.pred, nodes, consts, nonnull)
            if decided is None:
                continue
            taken = term.succs[0] if decided else term.succs[1]
            block.term = Term("jump", succs=(taken,))
            # A jump has no operand registers; drop the condition's value nodes so the
            # digest does not hash them as operands of the new terminator.
            self.builder.term_nodes[b] = []
            changed = True
        # Merge a block that does nothing but forward into its only predecessor: an empty
        # ops list means end-of-block state equals entry state, so the predecessor can take
        # the successor's terminator directly and the block disappears. This removes the
        # single-predecessor `-> jump`/cond shells a differently-laid-out spelling leaves.
        # Track which old block supplied each outgoing edge. A newly single-entry
        # join must first have its phis pruned; merge it on the following pass.
        origin = list(range(n))
        for b in range(n):
            block = lifted.blocks[b]
            if block.term.kind != "jump" or len(block.term.succs) != 1:
                continue
            t = block.term.succs[0]
            if t == b or t == 0 or len(self.builder.preds[t]) != 1:
                continue
            nxt = lifted.blocks[t]
            if nxt.ops or nxt.ends_trap or nxt.term.kind == "trap":
                continue
            # t's terminator reads registers at end of t, which equal end of b (t is empty and
            # b is its only predecessor), so b can carry it unchanged.
            block.term = nxt.term
            block.ends_trap = nxt.ends_trap
            # The old jump had no operand nodes; the adopted terminator's operands are the
            # ones recorded for t.
            self.builder.term_nodes[b] = self.builder.term_nodes[t]
            origin[b] = origin[t]
            changed = True
        if changed:
            self._rebuild(origin)
        return changed

    def _rebuild(self, origin: List[int]) -> None:
        """Remove dead blocks and realign phi inputs to the surviving incoming edges."""
        lifted = self.lifted
        # Canonical DFS order over live blocks, successors in term order.
        order: List[int] = []
        seen: Set[int] = set()
        stack = [0]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            order.append(cur)
            for s in reversed(lifted.blocks[cur].term.succs):
                if s not in seen:
                    stack.append(s)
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
            if node.kind != "phi":
                continue
            old = node.block
            node.block = new_id.get(old, -1)
            if node.block == -1:
                continue
            if old not in positions:
                slots = {p: i for i, p in enumerate(self.builder.preds[old])}
                indices = [slots[-1]] if old == 0 else []
                indices.extend(slots[origin[order[p]]] for p in lifted.preds[node.block])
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
    if lifted.traps or any(b.ends_trap for b in lifted.blocks):
        return
    canon = Canon(builder)
    g = builder.g
    while True:
        before = len(g._alias)
        changed = canon.pass_once()
        g.simplify_phis()
        if not changed and len(g._alias) == before:
            break
