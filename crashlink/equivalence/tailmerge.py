"""Canonicalisation of empty-block control flow on the built SSA graph.

Two meaning-preserving spellings can leave different empty blocks between the
same effects: one side threads a chain of single-successor blocks the other
kept, or materialises a boolean as a phi of constants that a later branch
tests. Both differences are resolved here, position-independently, at the
value-graph level:

- **jump threading**: an empty block that only jumps forwards its successor;
  every predecessor edge is retargeted and phi operands re-threaded.
- **per-edge branch decisions**: an empty `cond` block where *every*
  predecessor edge's operands are constant decides a successor per edge
  (possibly different ones). The block is removed and each predecessor is
  retargeted to the successor its edge decides. This turns a materialised
  `Bool` phi feeding a branch back into the fused-branch shape: the phi's
  constant operands make every edge decide, the empty join disappears, and
  the comparison blocks' own edges reach the final successors directly.

Both rules only fire on blocks with no ops, so no effect is duplicated or
dropped. They run inside the `sccp.canonicalise` fixpoint, so constant
branches they expose are folded by SCCP and the emptied predecessors are
threaded by the same rules — the result is a function of the value graph,
not of the original block layout.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple

from .build import Graph, Node
from .lift import PURE_OPS, Term
from .sccp import Const, Canon, _eval_pred

# Predicates a materialised `predbool` can fuse back into: every predicate
# `_eval_pred` knows how to evaluate on constant operands.
_FUSIBLE_PREDS = frozenset(
    {"null", "true", "eq", "slt", "ult", "lt", "lte"}
)


def _edge_value(canon: Canon, node: Node, block: int, pred: int) -> Node:
    """The SSA value `node` has on entry to `block` when arrived from `pred`.

    A phi at `block` resolves to the operand belonging to `pred`; every other
    node is a single SSA value shared by all entries."""
    g = canon.g
    node = g.find(node)
    if node.kind == "phi" and node.block == block and node.args:
        preds = canon.builder.preds[block]
        try:
            idx = preds.index(pred)
        except ValueError:
            return node
        if idx < len(node.args):
            return g.find(node.args[idx])
    return node


def _pred_decision(
    canon: Canon,
    block: int,
    pred: int,
    nodes: List[Node],
    consts: Dict[int, Const],
    nonnull: Set[int],
) -> Optional[bool]:
    """The branch outcome of `block`'s cond on the single edge from `pred`.

    Every operand is resolved to its per-edge value first (a phi operand
    becomes the value arriving from `pred`), then evaluated as a constant.
    Returns None when any operand is not constant on that edge."""
    g = canon.g
    operands: List[Optional[Const]] = []
    nn: List[bool] = []
    for nd in nodes:
        v = _edge_value(canon, nd, block, pred)
        operands.append(consts.get(g.find(v).id))
        nn.append(g.find(v).id in nonnull)
    term = canon.lifted.blocks[block].term
    return _eval_pred(term.pred, operands, nn)


def fuse_predbool_conds(canon: Canon) -> bool:
    """Rewrite `cond true(predbool(pred, negated)(operands))` as the comparison
    itself: `cond pred(operands)` with successors swapped when `negated`.

    A materialised comparison (`var b = x < y; if (b) ...`) keeps the `predbool`
    value node as the branch operand; the fused spelling branches on the
    comparison directly. Both are the same semantics — the `predbool` value is
    exactly `pred(operands) != negated` — so the canonical form is the bare
    predicate. The rewrite is a pure value-graph substitution: it applies
    wherever the operand sits, independent of block layout.

    Only the `true` predicate is rewritten (a Bool materialisation is always
    tested for non-zero); other predicates keep their operands."""
    lifted = canon.lifted
    builder = canon.builder
    g = canon.g
    changed = False
    for b, blk in enumerate(lifted.blocks):
        term = blk.term
        if term.kind != "cond" or len(term.succs) != 2 or term.succs[0] == term.succs[1]:
            continue
        nodes = builder.term_nodes[b]
        node = g.find(nodes[0]) if len(nodes) == 1 else None
        if node is None or node.kind != "predbool" or node.attrs[0] not in _FUSIBLE_PREDS:
            continue
        # A single-operand test (`true`/`null`) of the materialised Bool is
        # the same non-zero test on either predicate; a two-operand test
        # (`eq`/`slt`/…) compares the Bool against something else and does not
        # fuse.
        if len(nodes) != 1 or term.pred not in ("true", "null"):
            continue
        pred, negated = node.attrs
        succs = (term.succs[1], term.succs[0]) if negated else term.succs
        blk.term = Term("cond", (), str(pred), False, succs)
        builder.term_nodes[b] = list(node.args)
        changed = True
    return changed


def _block_is_empty(canon: Canon, b: int) -> bool:
    """Whether block `b` has no observable effect of its own: every op is a
    pure value computation (its node stays in the graph unreferenced if dead)
    and the memory chain it exits with is the one it entered with (no effect
    was emitted for it, e.g. a cell flush)."""
    lifted = canon.lifted
    builder = canon.builder
    g = canon.g
    block = lifted.blocks[b]
    if block.ends_trap or block.term.kind not in ("jump", "cond"):
        return False
    if any(op.op not in PURE_OPS for op in block.ops):
        return False
    mem = builder.exit_mem[b]
    if mem is None:
        return True
    node = g.find(mem)
    # The tail of the exit chain must not be an effect emitted inside b: pure
    # ops never create effect nodes, so a tail that is a phi, a pure node or a
    # memory root means b added nothing to the chain.
    return node.kind == "phi" or node.kind in g._pure_kinds or node.kind in (
        "entrymem",
        "excmem",
        "catchmem",
    )


def merge_entry_jump(canon: Canon) -> bool:
    """Fold an effect-free entry block that only jumps into its single-
    successor block: the successor's ops/terminator move into block 0 and the
    wrapper disappears. Only fires when block 1's sole predecessor is block 0,
    so no phi loses an edge."""
    lifted = canon.lifted
    builder = canon.builder
    g = canon.g
    if len(lifted.blocks) < 2:
        return False
    first, second = lifted.blocks[0], lifted.blocks[1]
    if (
        first.term.kind != "jump"
        or len(first.term.succs) != 1
        or first.term.succs[0] != 1
        or first.ends_trap
        or second.ends_trap
        or lifted.preds[1] != [0]
        or not _block_is_empty(canon, 0)
    ):
        return False
    # Adopt block 1's content.
    first.ops = list(first.ops) + list(second.ops)
    first.term = second.term
    builder.exit_mem[0] = builder.exit_mem[1]
    builder.term_nodes[0] = list(builder.term_nodes[1])
    # Block 1 is now unreachable; phi args at its successors keep the same
    # nodes (the merged block's exit values are block 1's exit values), only
    # the predecessor id changes 1 -> 0.
    # Phi args at each successor keep the same nodes — the merged block's
    # exit values are block 1's exit values — but the predecessor id changes
    # from 1 to 0, so each affected phi's args are re-aligned to the new
    # predecessor list.
    for t in set(second.term.succs):
        preds_t = builder.preds[t]
        if 1 not in preds_t:
            continue
        new_preds = sorted((set(preds_t) - {1}) | {0})
        builder.preds[t] = ([-1] + new_preds) if t == 0 else new_preds
        lifted.preds[t] = new_preds
        for node in g.nodes:
            if node.kind != "phi" or node.block != t or node.id in g._alias or not node.args:
                continue
            if len(node.args) != len(preds_t):
                continue
            amap = dict(zip(preds_t, node.args))
            arg1 = amap.pop(1)
            align = builder.preds[t]
            out = []
            ok = True
            for q in align:
                if q == 0:
                    out.append(arg1)
                elif q in amap:
                    out.append(amap[q])
                else:
                    ok = False
                    break
            if ok and len(out) == len(align):
                node.args = out
    # Remove block 1 via the generic path: it has no predecessors now? Its
    # preds list still says [0] but block0 no longer jumps to it. Recompute
    # preds then _rebuild.
    live: Set[int] = set()
    stack = [0]
    while stack:
        cur = stack.pop()
        if cur in live or cur >= len(lifted.blocks):
            continue
        live.add(cur)
        for s in lifted.blocks[cur].term.succs:
            stack.append(s)
    canon._rebuild(live)
    return True


def resolve_empty_blocks(canon: Canon) -> bool:
    """Remove effect-free jump/cond blocks whose every predecessor edge is
    decided (a `jump` always decides; a `cond` decides per edge when all its
    operands are constant on that edge).

    Returns True when the CFG changed; the caller (`sccp.canonicalise`)
    re-runs the whole fixpoint afterwards."""
    lifted = canon.lifted
    builder = canon.builder
    n = len(lifted.blocks)
    consts, nonnull = canon.constants()

    for j in range(n):
        if j == 0:
            continue
        block = lifted.blocks[j]
        if not _block_is_empty(canon, j):
            continue
        preds_j = list(lifted.preds[j])
        if not preds_j:
            continue  # unreachable; SCCP's reachability pass removes it
        term = block.term
        succ_of: Dict[int, int] = {}
        if term.kind == "jump" and len(term.succs) == 1:
            for p in preds_j:
                succ_of[p] = term.succs[0]
        elif term.kind == "cond" and len(term.succs) == 2 and term.succs[0] != term.succs[1]:
            nodes = builder.term_nodes[j]
            if len(nodes) != len(term.regs):
                continue
            ok = True
            for p in preds_j:
                d = _pred_decision(canon, j, p, nodes, consts, nonnull)
                if d is None:
                    ok = False
                    break
                succ_of[p] = term.succs[0] if d else term.succs[1]
            if not ok:
                continue
        else:
            continue
        if j in succ_of or j in succ_of.values():
            continue  # self-loop: leave it
        if _remove_block(canon, j, succ_of):
            return True
    return False


def _references_block_phi(g: Graph, node: Node, block: int) -> bool:
    """Whether `node` transitively references a phi belonging to `block`."""
    seen: Set[int] = set()
    stack = [node]
    while stack:
        cur = g.find(stack.pop())
        if cur.id in seen:
            continue
        seen.add(cur.id)
        if cur.kind == "phi" and cur.block == block:
            return True
        stack.extend(cur.args)
    return False


def _remove_block(canon: Canon, removed: int, succ_of: Dict[int, int]) -> bool:
    """Retarget every predecessor of `removed` to `succ_of[pred]`, re-thread
    the phi operands of the affected successors, drop the block and renumber
    via `Canon._rebuild`. All phi re-threading is computed before any mutation
    so a misaligned phi aborts the removal cleanly."""
    lifted = canon.lifted
    builder = canon.builder
    g = canon.g

    # Snapshot, per affected successor t, each phi's arg for pred `removed`.
    old_preds_t: Dict[int, List[int]] = {}
    affected: Dict[int, List[Tuple[Node, Node]]] = {}
    for t in set(succ_of.values()):
        preds_t = builder.preds[t]
        old_preds_t[t] = list(preds_t)
        for node in g.nodes:
            if node.kind != "phi" or node.block != t or node.id in g._alias or not node.args:
                continue
            if removed not in preds_t or len(node.args) != len(preds_t):
                continue
            idx = preds_t.index(removed)
            affected.setdefault(t, []).append((node, node.args[idx]))

    # Compute every phi's new arg list up front; bail (return False) if any
    # cannot be re-threaded, leaving the graph untouched.
    rpreds = sorted(succ_of)  # predecessors of `removed` (all >= 0)
    new_args: Dict[int, List[Node]] = {}
    for t, pairs in affected.items():
        old_align = old_preds_t[t]
        incoming = [p for p in rpreds if succ_of[p] == t]
        # New alignment of t's preds: old minus {removed} plus incoming.
        new_align = sorted((set(old_align) - {removed}) | set(incoming))
        for phi, forwarded in pairs:
            args = phi.args
            if len(args) != len(old_align):
                return False
            amap = dict(zip(old_align, args))
            fwd = g.find(forwarded)
            per_edge: Dict[int, Node] = {}
            if fwd.kind == "phi" and fwd.block == removed:
                # fwd.args were filled aligned to `removed`'s preds at fill
                # time = rpreds (removed != 0, so no -1 entry). A misaligned
                # phi cannot be re-threaded per edge: abort the removal.
                if not fwd.args or len(fwd.args) != len(rpreds):
                    return False
                per_edge = dict(zip(rpreds, fwd.args))
            else:
                # A non-phi forwarded node is replicated for every incoming
                # predecessor; it must not reach back into `removed`'s own
                # phis, which would keep them live under a dead block id.
                if _references_block_phi(g, fwd, removed):
                    return False
                per_edge = {p: fwd for p in incoming}
            out: List[Node] = []
            ok = True
            for q in new_align:
                if q in per_edge:
                    out.append(per_edge[q])
                elif q in amap:
                    out.append(amap[q])
                else:
                    ok = False
                    break
            if not ok or len(out) != len(new_align):
                return False
            new_args[phi.id] = out

    # --- commit -----------------------------------------------------------------

    # Retarget terminator successors.
    for b, blk in enumerate(lifted.blocks):
        if b == removed or b not in succ_of:
            continue
        term = blk.term
        if removed in term.succs:
            new_succs = tuple(succ_of[b] if s == removed else s for s in term.succs)
            if term.kind == "cond" and new_succs[0] == new_succs[1]:
                blk.term = Term("jump", succs=(new_succs[0],))
                builder.term_nodes[b] = []
            else:
                blk.term = Term(term.kind, term.regs, term.pred, term.negated, new_succs)

    # Recompute predecessor lists over old ids (removed now has no incoming).
    preds_list: List[List[int]] = [[] for _ in lifted.blocks]
    for i, blk in enumerate(lifted.blocks):
        if i == removed:
            continue
        for s in dict.fromkeys(blk.term.succs):
            if i not in preds_list[s]:
                preds_list[s].append(i)
    lifted.preds = [sorted(p) for p in preds_list]
    builder.preds = [([-1] + list(p)) if i == 0 else list(p) for i, p in enumerate(lifted.preds)]

    # Apply the precomputed phi args (aligned to builder.preds as rebuilt).
    for phi_id, out in new_args.items():
        node = g.nodes[phi_id]
        # builder.preds[t] for t != 0 equals lifted.preds[t]; new_align was
        # computed the same way. For t == 0 the -1 entry is not in new_align
        # (removed != 0 and incoming are real preds), but builder.preds[0]
        # prepends -1 — phi.args at block 0 are aligned WITH the -1 slot, so
        # prepend the old -1 arg.
        if node.block == 0 and builder.preds[0] and builder.preds[0][0] == -1:
            old_align = old_preds_t[0]
            if -1 in old_align and len(node.args) == len(old_align):
                node.args = [node.args[old_align.index(-1)]] + out
            else:
                node.args = out
        else:
            node.args = out

    # Reachability over old ids, then canonical renumber + phi re-align.
    live: Set[int] = set()
    stack = [0]
    while stack:
        cur = stack.pop()
        if cur in live or cur == removed or cur >= len(lifted.blocks):
            continue
        live.add(cur)
        for s in lifted.blocks[cur].term.succs:
            stack.append(s)
    canon._rebuild(live)
    return True
