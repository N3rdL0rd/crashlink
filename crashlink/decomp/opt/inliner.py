"""
Inlining and copy-propagation optimizers.
"""

from __future__ import annotations

import copy
from bisect import bisect_left, bisect_right
import itertools

import re
from typing import (
    TYPE_CHECKING,
    Any,
    Dict,
    FrozenSet,
    Iterable,
    Iterator,
    List,
    Optional,
    Set,
    Tuple,
    Union,
    cast,
)

if TYPE_CHECKING:
    from ..function import IRFunction

from ...core import (
    Opcode,
    Type,
)
from ...globals import DEBUG, dbg_print
from ..ir import (
    IRStatement,
    IRExpression,
    IRBlock,
    IRLocal,
    IRArithmetic,
    IRNeg,
    IRNot,
    IRTypeOf,
    IRTypeKind,
    IRAssign,
    IRCall,
    IRBoolExpr,
    IRConst,
    IRConditional,
    IRPrimitiveLoop,
    IRReturn,
    IRThrow,
    IRTrace,
    IRSwitch,
    IRTernary,
    IRNullCoalesce,
    IRPrimitiveJump,
    IRWhileLoop,
    IRForEachLoop,
    IRIntRangeLoop,
    IRField,
    IRNew,
    IRNativeArrayNew,
    IRCast,
    IRBoundClosure,
    IRStringConvert,
    IRArrayLiteral,
    IRArrayAccess,
    IRClassCast,
    IRDowncast,
    IRObjectLiteral,
    IRPosInfos,
    IRPostIncrement,
    IRStoreExpr,
    IRRef,
    IRRefNew,
    IRRefGet,
    IRRefSet,
    IREnumConstruct,
    IREnumIndex,
    IREnumField,
    IRTryCatch,
    IRUnliftedOpcode,
)
from . import (
    TraversingIROptimizer,
    _has_observable_effects,
    _structurally_equal,
)


def _is_pure_numeric_cast_tree(expr: IRExpression) -> bool:
    """Whether `expr` is a lossless Int -> Float conversion tree whose complete
    removal is unobservable. `_has_observable_effects` treats every cast as
    potentially throwing because a checked *downcast* (and, in HL, any
    float-to-int truncation) is; a widening ToSFloat/ToSF64 over pure operands
    is not, so it is safe both to move and to drop."""
    if isinstance(expr, IRCast):
        try:
            target_kind = expr.get_type().kind.value
            source_kind = expr.expr.get_type().kind.value
        except Exception:
            return False
        int_kinds = (Type.Kind.U8.value, Type.Kind.U16.value, Type.Kind.I32.value, Type.Kind.I64.value)
        float_kinds = (Type.Kind.F32.value, Type.Kind.F64.value)
        if target_kind not in float_kinds or source_kind not in int_kinds:
            return False
        return _is_pure_numeric_cast_tree(expr.expr)
    return not _has_observable_effects(expr)


_NARROW_NUMERIC_KINDS = frozenset(
    (Type.Kind.U8.value, Type.Kind.U16.value, Type.Kind.I64.value, Type.Kind.F32.value)
)


class _Continuation:
    """What runs after a statement: the rest of its block, then the rest of each
    enclosing block. Stored as (list, start) segments rather than copied, so building
    one per statement of a long block stays linear. Lists are never mutated in place
    while one is alive (passes build new lists), so this sees what a copy would."""

    __slots__ = ("segments",)

    def __init__(self, segments: Tuple[Tuple[List[IRStatement], int], ...] = ()) -> None:
        self.segments = segments

    @classmethod
    def after(
        cls, statements: List[IRStatement], start: int, rest: "Optional[_Continuation]" = None
    ) -> "_Continuation":
        return cls(((statements, start),) + (rest.segments if rest is not None else ()))

    def __iter__(self) -> Iterator[IRStatement]:
        for statements, start in self.segments:
            yield from itertools.islice(statements, start, None)

    def __bool__(self) -> bool:
        return any(start < len(statements) for statements, start in self.segments)


class IRMentionIndex:
    """Every mention of a local in a function's IR, and where each node's subtree sits.

    Mentions are numbered in evaluation order and every node owns the contiguous run its subtree
    makes, so "is this register mentioned inside, outside, or after this statement of a block" is a
    bisection over that register's own mentions rather than a walk of the function. Nodes in
    `skipped` and everything below them make no mentions. `unreliable` marks a tree the index
    cannot describe: one that shares a node between two parents, or holds unlifted opcodes, which
    may touch any register."""

    def __init__(self, root: IRStatement, skipped: Optional[Set[int]] = None):
        skipped = skipped if skipped is not None else set()
        self.unreliable = False
        self.mentions: List[IRLocal] = []
        self._is_read: List[bool] = []
        self._by_name: Dict[str, List[int]] = {}
        self._by_reg: Dict[int, List[int]] = {}
        self._reads_by_name: Dict[str, List[int]] = {}
        self._reads_by_reg: Dict[int, List[int]] = {}
        self._writes_by_name: Dict[str, List[int]] = {}
        self._writes_by_reg: Dict[int, List[int]] = {}
        # id(block.statements) -> id(block)
        self._lists: Dict[int, int] = {}
        # id(node) -> (enter tick, exit tick, first mention, end of mentions)
        self._nodes: Dict[int, Tuple[int, int, int, int]] = {}
        # id(block) -> (first mention of each statement)
        self._starts: Dict[int, List[int]] = {}
        tick = 0
        # (node, children, enter tick, first mention, statement starts when a block)
        stack: List[Tuple[IRStatement, Iterator[IRStatement], int, int, Optional[List[int]]]] = []

        def enter(node: IRStatement) -> None:
            nonlocal tick
            if id(node) in skipped:
                return
            if isinstance(node, IRBlock) and id(node) in self._nodes:
                self.unreliable = True
            entered = tick
            tick += 1
            first = len(self.mentions)
            if isinstance(node, IRUnliftedOpcode):
                self.unreliable = True
            if isinstance(node, IRLocal):
                # Leaves are shared freely and own no run of their own.
                self._record(node, True)
                return
            children: List[IRStatement]
            if isinstance(node, IRAssign) and isinstance(node.target, IRLocal):
                self._record(node.target, False)
                children = [node.expr] if isinstance(node.expr, IRStatement) else []
            else:
                children = list(node.get_children())
            stack.append((node, iter(children), entered, first, [] if isinstance(node, IRBlock) else None))

        enter(root)
        while stack:
            node, children, entered, first, starts = stack[-1]
            for child in children:
                if starts is not None:
                    starts.append(len(self.mentions))
                enter(child)
                break
            else:
                stack.pop()
                self._nodes[id(node)] = (entered, tick, first, len(self.mentions))
                if starts is not None:
                    self._starts[id(node)] = starts
                    self._lists[id(cast(IRBlock, node).statements)] = id(node)

    def _record(self, local: IRLocal, read: bool) -> None:
        position = len(self.mentions)
        self.mentions.append(local)
        self._is_read.append(read)
        self._by_name.setdefault(local.name, []).append(position)
        if read:
            self._reads_by_name.setdefault(local.name, []).append(position)
        else:
            self._writes_by_name.setdefault(local.name, []).append(position)
        if local.reg_idx is not None:
            self._by_reg.setdefault(local.reg_idx, []).append(position)
            if read:
                self._reads_by_reg.setdefault(local.reg_idx, []).append(position)
            else:
                self._writes_by_reg.setdefault(local.reg_idx, []).append(position)

    def contains(self, node: IRStatement, inner: IRStatement) -> bool:
        """Whether `inner` sits in `node`'s subtree."""
        outer_info, inner_info = self._nodes.get(id(node)), self._nodes.get(id(inner))
        if outer_info is None or inner_info is None:
            return False
        return outer_info[0] <= inner_info[0] < outer_info[1]

    def may_read(self, node: IRStatement, local: IRLocal, aliases: Any) -> bool:
        """Whether `node`'s subtree reads `local`'s storage anywhere. True when `node` is unknown."""
        info = self._nodes.get(id(node))
        if info is None:
            return True
        return self._first(local, info[2], info[3], aliases, True) is not None

    def span(self, block: IRBlock) -> Optional[Tuple[int, int, List[int]]]:
        """(first mention, end of mentions, first mention of each statement) of `block`."""
        info, starts = self._nodes.get(id(block)), self._starts.get(id(block))
        if info is None or starts is None:
            return None
        return info[2], info[3], starts

    def span_of_list(self, statements: List[IRStatement]) -> Optional[Tuple[int, int, List[int]]]:
        """`span` for the block whose statement list this is."""
        owner = self._lists.get(id(statements))
        if owner is None:
            return None
        info, starts = self._nodes.get(owner), self._starts.get(owner)
        if info is None or starts is None:
            return None
        return info[2], info[3], starts

    def first_read(self, local: IRLocal, low: int, high: int, aliases: Any) -> Optional[int]:
        """The first read of `local`'s storage numbered in [low, high)."""
        return self._first(local, low, high, aliases, True)

    def first_write(self, local: IRLocal, low: int, high: int) -> Optional[int]:
        """The first write that overwrites `local`'s storage numbered in [low, high)."""
        best: Optional[int] = None
        lists = [self._writes_by_name.get(local.name, [])]
        if local.reg_idx is not None:
            lists.append(self._writes_by_reg.get(local.reg_idx, []))
        for positions in lists:
            at = bisect_left(positions, low)
            if at < len(positions) and positions[at] < high and (best is None or positions[at] < best):
                best = positions[at]
        return best

    def first_mention(self, local: IRLocal, low: int, high: int, aliases: Any) -> Optional[int]:
        """The first mention of `local`'s storage numbered in [low, high)."""
        return self._first(local, low, high, aliases, False)

    def _first(self, local: IRLocal, low: int, high: int, aliases: Any, reads_only: bool) -> Optional[int]:
        by_name = self._reads_by_name if reads_only else self._by_name
        by_reg = self._reads_by_reg if reads_only else self._by_reg
        lists = [by_name.get(local.name, [])]
        if local.reg_idx is not None:
            lists.append(by_reg.get(local.reg_idx, []))
        best: Optional[int] = None
        for positions in lists:
            at = bisect_left(positions, low)
            while at < len(positions) and positions[at] < high and (best is None or positions[at] < best):
                if aliases(self.mentions[positions[at]], local):
                    best = positions[at]
                    break
                at += 1
        return best

    def read_outside(self, node: IRStatement, local: IRLocal, aliases: Any) -> bool:
        """Whether a read of `local`'s storage happens outside `node`'s subtree."""
        info = self._nodes.get(id(node))
        inside = (info[2], info[3]) if info is not None else (0, 0)
        before = self._first(local, 0, inside[0], aliases, True)
        return (
            before is not None or self._first(local, inside[1], len(self.mentions), aliases, True) is not None
        )


_WHOLE_FUNCTION_SCAN_LIMIT = 4000
"""IR nodes above which the relaxed loop-temp inlining does not scan the whole function per temp."""


class _ScopedLocalLifetime:
    """Prove a value dead at a straight-line kill, retaining uncertain exits.

    Storage identity includes register aliases introduced by debug naming. A
    nested write is not a kill, and unknown bytecode may read any register.
    Exception handlers and loop backedges require CFG reasoning and fail closed.
    """

    def __init__(self, root: IRBlock, indexed: bool = False):
        self.root = root
        # An index of the whole tree answers "is anything below this node read" and "is this block
        # below that node" without walking. It describes the tree as it was built, so only a caller
        # that analyses a tree it is not yet rewriting may ask for one.
        self._index: Optional[IRMentionIndex] = None
        if indexed:
            built = IRMentionIndex(root)
            self._index = None if built.unreliable else built

    @staticmethod
    def aliases(left: IRLocal, right: IRLocal) -> bool:
        return left.name == right.name or left.same_register(right)

    @staticmethod
    def kills(target: IRLocal, local: IRLocal) -> bool:
        """Whether writing `target` overwrites `local`'s storage.

        Unlike a read, a write ends the value whichever web of the register it
        starts (see `IRFunction._build_webs`).
        """
        return target.name == local.name or (target.reg_idx is not None and target.reg_idx == local.reg_idx)

    def reads(self, node: IRStatement, local: IRLocal, excluded: Optional[IRBlock] = None) -> bool:
        seen: Set[int] = set()
        tree = self._index

        def visit(current: IRStatement) -> bool:
            if current is excluded or id(current) in seen:
                return False
            seen.add(id(current))
            if tree is not None and not tree.may_read(current, local, self.aliases):
                return False
            if isinstance(current, IRUnliftedOpcode):
                return True
            if isinstance(current, IRLocal):
                return self.aliases(current, local)
            if isinstance(current, IRAssign) and isinstance(current.target, IRLocal):
                return visit(current.expr)
            if isinstance(current, IRBlock):
                # A register can be reused for an unrelated later value once
                # it's unconditionally redefined; a read after that point
                # belongs to the new value, not this one. Stop scanning this
                # straight-line statement list right there, same as
                # `dead_after`'s own top-level kill check - only a *direct*
                # reassignment counts, not one nested inside a branch.
                if tree is not None and excluded is None:
                    return not self._chain_dead(((current.statements, 0),), local)
                for stmt in current.statements:
                    if visit(stmt):
                        return True
                    if (
                        isinstance(stmt, IRAssign)
                        and isinstance(stmt.target, IRLocal)
                        and self.kills(stmt.target, local)
                    ):
                        return False
                return False
            return any(visit(child) for child in current.get_children())

        return visit(node)

    def _chain_spans(
        self, segments: Iterable[Tuple[List[IRStatement], int]]
    ) -> Optional[List[Tuple[List[IRStatement], int, int, List[int]]]]:
        """(statements, start, end of mentions, first mention of each statement) per non-empty
        segment, or None when there is no index or it does not know one of the lists."""
        tree = self._index
        if tree is None:
            return None
        spans = []
        for statements, start in segments:
            span = tree.span_of_list(statements)
            if span is None:
                return None
            if start < len(statements):
                spans.append((statements, start, span[1], span[2]))
        return spans

    def _chain_reads(self, segments: Iterable[Tuple[List[IRStatement], int]], local: IRLocal) -> bool:
        """Whether any statement of the continuation reads `local`."""
        segments = tuple(segments)
        tree, spans = self._index, self._chain_spans(segments)
        if tree is None or spans is None:
            return any(
                self.reads(stmt, local)
                for statements, start in segments
                for stmt in itertools.islice(statements, start, None)
            )
        for statements, start, end, starts in spans:
            cursor = starts[start]
            while (found := tree.first_read(local, cursor, end, self.aliases)) is not None:
                at = bisect_right(starts, found) - 1
                if self.reads(statements[at], local):
                    return True
                cursor = starts[at + 1] if at + 1 < len(starts) else end
        return False

    def _chain_dead(self, segments: Iterable[Tuple[List[IRStatement], int]], local: IRLocal) -> bool:
        """Whether, going through the continuation in order, a direct overwrite of `local` comes
        before any statement that reads it."""
        segments = tuple(segments)
        tree, spans = self._index, self._chain_spans(segments)
        if tree is None or spans is None:
            for statements, start in segments:
                for stmt in itertools.islice(statements, start, None):
                    if self.reads(stmt, local):
                        return False
                    if (
                        isinstance(stmt, IRAssign)
                        and isinstance(stmt.target, IRLocal)
                        and self.kills(stmt.target, local)
                    ):
                        return True
            return True
        for statements, start, end, starts in spans:
            # Only a statement of this list that is itself an assignment to the storage overwrites it.
            kill_end: Optional[int] = None
            probe = starts[start]
            while (written := tree.first_write(local, probe, end)) is not None:
                at = bisect_right(starts, written) - 1
                stmt = statements[at]
                if (
                    starts[at] == written
                    and isinstance(stmt, IRAssign)
                    and isinstance(stmt.target, IRLocal)
                    and self.kills(stmt.target, local)
                ):
                    kill_end = starts[at + 1] if at + 1 < len(starts) else end
                    break
                # Whatever else this statement writes is nested in it, not a direct overwrite.
                probe = starts[at + 1] if at + 1 < len(starts) else end
            cursor = starts[start]
            bound = kill_end if kill_end is not None else end
            while (found := tree.first_read(local, cursor, bound, self.aliases)) is not None:
                at = bisect_right(starts, found) - 1
                if self.reads(statements[at], local):
                    return False
                cursor = starts[at + 1] if at + 1 < len(starts) else end
            if kill_end is not None:
                return True
        return True

    def dead_after(self, block: IRBlock, index: int, local: IRLocal) -> bool:
        # Follow the enclosing continuation, not unrelated earlier/branch
        # lifetimes. Shared ancestor blocks fail closed rather than multiplying
        # paths through a converging CFG.
        found = False
        tree = self._index
        contains_cache: Dict[int, bool] = {}
        visited: Set[int] = set()

        def contains(node: IRStatement) -> bool:
            """Whether `block` sits in `node`'s subtree.

            Answered from the tree index when there is one. Otherwise the same lazy,
            short-circuiting, memoized search as the obvious recursion (a node re-entered
            while still open reads as False, so cycles terminate), but driven from an explicit
            stack: this is the hottest predicate in the inliner, and a Python frame per IR
            node made it dominate decompilation of large functions.
            """
            if node is block:
                return True
            if tree is not None:
                return tree.contains(node, block)
            key = id(node)
            memo = contains_cache.get(key)
            if memo is not None:
                return memo
            contains_cache[key] = False
            stack: List[Tuple[int, Iterator[IRStatement]]] = [(key, iter(node.get_children()))]
            while stack:
                hit = descended = False
                for child in stack[-1][1]:
                    if child is block:
                        hit = True
                        break
                    child_key = id(child)
                    child_memo = contains_cache.get(child_key)
                    if child_memo:
                        hit = True
                        break
                    if child_memo is None:
                        contains_cache[child_key] = False
                        stack.append((child_key, iter(child.get_children())))
                        descended = True
                        break
                if descended:
                    continue
                if hit:
                    for open_key, _ in stack:
                        contains_cache[open_key] = True
                    return True
                # Children exhausted without a hit: this node stays False.
                stack.pop()
            return False

        def visit(node: IRStatement, continuation: _Continuation, hazardous: bool) -> bool:
            nonlocal found
            if not contains(node):
                return True
            if id(node) in visited:
                return False
            visited.add(id(node))
            if node is block:
                found = True
                return not hazardous and self._chain_dead(
                    ((block.statements, index + 1), *continuation.segments), local
                )
            if isinstance(node, IRTryCatch):
                # The guarded body can be left for a handler mid-way, which then runs on to what
                # follows: that is a hazard only if either reads `local`. A handler itself runs
                # after the transfer, so what it does is no hazard of this statement.
                handled = any(
                    self.reads(part, local)
                    for part in (node.catch_block, *(handler for _, handler in node.extra_catches))
                ) or self._chain_reads(continuation.segments, local)
                return all(
                    visit(child, continuation, hazardous or (handled and child is node.try_block))
                    for child in node.get_children()
                )
            hazardous = hazardous or isinstance(
                node, (IRPrimitiveLoop, IRWhileLoop, IRForEachLoop, IRIntRangeLoop)
            )
            if isinstance(node, IRBlock):
                # Only a statement holding `block` can fail, and its continuation is the rest of this
                # block: building one for every sibling would make a long block quadratic.
                for pos, stmt in enumerate(node.statements):
                    if contains(stmt) and not visit(
                        stmt, _Continuation.after(node.statements, pos + 1, continuation), hazardous
                    ):
                        return False
                return True
            return all(visit(child, continuation, hazardous) for child in node.get_children())

        return visit(self.root, _Continuation(), False) and found

    def dead_in(self, remaining: Iterable[IRStatement], local: IRLocal) -> bool:
        """Like `dead_after`, but for an already-known continuation.

        `dead_after` rediscovers the continuation and hazard state by
        searching from `self.root` for `block` on every call - the hottest
        path in this optimizer on large, deeply nested functions. A caller
        that is itself walking the tree top-down (and so already knows both)
        should use this instead.
        """
        for stmt in remaining:
            if self.reads(stmt, local):
                return False
            if (
                isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and self.kills(stmt.target, local)
            ):
                return True
        return True


class _ReadCensus(Dict[IRLocal, int]):
    """Read counts per local, also indexed by name and by register so that "who else shares this
    storage" is a lookup."""

    def __init__(self) -> None:
        super().__init__()
        self.by_name: Dict[str, List[IRLocal]] = {}
        self.by_reg: Dict[int, List[IRLocal]] = {}

    def __setitem__(self, key: IRLocal, value: int) -> None:
        if key not in self:
            self.by_name.setdefault(key.name, []).append(key)
            if key.reg_idx is not None:
                self.by_reg.setdefault(key.reg_idx, []).append(key)
        super().__setitem__(key, value)


class _ReferenceAwareOptimizer(TraversingIROptimizer):
    """Keep address-exposed storage until an alias lifetime can be proven over.

    Ref takes the address of a register, not a snapshot of its value. Debug
    naming and register splitting can give that storage several IRLocal names.
    References remaining after conversion recovery have no proven escape/lifetime
    bound. Protect every such alias, including writes after address exposure.
    """

    def __init__(self, function: "IRFunction"):
        super().__init__(function)
        # Computed on first use, while this pass runs: every optimizer is built
        # before any runs, and earlier passes remove references (a recovered
        # `Std.string` conversion drops its count cell's `Ref`).
        self._address_sets: Optional[Tuple[Set[str], Set[int]]] = None

    def _is_preheader_copy(self, stmt: IRStatement) -> bool:
        """Whether `stmt` is one of the copies a function starts with right before its first
        loop header (`for (x in it)` copies the iterator first). They are the loop's
        preheader block, so dropping them merges the loop header into the entry block."""
        ops = self.func.ops
        # A range bound can also be copied immediately before an inner
        # loop. Preserve the snapshot even when the source looks invariant.
        if (
            isinstance(stmt, IRAssign)
            and isinstance(stmt.target, IRLocal)
            and isinstance(stmt.expr, IRLocal)
            and len(stmt.src_op_idxs) == 1
        ):
            i = next(iter(stmt.src_op_idxs))
            if (
                0 <= i
                and i + 2 < len(ops)
                and ops[i].op == "Mov"
                and ops[i + 1].op == "Label"
                and ops[i + 2].op == "JSGte"
                and ops[i].df["dst"].value == stmt.target.reg_idx == ops[i + 2].df["b"].value
                and ops[i].df["src"].value == stmt.expr.reg_idx
            ):
                stmt._loop_bound_copy = True
                return True
        leading = 0
        while leading < len(ops) and ops[leading].op == "Mov":
            leading += 1
        if not (0 < leading < len(ops) and ops[leading].op == "Label"):
            return False
        return bool(stmt.src_op_idxs) and max(stmt.src_op_idxs) < leading

    def _address_taken_sets(self) -> Tuple[Set[str], Set[int]]:
        if self._address_sets is None:
            names: Set[str] = set()
            regs: Set[int] = set()
            pending = [self.func.block] if hasattr(self.func, "block") else []
            visited: Set[int] = set()
            while pending:
                node = pending.pop()
                if id(node) in visited:
                    continue
                visited.add(id(node))
                if isinstance(node, (IRRef, IRRefNew)) and isinstance(node.target, IRLocal):
                    names.add(node.target.name)
                    if node.target.reg_idx is not None:
                        regs.add(node.target.reg_idx)
                pending.extend(node.get_children())
            self._address_sets = (names, regs)
        return self._address_sets

    @property
    def _address_names(self) -> Set[str]:
        return self._address_taken_sets()[0]

    @property
    def _address_regs(self) -> Set[int]:
        return self._address_taken_sets()[1]

    def _is_address_taken(self, local: IRLocal) -> bool:
        return local.name in self._address_names or local.reg_idx in self._address_regs

    def _reads_address_taken(self, expr: IRStatement) -> bool:
        if isinstance(expr, IRLocal):
            return self._is_address_taken(expr)
        return any(self._reads_address_taken(child) for child in expr.get_children())


class IRPrimitiveJumpLifter(TraversingIROptimizer):
    """
    Lifts an IRPrimitiveJump at the end of an IRPrimitiveLoop's condition block
    into an IRBoolExpr. This IRBoolExpr then becomes the new last statement
    of the condition block.

    This pass makes it easier for subsequent optimizers like IRConditionInliner
    to operate on the boolean logic.
    """

    def visit_primitive_loop(self, loop: IRPrimitiveLoop) -> None:
        """
        Focus on the condition block of the primitive loop.
        """
        if not loop.condition.statements:
            return  # Nothing to do

        last_cond_stmt = loop.condition.statements[-1]
        if not isinstance(last_cond_stmt, IRPrimitiveJump):
            # dbg_print(f"IRPrimitiveJumpLifter: Loop cond for {loop} does not end with IRPrimitiveJump. Skipping.")
            return

        primitive_jump: IRPrimitiveJump = last_cond_stmt
        original_jump_op: Opcode = primitive_jump.op

        # Map bytecode jump opcodes to IRBoolExpr.CompareType
        # This jump condition means "IF THIS EXPRESSION IS TRUE, THEN JUMP (conditionally exit/continue loop based on CFG)"
        # For a loop, the PrimitiveJump in the condition block usually signifies "if true, EXIT loop".
        # So, the IRBoolExpr we create here represents the EXIT condition.
        jump_to_bool_expr_map: Dict[str, IRBoolExpr.CompareType] = {
            "JTrue": IRBoolExpr.CompareType.ISTRUE,
            "JFalse": IRBoolExpr.CompareType.ISFALSE,
            "JNull": IRBoolExpr.CompareType.NULL,
            "JNotNull": IRBoolExpr.CompareType.NOT_NULL,
            "JSLt": IRBoolExpr.CompareType.LT,
            "JSGte": IRBoolExpr.CompareType.GTE,
            "JSGt": IRBoolExpr.CompareType.GT,
            "JSLte": IRBoolExpr.CompareType.LTE,
            "JULt": IRBoolExpr.CompareType.ULT,
            "JUGte": IRBoolExpr.CompareType.UGTE,
            "JNotLt": IRBoolExpr.CompareType.NOT_LT,
            "JNotGte": IRBoolExpr.CompareType.NOT_GTE,
            "JEq": IRBoolExpr.CompareType.EQ,
            "JNotEq": IRBoolExpr.CompareType.NEQ,
        }

        if original_jump_op.op not in jump_to_bool_expr_map:
            dbg_print(
                f"IRPrimitiveJumpLifter: Jump op {original_jump_op.op} not supported for BoolExpr conversion."
            )
            return

        condition_type = jump_to_bool_expr_map[original_jump_op.op]

        # Create the IRBoolExpr using operands from the original jump Opcode
        # These operands will be IRLocals.
        op_df = original_jump_op.df
        left_expr: Optional[IRExpression] = None
        right_expr: Optional[IRExpression] = None
        cond_operand_expr: Optional[IRExpression] = None

        # Helper to get operand as IRLocal. Prefer operands captured at lift time
        # so that later local-name splits do not change which value the jump was
        # testing (e.g. String.split's empty-delimiter loop bound).
        def resolve_operand(key_name: str) -> Optional[IRLocal]:
            stored: Optional[IRLocal] = None
            _attr = getattr(primitive_jump, key_name, None)
            if isinstance(_attr, IRLocal):
                stored = _attr
            if stored is not None:
                return stored
            if key_name not in op_df:
                return None
            try:
                reg_idx = op_df[key_name].value
                assert isinstance(reg_idx, int), "this should literally never happen!"
                local = self.func.locals[reg_idx]
                return local if isinstance(local, IRLocal) else None
            except (AttributeError, IndexError, KeyError):
                dbg_print(
                    f"IRPrimitiveJumpLifter: Could not resolve local for key {key_name} in {original_jump_op}"
                )
                return None

        if condition_type in [
            IRBoolExpr.CompareType.ISTRUE,
            IRBoolExpr.CompareType.ISFALSE,
        ]:
            cond_operand_expr = (
                resolve_operand("cond") if primitive_jump.cond is None else primitive_jump.cond
            )
            if not cond_operand_expr:
                return  # Failed to create
        elif condition_type in [
            IRBoolExpr.CompareType.NULL,
            IRBoolExpr.CompareType.NOT_NULL,
        ]:
            cond_operand_expr = resolve_operand("reg") if primitive_jump.cond is None else primitive_jump.cond
            if not cond_operand_expr:
                return
        else:  # Two-operand comparisons
            left_expr = primitive_jump.left if primitive_jump.left is not None else resolve_operand("a")
            right_expr = primitive_jump.right if primitive_jump.right is not None else resolve_operand("b")
            if not left_expr or not right_expr:
                dbg_print(f"IRPrimitiveJumpLifter: Missing operands for binary jump {original_jump_op.op}")
                return

        if cond_operand_expr:
            bool_condition_expr = IRBoolExpr(loop.code, condition_type, left=cond_operand_expr)
        else:
            bool_condition_expr = IRBoolExpr(loop.code, condition_type, left=left_expr, right=right_expr)
        if not primitive_jump.exit_on_true:
            bool_condition_expr.invert()

        # Replace the last statement (IRPrimitiveJump) with the new IRBoolExpr
        bool_condition_expr.adopt(last_cond_stmt)
        loop.condition.statements[-1] = bool_condition_expr
        dbg_print(f"IRPrimitiveJumpLifter: Lifted jump to {bool_condition_expr}")


def _zero(expr: Optional[IRExpression]) -> bool:
    # The pool wraps integers in SerialisableInt. Synthesized constants use int.
    return (
        isinstance(expr, IRConst)
        and expr.const_type == IRConst.ConstType.INT
        and getattr(expr.value, "value", expr.value) == 0
    )


def _guard_input(stmt: IRAssign, uses: Iterable[IRStatement]) -> bool:
    """Keep a default argument when substitution would fold its guard.

    Two shapes arise after inline expansion: a nullable callback or object
    forwarded in its non-null arm, and a zero index tested against both bounds.
    Only inhibit propagation. Never introduce a binding or change a comparison.
    """
    # Ternary recovery can hide the branch from a later inlining pass.
    if stmt._keep_guard_input:
        return True
    local, value = stmt.target, stmt.expr
    if not isinstance(value, IRConst) or not isinstance(local, IRLocal):
        return False
    null = value.const_type == IRConst.ConstType.NULL
    kind = local.get_type().kind.value if null else None
    if null:
        if kind not in (Type.Kind.FUN.value, Type.Kind.OBJ.value):
            return False
    elif not _zero(value):
        return False

    cmp = IRBoolExpr.CompareType
    pending = list(uses)
    seen: Set[int] = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, IRConditional) and isinstance(node.condition, IRBoolExpr):
            guard = node.condition
            if null and guard.left == local and guard.op in (cmp.NULL, cmp.NOT_NULL):
                arm = node.false_block if guard.op == cmp.NULL else node.true_block
                if arm and any(
                    isinstance(s, IRAssign)
                    and s.expr == local
                    and (isinstance(s.target, IRField) or kind == Type.Kind.FUN.value)
                    for s in arm.statements
                ):
                    stmt._keep_guard_input = True
                    return True
            if not null and guard.op == cmp.AND:
                tests = [guard]
                lower = upper = False
                while tests:
                    part = tests.pop()
                    if part.op == cmp.AND:
                        tests.extend(t for t in (part.left, part.right) if isinstance(t, IRBoolExpr))
                    elif part.left == local:
                        if part.op == cmp.GTE and _zero(part.right):
                            lower = True
                        if part.op == cmp.LT and isinstance(part.right, (IRField, IRLocal)):
                            upper = True
                if lower and upper:
                    stmt._keep_guard_input = True
                    return True
        if isinstance(node, (IRBlock, IRConditional, IRSwitch, IRWhileLoop)):
            pending.extend(
                c
                for c in node.get_children()
                if isinstance(c, (IRBlock, IRConditional, IRSwitch, IRWhileLoop))
            )
    return False


class IRConditionInliner(_ReferenceAwareOptimizer):
    """
    Optimizes IR by inlining expressions (especially IRConst or IRBoolExpr)
    that are assigned to a temporary local and then immediately used in a
    conditional statement (IRConditional, IRWhileLoop) or another expression.

    This helps simplify conditions and expressions before other optimization passes.
    """

    def __init__(self, function: "IRFunction"):
        super().__init__(function)
        self._user_variable_names: Set[str] = set()
        self._user_reg_indices: Set[int] = set()
        self._outer_loop_of_block: Optional[Dict[int, Optional[IRStatement]]] = None
        self._indexed_loop: Optional[IRStatement] = None
        self._loop_reads: Optional[IRMentionIndex] = None
        self._moved_names: Set[str] = set()
        self._moved_regs: Set[Tuple[int, Optional[int]]] = set()
        self._mentions: Optional[IRMentionIndex] = None
        self._try_blocks: Optional[Set[int]] = None
        if self.func.func.has_debug and self.func.func.assigns:
            for name_ref, op_idx, *_ in self.func.func.assigns:
                self._user_variable_names.add(name_ref.resolve(self.func.code))
                val = op_idx.value - 1
                if val >= 0 and val < len(self.func.ops):
                    op = self.func.ops[val]
                    try:
                        self._user_reg_indices.add(op.df["dst"].value)
                    except KeyError:
                        pass

    def optimize(self) -> None:
        super().optimize()
        # IRFunction retains its optimizers, but their indexes describe only this pass.
        self._loop_reads = None
        self._indexed_loop = None
        self._moved_names.clear()
        self._moved_regs.clear()
        self._outer_loop_of_block = None
        self._mentions = None
        self._try_blocks = None

    def _handler_blocks(self) -> Set[int]:
        """The bodies of try statements and their handlers: the blocks whose last values are the
        value of an expression the code after the statement reads."""
        if self._try_blocks is None:
            found: Set[int] = set()
            pending: List[IRStatement] = [self.func.block]
            seen: Set[int] = set()
            while pending:
                node = pending.pop()
                if id(node) in seen:
                    continue
                seen.add(id(node))
                if isinstance(node, IRTryCatch):
                    found.add(id(node.try_block))
                    found.add(id(node.catch_block))
                    found.update(id(extra) for _, extra in node.extra_catches)
                pending.extend(node.get_children())
            self._try_blocks = found
        return self._try_blocks

    def _read_beyond(self, local: IRLocal, consumer: IRStatement) -> bool:
        """Whether `local` may be read other than by `consumer`, somewhere the block scan did not
        look. The mentions are counted once for the function, and only ever shrink afterwards, so a
        count of one is proof that nothing else reads it."""
        if self._mentions is None:
            self._mentions = IRMentionIndex(self.func.block)
        index = self._mentions
        if index.unreliable:
            return True
        reads = len(index._reads_by_name.get(local.name, ()))
        if local.reg_idx is not None:
            reads = max(reads, len(index._reads_by_reg.get(local.reg_idx, ())))
        return reads > 1

    def _is_user_local(self, local: IRLocal) -> bool:
        if local.name in self._user_variable_names:
            return True
        if local.name.startswith("var"):
            try:
                idx = int(local.name[3:])
            except ValueError:
                return False
            if idx not in self._user_reg_indices:
                return False
            # A register marked user-named somewhere in the function only makes
            # this temp a real variable if the temp's own defining op carries
            # that debug name — otherwise the register was reused for an
            # unrelated compiler temp after the named variable's scope ended
            # (the scope leak). Fall back to the bare register match when scope
            # info is unavailable (a bare-bones IRFunction outside the pipeline).
            scoped = getattr(self.func, "is_scoped_user_temp", None)
            if scoped is None:
                return True
            return scoped(local)
        return False

    def _expr_contains_local(self, expr: Optional[IRExpression], local: IRLocal) -> bool:
        if expr is None:
            return False
        if expr == local:
            return True
        for child in expr.get_children():
            if isinstance(child, IRExpression) and self._expr_contains_local(child, local):
                return True
        return False

    def _stmt_contains_local(self, stmt: IRStatement, local: IRLocal) -> bool:
        if isinstance(stmt, IRAssign):
            if isinstance(stmt.target, IRExpression) and self._expr_contains_local(stmt.target, local):
                return True
            if self._expr_contains_local(stmt.expr, local):
                return True
        elif isinstance(stmt, IRExpression):
            if self._expr_contains_local(stmt, local):
                return True
        elif isinstance(stmt, IRReturn):
            if stmt.value is not None and self._expr_contains_local(stmt.value, local):
                return True
        elif isinstance(stmt, IRConditional):
            if self._expr_contains_local(stmt.condition, local):
                return True
        elif isinstance(stmt, IRWhileLoop):
            if self._expr_contains_local(stmt.condition, local):
                return True
        for child in stmt.get_children():
            if child is not stmt and self._stmt_contains_local(child, local):
                return True
        return False

    def _has_loop_condition_cost(self, expr: IRExpression) -> bool:
        """True if folding `expr` directly into a while-loop's condition would
        make it re-execute real work (arithmetic or a narrowing/widening cast)
        every iteration, instead of the original's single computation before
        the loop. Even a lone remaining use is unsafe to inline here — unlike
        an `if` condition (evaluated once either way), a loop condition is
        evaluated every pass, and Haxe's own compiler additionally lowers a
        non-trivial while-condition through a costlier `while(true){if(!c)
        break;}` shape instead of a direct comparison."""
        if isinstance(expr, (IRConst, IRLocal)):
            return False
        if isinstance(expr, (IRArithmetic, IRCast, IRNeg)):
            return True
        if isinstance(expr, IRField):
            return self._has_loop_condition_cost(expr.target)
        if isinstance(expr, IRArrayAccess):
            return self._has_loop_condition_cost(expr.array) or self._has_loop_condition_cost(expr.index)
        if isinstance(expr, (IRNot, IRTypeKind)):
            for child in expr.get_children():
                if isinstance(child, IRExpression) and self._has_loop_condition_cost(child):
                    return True
            return False
        return True

    def _is_safe_to_duplicate(self, expr: IRExpression, assigned_local: IRLocal) -> bool:
        # A retained assignment has already changed its destination. Re-evaluating
        # an RHS that reads that storage, under this name or another web of the same
        # register, would read the new value, not the old one.
        pending: List[IRStatement] = [expr]
        while pending:
            node = pending.pop()
            if isinstance(node, IRLocal) and _ScopedLocalLifetime.kills(assigned_local, node):
                return False
            pending.extend(node.get_children())
        return not _has_observable_effects(expr)

    def _is_movable_read(self, expr: IRExpression) -> bool:
        """A plain field/element read: throwing is its only effect.

        Such a read may be relocated into the condition it immediately feeds,
        where it still evaluates exactly once. Its own operands have to be
        equally quiet, since they come along for the ride.
        """
        if not isinstance(expr, (IRField, IRArrayAccess)):
            return False
        operands: List[IRExpression] = (
            [expr.target] if isinstance(expr, IRField) else [expr.array, expr.index]
        )
        return all(not _has_observable_effects(operand) for operand in operands)

    def _unconditional_read(self, expr: IRExpression, local: IRLocal) -> bool:
        """One use, reached before any other effect or short circuit."""
        if expr == local:
            return True
        if not isinstance(expr, (IRArithmetic, IRBoolExpr, IRCast, IRField)):
            return False
        found = False
        for child in expr.get_children():
            if not isinstance(child, IRExpression):
                continue
            if self._expr_contains_local(child, local):
                if found or not self._unconditional_read(child, local):
                    return False
                found = True
            elif not found and (
                _has_observable_effects(child)
                or (
                    isinstance(expr, IRBoolExpr)
                    and expr.op in (IRBoolExpr.CompareType.AND, IRBoolExpr.CompareType.OR)
                )
            ):
                return False
        return found

    def _stmt_contains_local_read(self, stmt: IRStatement, local: IRLocal) -> bool:
        """Like _stmt_contains_local but ignoring assignment targets (redefinitions)."""
        if isinstance(stmt, IRAssign):
            if self._expr_contains_local(stmt.expr, local):
                return True
            # A compound target (`obj.field = ...` or `arr[idx] = ...`) still
            # reads `local` to compute the field's containing object or the
            # array/index — only a bare local target (`local = ...`) is a
            # pure redefinition with no read of the old value.
            if isinstance(stmt.target, (IRField, IRArrayAccess)) and self._expr_contains_local(
                stmt.target, local
            ):
                return True
            return False
        if isinstance(stmt, IRExpression):
            return self._expr_contains_local(stmt, local)
        if isinstance(stmt, IRReturn):
            if stmt.value is not None and self._expr_contains_local(stmt.value, local):
                return True
        elif isinstance(stmt, IRConditional):
            if self._expr_contains_local(stmt.condition, local):
                return True
        elif isinstance(stmt, IRWhileLoop):
            if self._expr_contains_local(stmt.condition, local):
                return True
        for child in stmt.get_children():
            if child is not stmt and self._stmt_contains_local_read(child, local):
                return True
        return False

    def _local_reassigned_in_conditional(
        self,
        local: IRLocal,
        conditional_stmt: Union[IRConditional, IRWhileLoop],
    ) -> bool:
        """True if a branch/body of the conditional reassigns `local` itself.

        Inlining `local`'s defining expression into the condition (and dropping
        the original assignment) is unsound when a branch overwrites `local`:
        the branch's new value would never reach any later read of `local`."""
        if isinstance(conditional_stmt, IRConditional):
            blocks = [conditional_stmt.true_block]
            if conditional_stmt.false_block:
                blocks.append(conditional_stmt.false_block)
        else:
            blocks = [conditional_stmt.body]

        def walk(s: IRStatement) -> bool:
            if isinstance(s, IRAssign) and isinstance(s.target, IRLocal) and s.target.name == local.name:
                return True
            for child in s.get_children():
                if isinstance(child, IRBlock):
                    if any(walk(cs) for cs in child.statements):
                        return True
                elif isinstance(child, IRStatement) and walk(child):
                    return True
            return False

        return any(walk(s) for blk in blocks for s in blk.statements)

    def _loop_body_writes_operand(self, loop: IRWhileLoop, expr: IRExpression) -> bool:
        """True if the loop body assigns a local that `expr` reads."""
        names: Set[str] = set()
        pending: List[IRStatement] = [expr]
        while pending:
            node = pending.pop()
            if isinstance(node, IRLocal):
                names.add(node.name)
            pending.extend(node.get_children())
        if not names:
            return False
        pending = [loop.body]
        while pending:
            node = pending.pop()
            if isinstance(node, IRAssign) and isinstance(node.target, IRLocal) and node.target.name in names:
                return True
            pending.extend(node.get_children())
        return False

    def _record_moved_reads(self, expr: IRExpression) -> None:
        """Only operands of moved expressions can acquire reads outside their original spans."""
        pending: List[IRStatement] = [expr]
        while pending:
            node = pending.pop()
            if isinstance(node, IRLocal):
                self._moved_names.add(node.name)
                if node.reg_idx is not None:
                    self._moved_regs.add((node.reg_idx, node.web))
            else:
                pending.extend(node.get_children())

    def _read_elsewhere_in_loop(
        self, block: IRBlock, local: IRLocal, definition: IRAssign, consumer: IRAssign
    ) -> bool:
        """Whether the outermost enclosing loop reads `local` outside this assignment pair."""
        loops = (IRWhileLoop, IRPrimitiveLoop, IRForEachLoop, IRIntRangeLoop)

        def find(node: IRStatement, enclosing: Optional[IRStatement]) -> Optional[IRStatement]:
            if node is block:
                return enclosing
            for child in node.get_children():
                found = find(
                    child, enclosing if enclosing is not None else (node if isinstance(node, loops) else None)
                )
                if found is not None:
                    return found
            return None

        # Each block's outermost loop is learned for the whole function in one walk. Passes here do
        # not move blocks between loops, so the map holds for the pass; a block it does not know
        # (one made since) is searched for.
        if self._outer_loop_of_block is None:
            self._outer_loop_of_block = {}
            walk: List[Tuple[IRStatement, Optional[IRStatement]]] = [(self.func.block, None)]
            while walk:
                node, enclosing = walk.pop()
                if isinstance(node, IRBlock):
                    self._outer_loop_of_block.setdefault(id(node), enclosing)
                inner = enclosing if enclosing is not None else (node if isinstance(node, loops) else None)
                # Children are pushed in reverse so the first occurrence in tree order wins.
                walk.extend((child, inner) for child in reversed(node.get_children()))
        if id(block) in self._outer_loop_of_block:
            loop = self._outer_loop_of_block[id(block)]
        else:
            loop = find(self.func.block, None)
        if loop is None:
            return False

        # This pass drops assignments and substitutes their operands. For storage that
        # hasn't moved, the original reads are an upper bound. A possible hit still
        # needs the live tree: a previous inline may have removed that read.
        if self._indexed_loop is not loop or self._loop_reads is None:
            self._indexed_loop = loop
            self._loop_reads = IRMentionIndex(loop)
            self._moved_names.clear()
            self._moved_regs.clear()
        if (
            not self._loop_reads.unreliable
            and local.name not in self._moved_names
            and (local.reg_idx is None or (local.reg_idx, local.web) not in self._moved_regs)
            and not self._loop_reads.read_outside(consumer, local, _ScopedLocalLifetime.aliases)
        ):
            return False

        def reads(node: IRStatement) -> bool:
            if node is definition or node is consumer:
                return False
            if isinstance(node, IRLocal):
                return node == local or node.same_register(local)
            if isinstance(node, IRAssign):
                if isinstance(node.target, (IRField, IRArrayAccess)) and self._expr_contains_local(
                    node.target, local
                ):
                    return True
                return self._expr_contains_local(node.expr, local) or any(
                    reads(child)
                    for child in node.get_children()
                    if child is not node.target and child is not node.expr
                )
            return any(reads(child) for child in node.get_children())

        return reads(loop)

    def _local_used_outside_condition(
        self,
        local: IRLocal,
        conditional_stmt: Union[IRConditional, IRWhileLoop],
        later_statements: List[IRStatement],
    ) -> bool:
        """Return True if `local` is read in the branches/body of a conditional or after it."""
        if isinstance(conditional_stmt, IRConditional):
            blocks = [conditional_stmt.true_block]
            if conditional_stmt.false_block:
                blocks.append(conditional_stmt.false_block)
        else:
            blocks = [conditional_stmt.body]
        for blk in blocks:
            for s in blk.statements:
                if self._stmt_contains_local_read(s, local):
                    return True
        for s in later_statements:
            if self._stmt_contains_local_read(s, local):
                return True
            # a top-level write to the register kills the value; later reads don't count
            if (
                isinstance(s, IRAssign)
                and isinstance(s.target, IRLocal)
                and _ScopedLocalLifetime.kills(s.target, local)
            ):
                break
        return False

    def visit_block(self, block: IRBlock) -> None:
        """
        Iterates through statements to find inlining opportunities.
        """
        self._visit_block_pass(block)

    def _visit_block_pass(self, block: IRBlock) -> bool:
        new_statements: List[IRStatement] = []
        changed = False

        i = 0
        while i < len(block.statements):
            current_stmt = block.statements[i]
            inlined_something = False

            if isinstance(current_stmt, IRAssign) and isinstance(current_stmt.expr, IRExpression):
                assigned_local: IRLocal | IRField | IRArrayAccess = cast(
                    "IRLocal | IRField | IRArrayAccess", current_stmt.target
                )
                expr_to_inline: IRExpression = current_stmt.expr

                peek = block.statements[i + 1] if i + 1 < len(block.statements) else None
                if peek is not None and _guard_input(current_stmt, (peek,)):
                    new_statements.append(current_stmt)
                    i += 1
                    continue
                move_only = _has_observable_effects(expr_to_inline)
                if (
                    not isinstance(assigned_local, IRLocal)
                    or self._is_address_taken(assigned_local)
                    or self._reads_address_taken(expr_to_inline)
                    or (
                        move_only
                        and not (isinstance(peek, IRConditional) and self._is_movable_read(expr_to_inline))
                    )
                ):
                    new_statements.append(current_stmt)
                    i += 1
                    continue

                if (isinstance(assigned_local, IRLocal) and self._is_user_local(assigned_local)) or (
                    self._is_preheader_copy(current_stmt)
                ):
                    new_statements.append(current_stmt)
                    i += 1
                    continue

                # `x = x - 1; if (0 >= x) ...` updates a variable that outlives the test (the next trip
                # round a loop reads it again): folding the update into the condition drops it.
                if _ScopedLocalLifetime(self.func.block).reads(expr_to_inline, assigned_local):
                    new_statements.append(current_stmt)
                    i += 1
                    continue

                if i + 1 < len(block.statements):
                    next_stmt = block.statements[i + 1]

                    if isinstance(next_stmt, IRConditional):
                        conditional_stmt: IRConditional = next_stmt
                        if _guarded_literal(expr_to_inline, assigned_local, next_stmt):
                            new_statements.append(current_stmt)
                            i += 1
                            continue
                        used_outside = isinstance(
                            assigned_local, IRLocal
                        ) and self._local_used_outside_condition(
                            assigned_local, conditional_stmt, block.statements[i + 2 :]
                        )
                        reassigned_in_branch = isinstance(
                            assigned_local, IRLocal
                        ) and self._local_reassigned_in_conditional(assigned_local, conditional_stmt)
                        if reassigned_in_branch:
                            new_statements.append(current_stmt)
                            i += 1
                            continue
                        # An offset used by both bounds and the indexed read is
                        # computed once in HL. Keep its binding across the guard.
                        if (
                            isinstance(expr_to_inline, IRArithmetic)
                            and expr_to_inline.op
                            in (IRArithmetic.ArithmeticType.ADD, IRArithmetic.ArithmeticType.SUB)
                            and isinstance(expr_to_inline.left, IRLocal)
                            and expr_to_inline.left.get_type().kind.value == Type.Kind.I32.value
                            and isinstance(expr_to_inline.right, IRConst)
                            and expr_to_inline.right.const_type == IRConst.ConstType.INT
                            and isinstance(conditional_stmt.condition, IRBoolExpr)
                            and conditional_stmt.condition.op == IRBoolExpr.CompareType.AND
                            and used_outside
                            and self._expr_contains_local(conditional_stmt.condition, assigned_local)
                        ):
                            new_statements.append(current_stmt)
                            i += 1
                            continue
                        if move_only and (
                            used_outside
                            or not self._unconditional_read(conditional_stmt.condition, assigned_local)
                        ):
                            # A field or array read can throw. It must still run
                            # once, even when the condition short-circuits.
                            new_statements.append(current_stmt)
                            i += 1
                            continue
                        if conditional_stmt.condition == assigned_local:
                            if used_outside and not self._is_safe_to_duplicate(
                                expr_to_inline, assigned_local
                            ):
                                new_statements.append(current_stmt)
                                i += 1
                                continue
                            dbg_print(
                                f"IRCondInliner: Inlining {expr_to_inline} into IRConditional condition (direct) for {assigned_local}"
                            )
                            conditional_stmt.condition = expr_to_inline
                            if used_outside:
                                new_statements.append(current_stmt)
                            else:
                                conditional_stmt.adopt(current_stmt)  # current_stmt's opcode is dropped
                            new_statements.append(next_stmt)
                            i += 2
                            inlined_something = True
                        elif isinstance(conditional_stmt.condition, IRBoolExpr):
                            if used_outside and not self._is_safe_to_duplicate(
                                expr_to_inline, assigned_local
                            ):
                                new_statements.append(current_stmt)
                                i += 1
                                continue
                            modified_bool_expr = self._try_inline_into_boolexpr(
                                conditional_stmt.condition,
                                assigned_local,
                                expr_to_inline,
                            )
                            if modified_bool_expr:
                                dbg_print(
                                    f"IRCondInliner: Inlining {expr_to_inline} into IRBoolExpr within IRConditional for {assigned_local}"
                                )
                                conditional_stmt.condition = modified_bool_expr
                                if used_outside:
                                    new_statements.append(current_stmt)
                                else:
                                    conditional_stmt.adopt(current_stmt)  # current_stmt's opcode is dropped
                                new_statements.append(next_stmt)
                                i += 2
                                inlined_something = True

                    elif not inlined_something and isinstance(next_stmt, IRWhileLoop):
                        while_loop_stmt: IRWhileLoop = next_stmt
                        used_outside = isinstance(
                            assigned_local, IRLocal
                        ) and self._local_used_outside_condition(
                            assigned_local, while_loop_stmt, block.statements[i + 2 :]
                        )
                        reassigned_in_branch = isinstance(
                            assigned_local, IRLocal
                        ) and self._local_reassigned_in_conditional(assigned_local, while_loop_stmt)
                        # A loop condition re-runs every iteration, so an operand the
                        # body rewrites would be re-read changed (`for (i in 0...t)`
                        # evaluates its bound once, even when the body then edits `t`).
                        reassigned_in_branch = reassigned_in_branch or self._loop_body_writes_operand(
                            while_loop_stmt, expr_to_inline
                        )
                        if reassigned_in_branch:
                            new_statements.append(current_stmt)
                            i += 1
                            continue
                        if while_loop_stmt.condition == assigned_local:
                            if (
                                used_outside
                                and not self._is_safe_to_duplicate(expr_to_inline, assigned_local)
                            ) or (self._has_loop_condition_cost(expr_to_inline)):
                                new_statements.append(current_stmt)
                                i += 1
                                continue
                            dbg_print(
                                f"IRCondInliner: Inlining {expr_to_inline} into IRWhileLoop condition (direct) for {assigned_local}"
                            )
                            while_loop_stmt.condition = expr_to_inline
                            if used_outside:
                                new_statements.append(current_stmt)
                            else:
                                while_loop_stmt.adopt(current_stmt)  # current_stmt's opcode is dropped
                            new_statements.append(next_stmt)
                            i += 2
                            inlined_something = True
                        elif isinstance(while_loop_stmt.condition, IRBoolExpr):
                            if (
                                used_outside
                                and not self._is_safe_to_duplicate(expr_to_inline, assigned_local)
                            ) or (self._has_loop_condition_cost(expr_to_inline)):
                                new_statements.append(current_stmt)
                                i += 1
                                continue
                            modified_bool_expr = self._try_inline_into_boolexpr(
                                while_loop_stmt.condition,
                                assigned_local,
                                expr_to_inline,
                            )
                            if modified_bool_expr:
                                dbg_print(
                                    f"IRCondInliner: Inlining {expr_to_inline} into IRBoolExpr within IRWhileLoop for {assigned_local}"
                                )
                                while_loop_stmt.condition = modified_bool_expr
                                if used_outside:
                                    new_statements.append(current_stmt)
                                else:
                                    while_loop_stmt.adopt(current_stmt)  # current_stmt's opcode is dropped
                                new_statements.append(next_stmt)
                                i += 2
                                inlined_something = True

                    elif (
                        not inlined_something
                        and isinstance(next_stmt, IRAssign)
                        and isinstance(next_stmt.expr, IRExpression)
                    ):
                        assign_next_stmt: IRAssign = next_stmt
                        if not self._expr_contains_local(assign_next_stmt.expr, assigned_local):
                            new_statements.append(current_stmt)
                            i += 1
                            continue
                        # If the assigned local is read later, inlining it away here
                        # would disconnect that later use from its definition. Keep
                        # the original assignment when the expression is safe to
                        # duplicate; otherwise leave both statements untouched.
                        # Registers get reused for unrelated values throughout a
                        # function, so a later statement reassigning this same
                        # local name ends the lookahead: reads after that point
                        # belong to that new value, not the one being inlined here
                        # (keeping current_stmt around just to feed a read that's
                        # actually unrelated would also leave its now-inlined value
                        # double-applied wherever next_stmt's substitution put it).
                        # The consumer itself can kill the old value too. Any
                        # following reads then use its result, not current_stmt.
                        used_outside = False
                        if not (
                            isinstance(assign_next_stmt.target, IRLocal)
                            and _ScopedLocalLifetime.kills(assign_next_stmt.target, assigned_local)
                        ):
                            for s in block.statements[i + 2 :]:
                                if self._stmt_contains_local_read(s, assigned_local):
                                    used_outside = True
                                    break
                                if (
                                    isinstance(s, IRAssign)
                                    and isinstance(s.target, IRLocal)
                                    and _ScopedLocalLifetime.kills(s.target, assigned_local)
                                ):
                                    break
                        # In a loop, the next iteration reads whatever the body leaves behind: a
                        # read elsewhere in the loop (its condition, or ahead of this statement)
                        # keeps the assignment alive (`i = i + 1` feeding `j = i - 1`).
                        if isinstance(assigned_local, IRLocal) and not used_outside:
                            used_outside = self._read_elsewhere_in_loop(
                                block, assigned_local, current_stmt, assign_next_stmt
                            )
                        # A block hands its values on: a try body leaves its result in the local for
                        # the code after the try.
                        if (
                            isinstance(assigned_local, IRLocal)
                            and not used_outside
                            and (
                                # a try body or handler leaves its value for the code after the statement
                                id(block) in self._handler_blocks()
                                # an update in place (`v = v - 1`) is a variable, not a temporary
                                or self._expr_contains_local(expr_to_inline, assigned_local)
                                # `v = tmp`: the compiler's alias of `v`, which later code may read
                                or (
                                    assign_next_stmt.expr == assigned_local
                                    and isinstance(assign_next_stmt.target, IRLocal)
                                    and self._is_user_local(assign_next_stmt.target)
                                )
                            )
                            and self._read_beyond(assigned_local, assign_next_stmt)
                            and not (
                                isinstance(assign_next_stmt.target, IRLocal)
                                and _ScopedLocalLifetime.kills(assign_next_stmt.target, assigned_local)
                            )
                        ):
                            used_outside = not _ScopedLocalLifetime(self.func.block).dead_after(
                                block, i + 1, assigned_local
                            )
                        if used_outside and not self._is_safe_to_duplicate(expr_to_inline, assigned_local):
                            new_statements.append(current_stmt)
                            i += 1
                            continue
                        modified_rhs_expr = self._try_inline_into_generic_expr(
                            assign_next_stmt.expr, assigned_local, expr_to_inline
                        )
                        if modified_rhs_expr:
                            if DEBUG:
                                dbg_print(
                                    f"IRCondInliner: Inlining {expr_to_inline} into IRAssign RHS for {assigned_local}"
                                )
                            assign_next_stmt.expr = modified_rhs_expr
                            if used_outside:
                                new_statements.append(current_stmt)
                            else:
                                assign_next_stmt.adopt(current_stmt)  # current_stmt's opcode is dropped
                            new_statements.append(assign_next_stmt)
                            i += 2
                            inlined_something = True

                    elif not inlined_something and isinstance(next_stmt, IRReturn):
                        return_stmt: IRReturn = next_stmt
                        if return_stmt.value == assigned_local:
                            dbg_print(
                                f"IRCondInliner: Inlining {expr_to_inline} into IRReturn value (direct) for {assigned_local}"
                            )
                            return_stmt.value = expr_to_inline
                            return_stmt.adopt(current_stmt)  # current_stmt's opcode is dropped
                            new_statements.append(next_stmt)
                            i += 2
                            inlined_something = True
                        elif isinstance(return_stmt.value, IRExpression):
                            modified_ret_val = self._try_inline_into_generic_expr(
                                return_stmt.value, assigned_local, expr_to_inline
                            )
                            if modified_ret_val:
                                dbg_print(
                                    f"IRCondInliner: Inlining {expr_to_inline} into IRReturn expression for {assigned_local}"
                                )
                                return_stmt.value = modified_ret_val
                                return_stmt.adopt(current_stmt)  # current_stmt's opcode is dropped
                                new_statements.append(next_stmt)
                                i += 2
                                inlined_something = True

                    elif not inlined_something and isinstance(next_stmt, IRExpression):
                        # A call can leave this block (even by throwing) before
                        # another read. Keep a live definition in its original
                        # position instead of replaying it after the call.
                        if self._read_beyond(assigned_local, next_stmt) and not _ScopedLocalLifetime(
                            self.func.block
                        ).dead_after(block, i + 1, assigned_local):
                            new_statements.append(current_stmt)
                            i += 1
                            continue
                        modified_next_expr = self._try_inline_into_generic_expr(
                            next_stmt, assigned_local, expr_to_inline
                        )
                        if modified_next_expr:
                            dbg_print(
                                f"IRCondInliner: Inlining {expr_to_inline} into IRExpression statement {next_stmt} (now {modified_next_expr}) for {assigned_local}"
                            )
                            # The generic rewriter only descends into known
                            # operands. A read in another argument can remain.
                            if _ScopedLocalLifetime(self.func.block).reads(
                                modified_next_expr, assigned_local
                            ):
                                new_statements.append(current_stmt)
                            else:
                                modified_next_expr.adopt(current_stmt, next_stmt)
                            new_statements.append(modified_next_expr)
                            i += 2
                            inlined_something = True

            if not inlined_something:
                new_statements.append(current_stmt)
                i += 1
            else:
                if self._loop_reads is not None:
                    assert isinstance(current_stmt, IRAssign)
                    self._record_moved_reads(current_stmt.expr)
                changed = True

        block.statements = new_statements
        return changed

    def _try_inline_into_boolexpr(
        self,
        bool_expr: IRBoolExpr,
        target: IRLocal | IRField | IRArrayAccess,
        expr_to_inline: IRExpression,
    ) -> Optional[IRBoolExpr]:
        modified = False
        new_left = bool_expr.left
        new_right = bool_expr.right

        if bool_expr.left == target:
            new_left = expr_to_inline
            modified = True
        elif isinstance(bool_expr.left, IRExpression):
            inlined_nested_left = self._try_inline_into_generic_expr(bool_expr.left, target, expr_to_inline)
            if inlined_nested_left:
                new_left = inlined_nested_left
                modified = True

        if bool_expr.right == target:
            new_right = expr_to_inline
            modified = True
        elif isinstance(bool_expr.right, IRExpression):
            inlined_nested_right = self._try_inline_into_generic_expr(bool_expr.right, target, expr_to_inline)
            if inlined_nested_right:
                new_right = inlined_nested_right
                modified = True

        if modified:
            bool_expr.left = new_left
            bool_expr.right = new_right
            return bool_expr
        return None

    def _try_inline_into_generic_expr(
        self,
        current_expr: IRExpression,
        target: IRLocal | IRField | IRArrayAccess,
        expr_to_inline: IRExpression,
    ) -> Optional[IRExpression]:
        if current_expr == target:
            return expr_to_inline

        if isinstance(current_expr, IRArithmetic):
            arith_expr: IRArithmetic = current_expr
            modified_left = arith_expr.left
            modified_right = arith_expr.right
            made_change = False

            inlined_left_child = self._try_inline_into_generic_expr(arith_expr.left, target, expr_to_inline)
            if inlined_left_child:
                modified_left = inlined_left_child
                made_change = True

            inlined_right_child = self._try_inline_into_generic_expr(arith_expr.right, target, expr_to_inline)
            if inlined_right_child:
                modified_right = inlined_right_child
                made_change = True

            if made_change:
                arith_expr.left = modified_left
                arith_expr.right = modified_right
                return arith_expr
            return None

        elif isinstance(current_expr, IRBoolExpr):
            return self._try_inline_into_boolexpr(current_expr, target, expr_to_inline)

        elif isinstance(current_expr, IRCall):
            call_expr: IRCall = current_expr
            made_change = False
            new_args = list(call_expr.args)

            for i, arg_expr in enumerate(call_expr.args):
                inlined_arg = self._try_inline_into_generic_expr(arg_expr, target, expr_to_inline)
                if inlined_arg:
                    new_args[i] = inlined_arg
                    made_change = True

            if isinstance(call_expr.target, IRExpression):
                inlined_target_expr = self._try_inline_into_generic_expr(
                    call_expr.target, target, expr_to_inline
                )
                if inlined_target_expr:
                    if isinstance(inlined_target_expr, (IRConst, IRLocal, IRField, type(None))):
                        call_expr.target = inlined_target_expr
                        made_change = True

            if made_change:
                call_expr.args = new_args
                return call_expr
            return None

        elif isinstance(current_expr, IRCast):
            cast_expr: IRCast = current_expr
            inlined_inner = self._try_inline_into_generic_expr(cast_expr.expr, target, expr_to_inline)
            if inlined_inner:
                cast_expr.expr = inlined_inner
                return cast_expr
            return None

        elif isinstance(current_expr, IRField):
            field_expr: IRField = current_expr
            inlined_target = self._try_inline_into_generic_expr(field_expr.target, target, expr_to_inline)
            if inlined_target:
                field_expr.target = inlined_target
                return field_expr
            return None

        return None


def _casts_local(arm: IRBlock, local: IRLocal) -> bool:
    """Look for a checked conversion of the tested value inside the non-null arm."""
    pending: List[IRStatement] = [arm]
    seen: Set[int] = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, IRCast) and node.expr == local and not node.unsafe:
            return True
        pending.extend(c for c in node.get_children() if c is not None)
    return False


def _guarded_literal(value: IRExpression, local: IRLocal, stmt: IRStatement) -> bool:
    """Do not fold a nullable value tested then unboxed, or a flag
    choosing between method values. Haxe would discard an entire arm.
    """
    if not isinstance(value, IRConst) or value.const_type not in (
        IRConst.ConstType.NULL,
        IRConst.ConstType.BOOL,
    ):
        return False
    pending = [stmt]
    seen: Set[int] = set()
    cmp = IRBoolExpr.CompareType
    tests = 0
    selects_method = False
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, IRConditional):
            cond = node.condition
            if isinstance(cond, IRBoolExpr) and cond.left == local:
                if value.const_type == IRConst.ConstType.NULL and cond.op in (cmp.NULL, cmp.NOT_NULL):
                    arm = node.true_block if cond.op == cmp.NOT_NULL else node.false_block
                    if arm is not None and _casts_local(arm, local):
                        return True
                if value.const_type == IRConst.ConstType.BOOL and cond.op in (cmp.ISTRUE, cmp.ISFALSE):
                    tests += 1
                    left, right = node.true_block, node.false_block
                    if left and right and len(left.statements) == len(right.statements) == 1:
                        a, b = left.statements[0], right.statements[0]
                        if (
                            isinstance(a, IRAssign)
                            and isinstance(b, IRAssign)
                            and isinstance(a.target, IRLocal)
                            and a.target == b.target
                            and isinstance(a.expr, IRField)
                            and isinstance(b.expr, IRField)
                            and a.target.get_type().kind.value == Type.Kind.FUN.value
                        ):
                            selects_method = True
        if isinstance(node, (IRBlock, IRConditional, IRSwitch, IRWhileLoop)):
            pending.extend(
                c
                for c in node.get_children()
                if isinstance(c, (IRBlock, IRConditional, IRSwitch, IRWhileLoop))
            )
    return selects_method and tests > 1


class IRTempAssignmentInliner(_ReferenceAwareOptimizer):
    """
    Optimizes IR by inlining temporary variable assignments.
    This optimizer has two modes, controlled by the `aggressive` flag.

    Crucially, this optimizer will NOT inline any assignment to a variable
    that has an explicit name in the Haxe source code's debug information.
    It only targets compiler-generated temporary variables.

    - Conservative Mode (aggressive=False, default): Only inlines an assignment
      `temp = expr` if `temp` is used in the immediately following statement.

    - Aggressive Mode (aggressive=True): Inlines "safe" expressions (like constants)
      into all subsequent uses of a temporary variable, as long as that variable
      is not redefined.
    """

    def __init__(
        self,
        function: "IRFunction",
        aggressive: bool = False,
        past_kills: bool = False,
        move_into_reads: bool = False,
        final: bool = False,
    ):
        super().__init__(function)
        self.aggressive = aggressive
        # past_kills: a later redefinition bounds the substitution range instead of blocking inlining
        self.past_kills = past_kills
        # move_into_reads: also move a call into a single read position of the next statement
        # (`_movable_read_position_ok`: a return, condition, switch value, receiver chain, ...).
        # Off for the instances that run before the pattern optimizers that undo HashLink's
        # lowering, which expect such calls to still sit in their own `temp = call(...)`
        # statements; e.g. `return []` for an `Array<Dynamic>` otherwise loses its
        # `ArrayDyn.alloc` wrapper match.
        self.move_into_reads = move_into_reads
        # final: the pass that runs after every pattern recovery. Only it folds effect-free memory
        # reads and single-use temps inside loops, because the recovery passes (counted loops,
        # inline-function calls, ...) match the unfolded shapes.
        self.final = final
        self._census: Optional[_ReadCensus] = None
        self._cached_function_size = 0

        # --- NEW: Pre-calculate the set of all user-named variables ---
        self._user_variable_names: Set[str] = set()
        self._user_reg_indices: Set[int] = set()
        if self.func.func.has_debug and self.func.func.assigns:
            for name_ref, op_idx, *_ in self.func.func.assigns:
                self._user_variable_names.add(name_ref.resolve(self.func.code))
                val = op_idx.value - 1
                if val >= 0 and val < len(self.func.ops):
                    op = self.func.ops[val]
                    try:
                        reg = op.df["dst"].value
                        self._user_reg_indices.add(reg)
                    except KeyError:
                        pass
        dbg_print(f"IRTempAssignmentInliner: Protecting user variables: {self._user_variable_names}")
        dbg_print(f"IRTempAssignmentInliner: Protecting user reg indices: {self._user_reg_indices}")

    def _is_user_local(self, local: IRLocal) -> bool:
        if local.name in self._user_variable_names:
            return True
        # Preserve names like `b1` that _name_locals generated to disambiguate
        # two user-named locals sharing a debug name (see IRDeadTempEliminator's
        # identical check) -- without this, a disambiguated local silently loses
        # its "real variable" protection and gets inlined away like an anonymous
        # temp, since its suffixed name never matches the raw debug name set.
        for name in self._user_variable_names:
            if local.name.startswith(name) and local.name[len(name) :].isdigit():
                return True
        return False

    def _substitute_in_expr(
        self, expr: IRExpression, target: IRLocal, replacement: IRExpression
    ) -> Tuple[IRExpression, bool]:
        """Recursively substitutes a local with an expression within another expression."""
        if expr == target:
            return replacement, True

        made_change = False
        if isinstance(expr, (IRArithmetic, IRBoolExpr)):
            if expr.left:
                expr.left, changed = self._substitute_in_expr(expr.left, target, replacement)
                made_change = made_change or changed
            if expr.right:
                expr.right, changed = self._substitute_in_expr(expr.right, target, replacement)
                made_change = made_change or changed
        elif isinstance(expr, IRCall):
            if expr.target is not None:
                new_target, changed = self._substitute_in_expr(expr.target, target, replacement)
                expr.target = cast(Union[IRConst, IRLocal, IRField], new_target)
                made_change = made_change or changed
            new_args = []
            for arg in expr.args:
                new_arg, changed = self._substitute_in_expr(arg, target, replacement)
                new_args.append(new_arg)
                made_change = made_change or changed
            expr.args = new_args
        elif isinstance(expr, IRField):
            expr.target, changed = self._substitute_in_expr(expr.target, target, replacement)
            made_change = made_change or changed
        elif isinstance(expr, IRCast):
            if self._widened_dyn_read(expr, target, replacement):
                return expr, False  # keep the Dynamic temp: the cast out of it is a checked one
            expr.expr, changed = self._substitute_in_expr(expr.expr, target, replacement)
            made_change = made_change or changed
        elif isinstance(expr, IRArrayAccess):
            expr.array, changed = self._substitute_in_expr(expr.array, target, replacement)
            made_change = made_change or changed
            expr.index, changed = self._substitute_in_expr(expr.index, target, replacement)
            made_change = made_change or changed
        elif isinstance(expr, IRNew):
            new_args = []
            for arg in expr.constructor_args:
                new_arg, changed = self._substitute_in_expr(arg, target, replacement)
                new_args.append(new_arg)
                made_change = made_change or changed
            expr.constructor_args = new_args
        elif isinstance(expr, (IRRef, IRRefNew)):
            # This operand denotes storage: even another equal-valued local
            # would point at a different cell. Never value-substitute here.
            return expr, False
        elif isinstance(expr, IRRefGet):
            expr.ref, changed = self._substitute_in_expr(expr.ref, target, replacement)
            made_change = made_change or changed
        elif isinstance(expr, IRBoundClosure):
            expr.obj, changed = self._substitute_in_expr(expr.obj, target, replacement)
            made_change = made_change or changed
        elif isinstance(expr, IREnumConstruct):
            new_args = []
            for arg in expr.args:
                new_arg, changed = self._substitute_in_expr(arg, target, replacement)
                new_args.append(new_arg)
                made_change = made_change or changed
            expr.args = new_args
        elif isinstance(expr, (IREnumIndex, IRStringConvert)):
            expr.value, changed = self._substitute_in_expr(expr.value, target, replacement)
            made_change = made_change or changed
        elif isinstance(expr, IREnumField):
            expr.value, changed = self._substitute_in_expr(expr.value, target, replacement)
            made_change = made_change or changed
        elif isinstance(expr, (IRNeg, IRNot, IRTypeOf, IRTypeKind)):
            expr.expr, changed = self._substitute_in_expr(expr.expr, target, replacement)
            made_change = made_change or changed
        elif isinstance(expr, IRArrayLiteral):
            new_elements = []
            for element in expr.elements:
                new_element, changed = self._substitute_in_expr(element, target, replacement)
                new_elements.append(new_element)
                made_change = made_change or changed
            expr.elements = new_elements
        elif isinstance(expr, IRNativeArrayNew):
            expr.size, changed = self._substitute_in_expr(expr.size, target, replacement)
            made_change = made_change or changed

        return expr, made_change

    def _expr_contains_local(self, expr: IRExpression, local: IRLocal) -> bool:
        # One walk over `get_children`, each node once: descending into the operand
        # fields and then into get_children as well visited every node twice per level,
        # 2^depth for a long `a || b || ...` condition.
        pending: List[IRStatement] = [expr]
        seen: Set[int] = set()
        while pending:
            node = pending.pop()
            if id(node) in seen:
                continue
            seen.add(id(node))
            if node == local:
                return True
            pending.extend(child for child in node.get_children() if isinstance(child, IRExpression))
        return False

    @staticmethod
    def _widened_dyn_read(cast: IRCast, target: IRLocal, replacement: IRExpression) -> bool:
        """A cast out of a Dynamic temp that was filled from a statically typed value (`var d:Any = "s";
        (d : String)`). Substituting the value would leave a cast of a value that already has the
        type, which source cannot express and which compiles to no cast at all."""
        if cast.expr != target or target.get_type().kind.value != Type.Kind.DYN.value:
            return False
        value_kind = replacement.get_type().kind.value
        return value_kind != Type.Kind.DYN.value and cast.get_type().kind.value == value_kind

    def _substitute_in_statement(
        self,
        stmt: IRStatement,
        target: IRLocal,
        replacement: IRExpression,
        _visited: Optional[Set[int]] = None,
    ) -> bool:
        """
        Recursively traverses a statement to perform substitutions.
        Returns True if a substitution was made, False otherwise.
        """
        # The lifted IR is a DAG (shared continuation blocks). Mutating a shared
        # node once applies along every path that references it, so prune already
        # visited nodes to avoid exponential re-walks of converging control flow.
        if _visited is None:
            _visited = set()
        if id(stmt) in _visited:
            return False
        _visited.add(id(stmt))

        made_change = False

        if isinstance(stmt, IRAssign):
            if stmt.target != target and isinstance(stmt.target, IRExpression):
                _, changed = self._substitute_in_expr(stmt.target, target, replacement)
                made_change = made_change or changed
            if isinstance(stmt.expr, IRExpression):
                stmt.expr, changed = self._substitute_in_expr(stmt.expr, target, replacement)
                made_change = made_change or changed
        elif isinstance(stmt, IRExpression):
            # a root-equal match can't be replaced in place; don't report a phantom change
            if stmt != target:
                _, changed = self._substitute_in_expr(stmt, target, replacement)
                made_change = made_change or changed
        elif isinstance(stmt, IRReturn):
            if stmt.value:
                stmt.value, changed = self._substitute_in_expr(stmt.value, target, replacement)
                made_change = made_change or changed
        elif isinstance(stmt, IRThrow):
            # The thrown value is a direct child: a root-equal local can't be replaced by a child walk.
            stmt.value, changed = self._substitute_in_expr(stmt.value, target, replacement)
            made_change = made_change or changed
        elif isinstance(stmt, IRRefSet):
            stmt.ref, changed = self._substitute_in_expr(stmt.ref, target, replacement)
            made_change = made_change or changed
            stmt.value, changed = self._substitute_in_expr(stmt.value, target, replacement)
            made_change = made_change or changed
        elif isinstance(stmt, IRTrace):
            stmt.msg, changed = self._substitute_in_expr(stmt.msg, target, replacement)
            made_change = made_change or changed
            return made_change

        for child in stmt.get_children():
            if child is not stmt:
                if isinstance(child, IRBlock):
                    # Don't substitute past a direct reassignment of `target`
                    # inside a sub-block: reads after that point belong to the
                    # new value, not the one being inlined.
                    if id(child) in _visited:
                        continue
                    _visited.add(id(child))
                    for sub_stmt in child.statements:
                        if id(sub_stmt) in _visited:
                            continue
                        if self._substitute_in_statement(sub_stmt, target, replacement, _visited):
                            made_change = True
                        if (
                            isinstance(sub_stmt, IRAssign)
                            and isinstance(sub_stmt.target, IRLocal)
                            and (sub_stmt.target == target or sub_stmt.target.same_register(target))
                        ):
                            break
                elif self._substitute_in_statement(child, target, replacement, _visited):
                    made_change = True

        return made_change

    def _substitute_shallow(self, stmt: IRStatement, target: IRLocal, replacement: IRExpression) -> bool:
        """Substitute only at the top level of a statement, not recursing into child blocks."""
        made_change = False
        if isinstance(stmt, IRAssign):
            if stmt.target != target and isinstance(stmt.target, IRExpression):
                _, changed = self._substitute_in_expr(stmt.target, target, replacement)
                made_change = made_change or changed
            if isinstance(stmt.expr, IRExpression):
                stmt.expr, changed = self._substitute_in_expr(stmt.expr, target, replacement)
                made_change = made_change or changed
        elif isinstance(stmt, IRExpression):
            _, changed = self._substitute_in_expr(stmt, target, replacement)
            made_change = made_change or changed
        elif isinstance(stmt, IRReturn):
            if stmt.value:
                stmt.value, changed = self._substitute_in_expr(stmt.value, target, replacement)
                made_change = made_change or changed
        elif isinstance(stmt, IRThrow):
            # The thrown value is a direct child: a root-equal local can't be replaced by a child walk.
            stmt.value, changed = self._substitute_in_expr(stmt.value, target, replacement)
            made_change = made_change or changed
        elif isinstance(stmt, IRRefSet):
            stmt.ref, changed = self._substitute_in_expr(stmt.ref, target, replacement)
            made_change = made_change or changed
            stmt.value, changed = self._substitute_in_expr(stmt.value, target, replacement)
            made_change = made_change or changed
        elif isinstance(stmt, IRConditional):
            stmt.condition, changed = self._substitute_in_expr(stmt.condition, target, replacement)
            made_change = made_change or changed
        elif isinstance(stmt, IRWhileLoop):
            # Unlike a one-shot IRConditional, a while-loop's condition re-evaluates
            # on every iteration. If `target` is reassigned inside the body, the
            # condition needs that live value each time — substituting in the value
            # from before the loop would freeze it to a stale snapshot (e.g. turning
            # `idx = 0; while (idx < n)` into the loop-invariant `while (0 < n)`).
            if not self._is_local_redefined(target, stmt.body.statements):
                stmt.condition, changed = self._substitute_in_expr(stmt.condition, target, replacement)
                made_change = made_change or changed
        return made_change

    def _is_local_redefined(self, local_to_check: IRLocal, statements: List[IRStatement]) -> bool:
        """Checks if a local is the target of an assignment in a list of statements."""
        return self._is_local_redefined_walk(local_to_check, statements, set())

    def _is_local_redefined_walk(
        self, local_to_check: IRLocal, statements: List[IRStatement], visited: Set[int]
    ) -> bool:
        # The lifted IR is a DAG: shared continuation blocks are reachable from
        # many parents, so prune already-scanned nodes. Whether a local is
        # redefined inside a subtree is path-independent, so visiting it once is
        # correct and avoids exponential re-walks of converging control flow.
        for stmt in statements:
            if id(stmt) in visited:
                continue
            visited.add(id(stmt))
            if isinstance(stmt, IRAssign) and stmt.target == local_to_check:
                return True
            if (
                isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and stmt.target.same_register(local_to_check)
            ):
                return True
            if isinstance(stmt, IRTryCatch):
                # A catch clause binds its variable afresh, which ends any earlier value of it.
                caught = [stmt.catch_local] + [local for local, _ in stmt.extra_catches]
                if any(
                    isinstance(local, IRLocal)
                    and (local == local_to_check or local.same_register(local_to_check))
                    for local in caught
                ):
                    return True
            for child in stmt.get_children():
                child_stmts = child.statements if isinstance(child, IRBlock) else [child]
                if self._is_local_redefined_walk(local_to_check, child_stmts, visited):
                    return True
        return False

    def _collect_free_locals(self, expr: IRStatement) -> Set[str]:
        """Collect the names of all locals read within an expression.

        IR expression nodes do not implement get_children(), so traverse the
        known expression shapes explicitly (mirroring _expr_contains_local).
        """
        names: Set[str] = set()

        def walk(e: Optional[IRStatement]) -> None:
            if e is None:
                return
            if isinstance(e, IRLocal):
                names.add(e.name)
                if e.reg_idx is not None:
                    names.add(f"reg:{e.reg_idx}")
            elif isinstance(e, (IRArithmetic, IRBoolExpr)):
                walk(e.left)
                walk(e.right)
            elif isinstance(e, IRCall):
                walk(e.target)
                for arg in e.args:
                    walk(arg)
            elif isinstance(e, IRField):
                # An intervening write to this field invalidates a captured
                # read of it just like a reassigned local; track it the same
                # way as a "free var" so the reassignment-boundary check below
                # also blocks substitution across a SetField.
                names.add(f"field:{e.field_name}")
                walk(e.target)
            elif isinstance(e, IRCast):
                walk(e.expr)
            elif isinstance(e, IRArrayAccess):
                walk(e.array)
                walk(e.index)
            elif isinstance(e, IRRef):
                walk(e.target)
            elif isinstance(e, IREnumConstruct):
                for arg in e.args:
                    walk(arg)
            elif isinstance(e, (IREnumIndex, IREnumField)):
                walk(e.value)
            elif isinstance(e, IRNew):
                for arg in e.constructor_args:
                    walk(arg)
            else:
                for child in e.get_children():
                    walk(child)

        walk(expr)
        return names

    def _stmt_reassigns_any(self, stmt: IRStatement, names: Set[str]) -> bool:
        """Return True if `stmt` (or any nested statement) assigns to a local in `names`."""
        if (
            isinstance(stmt, IRAssign)
            and isinstance(stmt.target, IRLocal)
            and (stmt.target.name in names or f"reg:{stmt.target.reg_idx}" in names)
        ):
            return True
        if (
            isinstance(stmt, IRAssign)
            and isinstance(stmt.target, IRField)
            and f"field:{stmt.target.field_name}" in names
        ):
            return True
        for child in stmt.get_children():
            if child is not stmt and self._stmt_reassigns_any(child, names):
                return True
        return False

    def is_safe_to_inline_aggressively(self, expr: IRExpression) -> bool:
        return not _has_observable_effects(expr)

    @staticmethod
    def _expr_operands(expr: IRExpression) -> List[IRExpression]:
        """The expressions `expr` is built from. Mirrors an explicit per-node-type dispatch:
        most IRExpression subclasses don't implement get_children(), so a blind
        get_children() walk silently misses reads nested in arithmetic, casts, calls, etc."""
        if isinstance(expr, (IRArithmetic, IRBoolExpr)):
            return [operand for operand in (expr.left, expr.right) if operand]
        if isinstance(expr, IRCall):
            return ([expr.target] if expr.target is not None else []) + list(expr.args)
        if isinstance(expr, IRField):
            return [expr.target]
        if isinstance(expr, IRCast):
            return [expr.expr]
        if isinstance(expr, IRArrayAccess):
            return [expr.array, expr.index]
        if isinstance(expr, IRRef):
            return [expr.target]
        if isinstance(expr, IREnumConstruct):
            return list(expr.args)
        if isinstance(expr, (IREnumIndex, IREnumField)):
            return [expr.value]
        if isinstance(expr, (IRNeg, IRNot, IRTypeOf, IRTypeKind)):
            return [expr.expr]
        if isinstance(expr, IRNew):
            return list(expr.constructor_args)
        if isinstance(expr, IRArrayLiteral):
            return list(expr.elements)
        if isinstance(expr, IRNativeArrayNew):
            return [expr.size]
        return [child for child in expr.get_children() if isinstance(child, IRExpression)]

    def _count_expr_local(self, expr: IRExpression, local: IRLocal) -> int:
        """Like `_expr_contains_local` but counting every occurrence instead of
        stopping at the first."""
        if expr == local:
            return 1
        return sum(self._count_expr_local(operand, local) for operand in self._expr_operands(expr))

    def _census_expr(self, expr: IRExpression, census: Dict[IRLocal, int], step: int = 1) -> None:
        if isinstance(expr, IRLocal):
            census[expr] = census.get(expr, 0) + step
            return
        for operand in self._expr_operands(expr):
            self._census_expr(operand, census, step)

    def _census_statement(
        self, root: IRStatement, census: Dict[IRLocal, int], step: int = 1, parts: str = "all"
    ) -> None:
        """Add (or with a negative `step`, take away) the reads in `root`, counted the way
        `_count_local_reads` counts a single local: a block reached twice counts once. `parts`
        picks only the statement's own expressions (`"direct"`) or only the blocks under it
        (`"nested"`); a statement standing twice in a tree shares its blocks."""
        seen: Set[int] = set()
        pending: List[Tuple[IRStatement, bool]] = [(root, True)]
        while pending:
            stmt, is_root = pending.pop()
            if isinstance(stmt, IRBlock):
                if id(stmt) in seen:
                    continue
                seen.add(id(stmt))
                pending.extend((child, False) for child in stmt.statements)
                continue
            if not is_root or parts != "nested":
                self._census_own(stmt, census, step)
            if not is_root or parts != "direct":
                pending.extend((child, False) for child in stmt.get_children() if isinstance(child, IRBlock))

    def _census_own(self, stmt: IRStatement, census: Dict[IRLocal, int], step: int) -> None:
        """The reads in `stmt`'s own expressions, not in the blocks under it."""
        if isinstance(stmt, IRAssign):
            if isinstance(stmt.target, IRExpression) and not isinstance(stmt.target, IRLocal):
                self._census_expr(stmt.target, census, step)
            if isinstance(stmt.expr, IRExpression):
                self._census_expr(stmt.expr, census, step)
        elif isinstance(stmt, IRExpression):
            self._census_expr(stmt, census, step)
        elif isinstance(stmt, IRReturn):
            if stmt.value is not None:
                self._census_expr(stmt.value, census, step)
        elif isinstance(stmt, (IRConditional, IRWhileLoop)):
            self._census_expr(stmt.condition, census, step)
        elif isinstance(stmt, IRSwitch):
            self._census_expr(stmt.value, census, step)
        else:
            for child in stmt.get_children():
                if isinstance(child, IRExpression):
                    self._census_expr(child, census, step)

    def _read_census(self) -> _ReadCensus:
        """How often each local is read in the whole function, counted in one walk. Kept true
        across the inlines of a pass (see `_census_moved`, `_census_resume`, `_census_rebuilt`)
        instead of being recounted for every question."""
        census = self._census
        if census is None:
            census = self._census = _ReadCensus()
            self._census_statement(self.func.block, census)
        return census

    def _census_moved(self, temp: IRLocal, replacement: IRExpression, replaced: int) -> None:
        """`replaced` reads of `temp` became copies of `replacement`."""
        census = self._census
        if census is None:
            return
        if replaced < 1:
            self._census = None
            return
        census[temp] = census.get(temp, 0) - replaced
        operands: Dict[IRLocal, int] = {}
        self._census_expr(replacement, operands)
        for local, count in operands.items():
            census[local] = census.get(local, 0) + count * replaced

    def _census_forwarded(
        self, statements: List[IRStatement], i: int, new_statements: List[IRStatement]
    ) -> None:
        """A `temp = expr` definition was moved into the one statement that read `temp`, and its
        slot in the old list is taken by the statement emitted before it (if any): the reads of
        `expr` stay where they are in count, `temp` loses its read, and the slot's change is
        what `_census_resume` accounts for."""
        census = self._census
        if census is None:
            return
        moved = statements[i]
        if not (isinstance(moved, IRAssign) and isinstance(moved.target, IRLocal)):
            self._census = None
            return
        census[moved.target] = census.get(moved.target, 0) - 1
        # Moving a local definition's RHS into its sole use leaves its operand counts unchanged.
        if new_statements:
            self._census_statement(new_statements[-1], census, 1, "direct")

    def _census_resume(self, statements: List[IRStatement], new_statements: List[IRStatement], i: int) -> int:
        """`_resume_after_drop`, keeping the census true: the statement emitted before the dropped
        one takes its slot, so it then stands twice in the old list."""
        census = self._census
        if census is not None and new_statements:
            # The dropped slot is always a local assignment; it owns no nested blocks.
            self._census_own(statements[i], census, -1)
            self._census_statement(new_statements[-1], census, 1, "direct")
        return self._resume_after_drop(statements, new_statements, i)

    def _census_rebuilt(self, old: List[IRStatement], new: List[IRStatement]) -> None:
        """A block's statement list was replaced by the one built from it."""
        census = self._census
        if census is None:
            return
        before: Dict[int, int] = {}
        after: Dict[int, int] = {}
        by_id: Dict[int, IRStatement] = {}
        for stmt in old:
            before[id(stmt)] = before.get(id(stmt), 0) + 1
            by_id[id(stmt)] = stmt
        for stmt in new:
            after[id(stmt)] = after.get(id(stmt), 0) + 1
            by_id[id(stmt)] = stmt
        for key, stmt in by_id.items():
            was, now = before.get(key, 0), after.get(key, 0)
            if was == now:
                continue
            # Each standing of the statement counts its own expressions; the blocks under it, once.
            self._census_statement(stmt, census, now - was, "direct")
            if (was > 0) != (now > 0):
                self._census_statement(stmt, census, 1 if now else -1, "nested")

    def _read_only_in(self, stmt: IRStatement, local: IRLocal) -> bool:
        """Whether every read of `local`'s storage in the whole function is inside `stmt`, so nothing
        after it reads the value: the census says so without walking the rest of the function.
        Any other local with its name or its register counts as a read of the same storage."""
        census = self._read_census()
        total = census.get(local, 0)
        # Counting stops once it has found them all: a statement is rarely the whole function.
        if total == 0 or self._count_local_reads(stmt, local, None, None, total) != total:
            return False
        sharing = census.by_name.get(local.name, []) + (
            census.by_reg.get(local.reg_idx, []) if local.reg_idx is not None else []
        )
        return not any(
            census[other] > 0 and other != local and (other.name == local.name or other.same_register(local))
            for other in sharing
        )

    def _read_only_by(self, stmt: IRStatement, local: IRLocal) -> bool:
        """True if `stmt` is a plain statement (no nested control flow) that holds every
        read of `local` in the whole function, so whatever hazard surrounds the
        definition (a try body, a loop) cannot carry the value to another reader."""
        if isinstance(stmt, (IRConditional, IRTryCatch, IRSwitch, IRPrimitiveLoop, IRWhileLoop)):
            return False
        if self._use_is_speculative(stmt):
            return False
        # Whether any read lies outside `stmt`: the first one found settles it.
        return self._read_census().get(local, 0) == self._count_local_reads(stmt, local)

    def _count_local_reads(
        self,
        stmt: IRStatement,
        local: IRLocal,
        _visited: Optional[Set[int]] = None,
        _skip: Optional[IRStatement] = None,
        _first: int = 0,
    ) -> int:
        """Count read occurrences of `local` within `stmt`, recursing into
        nested blocks. Unlike `_stmt_contains_local` (which just answers "does
        this statement touch it anywhere", so an IRConditional whose condition
        AND branch body both read the same temp still counts as a single
        "use"), this counts every read site separately so callers can tell
        "one remaining use" from "several"."""
        if _visited is None:
            _visited = set()
        if _skip is not None and stmt is _skip:
            return 0
        if isinstance(stmt, IRBlock):
            if id(stmt) in _visited:
                return 0
            _visited.add(id(stmt))
            count = 0
            for s in stmt.statements:
                count += self._count_local_reads(s, local, _visited, _skip, _first)
                if _first and count >= _first:
                    break
            return count

        count = 0
        if isinstance(stmt, IRAssign):
            if isinstance(stmt.target, IRExpression) and not isinstance(stmt.target, IRLocal):
                count += self._count_expr_local(stmt.target, local)
            if isinstance(stmt.expr, IRExpression):
                count += self._count_expr_local(stmt.expr, local)
            return count
        if isinstance(stmt, IRExpression):
            return self._count_expr_local(stmt, local)
        if isinstance(stmt, IRReturn):
            if stmt.value is not None:
                count += self._count_expr_local(stmt.value, local)
        elif isinstance(stmt, IRConditional):
            count += self._count_expr_local(stmt.condition, local)
        elif isinstance(stmt, IRWhileLoop):
            count += self._count_expr_local(stmt.condition, local)
        elif isinstance(stmt, IRSwitch):
            count += self._count_expr_local(stmt.value, local)
        else:
            for child in stmt.get_children():
                if isinstance(child, IRExpression):
                    count += self._count_expr_local(child, local)

        for child in stmt.get_children():
            if isinstance(child, IRBlock):
                count += self._count_local_reads(child, local, _visited, _skip, _first)
                if _first and count >= _first:
                    break
        return count

    @staticmethod
    def _repeated_guard(value: IRExpression, local: IRLocal, uses: Iterable[IRStatement]) -> bool:
        """Keep anonymous guard locals introduced by expanding an inline call.

        Substituting a literal into multiple tests lets Haxe erase complete
        branches on recompilation, including calls and stores. Only count
        direct guards here, not copies or unrelated literal arguments.
        """
        if not isinstance(value, IRConst) or value.const_type not in (
            IRConst.ConstType.NULL,
            IRConst.ConstType.BOOL,
        ):
            return False
        cmp = IRBoolExpr.CompareType
        tests = (
            (cmp.NULL, cmp.NOT_NULL)
            if value.const_type == IRConst.ConstType.NULL
            else (cmp.ISTRUE, cmp.ISFALSE)
        )
        seen: Set[int] = set()
        pending = list(uses)
        found = 0
        while pending:
            node = pending.pop()
            if id(node) in seen:
                continue
            seen.add(id(node))
            if isinstance(node, IRBoolExpr) and node.op in tests and node.left == local:
                found += 1
                if found == 2:
                    return True
            if isinstance(node, IRBlock):
                pending.extend(node.statements)
            elif isinstance(node, IRBoolExpr):
                pending.extend(x for x in (node.left, node.right) if isinstance(x, IRBoolExpr))
            elif isinstance(node, (IRConditional, IRSwitch, IRWhileLoop)):
                pending.extend(node.get_children())
        return False

    def _has_nontrivial_computation(self, expr: IRExpression) -> bool:
        """True if duplicating `expr` would re-execute real work (arithmetic or a
        narrowing/widening cast) rather than just re-reading a field chain.
        Field/array-access chains (`.bytes`, `.array`, ...) are cheap to
        duplicate and later pattern-matching passes rely on seeing them at
        every use site; a division or int/float cast is not, and duplicating
        those recomputes something the original bytecode only did once.
        """
        if isinstance(expr, (IRConst, IRLocal)):
            return False
        if isinstance(expr, (IRArithmetic, IRCast, IRNeg)):
            return True
        if isinstance(expr, IRField):
            return self._has_nontrivial_computation(expr.target)
        if isinstance(expr, IRArrayAccess):
            # `a[i]` on an Array object is the bounds-checked read (`IRArrayObjBoundsCheckCollapser`
            # folded the check into it): every copy recompiles to its own check and branch, where
            # the original read the element once into a register.
            try:
                if expr.array.get_type().kind.value == Type.Kind.OBJ.value:
                    return True
            except Exception:
                pass
            return self._has_nontrivial_computation(expr.array) or self._has_nontrivial_computation(
                expr.index
            )
        if isinstance(expr, (IRTypeOf, IRTypeKind, IRNot)):
            return self._has_nontrivial_computation(expr.expr)
        return True

    def _is_boxing_cast(self, expr: IRCast) -> bool:
        """A widening cast cannot fail, unlike a checked downcast.

        Both `Dynamic` and `Null<T>` are representation changes: HL boxes a
        value to hand it to a nullable/dynamic slot, and that box is pure noise
        at the single site that consumes it.
        """
        try:
            kind = expr.get_type().kind.value
        except Exception:
            return False
        return kind in (Type.Kind.DYN.value, Type.Kind.NULL.value)

    def is_safe_to_inline_conservatively(self, expr: IRExpression) -> bool:
        # Conservative mode only ever *moves* an expression into its sole,
        # immediately-following use — never duplicates or discards it — so
        # evaluation count and order are preserved. That makes read-like
        # expressions (field/array/enum reads, plain arithmetic, numeric
        # representation casts) foldable even though they can in principle
        # throw: they still execute exactly once, at the same point.
        # A representation change is not work: HL boxes a value into a Dynamic
        # temp (or stringifies it) right before the single statement that
        # consumes it, and that temp is pure noise at the use site. A checked
        # cast is a different matter and stays put, except for the null literal:
        # a cast of null cannot fail, so moving it is unobservable, and it keeps
        # the receiver null check that Haxe emits first in `arr[i] = cast null`.
        if isinstance(expr, IRCast) and self._is_boxing_cast(expr):
            return self.is_safe_to_inline_conservatively(expr.expr)
        if (
            isinstance(expr, IRCast)
            and isinstance(expr.expr, IRConst)
            and expr.expr.const_type == IRConst.ConstType.NULL
        ):
            return True
        if isinstance(expr, (IRConst, IRLocal)):
            return True
        # Numeric casts (Int -> Float and friends) are pure representation
        # conversions; a checked downcast (to a specific object type) is not
        # covered here and stays as an explicit statement. `_is_pure_numeric_cast_tree`
        # also guarantees the whole tree is droppable, which matters for the
        # dead-temp eliminator.
        if isinstance(expr, IRCast) and _is_pure_numeric_cast_tree(expr):
            return True
        # Pure reads: field and array element access. These are the temps HL
        # emits constantly (an `obj.field` or `arr[i]` read feeding one
        # consumer), and they survive today only because
        # `_has_observable_effects` treats every potentially-throwing read as
        # immovable — which matters for duplication/speculation, not for a
        # single-use move. Enum index/field reads are excluded: IREnumSwitch-
        # Optimizer pattern-matches their raw assignment/condition shape when
        # recovering destructuring switches, so they must stay put.
        if isinstance(expr, (IRField, IRArrayAccess)):
            # The container/index operands are read at the use site either way;
            # they just can't contain calls/allocs of their own.
            operands: List[IRExpression] = (
                [expr.target] if isinstance(expr, IRField) else [expr.array, expr.index]
            )
            return all(not _has_observable_effects(op) for op in operands)
        # Allow flat arithmetic (both operands are leaves) to enable compound assignment detection.
        # Nested arithmetic is excluded to prevent exponential chaining.
        if isinstance(expr, IRArithmetic):
            if not _has_observable_effects(expr):
                return isinstance(expr.left, (IRConst, IRLocal)) and isinstance(
                    expr.right, (IRConst, IRLocal)
                )
            return False
        if isinstance(expr, (IRNeg, IRNot)):
            return self.is_safe_to_inline_conservatively(expr.expr)
        if isinstance(expr, IRStringConvert):
            return self.is_safe_to_inline_conservatively(expr.value)
        # Unknown expressions, calls, allocations and anything else that may
        # have observable effects must not migrate into conditional or repeated
        # evaluation sites.
        if _has_observable_effects(expr):
            return False
        return False

    def _call_move_ok(self, stmt: IRStatement, temp: IRLocal) -> bool:
        """True if `stmt` reads `temp` exactly once from an expression built only
        from consts, locals and arithmetic — so moving a call into it preserves
        evaluation order and count.

        The destination may be a local, or a field/element store addressed by
        constants and locals (`obj.field = f()`, `arr[i] = f()`): such a
        destination is computed from values the call cannot change, so the store
        still happens once, after the call.
        """
        if not isinstance(stmt, IRAssign):
            return False

        def destination_ok(e: Optional[IRExpression]) -> bool:
            # The destination is not moved - only the call is - so it just has
            # to be independent of the call and unable to throw ahead of it. A
            # GLOBAL_OBJ const (the class reference in `Pkg.Cls.field = ...`) is
            # a constant address, and is fine here even though it reads as
            # effectful to optimizers that want to discard or duplicate it.
            if isinstance(e, IRConst):
                return True
            if isinstance(e, IRLocal):
                return e != temp and not self._is_address_taken(e)
            return False

        target = stmt.target
        if isinstance(target, IRField):
            if not destination_ok(target.target):
                return False
        elif isinstance(target, IRArrayAccess):
            if not (destination_ok(target.array) and destination_ok(target.index)):
                return False
        elif not isinstance(target, IRLocal):
            return False

        count = 0

        def walk(e: Optional[IRExpression]) -> bool:
            nonlocal count
            if e is None:
                return True
            if e == temp:
                count += 1
                return True
            if isinstance(e, (IRConst, IRLocal)):
                return not _has_observable_effects(e) and not (
                    isinstance(e, IRLocal) and self._is_address_taken(e)
                )
            if isinstance(e, IRArithmetic):
                return not _has_observable_effects(e) and walk(e.left) and walk(e.right)
            if isinstance(e, IRNativeArrayNew):
                return walk(e.size)
            return False

        return walk(stmt.expr) and count == 1

    def _is_effect_free(self, expr: Optional[IRExpression]) -> bool:
        """True if evaluating `expr` neither writes memory nor calls out: only reads and arithmetic.

        It may still throw (a null receiver, a division by zero, a failed cast), so it can be
        moved across other effect-free code but never across a call, allocation or store.
        Enum index/field reads are excluded: `IREnumSwitchOptimizer` matches their raw shape.
        """
        if expr is None or isinstance(expr, (IRConst, IRLocal)):
            return True
        if isinstance(
            expr, (IRArithmetic, IRBoolExpr, IRField, IRArrayAccess, IRCast, IRNeg, IRNot, IRTernary)
        ):
            return all(self._is_effect_free(op) for op in self._expr_operands(expr))
        return False

    def _evaluation_steps(self, expr: IRExpression) -> Optional[List[Tuple[IRExpression, bool]]]:
        """The sub-expressions `expr` evaluates, in order, each flagged `True` when it runs only
        under a condition (`a && b`'s right side, a ternary's branches). None for a kind whose
        evaluation order is not modelled."""
        if isinstance(expr, IRBoolExpr) and expr.op in (
            IRBoolExpr.CompareType.AND,
            IRBoolExpr.CompareType.OR,
        ):
            if expr.left is None or expr.right is None:
                return None
            return [(expr.left, False), (expr.right, True)]
        if isinstance(expr, IRTernary):
            return [(expr.condition, False), (expr.then_expr, True), (expr.else_expr, True)]
        if isinstance(
            expr,
            (
                IRArithmetic,
                IRBoolExpr,
                IRField,
                IRArrayAccess,
                IRCast,
                IRNeg,
                IRNot,
                IRTypeOf,
                IRTypeKind,
                IRCall,
                IRStringConvert,
            ),
        ):
            return [(op, False) for op in self._expr_operands(expr)]
        return None

    def _reaches_unconditionally(self, expr: Optional[IRExpression], temp: IRLocal) -> bool:
        """True if `temp` is evaluated whenever `expr` is, and everything `expr` evaluates before
        reaching it is effect-free (so a value read earlier cannot differ at that point)."""
        if expr is None:
            return False
        if expr == temp:
            return True
        steps = self._evaluation_steps(expr)
        if steps is None:
            return False
        for child, conditional in steps:
            if self._expr_contains_local(child, temp):
                return not conditional and self._reaches_unconditionally(child, temp)
            if not self._is_effect_free(child):
                return False
        return False

    @staticmethod
    def _is_returned_join(stmt: IRStatement, temp: IRLocal, expr: IRExpression) -> bool:
        """`t = c ? a : b; return t`: Haxe compiles `return c ? a : b` to a different CFG, so the
        temp is what keeps a recompile structurally identical."""
        if not (isinstance(stmt, IRReturn) and stmt.value == temp):
            return False
        return isinstance(expr, (IRTernary, IRNullCoalesce)) or (
            isinstance(expr, IRBoolExpr)
            and expr.op in (IRBoolExpr.CompareType.AND, IRBoolExpr.CompareType.OR)
        )

    def _pure_move_ok(self, stmt: IRStatement, temp: IRLocal, expr: IRExpression) -> bool:
        """True if the effect-free `expr` defining `temp` can move into the single, unconditionally
        evaluated read of `temp` in `stmt`: nothing evaluated before that read writes memory or
        calls out, so the value computed there is the one computed at the definition."""
        if not self._is_effect_free(expr) or self._count_local_reads(stmt, temp) != 1:
            return False
        # The temp's declared type is what makes a literal-heavy expression `I64` or `F32`;
        # inlined it would be retyped by the literals.
        try:
            if expr.get_type().kind.value in _NARROW_NUMERIC_KINDS:
                return False
        except Exception:
            return False
        if isinstance(stmt, IRAssign):
            if not isinstance(stmt.expr, IRExpression):
                return False
            target = stmt.target
            if isinstance(target, IRLocal):
                pass
            elif isinstance(target, IRField):
                # `t = a[i]; t.field = v` still reads a[i] first. The
                # occurrence count above rules out another read in v.
                if self._expr_contains_local(target.target, temp):
                    return self._reaches_unconditionally(target.target, temp)
                if not self._is_effect_free(target.target):
                    return False
            elif isinstance(target, IRArrayAccess):
                if not (
                    self._is_effect_free(target.array)
                    and self._is_effect_free(target.index)
                    and not self._expr_contains_local(target, temp)
                ):
                    return False
            else:
                return False
            return self._reaches_unconditionally(stmt.expr, temp)
        if isinstance(stmt, IRConditional):
            return self._reaches_unconditionally(stmt.condition, temp)
        if isinstance(stmt, IRSwitch):
            return self._reaches_unconditionally(stmt.value, temp)
        if isinstance(stmt, (IRReturn, IRThrow)):
            if stmt.value is None:
                return False
            return self._reaches_unconditionally(stmt.value, temp)
        if isinstance(stmt, IRExpression):
            return self._reaches_unconditionally(stmt, temp)
        return False

    def _count_expr_occurrences(self, expr: Optional[IRExpression], local: IRLocal) -> int:
        """Total occurrences of `local` in `expr`'s tree. Never descends into
        `IRRef`/`IRRefNew` (address-of): a match there is storage identity,
        not a value read, and `_substitute_in_expr` refuses to rewrite it -
        counting it here would let a single-occurrence check pass for a value
        that substitution then silently leaves untouched.
        """
        if expr is None:
            return 0
        if isinstance(expr, (IRRef, IRRefNew)):
            return 0
        if expr == local:
            return 1
        n = 0
        for child in expr.get_children():
            if isinstance(child, IRExpression):
                n += self._count_expr_occurrences(child, local)
        return n

    def _first_evaluated_occurrence(
        self, expr: Optional[IRExpression], local: IRLocal, moved_ops: FrozenSet[int] = frozenset()
    ) -> bool:
        """True if `local` sits at the position `expr`'s evaluation order
        reaches first: nothing structurally evaluated before it (a call's
        receiver before its args, a field/array access's target/array before
        its index, arithmetic's left before right, ...) can have an
        observable effect, and nothing reads storage the moved-in call could
        itself mutate through an alias (an address-taken local can change
        value across the call even though reading it is not itself an
        "observable effect"). Moving a call/allocation currently assigned to
        `local` in to replace this occurrence therefore preserves both when
        and how many times it runs, and what every operand around it reads -
        the same guarantees `_call_move_ok` establishes for arithmetic,
        generalized to call/field receiver chains (`a().b.c()`) and
        non-assignment read positions alike.

        A call's receiver is passed over when the original evaluated and
        null-checked it before every opcode in `moved_ops` (the moved
        definition's): the recompiled call evaluates and checks it first too.
        """
        if expr is None:
            return False
        if expr == local:
            return True
        if isinstance(expr, (IRRef, IRRefNew)):
            return False
        checked = self._receiver_checked_before(expr, moved_ops)
        for child in expr.get_children():
            if not isinstance(child, IRExpression):
                continue
            if self._expr_contains_local(child, local):
                return self._first_evaluated_occurrence(child, local, moved_ops)
            if child is checked:
                continue
            if _has_observable_effects(child) or self._reads_address_taken(child):
                return False
        return False

    @staticmethod
    def _receiver_checked_before(expr: IRExpression, moved_ops: FrozenSet[int]) -> Optional[IRExpression]:
        """The receiver of call `expr` if its null check preceded every opcode in `moved_ops`.

        `IRCall.receiver_checked` brackets the opcodes that ran after the check
        and before the call in the same block.
        """
        if not (isinstance(expr, IRCall) and expr.receiver_checked is not None and moved_ops):
            return None
        check, call = expr.receiver_checked
        if not all(check < op < call for op in moved_ops):
            return None
        if expr.call_type == IRCall.CallType.FUNC:
            return expr.args[0] if expr.args else None
        if expr.call_type in (IRCall.CallType.METHOD, IRCall.CallType.CLOSURE):
            return expr.target
        return None

    def _movable_single_occurrence(
        self, expr: Optional[IRExpression], local: IRLocal, moved_ops: FrozenSet[int] = frozenset()
    ) -> bool:
        if expr is None or self._count_expr_occurrences(expr, local) != 1:
            return False
        return self._first_evaluated_occurrence(expr, local, moved_ops)

    def _movable_read_position_ok(
        self, stmt: IRStatement, temp: IRLocal, moved_ops: FrozenSet[int] = frozenset()
    ) -> bool:
        """Broader sibling of `_call_move_ok` for read positions it doesn't
        cover: a chained receiver/field access (`temp.method()`, `temp.field`)
        feeding the very next assignment's RHS, or `temp` sitting in a
        conditional/loop condition, switch value, or return/throw value.
        Field/array-store destinations stay with `_call_move_ok`, which
        already proves those safe independently of the call being moved; a
        read at the head of a field store's object, or in the value stored
        into a local's or constant's field, is covered here. `moved_ops` are
        the opcodes of `temp`'s definition (see `_first_evaluated_occurrence`).
        """
        if isinstance(stmt, IRAssign):
            if (
                isinstance(stmt.target, IRField)
                and isinstance(stmt.expr, IRExpression)
                and not self._expr_contains_local(stmt.expr, temp)
            ):
                # `temp.a.b = v`: a store evaluates its object before its value.
                if self._movable_single_occurrence(stmt.target.target, temp, moved_ops):
                    return True
            if isinstance(stmt.target, IRField):
                # `o.f = g(temp)`: an object held in a local or constant is
                # fixed whatever the value's evaluation does.
                obj = stmt.target.target
                if not (
                    isinstance(obj, IRConst)
                    or (isinstance(obj, IRLocal) and obj != temp and not self._is_address_taken(obj))
                ):
                    return False
                return isinstance(stmt.expr, IRExpression) and self._movable_single_occurrence(
                    stmt.expr, temp, moved_ops
                )
            if isinstance(stmt.target, IRArrayAccess):
                return self._movable_into_array_index(stmt, temp, moved_ops)
            if not isinstance(stmt.target, IRLocal) or stmt.target == temp:
                return False
            return isinstance(stmt.expr, IRExpression) and self._movable_single_occurrence(
                stmt.expr, temp, moved_ops
            )
        if isinstance(stmt, (IRConditional, IRWhileLoop)):
            return self._movable_single_occurrence(stmt.condition, temp, moved_ops)
        if isinstance(stmt, IRSwitch):
            return self._movable_single_occurrence(stmt.value, temp, moved_ops)
        if isinstance(stmt, (IRReturn, IRThrow)):
            return self._movable_single_occurrence(stmt.value, temp, moved_ops)
        if isinstance(stmt, IRTrace):
            return self._movable_into_trace(stmt, temp, moved_ops)
        if isinstance(stmt, IRExpression):
            return self._movable_single_occurrence(stmt, temp, moved_ops)
        return False

    def _movable_into_array_index(self, stmt: IRAssign, temp: IRLocal, moved_ops: FrozenSet[int]) -> bool:
        """`arr[temp] = v` with `arr` a local: a store evaluates and null-checks its array, then the
        index, then the value. Moving `temp`'s definition into the index is exact when `arr` was
        checked before every opcode of the definition (`arr[side(i)] = side(v)`)."""
        target = stmt.target
        if not (isinstance(target, IRArrayAccess) and isinstance(stmt.expr, IRExpression)):
            return False
        array = target.array
        if not isinstance(array, IRLocal) or array == temp or self._is_address_taken(array):
            return False
        if self._count_expr_occurrences(stmt.expr, temp) != 0 or self._expr_contains_local(array, temp):
            return False
        if not self._movable_single_occurrence(target.index, temp, moved_ops):
            return False
        return array.reg_idx is not None and self._null_checked_before(array.reg_idx, moved_ops)

    def _null_checked_before(self, reg: int, moved_ops: FrozenSet[int]) -> bool:
        """True if a `NullCheck` of register `reg` precedes every opcode in `moved_ops`, with straight-line
        code from the check to the first of them."""
        if not moved_ops:
            return False
        ops = self.func.ops
        first = min(moved_ops)
        if first > len(ops):
            return False
        for idx in range(first - 1, -1, -1):
            op = ops[idx]
            if op.op == "NullCheck" and op.df["reg"].value == reg:
                return True
            # A jump or its target ends the straight line; a write to the register
            # makes an earlier check apply to another value.
            if op.op == "Label" or "offset" in op.df or op.op in ("Switch", "Trap"):
                return False
            if "dst" in op.df and op.df["dst"].value == reg:
                return False
        return False

    def _movable_into_trace(self, stmt: IRTrace, temp: IRLocal, moved_ops: FrozenSet[int]) -> bool:
        """`trace(msg, extras...)` evaluates its arguments left to right after `haxe.Log.trace` was
        null-checked. Moving `temp`'s definition into the first argument that reads it is exact when
        the check preceded every opcode of the definition."""
        closure = next(
            (
                self.func.ops[idx].df["fun"].value
                for idx in sorted(stmt.src_op_idxs, reverse=True)
                if idx < len(self.func.ops) and self.func.ops[idx].op == "CallClosure"
            ),
            None,
        )
        if closure is None or not self._null_checked_before(closure, moved_ops):
            return False
        args = [stmt.msg, *stmt.extra_args]
        if sum(self._count_expr_occurrences(arg, temp) for arg in args) != 1:
            return False
        for arg in args:
            if self._expr_contains_local(arg, temp):
                return self._first_evaluated_occurrence(arg, temp, moved_ops)
            if _has_observable_effects(arg) or self._reads_address_taken(arg):
                return False
        return False

    def _provably_loop_fresh(
        self,
        block: IRBlock,
        def_index: int,
        temp: IRLocal,
        continuation: Optional[_Continuation] = None,
    ) -> bool:
        """True if dropping `temp`'s definition at `block.statements[def_index]`
        is safe even though `block` is (or is nested in) a loop body.

        `_ScopedLocalLifetime.dead_after` fails closed for anything inside a
        loop, since in general a register can carry a value across
        iterations. This establishes a narrower, sufficient condition instead:
        nothing earlier in `block` reads `temp` (so this define is always the
        first thing that happens to it whenever the loop body runs - no
        stale cross-iteration value can leak in), and its very next statement
        is the last one in `block` (so nothing later in the same iteration
        reads it either, beyond the substitution already being performed
        there).
        """
        statements = block.statements
        lifetime = _ScopedLocalLifetime(self.func.block)
        if def_index + 2 == len(statements):
            if any(lifetime.reads(stmt, temp) for stmt in statements[:def_index]):
                return False
            # `block` need not be the loop body itself: an arm of a conditional ends here too, and
            # what follows the conditional may still read the temp.
            return continuation is None or lifetime.dead_in(
                _Continuation.after(statements, def_index + 2, continuation), temp
            )
        # The use may also be followed by more statements, as long as no read of `temp` survives
        # anywhere (none in the rest of the block, none elsewhere in the function). A copy of another
        # local (`t = i; i++; use(t)`) is left alone: inlining it turns the use into `i - 1`, which
        # later loop recovery (a counted `for`) does not expect.
        define = statements[def_index]
        if not isinstance(define, IRAssign):
            return False
        if isinstance(define.expr, IRLocal):
            return False
        # Keep the first size measurement at the original proof site: this pass shrinks
        # the tree. Once over the limit, don't scan the suffix for every other candidate.
        if self._cached_function_size > _WHOLE_FUNCTION_SCAN_LIMIT:
            return False
        # A value computed from a local this block also writes (a loop counter and its increment) is
        # a snapshot: moving it past the write needs the compensation that counted-loop recovery
        # does not expect. A plain write before the definition (`s = f(); t = s.g()`) is harmless: the
        # value was read after it. A block that updates a counter (`i = i + 1`) keeps the strict rule:
        # its temps are the snapshots counted-loop recovery works from.
        read_names = self._collect_free_locals(define.expr)
        counts = any(
            isinstance(stmt, IRAssign)
            and isinstance(stmt.target, IRLocal)
            and isinstance(stmt.expr, IRArithmetic)
            and stmt.expr.left == stmt.target
            and isinstance(stmt.expr.right, IRConst)
            for stmt in statements
        )
        for position, stmt in enumerate(statements):
            if (
                isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and stmt.target.name in read_names
                and (position > def_index or counts)
            ):
                return False
        if not lifetime.dead_in(_Continuation.after(statements, def_index + 2), temp):
            return False
        return self._function_size() <= _WHOLE_FUNCTION_SCAN_LIMIT and not lifetime.reads(
            self.func.block, temp
        )

    def _function_size(self) -> int:
        size = self._cached_function_size
        if not size:
            stack: List[IRStatement] = [self.func.block]
            while stack:
                node = stack.pop()
                size += 1
                if size > _WHOLE_FUNCTION_SCAN_LIMIT:
                    break
                stack.extend(node.statements if isinstance(node, IRBlock) else node.get_children())
            self._cached_function_size = size
        return size

    def optimize(self) -> None:
        self._census = None
        self._cached_function_size = 0
        super().optimize()

    def visit_block(self, block: IRBlock) -> None:
        if self.aggressive:
            self._visit_block_aggressive(block)
        else:
            self._visit_block_conservative(block)

    def _stmt_contains_local(self, stmt: IRStatement, local: IRLocal) -> bool:
        """Return True if `stmt` (recursively into child blocks/expressions) reads `local`."""
        if isinstance(stmt, IRAssign):
            if isinstance(stmt.target, IRExpression) and self._expr_contains_local(stmt.target, local):
                return True
            if isinstance(stmt.expr, IRExpression) and self._expr_contains_local(stmt.expr, local):
                return True
        elif isinstance(stmt, IRExpression):
            if self._expr_contains_local(stmt, local):
                return True
        elif isinstance(stmt, IRReturn):
            if stmt.value is not None and self._expr_contains_local(stmt.value, local):
                return True
        elif isinstance(stmt, IRConditional):
            if self._expr_contains_local(stmt.condition, local):
                return True
        elif isinstance(stmt, IRWhileLoop):
            if self._expr_contains_local(stmt.condition, local):
                return True
        elif isinstance(stmt, IRSwitch):
            if self._expr_contains_local(stmt.value, local):
                return True

        for child in stmt.get_children():
            if child is not stmt and self._stmt_contains_local(child, local):
                return True
        return False

    def _is_loop_body_block(self, parent: IRStatement, child: IRStatement) -> bool:
        """Return True if `child` is the body block of a loop statement."""
        return (
            isinstance(parent, (IRWhileLoop, IRPrimitiveLoop, IRForEachLoop, IRIntRangeLoop))
            and getattr(parent, "body", None) is child
        )

    def _is_hazard_block(self, parent: IRStatement, child: IRStatement) -> bool:
        """True if `child` is a loop body or a try/catch arm.

        Matches `_ScopedLocalLifetime.dead_after`'s hazard classification:
        control may not reach the next statement in program order (a loop
        repeats; a try body/handler can be entered or exited mid-statement).
        """
        if self._is_loop_body_block(parent, child):
            return True
        if isinstance(parent, IRTryCatch):
            if child is parent.try_block or child is parent.catch_block:
                return True
            if any(child is catch_body for _, catch_body in parent.extra_catches):
                return True
        return False

    def _flatten_stmts(self, stmts: Iterable[IRStatement]) -> List[IRStatement]:
        """Document-order flattening of a statement list and their nested blocks."""
        out: List[IRStatement] = []
        for s in stmts:
            out.append(s)
            for child in s.get_children():
                if isinstance(child, IRBlock):
                    out.extend(self._flatten_stmts(child.statements))
        return out

    def _local_read_in_continuation(self, continuation: Iterable[IRStatement], local: IRLocal) -> bool:
        """Whether `local` is read anywhere in `continuation` (what executes after
        the current block, e.g. code following the enclosing if/loop). Unlike a
        whole-function scan, this only looks at statements actually reachable after
        the current point — it deliberately excludes sibling branches (e.g. the
        `else` of the `if` we're inside), which are mutually exclusive with us and
        would otherwise cause false "still read" positives for register reuse
        across branches.
        """
        return any(self._stmt_contains_local(s, local) for s in self._flatten_stmts(continuation))

    def _is_pure_copy_kill(self, stmt: IRStatement, temp: IRLocal) -> bool:
        """Whether `stmt` is a bare `temp = temp` — a copy that only reads
        `temp` and nothing else. When `stmt` is the next statement after
        `temp = expr`, folding turns it into `temp = expr`, evaluating `expr`
        exactly once at the same point. This is the self-referential kill that
        otherwise blocks inlining (the next statement both reads and redefines
        the temp)."""
        return (
            isinstance(stmt, IRAssign)
            and isinstance(stmt.target, IRLocal)
            and (stmt.target == temp or stmt.target.same_register(temp))
            and isinstance(stmt.expr, IRLocal)
            and (stmt.expr == temp or stmt.expr.same_register(temp))
        )

    def _forward_inline_single_use(
        self,
        block: IRBlock,
        i: int,
        new_statements: List[IRStatement],
        continuation: Optional[_Continuation],
        hazardous: bool = False,
    ) -> bool:
        """Move a single-use, pure temp assignment forward to its sole later use
        in the same block, dropping the assignment. Returns True when folded.

        Unlike the adjacent-statement path, this handles a temp whose use is
        separated from its definition by other straight-line statements (e.g.
        the paired conversions HL emits for `a / b` on Ints: `t1 = (Float)a;
        t2 = (Float)b; res = t1 / t2;`). It is still a move — the expression
        evaluates exactly once, at the use site — so `expr` must be pure
        (reordering it across an intervening side effect would be observable),
        and nothing between may reassign the temp or any local it reads."""
        statements = block.statements
        current_stmt = statements[i]
        assert isinstance(current_stmt, IRAssign) and isinstance(current_stmt.target, IRLocal)
        temp = current_stmt.target
        expr = current_stmt.expr
        assert isinstance(expr, IRExpression)

        # The expression must be pure: we move it across intervening statements,
        # so it cannot itself have observable effects (calls, allocation,
        # throwing reads). Numeric casts/consts/locals/arithmetic qualify.
        # With debug info (the late, `move_into_reads` passes) a value built from memory reads
        # may also move, but only across plain local assignments of effect-free values: nothing
        # then writes memory or calls out between the definition and the use.
        reads_memory = False
        if _has_observable_effects(expr) and not _is_pure_numeric_cast_tree(expr):
            if not (
                self.final
                and self.func.func.has_debug
                and self._is_effect_free(expr)
                and not self._reads_address_taken(expr)
            ):
                return False
            reads_memory = True
        elif self._is_throw_capable_read(expr):
            return False
        # No self-reference.
        if _ScopedLocalLifetime(self.func.block).reads(expr, temp):
            return False

        free_vars = self._collect_free_locals(expr)
        free_vars.discard(temp.name)

        # Scan forward for the sole use, requiring every intervening statement
        # to be a straight-line, side-effect-free one that touches neither the
        # temp nor the locals the expression reads.
        # Scan forward for the sole use. We only need the window up to and
        # including that use to be clean straight-line code (the expression
        # never evaluates past it); what follows is irrelevant to this move.
        use_idx: Optional[int] = None
        temp_keys = {temp.name, f"reg:{temp.reg_idx}"}
        for j in range(i + 1, len(statements)):
            s = statements[j]
            # Stop (fail) at anything that isn't a plain side-effect-free
            # assignment or pure expression statement: control flow, calls,
            # returns, etc. all reorder or guard evaluation.
            if reads_memory:
                if not self._stmt_contains_local(s, temp):
                    if not (
                        isinstance(s, IRAssign)
                        and isinstance(s.target, IRLocal)
                        and not self._is_address_taken(s.target)
                        and self._is_effect_free(s.expr if isinstance(s.expr, IRExpression) else None)
                        and isinstance(s.expr, IRExpression)
                        and not self._reads_address_taken(s.expr)
                    ):
                        return False
            elif not (
                isinstance(s, IRAssign) and isinstance(s.target, (IRLocal, IRField, IRArrayAccess))
            ) and not (isinstance(s, IRExpression) and not _has_observable_effects(s)):
                return False
            # A write to the temp itself ends its lifetime: a read is the use
            # we're looking for; a blind overwrite means the value was never
            # consumed.
            if self._stmt_reassigns_any(s, temp_keys):
                if self._stmt_contains_local(s, temp):
                    if use_idx is not None:
                        return False  # second use — not single-use
                    use_idx = j
                    break  # found the use; past statements never execute before it
                else:
                    return False  # killed without being read
                continue
            # Intervening writes to a free variable of the inlined expression
            # would change what it reads at the use site.
            if free_vars and self._stmt_reassigns_any(s, free_vars):
                return False
            if self._stmt_contains_local(s, temp):
                if use_idx is not None:
                    return False  # second use — not single-use
                use_idx = j
                break  # found the use; past statements never execute before it
        if use_idx is None:
            return False
        use_stmt = statements[use_idx]
        # Exactly one read at the use site.
        if self._count_local_reads(use_stmt, temp) != 1:
            return False
        if reads_memory and (
            self._is_returned_join(use_stmt, temp, expr) or not self._pure_move_ok(use_stmt, temp, expr)
        ):
            return False
        # The use may write the temp itself only when the read is its own RHS —
        # `temp = f(temp)` becomes `temp = f(expr)`, still evaluating `expr`
        # exactly once before the store. Any other redefinition means the read
        # is not the temp's value use.
        if self._is_local_redefined(temp, [use_stmt]) and not (
            isinstance(use_stmt, IRAssign)
            and isinstance(use_stmt.target, IRLocal)
            and (use_stmt.target == temp or use_stmt.target.same_register(temp))
            and isinstance(use_stmt.expr, IRExpression)
            and self._expr_contains_local(use_stmt.expr, temp)
        ):
            return False
        # A pure expression can move into a conditional's condition (evaluated
        # unconditionally), but not into a branch/loop body or switch case.
        if self._use_is_speculative(use_stmt) and not (
            isinstance(use_stmt, IRConditional) and self._expr_contains_local(use_stmt.condition, temp)
        ):
            return False
        # No reuse of the register after the use. Uses the already-known
        # continuation instead of `dead_after`'s expensive root-to-block
        # search (see `_visit_block_conservative`).
        if hazardous:
            # A loop body or try arm may carry the value to another reader: the move is exact only
            # when the read being replaced is the only one in the whole function.
            if not (
                self.final
                and self.func.func.has_debug
                and (self._read_only_by(use_stmt, temp) or self._read_only_in(use_stmt, temp))
            ):
                return False
        elif not _ScopedLocalLifetime(self.func.block).dead_in(
            _Continuation.after(statements, use_idx + 1, continuation), temp
        ):
            return False

        substituted = self._substitute_in_statement(use_stmt, temp, expr)
        if not substituted:
            return False
        use_stmt.adopt(current_stmt)
        dbg_print(f"Forward-inlining single-use temp '{temp.name}' to its use site.")
        # The caller drops the definition; every statement between it and the use stays.
        return True

    def _is_throw_capable_read(self, expr: IRExpression) -> bool:
        """Whether `expr` is (or contains) a read that may throw — a field or
        array access. Such a read must never migrate into a context that runs
        on fewer executions than the statement it came from (e.g. only one
        branch of a conditional), since the throw is observable behavior."""
        if isinstance(expr, IRField) and isinstance(expr.target, IRConst):
            # `Class.field`: a static read off the class global cannot be null or throw.
            return expr.target.const_type != IRConst.ConstType.GLOBAL_OBJ
        if isinstance(expr, (IRField, IRArrayAccess)):
            return True
        if isinstance(expr, (IRCast, IRNeg, IRNot, IRTypeOf, IRTypeKind)):
            return self._is_throw_capable_read(expr.expr)
        if isinstance(expr, IRStringConvert):
            return self._is_throw_capable_read(expr.value)
        return False

    def _reads_in_body(self, stmt: IRStatement, local: IRLocal) -> bool:
        """Whether a control-flow `stmt` reads `local` inside a branch, case or
        loop body, rather than in the subject it evaluates up front."""
        if not self._use_is_speculative(stmt):
            return False
        subjects: List[Optional[IRExpression]] = []
        if isinstance(stmt, (IRConditional, IRWhileLoop)):
            subjects = [stmt.condition]
        elif isinstance(stmt, IRSwitch):
            subjects = [stmt.value]
        elif isinstance(stmt, IRForEachLoop):
            subjects = [stmt.array]
        elif isinstance(stmt, IRIntRangeLoop):
            subjects = [stmt.start, stmt.end]
        in_subjects = sum(self._count_local_reads(e, local) for e in subjects if e is not None)
        return self._count_local_reads(stmt, local) > in_subjects

    def _use_is_speculative(self, stmt: IRStatement) -> bool:
        """Whether substituting into `stmt` could evaluate the expression on
        paths where it previously did not run: the branches of a conditional,
        a loop body/condition, or a switch case."""
        return isinstance(
            stmt, (IRConditional, IRWhileLoop, IRPrimitiveLoop, IRForEachLoop, IRIntRangeLoop, IRSwitch)
        )

    @staticmethod
    def _resume_after_drop(statements: List[IRStatement], new_statements: List[IRStatement], i: int) -> int:
        """`statements[i]` was folded into `statements[i + 1]`, which is examined next.

        The statement emitted before it is examined again first: the fold can make it
        adjacent to its own use (`b = f(a); c = g(t); d = h(b, c)` once `t` is folded
        leaves `b` right before `d`), which a single forward scan would otherwise miss
        until a later pass.
        """
        if new_statements:
            statements[i] = new_statements.pop()
            return i
        return i + 1

    def _visit_block_conservative(
        self,
        block: IRBlock,
        inside_loop_body: bool = False,
        continuation: Optional[_Continuation] = None,
        hazardous: bool = False,
    ) -> None:
        """Only inlines an assignment if it is used in the very next statement.

        Inside a loop body we still perform the inline substitution, but we keep
        the original assignment. Removing it would destroy the loop-carried value
        that is live after the loop (e.g. String.indexOf's search result).
        """
        if continuation is None:
            continuation = _Continuation()
        if not block.statements:
            return

        new_statements: List[IRStatement] = []
        i = 0
        statements = block.statements
        while i < len(statements):
            current_stmt = statements[i]
            inlined = False

            if isinstance(current_stmt, IRAssign) and isinstance(current_stmt.target, IRLocal):
                temp_local = current_stmt.target
                if i + 1 < len(statements) and _guard_input(current_stmt, (statements[i + 1],)):
                    new_statements.append(current_stmt)
                    i += 1
                    continue
                if self._is_address_taken(temp_local) or self._reads_address_taken(current_stmt.expr):
                    new_statements.append(current_stmt)
                    i += 1
                    continue

                # A debug-named register can still be reused by the compiler for an
                # unrelated, short-lived value (e.g. a string literal fed straight
                # into the next call) after the named variable's real last read has
                # already happened. Allow folding that case too, but only when the
                # value is consumed by the very next statement, nothing else in this
                # block follows, we're not inside a loop body (which needs the
                # variable to stay live past the loop), and the whole rest of the
                # function never reads it again — i.e. it's truly dead, not just
                # locally dead within this block. Excluding a bare-IRLocal RHS keeps
                # `s = var1; return s.bytes;` copy-propagation renames intact: that
                # pattern intentionally gives a synthetic temp a readable name, and
                # folding it back would just undo the rename.
                _reuse_expr = current_stmt.expr
                while isinstance(_reuse_expr, IRCast):
                    _reuse_expr = _reuse_expr.expr
                user_local_reuse = (
                    self._is_user_local(temp_local)
                    and not isinstance(_reuse_expr, IRLocal)
                    and not self._has_nontrivial_computation(_reuse_expr)
                    and not inside_loop_body
                    and i + 2 == len(statements)
                )

                if not self._is_user_local(temp_local) or (
                    user_local_reuse
                    and i + 1 < len(statements)
                    and not getattr(statements[i + 1], "_no_user_inline", False)
                ):
                    expr_to_inline = current_stmt.expr
                    # With debug info every user variable is named, so an anonymous temp holding
                    # an effect-free value is compiler scaffolding: fold it into the single
                    # unconditional read in the next statement (`_pure_move_ok`).
                    pure_move = (
                        self.final
                        and self.func.func.has_debug
                        and isinstance(expr_to_inline, IRExpression)
                        and i + 1 < len(statements)
                        and self._pure_move_ok(statements[i + 1], temp_local, expr_to_inline)
                    )
                    loop_fresh = False
                    if not pure_move and not self.is_safe_to_inline_conservatively(expr_to_inline):
                        # Anything `is_safe_to_inline_conservatively` didn't already
                        # clear (a call/allocation, or a read `_has_observable_effects`
                        # flags defensively, e.g. a static field's GLOBAL_OBJ class
                        # reference) can still be moved — not duplicated — into an
                        # adjacent single use: `_call_move_ok`/`_movable_read_position_ok`
                        # independently prove `temp` occurs there exactly once, at the
                        # position that use's own evaluation order reaches first, so
                        # relocating it changes neither when nor how many times it runs.
                        # Only when the assignment gets dropped entirely (never inside a
                        # loop body unless `_provably_loop_fresh` proves the value can't
                        # leak across iterations, where it is otherwise kept and a call
                        # would run twice).
                        if not (
                            isinstance(expr_to_inline, IRExpression)
                            and i + 1 < len(statements)
                            and (
                                self._call_move_ok(statements[i + 1], temp_local)
                                or (
                                    self.move_into_reads
                                    and self._movable_read_position_ok(
                                        statements[i + 1], temp_local, frozenset(current_stmt.src_op_idxs)
                                    )
                                )
                            )
                            and (
                                not inside_loop_body
                                or self._provably_loop_fresh(block, i, temp_local, continuation)
                            )
                        ):
                            new_statements.append(current_stmt)
                            i += 1
                            continue
                        loop_fresh = inside_loop_body
                    if self._is_preheader_copy(current_stmt) or (
                        isinstance(expr_to_inline, IRExpression)
                        and i + 1 < len(statements)
                        and self._is_returned_join(statements[i + 1], temp_local, expr_to_inline)
                    ):
                        new_statements.append(current_stmt)
                        i += 1
                        continue
                    if isinstance(expr_to_inline, IRExpression) and _ScopedLocalLifetime(
                        self.func.block
                    ).reads(expr_to_inline, temp_local):
                        new_statements.append(current_stmt)
                        i += 1
                        continue
                    if i + 1 < len(statements) and not (
                        # A read that can throw must not migrate into a context
                        # that executes on fewer paths than it did before (one
                        # branch of a conditional, a loop body, a switch case).
                        not pure_move
                        and self._is_throw_capable_read(expr_to_inline)
                        and self._use_is_speculative(statements[i + 1])
                    ):
                        next_stmt = statements[i + 1]
                        # A preceding argument or store destination can mutate the
                        # array just as an arithmetic operand can. Move the read
                        # only to a single, unconditional use before such effects, or
                        # after a receiver the original had already checked.
                        if (
                            isinstance(expr_to_inline, IRArrayAccess)
                            and not pure_move
                            and not self._pure_move_ok(next_stmt, temp_local, expr_to_inline)
                            and not self._movable_read_position_ok(
                                next_stmt, temp_local, frozenset(current_stmt.src_op_idxs)
                            )
                        ):
                            new_statements.append(current_stmt)
                            i += 1
                            continue
                        if _guarded_literal(expr_to_inline, temp_local, next_stmt):
                            new_statements.append(current_stmt)
                            i += 1
                            continue
                        # A bare `temp = temp` next statement is the
                        # self-referential kill the compiler emits when a value
                        # is recomputed in place. Folding `temp = expr` into it
                        # yields `temp = expr` — `expr` still evaluates exactly
                        # once, at the same point.
                        pure_copy_kill = self._is_pure_copy_kill(next_stmt, temp_local)
                        # `t = e; v = t - x` with `v` on t's register (HL computes into the
                        # left operand's register, `var v = e - x`): the read comes first,
                        # and the store ends the temp's value.
                        rebinds = (
                            isinstance(next_stmt, IRAssign)
                            and isinstance(next_stmt.target, IRLocal)
                            and _ScopedLocalLifetime.kills(next_stmt.target, temp_local)
                        )
                        # A store to a field the expression reads is still exact when the
                        # temp is the first thing its right-hand side evaluates (`t = o.f;
                        # o.f = t op r` is `o.f op= r`): the read happens before `r` and the store.
                        free_locals = self._collect_free_locals(expr_to_inline)
                        if (
                            isinstance(next_stmt, IRAssign)
                            and isinstance(next_stmt.target, IRField)
                            and (
                                next_stmt.expr == temp_local
                                or (
                                    isinstance(next_stmt.expr, IRArithmetic)
                                    and next_stmt.expr.left == temp_local
                                )
                            )
                        ):
                            free_locals.discard(f"field:{next_stmt.target.field_name}")
                        # `t = f(x); x = t` is `x = f(x)`: the whole expression is read before the store.
                        if (
                            isinstance(next_stmt, IRAssign)
                            and isinstance(next_stmt.target, IRLocal)
                            and next_stmt.expr == temp_local
                            and next_stmt.target != temp_local
                        ):
                            free_locals.discard(next_stmt.target.name)
                            free_locals.discard(f"reg:{next_stmt.target.reg_idx}")
                        nontrivial = self._has_nontrivial_computation(expr_to_inline)
                        if (
                            self._stmt_contains_local(next_stmt, temp_local)
                            and not self._repeated_guard(expr_to_inline, temp_local, (next_stmt,))
                            # A loop condition re-runs every iteration; real work (a call, arithmetic)
                            # hoisted into it would run once per iteration instead of once.
                            and not (nontrivial and isinstance(next_stmt, (IRWhileLoop, IRPrimitiveLoop)))
                            and not (
                                (nontrivial or isinstance(expr_to_inline, IRField))
                                and self._count_local_reads(next_stmt, temp_local) > 1
                            )
                            and (
                                pure_copy_kill
                                or rebinds
                                or not self._is_local_redefined(temp_local, [next_stmt])
                            )
                            and not self._stmt_reassigns_any(next_stmt, free_locals)
                        ):
                            # Reuse a successful proof only until substitution changes the tree.
                            # A rebind kills the value, but can't justify repeating real work.
                            if inside_loop_body and not loop_fresh and (nontrivial or not rebinds):
                                loop_fresh = self._provably_loop_fresh(block, i, temp_local, continuation)
                            later_uses = inside_loop_body and nontrivial and not loop_fresh
                            if not later_uses and not loop_fresh and not rebinds:
                                later_uses = (
                                    hazardous and not self._read_only_by(next_stmt, temp_local)
                                ) or not (
                                    self._read_only_in(next_stmt, temp_local)
                                    or _ScopedLocalLifetime(self.func.block).dead_in(
                                        _Continuation.after(block.statements, i + 2, continuation),
                                        temp_local,
                                    )
                                )
                            if not later_uses:
                                if pure_copy_kill:
                                    # Replace the whole `temp = temp` with `temp = expr`.
                                    # pure_copy_kill guarantees next_stmt is an IRAssign.
                                    assert isinstance(next_stmt, IRAssign)
                                    next_stmt.expr = expr_to_inline
                                    next_stmt.adopt(current_stmt)
                                    self._census_moved(temp_local, expr_to_inline, 1)
                                    i = self._census_resume(statements, new_statements, i)
                                    inlined = True
                                else:
                                    reads_before = (
                                        self._count_local_reads(next_stmt, temp_local)
                                        if self._census is not None
                                        else 0
                                    )
                                    # Nothing else reads the temp, so inside a loop no later iteration
                                    # can need the definition kept either.
                                    sole_reader = (
                                        self.final
                                        and self.func.func.has_debug
                                        and self._read_only_by(next_stmt, temp_local)
                                    )
                                    substituted = self._substitute_in_statement(
                                        next_stmt, temp_local, expr_to_inline
                                    )
                                    if substituted:
                                        if self._census is not None:
                                            self._census_moved(
                                                temp_local,
                                                expr_to_inline,
                                                reads_before - self._count_local_reads(next_stmt, temp_local),
                                            )
                                        dbg_print(
                                            f"Conservatively inlining assignment for temporary '{temp_local.name}'."
                                        )
                                        if (
                                            inside_loop_body
                                            and not sole_reader
                                            and not self._provably_loop_fresh(
                                                block, i, temp_local, continuation
                                            )
                                        ):
                                            new_statements.append(current_stmt)
                                            new_statements.append(next_stmt)
                                            i += 2
                                        else:
                                            next_stmt.adopt(current_stmt)  # current_stmt is dropped
                                            # If this inline merged a user variable into a conditional,
                                            # the resulting statement is a synthetic merge — don't let it
                                            # become a target for further user-var inlining.
                                            if self._is_user_local(temp_local):
                                                next_stmt._no_user_inline = True
                                            i = self._census_resume(statements, new_statements, i)
                                        inlined = True

            # Not consumed by the immediately-following statement: try to move a
            # single-use, pure expression forward to its *sole* later use in this
            # block. This is still a move, not a duplication — the expression
            # evaluates exactly once, just at the use site. Only straight-line,
            # side-effect-free statements may intervene (so evaluation order is
            # preserved), and a potentially-throwing read may not move into a
            # speculatively-executed context.
            if (
                not inlined
                and (not inside_loop_body or (self.final and self.func.func.has_debug))
                and isinstance(current_stmt, IRAssign)
                and isinstance(current_stmt.target, IRLocal)
                and not self._is_user_local(current_stmt.target)
                and isinstance(current_stmt.expr, IRExpression)
            ):
                inlined = self._forward_inline_single_use(block, i, new_statements, continuation, hazardous)
                if inlined:
                    self._census_forwarded(statements, i, new_statements)
                    if new_statements:
                        statements[i] = new_statements.pop()
                    else:
                        del statements[i]

            if not inlined:
                new_statements.append(current_stmt)
                i += 1

        self._census_rebuilt(statements, new_statements)
        block.statements = new_statements

        for idx, stmt in enumerate(block.statements):
            child_continuation = _Continuation.after(block.statements, idx + 1, continuation)
            for child in stmt.get_children():
                if isinstance(child, IRBlock):
                    # This recursion already fully processes `child` with the
                    # correct continuation/hazard state. The framework's own
                    # generic traversal (`TraversingIROptimizer.visit`) would
                    # otherwise reach the same block again afterward and call
                    # `visit_block` on it with none of that context - marking
                    # it visited here makes that walk skip it, the same way it
                    # already skips any other already-visited node.
                    self._visited_ids.add(id(child))
                    self._visit_block_conservative(
                        child,
                        inside_loop_body=inside_loop_body or self._is_loop_body_block(stmt, child),
                        continuation=child_continuation,
                        hazardous=hazardous or self._is_hazard_block(stmt, child),
                    )

    @staticmethod
    def _isolated_switch_read(block: IRBlock, i: int, switch: IRSwitch, local: IRLocal) -> bool:
        """Prove a later reference cannot observe the switch temporary.

        Require a fresh register at function level and a straight-line overwrite
        before any further read, counting references even through renamed webs.
        """
        index = IRMentionIndex(block)
        span = index.span(block)
        if index.unreliable or span is None or switch.enum_patterns:
            return False
        aliases = _ScopedLocalLifetime.kills
        if index.first_read(local, 0, span[2][i + 1], aliases) is not None:
            return False

        def safe(statements: Iterable[IRStatement]) -> bool:
            for stmt in statements:
                if index.may_read(stmt, local, aliases):
                    return False
                if (
                    isinstance(stmt, IRAssign)
                    and isinstance(stmt.target, IRLocal)
                    and aliases(stmt.target, local)
                ):
                    break
            return True

        return (
            (switch.default is None or safe(switch.default.statements))
            and all(safe(arm.statements) for arm in switch.cases.values())
            and safe(itertools.islice(block.statements, i + 2, None))
        )

    def _visit_block_aggressive(
        self,
        block: IRBlock,
        inside_loop_body: bool = False,
        continuation: Optional[_Continuation] = None,
        hazardous: bool = False,
    ) -> None:
        """Inlines safe expressions everywhere they are used, until no more changes can be made.

        As in conservative mode, assignments inside a loop body are preserved so
        loop-carried values remain live after the loop.
        """
        if continuation is None:
            continuation = _Continuation()
        made_change_in_pass = True
        while made_change_in_pass:
            made_change_in_pass = False
            statements_to_remove: List[IRStatement] = []

            for i, stmt in enumerate(block.statements):
                if not (isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal)):
                    continue

                temp_local = stmt.target

                if self._is_user_local(temp_local):
                    continue
                if self._is_address_taken(temp_local):
                    if (
                        block is self.func.block
                        and isinstance(stmt.expr, IRField)
                        and isinstance(stmt.expr.target, IRLocal)
                        and i + 1 < len(block.statements)
                        and isinstance(switch := block.statements[i + 1], IRSwitch)
                        and switch.value == temp_local
                        and self._isolated_switch_read(block, i, switch, temp_local)
                    ):
                        switch.adopt(stmt)
                        switch.value = stmt.expr
                        statements_to_remove.append(stmt)
                        made_change_in_pass = True
                    continue
                if self._is_preheader_copy(stmt):
                    continue

                expr_to_inline = stmt.expr
                if self._reads_address_taken(expr_to_inline):
                    continue

                if not isinstance(expr_to_inline, IRExpression) or not self.is_safe_to_inline_aggressively(
                    expr_to_inline
                ):
                    continue
                if _ScopedLocalLifetime(self.func.block).reads(expr_to_inline, temp_local):
                    continue

                remaining_statements = block.statements[i + 1 :]
                # A top-level write to the register ends this value whichever web it
                # starts; its right-hand side still reads the old value.
                for j, s in enumerate(remaining_statements):
                    if (
                        isinstance(s, IRAssign)
                        and isinstance(s.target, IRLocal)
                        and _ScopedLocalLifetime.kills(s.target, temp_local)
                    ):
                        remaining_statements = remaining_statements[: j + 1]
                        break
                must_keep_assign = False
                boundary_stmt: Optional[IRStatement] = None
                if self.past_kills:
                    # A top-level reassign is a guaranteed kill: substitute up to and
                    # including it (its RHS still reads the old value). A nested
                    # redefinition only kills on some paths, so stop before it and
                    # keep the assignment.
                    for j, s in enumerate(remaining_statements):
                        if self._is_local_redefined(temp_local, [s]):
                            is_top_level_kill = (
                                isinstance(s, IRAssign)
                                and isinstance(s.target, IRLocal)
                                and (s.target == temp_local or s.target.same_register(temp_local))
                            )
                            if is_top_level_kill:
                                remaining_statements = remaining_statements[: j + 1]
                            else:
                                remaining_statements = remaining_statements[:j]
                                must_keep_assign = True
                                # A conditional/switch subject is evaluated before any
                                # branch can redefine the temp, so it can still be
                                # substituted into even though the branches can't.
                                if isinstance(s, (IRConditional, IRSwitch)):
                                    boundary_stmt = s
                            break
                elif self._is_local_redefined(temp_local, remaining_statements):
                    continue

                # The inlined expression reads other locals (its free variables).
                # If one of them is reassigned at a later statement, the value of
                # `expr_to_inline` there differs from its value at the definition
                # site, so we must not substitute past that point.
                free_vars = self._collect_free_locals(expr_to_inline)
                free_vars.discard(temp_local.name)

                # Find every remaining statement that reads `temp_local` before it
                # is redefined. If a free variable referenced by expr_to_inline
                # gets reassigned anywhere between the definition and a given
                # use (not just by the use statement itself — an unrelated
                # statement in between counts too), substituting the captured
                # expression there would silently start reading the *new* value
                # of that free variable instead of the one live when temp_local
                # was actually computed. Keep the temp and let copy propagation
                # clean up the simple copy instead.
                use_indices = [
                    j for j, s in enumerate(remaining_statements) if self._stmt_contains_local(s, temp_local)
                ]
                if _guard_input(stmt, (remaining_statements[j] for j in use_indices)):
                    continue
                boundary_subject: Optional[IRExpression] = None
                if boundary_stmt is not None:
                    subject = (
                        boundary_stmt.condition
                        if isinstance(boundary_stmt, IRConditional)
                        else cast(IRSwitch, boundary_stmt).value
                    )
                    if self._expr_contains_local(subject, temp_local) and not (
                        free_vars
                        and any(self._stmt_reassigns_any(s, free_vars) for s in remaining_statements)
                    ):
                        boundary_subject = subject
                if not use_indices and boundary_subject is None:
                    continue
                if any(
                    _guarded_literal(expr_to_inline, temp_local, remaining_statements[j]) for j in use_indices
                ):
                    continue
                # Inlining duplicates expr_to_inline's computation into every use
                # site. For a bare const/local that's free (same op count either
                # way); for anything else (casts, arithmetic, field reads...)
                # duplicating it into 2+ sites re-executes work the original
                # bytecode only did once. Keep the temp (and let a single-use
                # pass, or copy-prop, handle it) once there's more than one use.
                total_uses = sum(
                    self._count_local_reads(remaining_statements[j], temp_local) for j in use_indices
                )
                if boundary_subject is not None:
                    total_uses += self._count_local_reads(boundary_subject, temp_local)
                # Duplicating a shared floating constant emits a second
                # Float load. Keep one definition for repeated reads.
                if (
                    total_uses == 2
                    and isinstance(expr_to_inline, IRConst)
                    and expr_to_inline.const_type == IRConst.ConstType.FLOAT
                ):
                    continue
                if total_uses > 1 and self._repeated_guard(
                    expr_to_inline, temp_local, (remaining_statements[j] for j in use_indices)
                ):
                    continue
                if total_uses > 1 and self._has_nontrivial_computation(expr_to_inline):
                    continue
                # A while-loop condition re-evaluates on every iteration, so even
                # a single logical use there is unsafe to inline when it's real
                # computation (arithmetic/casts): the original only paid that cost
                # once, before the loop, and Haxe's own compiler additionally
                # lowers a non-trivial while-condition through a costlier
                # `while(true){if(!c)break;}` shape instead of a direct compare.
                if self._has_nontrivial_computation(expr_to_inline) and any(
                    isinstance(remaining_statements[j], IRWhileLoop)
                    and self._count_expr_local(
                        cast(IRWhileLoop, remaining_statements[j]).condition, temp_local
                    )
                    > 0
                    for j in use_indices
                ):
                    continue
                # Likewise the original computed the value once, ahead of any
                # branch: moving real computation into a branch or loop body
                # (rather than its condition) relocates it in the bytecode.
                if self._has_nontrivial_computation(expr_to_inline) and any(
                    self._reads_in_body(remaining_statements[j], temp_local) for j in use_indices
                ):
                    continue
                blocked = False
                if free_vars:
                    for ui in use_indices:
                        if any(
                            self._stmt_reassigns_any(remaining_statements[k], free_vars)
                            for k in range(ui + 1)
                        ):
                            blocked = True
                            break
                if blocked:
                    continue

                any_substituted = False
                substituted_into: List[IRStatement] = []
                for subsequent_stmt in remaining_statements:
                    if self._substitute_in_statement(subsequent_stmt, temp_local, expr_to_inline):
                        any_substituted = True
                        substituted_into.append(subsequent_stmt)

                if boundary_subject is not None and boundary_stmt is not None:
                    new_subject, changed = self._substitute_in_expr(
                        boundary_subject, temp_local, expr_to_inline
                    )
                    if changed:
                        if isinstance(boundary_stmt, IRConditional):
                            boundary_stmt.condition = new_subject
                        else:
                            cast(IRSwitch, boundary_stmt).value = new_subject
                        any_substituted = True
                        substituted_into.append(boundary_stmt)

                if not any_substituted:
                    continue

                dbg_print(f"Aggressively inlining safe expression from temporary '{temp_local.name}'.")
                # After substitution, prove this definition's value dead rather
                # than counting reads from every later reuse of its VM register.
                # Uses the already-known continuation instead of `dead_after`'s
                # own expensive root-to-block search (see `_visit_block_conservative`).
                lifetime_dead = not hazardous and _ScopedLocalLifetime(self.func.block).dead_in(
                    _Continuation.after(block.statements, i + 1, continuation), temp_local
                )
                if not inside_loop_body and not must_keep_assign and lifetime_dead:
                    # stmt is dropped below; every site the expression got inlined
                    # into inherits its opcode (setdefault means whichever renders
                    # first in output wins, so adopting onto all of them is safe).
                    for target_stmt in substituted_into:
                        target_stmt.adopt(stmt)
                    statements_to_remove.append(stmt)
                made_change_in_pass = True
                # Keep scanning this pass rather than restarting from the top: later
                # candidates only look forward, and anything this inline unlocked
                # earlier in the block is picked up by the next pass. Restarting after
                # every inline made long straight-line blocks cubic.

            if statements_to_remove:
                removed = {id(s) for s in statements_to_remove}
                block.statements = [s for s in block.statements if id(s) not in removed]

        for idx, stmt in enumerate(block.statements):
            child_continuation = _Continuation.after(block.statements, idx + 1, continuation)
            for child in stmt.get_children():
                if isinstance(child, IRBlock):
                    # See _visit_block_conservative: this recursion already
                    # fully processes `child`, so mark it visited to keep the
                    # framework's generic traversal from redoing it without
                    # this continuation/hazard context.
                    self._visited_ids.add(id(child))
                    self._visit_block_aggressive(
                        child,
                        inside_loop_body=inside_loop_body or self._is_loop_body_block(stmt, child),
                        continuation=child_continuation,
                        hazardous=hazardous or self._is_hazard_block(stmt, child),
                    )


class IRTerminalValueInliner(_ReferenceAwareOptimizer):
    """
    Folds `temp = expr; return temp` / `throw temp` into `return expr` / `throw expr`
    for compiler temporaries. Because the use is adjacent and terminal, the
    expression is moved (not duplicated), so even calls are safe to inline here.
    """

    def __init__(self, function: "IRFunction"):
        super().__init__(function)
        self._user_variable_names: Set[str] = set()
        if self.func.func.has_debug and self.func.func.assigns:
            for name_ref, _, *_ in self.func.func.assigns:
                self._user_variable_names.add(name_ref.resolve(self.func.code))

    def visit_block(self, block: IRBlock) -> None:
        changed = True
        while changed:
            changed = False
            for i in range(len(block.statements) - 1):
                stmt = block.statements[i]
                nxt = block.statements[i + 1]
                if not (isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal)):
                    continue
                if stmt.target.name in self._user_variable_names or self._is_address_taken(stmt.target):
                    continue
                if not isinstance(nxt, (IRReturn, IRThrow)) or nxt.value is None:
                    continue
                if not isinstance(stmt.expr, IRExpression):
                    continue
                # `return c ? a : b` makes Haxe return from each arm; a ternary
                # joined into a temp that is then returned is `var t = c ? a : b;
                # return t` (e.g. an inlined body), whose join block must survive.
                if isinstance(stmt.expr, IRTernary) and isinstance(nxt, IRReturn):
                    continue
                if nxt.value == stmt.target:
                    nxt.value = stmt.expr
                elif not self._subst_leftmost(nxt, stmt.target, stmt.expr):
                    continue
                nxt.adopt(stmt)
                del block.statements[i]
                changed = True
                break

    def _count_reads(self, expr: Optional[IRExpression], local: IRLocal) -> int:
        if expr is None:
            return 0
        if expr == local:
            return 1
        n = 0
        # expression nodes don't expose operands via get_children()
        if isinstance(expr, (IRArithmetic, IRBoolExpr)):
            n += self._count_reads(expr.left, local) + self._count_reads(expr.right, local)
        elif isinstance(expr, IRCall):
            if isinstance(expr.target, IRExpression):
                n += self._count_reads(expr.target, local)
            for arg in expr.args:
                n += self._count_reads(arg, local)
        elif isinstance(expr, IRField):
            n += self._count_reads(expr.target, local)
        elif isinstance(expr, IRCast):
            n += self._count_reads(expr.expr, local)
        elif isinstance(expr, IRArrayAccess):
            n += self._count_reads(expr.array, local) + self._count_reads(expr.index, local)
        else:
            for child in expr.get_children():
                if isinstance(child, IRExpression):
                    n += self._count_reads(child, local)
        return n

    def _subst_leftmost(
        self, stmt: Union[IRReturn, IRThrow], local: IRLocal, replacement: IRExpression
    ) -> bool:
        # Only fold into the leftmost operand of an arithmetic chain: it is
        # evaluated first, so moving a (possibly side-effecting) expression
        # there preserves evaluation order.
        if self._count_reads(stmt.value, local) != 1:
            return False
        # Descend to the first-evaluated leaf: left of arithmetic, or arg 0 of a
        # const-target call (args evaluate left-to-right).
        node: Optional[IRExpression] = stmt.value
        spine: List[IRExpression] = []
        while node != local:
            if isinstance(node, IRArithmetic):
                spine.append(node)
                node = node.left
            elif isinstance(node, IRCall) and node.args and isinstance(node.target, IRConst):
                spine.append(node)
                node = node.args[0]
            else:
                return False

        # Earlier folds can share operands with the assignment being moved.
        # Mutating that operand in place can rewrite replacement into itself
        # (A.left = A), and also changes earlier evaluations of the shared node.
        # Copy just the modified path, preserving code/local identity and all
        # untouched operands rather than deep-copying the function graph.
        result = replacement
        for parent in reversed(spine):
            rewritten = copy.copy(parent)
            if isinstance(rewritten, IRArithmetic):
                rewritten.left = result
            else:
                rewritten = cast(IRCall, rewritten)
                rewritten.args = list(rewritten.args)
                rewritten.args[0] = result
            result = rewritten
        stmt.value = result
        return True


class IRCopyPropOptimizer(_ReferenceAwareOptimizer):
    """
    Propagates copies of user-named locals introduced by switch/conditional branches.

    If every branch of an IRConditional or IRSwitch ends with the same
    `user_local = temp` assignment, then after the construct `temp` is equivalent
    to `user_local`. We can replace subsequent reads of `temp` with `user_local`
    until `temp` is redefined.
    """

    def visit_block(self, block: IRBlock) -> None:
        new_statements: List[IRStatement] = []
        for stmt in block.statements:
            replacement = self._propagate(stmt, block)
            if replacement is not None:
                new_statements.append(replacement)
            else:
                new_statements.append(stmt)
        block.statements = new_statements

    def _propagate(self, stmt: IRStatement, block: IRBlock) -> Optional[IRStatement]:
        # Branch-level copy propagation for switch/conditional merge temps.
        if isinstance(stmt, (IRConditional, IRSwitch)):
            copy = self._common_copy(stmt)
            if copy is not None:
                temp_local, user_local = copy
                if self._is_address_taken(temp_local) or self._is_address_taken(user_local):
                    return None
                if block is not None:
                    idx = block.statements.index(stmt)
                    for later in block.statements[idx + 1 :]:
                        if self._writes_copy_local(later, temp_local, user_local):
                            break
                        self._replace_local_shallow(later, temp_local, user_local)
                return None

            return None

        # Simple sequential copy propagation: after `user = temp`, replace reads
        # of `temp` with `user` until `temp` (or `user`) is redefined.
        #
        # `temp` qualifies if it is a non-user local, or a syntactic `varN`
        # compiler temp. The latter matters when a register is later reused for
        # a user variable (so the reg-based _is_user_local check returns True)
        # but the assignment is still really `user = <synthetic temp>`.
        if (
            isinstance(stmt, IRAssign)
            and isinstance(stmt.target, IRLocal)
            and isinstance(stmt.expr, IRLocal)
            and not self._is_address_taken(stmt.target)
            and not self._is_address_taken(stmt.expr)
            and self._is_user_local(stmt.target)
            and (not self._is_user_local(stmt.expr) or self._is_synthetic_temp(stmt.expr))
        ):
            user_local = stmt.target
            temp_local = stmt.expr
            if block is not None:
                idx = block.statements.index(stmt)
                for later in block.statements[idx + 1 :]:
                    # Stop once either name is reassigned: after that point the
                    # two are no longer guaranteed equal.
                    if self._writes_copy_local(later, temp_local, user_local):
                        break
                    self._replace_local_shallow(later, temp_local, user_local)
        return None

    def _writes_copy_local(self, stmt: IRStatement, temp: IRLocal, user: IRLocal) -> bool:
        """A write on any branch invalidates equality after the merge/backedge."""
        pending = [stmt]
        visited: Set[int] = set()
        while pending:
            node = pending.pop()
            if id(node) in visited:
                continue
            visited.add(id(node))
            if isinstance(node, IRAssign) and isinstance(node.target, IRLocal):
                if any(node.target == local or node.target.same_register(local) for local in (temp, user)):
                    return True
            pending.extend(node.get_children())
        return False

    @staticmethod
    def _is_synthetic_temp(local: IRLocal) -> bool:
        """Return True for compiler-generated `varN` temporaries (no debug name)."""
        return bool(re.fullmatch(r"var\d+", local.name))

    def _common_copy(self, stmt: IRStatement) -> Optional[Tuple[IRLocal, IRLocal]]:
        """Return (temp_local, user_local) if all branches end with user_local = temp_local."""
        branches: List[IRBlock] = []
        if isinstance(stmt, IRConditional):
            if stmt.false_block is None:
                return None
            branches.append(stmt.true_block)
            if stmt.false_block:
                branches.append(stmt.false_block)
        elif isinstance(stmt, IRSwitch):
            if stmt.default is None:
                return None
            branches.extend(stmt.cases.values())
            if stmt.default:
                branches.append(stmt.default)
        else:
            return None

        copy: Optional[Tuple[IRLocal, IRLocal]] = None
        for branch in branches:
            last = self._last_significant_statement(branch)
            if not isinstance(last, IRAssign):
                return None
            if not isinstance(last.target, IRLocal) or not isinstance(last.expr, IRLocal):
                return None
            user, temp = last.target, last.expr
            # The assignment direction must be user_local = temp (temp is the switch value).
            if self._is_user_local(user) and not self._is_user_local(temp):
                current = (temp, user)
            elif self._is_user_local(temp) and not self._is_user_local(user):
                current = (user, temp)
            else:
                return None
            if copy is None:
                copy = current
            elif copy != current:
                return None
        return copy

    def _last_significant_statement(self, block: IRBlock) -> Optional[IRStatement]:
        """Return the last non-IRReturn statement in a block, or None."""
        for s in reversed(block.statements):
            if not isinstance(s, IRReturn):
                return s
        return None

    def _replace_local_shallow(self, stmt: IRStatement, target: IRLocal, replacement: IRLocal) -> bool:
        """Replace reads of target with replacement only at the top level of stmt."""
        if self._is_address_taken(target) or self._is_address_taken(replacement):
            return False
        made_change = False
        if isinstance(stmt, IRAssign):
            if isinstance(stmt.target, IRExpression) and stmt.target != target:
                _, changed = self._replace_local_in_expr(stmt.target, target, replacement)
                made_change = made_change or changed
            if isinstance(stmt.expr, IRExpression):
                stmt.expr, changed = self._replace_local_in_expr(stmt.expr, target, replacement)
                made_change = made_change or changed
        elif isinstance(stmt, IRExpression):
            _, changed = self._replace_local_in_expr(stmt, target, replacement)
            made_change = made_change or changed
        elif isinstance(stmt, IRReturn):
            if stmt.value:
                stmt.value, changed = self._replace_local_in_expr(stmt.value, target, replacement)
                made_change = made_change or changed
        elif isinstance(stmt, IRConditional):
            stmt.condition, changed = self._replace_local_in_expr(stmt.condition, target, replacement)
            made_change = made_change or changed
        elif isinstance(stmt, IRWhileLoop):
            stmt.condition, changed = self._replace_local_in_expr(stmt.condition, target, replacement)
            made_change = made_change or changed
        elif isinstance(stmt, IRSwitch):
            stmt.value, changed = self._replace_local_in_expr(stmt.value, target, replacement)
            made_change = made_change or changed
        return made_change

    def _replace_local_in_statement(self, stmt: IRStatement, target: IRLocal, replacement: IRLocal) -> bool:
        made_change = False
        if isinstance(stmt, IRAssign):
            if isinstance(stmt.target, IRExpression) and stmt.target != target:
                _, changed = self._replace_local_in_expr(stmt.target, target, replacement)
                made_change = made_change or changed
            if isinstance(stmt.expr, IRExpression):
                stmt.expr, changed = self._replace_local_in_expr(stmt.expr, target, replacement)
                made_change = made_change or changed
        elif isinstance(stmt, IRExpression):
            _, changed = self._replace_local_in_expr(stmt, target, replacement)
            made_change = made_change or changed
        elif isinstance(stmt, IRReturn):
            if stmt.value:
                stmt.value, changed = self._replace_local_in_expr(stmt.value, target, replacement)
                made_change = made_change or changed
        elif isinstance(stmt, IRConditional):
            stmt.condition, changed = self._replace_local_in_expr(stmt.condition, target, replacement)
            made_change = made_change or changed
        elif isinstance(stmt, IRWhileLoop):
            stmt.condition, changed = self._replace_local_in_expr(stmt.condition, target, replacement)
            made_change = made_change or changed

        for child in stmt.get_children():
            if child is not stmt and isinstance(child, IRStatement):
                if self._replace_local_in_statement(child, target, replacement):
                    made_change = True
        return made_change

    def _replace_local_in_expr(
        self, expr: IRExpression, target: IRLocal, replacement: IRLocal
    ) -> Tuple[IRExpression, bool]:
        if expr == target:
            return replacement, True
        made_change = False
        if isinstance(expr, (IRArithmetic, IRBoolExpr)):
            if expr.left is not None:
                expr.left, changed = self._replace_local_in_expr(expr.left, target, replacement)
                made_change = made_change or changed
            if expr.right is not None:
                expr.right, changed = self._replace_local_in_expr(expr.right, target, replacement)
                made_change = made_change or changed
        elif isinstance(expr, IRCall):
            for i, arg in enumerate(expr.args):
                expr.args[i], changed = self._replace_local_in_expr(arg, target, replacement)
                made_change = made_change or changed
        elif isinstance(expr, IRField):
            expr.target, changed = self._replace_local_in_expr(expr.target, target, replacement)
            made_change = made_change or changed
        elif isinstance(expr, IRCast):
            expr.expr, changed = self._replace_local_in_expr(expr.expr, target, replacement)
            made_change = made_change or changed
        elif isinstance(expr, (IREnumIndex, IREnumField)):
            expr.value, changed = self._replace_local_in_expr(expr.value, target, replacement)
            made_change = made_change or changed
        elif isinstance(expr, IRArrayAccess):
            expr.array, changed = self._replace_local_in_expr(expr.array, target, replacement)
            made_change = made_change or changed
            expr.index, changed = self._replace_local_in_expr(expr.index, target, replacement)
            made_change = made_change or changed
        elif isinstance(expr, IREnumConstruct):
            for i, arg in enumerate(expr.args):
                expr.args[i], changed = self._replace_local_in_expr(arg, target, replacement)
                made_change = made_change or changed
        return expr, made_change

    def _is_user_local(self, local: IRLocal) -> bool:
        if not self.func.func.has_debug or not self.func.func.assigns:
            return False
        user_names = {name_ref.resolve(self.func.code) for name_ref, _, *_ in self.func.func.assigns}
        if local.name in user_names:
            return True
        if local.name.startswith("var"):
            # Only a temp whose own defining op carries a debug name is a real
            # variable; a register user-named elsewhere in the function (inside
            # a scope that has since closed) does not make this temp real. Fall
            # back to the register-index check when scope info is unavailable
            # (e.g. a bare-bones IRFunction built outside the normal pipeline).
            scoped = getattr(self.func, "is_scoped_user_temp", None)
            if scoped is not None:
                if scoped(local):
                    return True
                return False
            try:
                idx = int(local.name[3:])
            except ValueError:
                return False
            for _, op_idx, *_ in self.func.func.assigns:
                val = op_idx.value - 1
                if 0 <= val < len(self.func.ops):
                    op = self.func.ops[val]
                    if "dst" in op.df and op.df["dst"].value == idx:
                        return True
        return False


class IRRecomputeUseFolder(_ReferenceAwareOptimizer):
    """Replaces a recomputed expression with the still-live temp that already
    holds it.

    The decompiler expands `v = a - b; ... (a - b < 0 ? -v : v)` when the
    original kept the difference in a variable and reused it in the condition
    (see Dead Cells' abs idiom, `tools/abs_cond_fold.py`). The bytecode computed
    `a - b` once; the second occurrence is the lifter re-expanding a register
    the inliner had folded. For each straight-line `local = E` where `E` is
    pure and non-trivial, later statements in the same block that recompute `E`
    verbatim get the local instead — but only while neither `local` nor any of
    `E`'s free variables is reassigned, and only inside statements that
    evaluate unconditionally (no branches/loops, whose skipped paths would
    change when the read happens).
    """

    def visit_block(self, block: IRBlock) -> None:
        stmts = block.statements
        # Candidate definitions: local = pure non-trivial expr.
        for i, stmt in enumerate(stmts):
            if not (
                isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and isinstance(stmt.expr, IRExpression)
                and not isinstance(stmt.expr, (IRLocal, IRConst))
                and not _has_observable_effects(stmt.expr)
                and self._nontrivial(stmt.expr)
                and not self._expr_contains_local(stmt.expr, stmt.target)
                and not self._is_address_taken(stmt.target)
                and not self._reads_address_taken(stmt.expr)
            ):
                continue
            local = stmt.target
            expr = stmt.expr
            free = self._collect_free(expr)
            if local.reg_idx is not None and f"reg:{local.reg_idx}" in free:
                continue
            j = i + 1
            while j < len(stmts):
                nxt = stmts[j]
                # A conditional's test evaluates unconditionally on every path
                # that reaches it, so a recompute there folds the same way; its
                # branches don't (a skipped path would move the read).
                if isinstance(nxt, IRConditional):
                    if self._stmt_kills_any(nxt.condition, local, free):
                        break
                    self._fold_recomputes(nxt.condition, local, expr)
                    break
                # Terminators evaluate their value unconditionally too.
                if isinstance(nxt, (IRReturn, IRThrow)):
                    if nxt.value is not None and not self._stmt_kills_any(nxt.value, local, free):
                        self._fold_recomputes(nxt.value, local, expr)
                    break
                # Stop at anything else that isn't a plain statement: branches
                # and loops make "still live / unchanged" path-dependent.
                if isinstance(
                    nxt,
                    (IRWhileLoop, IRPrimitiveLoop, IRForEachLoop, IRIntRangeLoop, IRSwitch, IRTryCatch),
                ):
                    break
                # A write to the temp or to anything `expr` reads ends the window.
                if self._stmt_kills_any(nxt, local, free):
                    break
                replaced = self._fold_recomputes(nxt, local, expr)
                if replaced:
                    nxt.adopt(stmt)
                j += 1

    def _expr_contains_local(self, expr: Optional[IRExpression], local: IRLocal) -> bool:
        if expr is None:
            return False
        if expr == local:
            return True
        for child in expr.get_children():
            if isinstance(child, IRExpression) and self._expr_contains_local(child, local):
                return True
        return False

    def _collect_free(self, expr: IRExpression) -> Set[str]:
        """Names/registers `expr` reads, including field names (a write to the
        same field between def and use would change the recomputed value)."""
        names: Set[str] = set()
        seen: Set[int] = set()
        pending: List[IRExpression] = [expr]
        while pending:
            node = pending.pop()
            if id(node) in seen:
                continue
            seen.add(id(node))
            if isinstance(node, IRLocal):
                names.add(node.name)
                if node.reg_idx is not None:
                    names.add(f"reg:{node.reg_idx}")
            elif isinstance(node, IRField):
                names.add(f"field:{node.field_name}")
            for child in node.get_children():
                if isinstance(child, IRExpression):
                    pending.append(child)
        return names

    def _nontrivial(self, expr: IRExpression) -> bool:
        """Whether `expr` is real computation worth keeping in a temp (mirrors
        `_has_nontrivial_computation`: arithmetic/casts/negation, not a bare
        field chain)."""
        if isinstance(expr, (IRConst, IRLocal)):
            return False
        if isinstance(expr, (IRArithmetic, IRCast, IRNeg, IRNot, IRTernary, IRCall, IRNew)):
            return True
        return any(self._nontrivial(c) for c in self._expr_operands(expr))

    def _expr_operands(self, expr: IRExpression) -> List[IRExpression]:
        return IRTempAssignmentInliner._expr_operands(expr)

    def _stmt_kills_any(self, stmt: IRStatement, local: IRLocal, free: Set[str]) -> bool:
        """Whether `stmt` reassigns `local` or any name/register `expr` reads."""
        pending: List[IRStatement] = [stmt]
        while pending:
            node = pending.pop()
            # IRStoreExpr exposes its operands, not the IRAssign node.
            if isinstance(node, (IRAssign, IRStoreExpr)) and isinstance(node.target, IRLocal):
                t = node.target
                if t.name == local.name or (local.reg_idx is not None and t.reg_idx == local.reg_idx):
                    return True
                if t.name in free or (t.reg_idx is not None and f"reg:{t.reg_idx}" in free):
                    return True
            pending.extend(c for c in node.get_children() if isinstance(c, IRStatement))
        return False

    def _fold_recomputes(self, stmt: IRStatement, local: IRLocal, expr: IRExpression) -> bool:
        """Replace structurally-equal subexpressions of `stmt` with `local`."""
        made = False
        pending: List[IRStatement] = [stmt]
        seen: Set[int] = set()
        while pending:
            node = pending.pop()
            if id(node) in seen:
                continue
            seen.add(id(node))
            if isinstance(node, IRBlock):
                pending.extend(node.statements)
                continue
            for name, value in vars(node).items():
                if name in ("code", "src_op_idxs", "comment", "src_line", "src_file_idx"):
                    continue
                if isinstance(value, IRExpression):
                    new, ch = self._subst_expr(value, local, expr)
                    if ch:
                        setattr(node, name, new)
                        made = True
                elif isinstance(value, list):
                    for k, item in enumerate(value):
                        if isinstance(item, IRExpression):
                            new, ch = self._subst_expr(item, local, expr)
                            if ch:
                                value[k] = new
                                made = True
                        elif isinstance(item, IRStatement):
                            pending.append(item)
                elif isinstance(value, IRStatement):
                    pending.append(value)
        return made

    def _subst_expr(
        self, node: IRExpression, local: IRLocal, expr: IRExpression
    ) -> Tuple[IRExpression, bool]:
        """Bottom-up: replace the largest matching subtrees with `local`."""
        # Don't descend into the definition's own RHS position markers; plain
        # structural walk over expression operands.
        for attr in self._expr_attr_names(node):
            value = getattr(node, attr, None)
            if isinstance(value, IRExpression):
                new, ch = self._subst_expr(value, local, expr)
                if ch:
                    setattr(node, attr, new)
                    return node, True
            elif isinstance(value, list):
                for k, item in enumerate(value):
                    if isinstance(item, IRExpression):
                        new, ch = self._subst_expr(item, local, expr)
                        if ch:
                            value[k] = new
                            return node, True
        if _structurally_equal(node, expr):
            return local, True
        return node, False

    @staticmethod
    def _expr_attr_names(node: IRExpression) -> List[str]:
        """Expression-valued attributes to recurse into, per node kind — mirrors
        `_expr_operands` without allocating."""
        if isinstance(node, (IRArithmetic, IRBoolExpr)):
            return [a for a in ("left", "right") if getattr(node, a, None) is not None]
        if isinstance(node, IRCall):
            return ["target", "args"] if node.target is not None else ["args"]
        if isinstance(
            node,
            (
                IRField,
                IRArrayAccess,
                IRCast,
                IRNeg,
                IRNot,
                IRTypeOf,
                IRTypeKind,
                IRStringConvert,
                IRBoundClosure,
            ),
        ):
            return (
                ["target"]
                if isinstance(node, IRField)
                else (["array", "index"] if isinstance(node, IRArrayAccess) else ["expr"])
            )
        if isinstance(node, IRTernary):
            return ["condition", "then_expr", "else_expr"]
        if isinstance(node, IRNew):
            return ["constructor_args"]
        if isinstance(node, IRArrayLiteral):
            return ["elements"]
        if isinstance(node, (IREnumConstruct,)):
            return ["args"]
        if isinstance(node, (IREnumIndex, IREnumField)):
            return ["value"]
        if isinstance(node, IRNativeArrayNew):
            return ["size"]
        if isinstance(node, IRStoreExpr):
            return ["assign"]
        if isinstance(node, IRPostIncrement):
            return ["target"]
        if isinstance(node, (IRRef, IRRefGet)):
            return ["target"] if hasattr(node, "target") else ["ref"]
        if isinstance(node, IRRefNew):
            return ["target"]
        if isinstance(node, IRNullCoalesce):
            return [a for a in ("left", "right") if getattr(node, a, None) is not None]
        if isinstance(node, IRPosInfos):
            return ["value"] if hasattr(node, "value") else []
        if isinstance(node, IRObjectLiteral):
            return []
        if isinstance(node, (IRClassCast, IRDowncast)):
            return ["expr"]
        return []
