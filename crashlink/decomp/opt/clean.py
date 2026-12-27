"""
Structural cleanup and dead-code elimination optimizers.
"""

from __future__ import annotations

import copy
import re
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Set, Tuple, Union, cast

if TYPE_CHECKING:
    from ..function import IRFunction

from ...core import (
    Bool,
    Bytecode,
    DynObj,
    Enum,
    Fun,
    Function,
    I32,
    Null,
    Obj,
    Opcode,
    Ref,
    Type,
    Virtual,
    destaticify,
    tIndex,
)
from ...errors import DecompError
from ...recovery import typeinit
from ... import disasm
from ...globals import DEBUG, dbg_print
from ..ir import (
    basic_type_of_global,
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
    IRBreak,
    IRContinue,
    IRReturn,
    IRThrow,
    IRTrace,
    IRTryCatch,
    IRSwitch,
    IRPrimitiveJump,
    IRWhileLoop,
    IRForEachLoop,
    IRIntRangeLoop,
    IRField,
    IRNew,
    IRNativeArrayNew,
    IRCast,
    IRArrayLiteral,
    IRObjectLiteral,
    IRArrayAccess,
    IRRef,
    IRRefGet,
    IRRefNew,
    IREnumConstruct,
    IREnumIndex,
    IREnumField,
    IRTernary,
    IRNullCoalesce,
)

from . import (
    IROptimizer,
    TraversingIROptimizer,
    _has_observable_effects,
    _ir_structurally_equal,
    _structurally_equal,
    _stmt_lists_structurally_equal,
)
from .inliner import _ReferenceAwareOptimizer, _is_pure_numeric_cast_tree


def _same_value(a: IRExpression, b: IRExpression) -> bool:
    """Whether two expressions denote the same value. Locals compare by variable identity: the
    per-write `defining_op_idx` differs between two writes to one local, so a deep compare would
    reject a ternary whose arms assign the same variable."""
    if isinstance(a, IRLocal) and isinstance(b, IRLocal):
        return a == b
    return _ir_structurally_equal(a, b)


class IRLoopConditionOptimizer(_ReferenceAwareOptimizer):
    """
    Optimizes IRPrimitiveLoop structures into IRWhileLoop.
    It expects the IRPrimitiveLoop's condition block to end with an IRBoolExpr
    (which would typically have been lifted from a jump by IRPrimitiveJumpLifter).
    This IRBoolExpr determines the loop *exit* condition.

    Setup assignments may move into the condition only as a single-evaluation,
    ordered expression chain. Unsupported chains retain their original statements
    in a while(true)/break loop; potentially throwing reads are never discarded.
    """

    def _clone_bool_expr(self, expr: IRBoolExpr) -> IRBoolExpr:
        return IRBoolExpr(expr.code, expr.op, expr.left, expr.right).adopt(expr)

    def optimize(self) -> None:
        self._loop_live_out: Dict[int, Set[str]] = {}
        self._catch_reads: Set[str] = set()
        pending: List[IRStatement] = [self.func.block]
        visited: Set[int] = set()
        while pending:
            stmt = pending.pop()
            if id(stmt) in visited:
                continue
            visited.add(id(stmt))
            if isinstance(stmt, IRTryCatch):
                # A later throw can expose an earlier setup store to a handler.
                self._catch_reads.update(self._read_names(stmt))
            pending.extend(stmt.get_children())
        self._live_before(self.func.block, set())
        super().optimize()

    def _read_names(self, stmt: IRStatement) -> Set[str]:
        if isinstance(stmt, IRLocal):
            return {stmt.name}
        if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal):
            return self._read_names(stmt.expr)
        names: Set[str] = set()
        for child in stmt.get_children():
            names.update(self._read_names(child))
        return names

    def _live_before(self, stmt: IRStatement, live_out: Set[str]) -> Set[str]:
        if isinstance(stmt, IRBlock):
            live = set(live_out)
            for child in reversed(stmt.statements):
                if isinstance(child, IRAssign) and isinstance(child.target, IRLocal):
                    # The common statement, updated in place: copying the live set for each one
                    # makes a long block quadratic.
                    live.discard(child.target.name)
                    live.update(self._read_names(child.expr))
                else:
                    live = self._live_before(child, live)
            return live
        if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal):
            return (live_out - {stmt.target.name}) | self._read_names(stmt.expr)
        if isinstance(stmt, IRConditional):
            return (
                self._read_names(stmt.condition)
                | self._live_before(stmt.true_block, live_out)
                | (self._live_before(stmt.false_block, live_out) if stmt.false_block else live_out)
            )
        if isinstance(stmt, (IRPrimitiveLoop, IRWhileLoop)):
            self._loop_live_out.setdefault(id(stmt), set()).update(live_out)
            live = set(live_out)
            while True:
                body_in = self._live_before(stmt.body, live)
                before = self._live_before(stmt.condition, body_in | live_out) | live
                if before == live:
                    return live
                live = before
        # Unknown control flow does not kill a live value. Still visit nested
        # blocks so their loops receive conservative continuation information.
        live = live_out | self._read_names(stmt)
        for child in stmt.get_children():
            if isinstance(child, IRBlock):
                self._live_before(child, live)
        return live

    def _condition_children(self, expr: IRExpression) -> Optional[List[str]]:
        if isinstance(expr, (IRLocal, IRConst)):
            return [] if not _has_observable_effects(expr) else None
        if isinstance(expr, (IRField, IRArrayAccess)):
            # Ordered, possibly-faulting reads: the proof below checks that
            # folding keeps them in the same sequence.
            return ["target"] if isinstance(expr, IRField) else ["array", "index"]
        if isinstance(expr, IRBoolExpr):
            if expr.op in (IRBoolExpr.CompareType.AND, IRBoolExpr.CompareType.OR):
                return None
            return [attr for attr in ("left", "right") if getattr(expr, attr) is not None]
        if isinstance(expr, IRArithmetic):
            # Check the operation itself without classifying its field operands
            # as discardable. Division, dynamic arithmetic, etc. stay unsupported.
            shell = copy.copy(expr)
            shell._cached_type = expr.get_type()
            shell.left = IRConst(expr.code, IRConst.ConstType.INT, value=0)
            shell.right = shell.left
            if not _has_observable_effects(shell):
                return ["left", "right"]
        if isinstance(expr, (IRNeg, IRNot)):
            return ["expr"]
        return None

    def _fold_condition_setup(
        self,
        loop: Union[IRPrimitiveLoop, IRWhileLoop],
        setup: List[IRStatement],
        condition: IRBoolExpr,
    ) -> Optional[IRBoolExpr]:
        reads: List[int] = []

        def ordered_reads(expr: IRExpression, result: List[int]) -> bool:
            if isinstance(expr, IRCall):
                # A call is an ordered, possibly-faulting event like a field read: its
                # callee and arguments are evaluated first, then the call itself.
                if self._reads_address_taken(expr) or not all(
                    ordered_reads(child, result)
                    for child in expr.get_children()
                    if isinstance(child, IRExpression)
                ):
                    return False
                result.append(id(expr))
                return True
            attrs = self._condition_children(expr)
            if attrs is None or self._reads_address_taken(expr):
                return False
            for attr in attrs:
                if not ordered_reads(getattr(expr, attr), result):
                    return False
            if isinstance(expr, (IRField, IRArrayAccess)):
                result.append(id(expr))
            return True

        assignments: List[IRAssign] = []
        for stmt in setup:
            if not (
                isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and not self._is_address_taken(stmt.target)
                and ordered_reads(stmt.expr, reads)
            ):
                return None
            assignments.append(stmt)
        if not ordered_reads(condition, reads):
            return None

        # Copy only changed expression paths, preserving field identities for
        # the evaluation-order proof below (rather than copying the Bytecode).
        field_origins: Dict[int, int] = {}

        def substitute(expr: IRExpression, target: IRLocal, value: IRExpression) -> Tuple[IRExpression, int]:
            if expr == target:
                return value, 1
            changed = 0
            result = expr
            if isinstance(expr, IRCall):
                new_args: List[IRExpression] = []
                for arg in expr.args:
                    child, count = substitute(arg, target, value)
                    new_args.append(child)
                    changed += count
                if expr.target is not None:
                    new_target, count = substitute(expr.target, target, value)
                    changed += count
                else:
                    new_target = None
                if changed:
                    result = copy.copy(expr)
                    field_origins[id(result)] = field_origins.get(id(expr), id(expr))
                    result.args = new_args
                    result.target = cast(Any, new_target)
                return result, changed
            for attr in self._condition_children(expr) or []:
                child, count = substitute(getattr(expr, attr), target, value)
                if count:
                    if result is expr:
                        result = copy.copy(expr)
                        if isinstance(expr, (IRField, IRArrayAccess)):
                            field_origins[id(result)] = field_origins.get(id(expr), id(expr))
                    setattr(result, attr, child)
                    changed += count
            return result, changed

        working: IRExpression = condition
        for i in range(len(assignments) - 1, -1, -1):
            stmt = assignments[i]
            target = cast(IRLocal, stmt.target)
            later = assignments[i + 1 :]
            # A killed register's old value may be folded, but its operands
            # must still denote the values captured at this assignment.
            if any(self._statement_reads_target(stmt.expr, other.target) for other in later):
                return None
            killed = any(other.target == target for other in later)
            if target.name in self._catch_reads:
                return None
            if not killed and (
                target.name in self._loop_live_out.get(id(loop), set())
                or self._reads_target_before_redefine(list(loop.body.statements) + setup[: i + 1], target)
            ):
                return None
            working, count = substitute(working, target, stmt.expr)
            if count != 1:
                return None

        folded_reads: List[int] = []
        if not ordered_reads(working, folded_reads):
            return None
        if reads != [field_origins.get(origin, origin) for origin in folded_reads]:
            return None
        result = cast(IRBoolExpr, working)
        result = self._clone_bool_expr(result)
        for stmt in assignments:
            result.adopt(stmt)
        return result

    def _reads_target_before_redefine(
        self, statements: List[IRStatement], target: IRLocal | IRField | IRArrayAccess
    ) -> bool:
        """Scan a top-level statement list in order for a read of `target`, stopping at
        the first statement that reassigns it. HL freely reuses dead registers, so a
        later statement matching `target` by name/register may be a genuine read of our
        value, or it may be operating on the register after it's been overwritten for an
        unrelated purpose - once reassigned, later statements can no longer be reading
        the value we're trying to inline."""
        for stmt in statements:
            if self._statement_reads_target(stmt, target):
                return True
            pending = [stmt]
            while pending:
                child = pending.pop()
                if isinstance(child, (IRBreak, IRContinue, IRReturn, IRThrow)):
                    return True
                pending.extend(child.get_children())
            if isinstance(stmt, IRAssign) and stmt.target == target:
                return False
        return False

    def _statement_reads_target(
        self, statement: IRStatement, target: IRLocal | IRField | IRArrayAccess | IREnumField | IRConst
    ) -> bool:
        if statement == target:
            return True
        if isinstance(statement, IRAssign) and isinstance(statement.target, IRLocal):
            return self._statement_reads_target(statement.expr, target)
        if isinstance(statement, (IRBoolExpr, IRArithmetic)):
            return (statement.left is not None and self._statement_reads_target(statement.left, target)) or (
                statement.right is not None and self._statement_reads_target(statement.right, target)
            )
        return any(self._statement_reads_target(child, target) for child in statement.get_children())

    def _convert_to_while_true_break(
        self,
        loop: IRPrimitiveLoop,
        setup_statements: List[IRStatement],
        exit_condition_expr: IRBoolExpr,
    ) -> IRWhileLoop:
        true_loop_condition = IRBoolExpr(loop.code, IRBoolExpr.CompareType.TRUE)
        break_block = IRBlock(loop.code)
        break_block.statements.append(IRBreak(loop.code))
        if_break_stmt = IRConditional(loop.code, exit_condition_expr, break_block, IRBlock(loop.code))

        new_body_block = IRBlock(loop.code)
        new_body_block.statements = setup_statements + [if_break_stmt] + list(loop.body.statements)

        new_while_loop = IRWhileLoop(loop.code, true_loop_condition, new_body_block)
        new_while_loop.comment = loop.comment
        new_while_loop.adopt(loop, exit_condition_expr)
        return new_while_loop

    def __init__(self, function: "IRFunction", retry: bool = False):
        super().__init__(function)
        # A retry pass revisits the while(true)+break form this optimizer
        # emits when it first runs: by then array guards have collapsed, so a
        # condition that read an element is no longer a branch.
        self.retry = retry

    def visit_block(self, block: IRBlock) -> None:
        new_statements: List[IRStatement] = []
        for stmt in block.statements:
            if isinstance(stmt, IRPrimitiveLoop):
                converted_loop = self._try_convert_to_while(stmt)
                new_statements.append(converted_loop if converted_loop else stmt)
            elif self.retry and isinstance(stmt, IRWhileLoop):
                recovered = self._try_recover_condition(stmt)
                new_statements.append(recovered if recovered else stmt)
            else:
                new_statements.append(stmt)
        block.statements = new_statements

    def _try_recover_condition(self, loop: IRWhileLoop) -> Optional[IRWhileLoop]:
        """Rebuild `while (cond)` from the while(true) + leading break form."""
        condition = loop.condition
        if not (isinstance(condition, IRBoolExpr) and condition.op == IRBoolExpr.CompareType.TRUE):
            return None
        statements = loop.body.statements
        branch_idx = next(
            (index for index, stmt in enumerate(statements) if isinstance(stmt, IRConditional)), None
        )
        if branch_idx is None:
            return None
        setup = statements[:branch_idx]
        branch = cast(IRConditional, statements[branch_idx])
        rest = statements[branch_idx + 1 :]

        def breaks(block: Optional[IRBlock]) -> bool:
            return (
                block is not None and len(block.statements) == 1 and isinstance(block.statements[0], IRBreak)
            )

        def empty(block: Optional[IRBlock]) -> bool:
            return block is None or not block.statements

        if not isinstance(branch.condition, IRBoolExpr):
            return None
        if breaks(branch.true_block) and empty(branch.false_block):
            exit_condition = self._clone_bool_expr(branch.condition)
            body_statements = list(rest)
        elif breaks(branch.false_block) and branch.true_block is not None:
            exit_condition = self._clone_bool_expr(branch.condition)
            exit_condition.invert()
            body_statements = list(branch.true_block.statements) + list(rest)
        else:
            return None

        if setup:
            # Setup the condition never reads stays in the loop, at the head of
            # the body: it still runs once per iteration, just after the test
            # it cannot influence.
            required, deferred = self._split_condition_setup(setup, exit_condition)
            if any(not isinstance(stmt, IRAssign) or _has_observable_effects(stmt.expr) for stmt in deferred):
                return None
            # The original ran this setup before every test, including the one that
            # exits (and the first one). Skipping it on that pass is only invisible
            # when nothing after the loop can observe what it stored.
            live_after = self._loop_live_out.get(id(loop), set()) | self._catch_reads
            if any(
                not isinstance(cast(IRAssign, stmt).target, IRLocal)
                or cast(IRLocal, cast(IRAssign, stmt).target).name in live_after
                for stmt in deferred
            ):
                return None
            # Folding a temp into the condition deletes its store, so no later
            # statement of the iteration may still read it.
            for stmt in required:
                target = cast(IRAssign, stmt).target
                for later in list(deferred) + body_statements:
                    if self._statement_reads_target(later, target):
                        return None
                    if isinstance(later, IRAssign) and later.target == target:
                        break
            if required:
                folded = self._fold_condition_setup(loop, required, exit_condition)
                if folded is None:
                    return None
                exit_condition = folded
            body_statements = list(deferred) + body_statements

        continuation = self._clone_bool_expr(exit_condition)
        continuation.invert()
        body = IRBlock(loop.code)
        body.statements = body_statements
        recovered = IRWhileLoop(loop.code, continuation, body)
        recovered.comment = loop.comment
        recovered.adopt(loop, branch)
        if DEBUG:
            dbg_print(f"IRLoopCondOpt: recovered while condition {continuation}")
        return recovered

    def _split_condition_setup(
        self, setup: List[IRStatement], condition: IRBoolExpr
    ) -> Tuple[List[IRStatement], List[IRStatement]]:
        """Partition setup into what the condition depends on and the rest."""
        needed_names = self._read_names(condition)
        required_ids: Set[int] = set()
        for stmt in reversed(setup):
            if (
                isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and stmt.target.name in needed_names
            ):
                required_ids.add(id(stmt))
                needed_names |= self._read_names(stmt.expr)
        required = [stmt for stmt in setup if id(stmt) in required_ids]
        deferred = [stmt for stmt in setup if id(stmt) not in required_ids]
        return required, deferred

    def _try_convert_to_while(self, loop: IRPrimitiveLoop) -> Optional[IRWhileLoop]:
        if not loop.condition.statements:
            dbg_print(f"IRLoopCondOpt: PrimitiveLoop at {loop} has empty condition block. Cannot convert.")
            return None

        last_cond_stmt = loop.condition.statements[-1]

        if not isinstance(last_cond_stmt, IRBoolExpr):
            dbg_print(
                f"IRLoopCondOpt: PrimitiveLoop at {loop} condition does not end with IRBoolExpr. Ends with {type(last_cond_stmt).__name__}. Cannot convert."
            )
            return None

        setup_statements_for_body = loop.condition.statements[:-1]
        working_exit_condition = self._clone_bool_expr(last_cond_stmt)
        if setup_statements_for_body:
            folded = self._fold_condition_setup(loop, setup_statements_for_body, working_exit_condition)
            if folded is None:
                dbg_print("IRLoopCondOpt: Preserving condition setup in while(true)+break form.")
                return self._convert_to_while_true_break(
                    loop, setup_statements_for_body, working_exit_condition
                )
            working_exit_condition = folded

        loop_continuation_expr = self._clone_bool_expr(working_exit_condition)
        loop_continuation_expr.invert()

        new_body_statements = list(loop.body.statements)
        new_body_block = IRBlock(loop.code)
        new_body_block.statements = new_body_statements

        new_while_loop = IRWhileLoop(loop.code, loop_continuation_expr, new_body_block)

        new_while_loop.comment = loop.comment
        new_while_loop.adopt(loop, loop_continuation_expr)

        dbg_print(
            f"IRLoopCondOpt: Converted IRPrimitiveLoop to IRWhileLoop. While condition: {loop_continuation_expr}"
        )
        return new_while_loop


class IRSelfAssignOptimizer(TraversingIROptimizer):
    """
    Optimizes away redundant assignments like `x = x`, including cases where
    `x` is wrapped in round-trip casts back to its own type (e.g. HL's
    Dyn->I32->Dyn unboxing shim on generic-method results).
    """

    @staticmethod
    def _strip_casts(expr: IRExpression) -> IRExpression:
        while isinstance(expr, IRCast):
            expr = expr.expr
        return expr

    def visit_block(self, block: IRBlock) -> None:
        new_statements = []

        for stmt in block.statements:
            if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal):
                # only elide if the assignment's own outer type is a no-op
                # round-trip back to the target's declared type
                if isinstance(stmt.expr, IRCast) and stmt.expr.get_type() is not stmt.target.get_type():
                    new_statements.append(stmt)
                    continue
                inner = self._strip_casts(stmt.expr)
                if stmt.target == inner:
                    if DEBUG:
                        dbg_print(f"IRSelfAssignOptimizer: Removing redundant assignment: {stmt}")
                    continue
            new_statements.append(stmt)

        block.statements = new_statements


def _next_stmt_is_return_of(stmts: List[IRStatement], idx: int, target: IRLocal) -> bool:
    """True if the statement right after `idx` is `return target;`."""
    if idx + 1 >= len(stmts):
        return False
    nxt = stmts[idx + 1]
    return isinstance(nxt, IRReturn) and nxt.value is not None and nxt.value == target


class IRBoolMaterializationCollapser(TraversingIROptimizer):
    """
    Collapses `if (cond) { t = true; } else { t = false; }` into `t = cond`,
    the inverted constant pair into `t = !cond`, and unwraps double negation.
    """

    @staticmethod
    def _negated_operand(expr: IRExpression) -> Optional[IRExpression]:
        if isinstance(expr, IRNot):
            return expr.expr
        if (
            isinstance(expr, IRBoolExpr)
            and expr.op in (IRBoolExpr.CompareType.ISFALSE, IRBoolExpr.CompareType.NOT)
            and expr.left is not None
        ):
            return expr.left
        return None

    @staticmethod
    def _strip_istrue(expr: IRExpression) -> IRExpression:
        while (
            isinstance(expr, IRBoolExpr)
            and expr.op == IRBoolExpr.CompareType.ISTRUE
            and expr.left is not None
        ):
            expr = expr.left
        return expr

    @classmethod
    def _unwrap_double_not(cls, expr: IRExpression) -> IRExpression:
        inner = cls._negated_operand(cls._strip_istrue(expr))
        if inner is None:
            return expr
        inner2 = cls._negated_operand(cls._strip_istrue(inner))
        if inner2 is None:
            return expr
        return cls._unwrap_double_not(inner2)

    @staticmethod
    def _branch_bool_assign(block: Optional[IRBlock]) -> Optional[Tuple[IRLocal, bool]]:
        if block is None or len(block.statements) != 1:
            return None
        stmt = block.statements[0]
        if (
            isinstance(stmt, IRAssign)
            and isinstance(stmt.target, IRLocal)
            and isinstance(stmt.expr, IRConst)
            and stmt.expr.const_type == IRConst.ConstType.BOOL
        ):
            return stmt.target, bool(stmt.expr.value)
        return None

    def _is_scoped_user_local(self, local: IRLocal) -> bool:
        """Whether a `varN` local is genuinely user-named: its register carries
        a debug assign at the local's own defining op. Anonymous temps that
        reuse a user-named register outside that variable's scope are not."""
        scoped = getattr(self.func, "is_scoped_user_temp", None)
        return bool(scoped(local)) if scoped is not None else True

    def visit_block(self, block: IRBlock) -> None:
        new_statements: List[IRStatement] = []
        for idx, stmt in enumerate(block.statements):
            if isinstance(stmt, IRAssign) and isinstance(stmt.expr, IRExpression):
                stmt.expr = self._unwrap_double_not(stmt.expr)
            elif isinstance(stmt, IRConditional):
                stmt.condition = self._unwrap_double_not(stmt.condition)
            elif isinstance(stmt, IRWhileLoop):
                stmt.condition = self._unwrap_double_not(stmt.condition)
            elif isinstance(stmt, IRReturn) and stmt.value is not None:
                stmt.value = self._unwrap_double_not(stmt.value)
            if isinstance(stmt, IRConditional):
                true_assign = self._branch_bool_assign(stmt.true_block)
                false_assign = self._branch_bool_assign(stmt.false_block)
                if (
                    true_assign is not None
                    and false_assign is not None
                    and true_assign[0] == false_assign[0]
                    and true_assign[1] != false_assign[1]
                    and not (
                        isinstance(true_assign[0], IRLocal)
                        and re.match(r"^var\d+$", true_assign[0].name)
                        # A genuinely anonymous compiler temp (no debug name at
                        # its own defining op) is not a user variable — a
                        # boolean if/else writing it is just `t = cond`. Only a
                        # varN that a debug assign actually names (a scoped user
                        # temp) keeps the branch structure for round-trip.
                        and self._is_scoped_user_local(true_assign[0])
                        # Exception: collapse `if (cond) { t = C1; } else { t = C2; }
                        # return t;` into `return cond;` even for varN temps, so
                        # `return x != null` doesn't decompile as a 4-line if/else.
                        and not _next_stmt_is_return_of(block.statements, idx, true_assign[0])
                    )
                ):
                    target = true_assign[0]
                    cond = stmt.condition
                    if not true_assign[1]:
                        # Negate: prefer inverting a comparison in-place over
                        # wrapping in IRNot to avoid `!(a >= b)` → `a < b`.
                        if isinstance(cond, IRBoolExpr) and cond.op in (
                            IRBoolExpr.CompareType.LT,
                            IRBoolExpr.CompareType.LTE,
                            IRBoolExpr.CompareType.GT,
                            IRBoolExpr.CompareType.GTE,
                            IRBoolExpr.CompareType.EQ,
                            IRBoolExpr.CompareType.NEQ,
                            IRBoolExpr.CompareType.NULL,
                            IRBoolExpr.CompareType.NOT_NULL,
                            IRBoolExpr.CompareType.ULT,
                            IRBoolExpr.CompareType.UGTE,
                            IRBoolExpr.CompareType.NOT_LT,
                            IRBoolExpr.CompareType.NOT_LTE,
                            IRBoolExpr.CompareType.NOT_GT,
                            IRBoolExpr.CompareType.NOT_GTE,
                        ):
                            cond = copy.copy(cond)
                            cond.invert()
                        elif isinstance(cond, IRBoolExpr) and cond.op in (
                            IRBoolExpr.CompareType.AND,
                            IRBoolExpr.CompareType.OR,
                        ):
                            # The chain came from jumps, not a `!` over a value:
                            # De Morgan gives back the jumps' own condition.
                            try:
                                cond.invert()
                            except DecompError:
                                cond = IRNot(self.func.code, cond)
                        else:
                            cond = cond.expr if isinstance(cond, IRNot) else IRNot(self.func.code, cond)
                    assign = IRAssign(self.func.code, target, cond)
                    assign.adopt(stmt)
                    # The collapsed `t = cond` is a synthetic merge of the original
                    # branch — folding constants into it would lose the branch
                    # structure on recompile (e.g. `cond = 4 != 3` → `Bool True`).
                    assign._no_user_inline = True
                    dbg_print(f"IRBoolMaterializationCollapser: {stmt} -> {assign}")
                    new_statements.append(assign)
                    continue
            new_statements.append(stmt)
        block.statements = new_statements


class _TemporaryUseRecovery(_ReferenceAwareOptimizer):
    """Prove that removing a temporary won't strand another read or an alias."""

    _mentions: Optional[Dict[Union[str, Tuple[int, Optional[int]]], int]] = None

    def optimize(self) -> None:
        super().optimize()
        self._mentions = None

    def _only_refs(self, local: IRLocal, count: int) -> bool:
        if (
            local.reg_idx is None
            or not re.fullmatch(r"var[0-9]+", local.name)
            or self._is_address_taken(local)
        ):
            return False
        if self._mentions is None:
            # These passes only remove uses. Index the function once, counting each
            # path into a shared expression, not just its first incoming edge. Four
            # visits suffice: no pattern accepts more than three occurrences.
            mentions: Dict[Union[str, Tuple[int, Optional[int]]], int] = {}
            visits: Dict[int, int] = {}
            pending: List[IRStatement] = [self.func.block]
            while pending:
                item = pending.pop()
                if isinstance(item, IRLocal):
                    mentions[item.name] = mentions.get(item.name, 0) + 1
                    if item.reg_idx is not None:
                        key = item.reg_idx, item.web
                        mentions[key] = mentions.get(key, 0) + 1
                    continue
                seen = visits.get(id(item), 0)
                if seen == 4:
                    continue
                visits[id(item)] = seen + 1
                pending.extend(item.get_children())
            self._mentions = mentions
        return self._mentions.get(local.name) == self._mentions.get((local.reg_idx, local.web)) == count


class IRShortCircuitValueRecovery(_TemporaryUseRecovery):
    """
    Recovers `&&` and `||` used as values. HL lowers `v = a && b` to
    `if (a) { v = b; } else { v = false; }`, and `return a || b` to a branch
    that returns `true` beside one that computes `b` (the return is duplicated
    into both paths). The constant arm always comes after the other in the
    bytecode, which is what separates this from a source guard like
    `if (!a) return false; return b;`, so other layouts are left alone.
    """

    @staticmethod
    def _single(block: Optional[IRBlock]) -> Optional[IRStatement]:
        return block.statements[0] if block is not None and len(block.statements) == 1 else None

    @staticmethod
    def _bool_const(expr: Optional[IRExpression]) -> Optional[bool]:
        if isinstance(expr, IRConst) and expr.const_type == IRConst.ConstType.BOOL:
            return bool(expr.value)
        return None

    @staticmethod
    def _is_bool(expr: Optional[IRExpression]) -> bool:
        return expr is not None and expr.get_type().kind.value == Type.Kind.BOOL.value

    def _as_bool_expr(self, expr: IRExpression) -> IRBoolExpr:
        if isinstance(expr, IRBoolExpr):
            return expr
        return IRBoolExpr(self.func.code, IRBoolExpr.CompareType.ISTRUE, expr)

    def _combine(
        self, cond: IRExpression, const_on_true: bool, const: bool, value: IRExpression
    ) -> IRBoolExpr:
        """`cond ? const : value` (or `cond ? value : const`) as `&&`/`||`."""
        left = self._as_bool_expr(cond)
        if const_on_true != const:
            # `c ? false : v` is `!c && v`, and `c ? v : true` is `!c || v`.
            try:
                left.invert()
            except DecompError:
                left = IRBoolExpr(self.func.code, IRBoolExpr.CompareType.NOT, left)
        op = IRBoolExpr.CompareType.OR if const else IRBoolExpr.CompareType.AND
        return IRBoolExpr(self.func.code, op, left, self._as_bool_expr(value))

    def _const_after(self, const_part: IRBlock, value_part: IRBlock) -> bool:
        const_op = IRElseFlattener._first_op(const_part)
        value_op = IRElseFlattener._first_op(value_part)
        return const_op is not None and value_op is not None and const_op > value_op

    def _value_arm(self, stmt: IRStatement, const_arm: IRStatement) -> Optional[Tuple[bool, IRExpression]]:
        """The constant and the value of a (constant arm, value arm) pair of the
        same kind: two returns, or two writes to one local."""
        if isinstance(const_arm, IRReturn) and isinstance(stmt, IRReturn):
            const, value = self._bool_const(const_arm.value), stmt.value
        elif (
            isinstance(const_arm, IRAssign)
            and isinstance(stmt, IRAssign)
            and isinstance(stmt.target, IRLocal)
            and const_arm.target == stmt.target
            and isinstance(stmt.expr, IRExpression)
        ):
            const, value = self._bool_const(const_arm.expr), stmt.expr
        else:
            return None
        if const is None or value is None or self._bool_const(value) is not None or not self._is_bool(value):
            return None
        return const, value

    @staticmethod
    def _has_local(node: IRStatement, local: IRLocal) -> bool:
        """Whether `local` occurs anywhere below `node` (DAG-safe)."""
        stack: List[IRStatement] = [node]
        seen: Set[int] = set()
        while stack:
            cur = stack.pop()
            if id(cur) in seen:
                continue
            seen.add(id(cur))
            if isinstance(cur, IRLocal) and cur == local:
                return True
            stack.extend(cur.get_children())
        return False

    @classmethod
    def _subst_local(
        cls, expr: IRExpression, local: IRLocal, replacement: IRExpression
    ) -> Optional[IRExpression]:
        """Substitute only at the first, unconditional evaluation in the return.

        The definition ran before the entire return expression. Even a single
        use on the right of `&&` or after another call could skip or reorder it.
        Copy only the path to the read; other expressions can be shared.
        """
        if expr == local:
            return replacement
        if isinstance(expr, (IRBoolExpr, IRArithmetic)):
            attr = "left"
        elif isinstance(expr, (IRCast, IRNeg, IRNot, IRTypeOf, IRTypeKind)):
            attr = "expr"
        elif isinstance(expr, IRField):
            attr = "target"
        elif isinstance(expr, IRArrayAccess):
            attr = "array"
        elif isinstance(expr, IRTernary):
            attr = "condition"
        elif isinstance(expr, IRNullCoalesce):
            attr = "value"
        else:
            return None
        first = getattr(expr, attr)
        if first is None:
            return None
        substituted = cls._subst_local(first, local, replacement)
        if substituted is None:
            return None
        node = copy.copy(expr)
        setattr(node, attr, substituted)
        if isinstance(node, IRArithmetic):
            node._cached_type = None
        return node

    @classmethod
    def _demorgan_or(cls, expr: IRExpression) -> List[IRExpression]:
        """The operands of `!expr` as an OR chain: an AND tree flattens to its
        inverted conjuncts, anything else to its own inversion."""
        if isinstance(expr, IRBoolExpr) and expr.op == IRBoolExpr.CompareType.AND:
            left = cls._demorgan_or(expr.left) if expr.left is not None else []
            right = cls._demorgan_or(expr.right) if expr.right is not None else []
            return left + right
        # Inverting an OR in place would also mutate its shared operands.
        if isinstance(expr, IRBoolExpr) and expr.op != IRBoolExpr.CompareType.OR:
            inverted = copy.copy(expr)
            try:
                inverted.invert()
                return [inverted]
            except DecompError:
                pass
        return [IRBoolExpr(expr.code, IRBoolExpr.CompareType.NOT, expr)]

    def _temp_refcount(self, temp: IRLocal) -> int:
        """Occurrences of `temp` in the whole function IR (reads and writes)."""
        root = getattr(self.func, "block", None)
        if root is None:
            return -1
        count = 0
        stack: List[IRStatement] = [root]
        seen: Set[int] = set()
        while stack:
            node = stack.pop()
            # A local can be the same object reached through two parents (a
            # shared continuation); count every occurrence, dedup only the
            # containers that could cycle.
            if isinstance(node, IRLocal):
                if node == temp:
                    count += 1
                continue
            if id(node) in seen:
                if self._has_local(node, temp):
                    return -1  # a shared subtree can evaluate the same read twice
                continue
            seen.add(id(node))
            stack.extend(node.get_children())
        return count

    def _bool_phi_return(self, stmts: List[IRStatement], i: int) -> Optional[Tuple[IRStatement, int]]:
        """`if (G) { v = E; } else { return K; } return R(v);` -> `return !G || R(E)`.

        A bool `||`/`&&` chain whose last operand contains an array read is lowered
        with the read hoisted into a temp on the in-bounds arm; written out, the
        chain's own short-circuit jumps are lost. Rebuilding `!G || R[E/v]` (or
        `G && R[E/v]`, and the mirrored arm order) restores the expression the
        jumps came from. `v` must be an anonymous temp occurring exactly twice —
        its defining assign and the one read in the return — so nothing else can
        observe the value the fold removes.
        """
        stmt = stmts[i]
        assert isinstance(stmt, IRConditional)
        code = self.func.code
        nxt = stmts[i + 1] if i + 1 < len(stmts) else None
        if nxt is None or not isinstance(nxt, IRReturn) or nxt.value is None:
            return None
        t, f = self._single(stmt.true_block), self._single(stmt.false_block)
        for value_on_true, assign_arm, ret_arm in (
            (True, t, f),
            (False, f, t),
        ):
            if (
                not isinstance(assign_arm, IRAssign)
                or not isinstance(assign_arm.target, IRLocal)
                or not isinstance(assign_arm.expr, IRExpression)
                or not isinstance(ret_arm, IRReturn)
                or ret_arm.value is None
            ):
                continue
            const = self._bool_const(ret_arm.value)
            if const is None:
                continue
            temp = assign_arm.target
            if not re.fullmatch(r"var\d+", temp.name):
                continue
            ret_expr = nxt.value
            if not self._is_bool(ret_expr):
                continue
            # The temp occurs as the assign target and once inside the return.
            if self._temp_refcount(temp) != 2:
                continue
            substituted = self._subst_local(ret_expr, temp, assign_arm.expr)
            if substituted is None or substituted is ret_expr:
                continue
            cond = stmt.condition
            value = self._as_bool_expr(substituted)
            if value_on_true:
                # `G ? R' : K`
                if const:
                    # `G ? R' : true` == `!G || R'`; `!G` of an AND tree is its
                    # inverted conjuncts OR-ed, which is the chain's own shape.
                    parts = self._demorgan_or(cond)
                    parts.append(value)
                    combined: IRExpression = parts[0]
                    for part in parts[1:]:
                        combined = IRBoolExpr(code, IRBoolExpr.CompareType.OR, combined, part)
                else:
                    # `G ? R' : false` == `G && R'`
                    combined = IRBoolExpr(code, IRBoolExpr.CompareType.AND, self._as_bool_expr(cond), value)
            else:
                # `G ? K : R'`
                if const:
                    # `G ? true : R'` == `G || R'`
                    combined = IRBoolExpr(code, IRBoolExpr.CompareType.OR, self._as_bool_expr(cond), value)
                else:
                    # `G ? false : R'` == `!G && R'`
                    parts = self._demorgan_or(cond)
                    head: IRExpression = parts[0]
                    for part in parts[1:]:
                        head = IRBoolExpr(code, IRBoolExpr.CompareType.OR, head, part)
                    combined = IRBoolExpr(code, IRBoolExpr.CompareType.AND, head, value)
            return IRReturn(code, combined), 2
        return None

    def _rewrite(self, stmts: List[IRStatement], i: int) -> Optional[Tuple[IRStatement, int]]:
        """The statement replacing `stmts[i]` and how many statements it spans."""
        stmt = stmts[i]
        assert isinstance(stmt, IRConditional)
        compared = self._guarded_comparison(stmt)
        if compared is not None:
            return compared, 1
        recovered = self._shared_guard(stmt)
        if recovered is not None:
            return recovered, 1
        code = self.func.code
        folded = self._bool_phi_return(stmts, i)
        if folded is not None:
            return folded
        t, f = self._single(stmt.true_block), self._single(stmt.false_block)
        nxt = stmts[i + 1] if i + 1 < len(stmts) else None
        if t is None:
            return None
        for const_on_true, const_arm, value_arm, const_block, value_block in (
            (True, t, f, stmt.true_block, stmt.false_block),
            (False, f, t, stmt.false_block, stmt.true_block),
        ):
            if const_arm is None or value_arm is None or not self._const_after(const_block, value_block):
                continue
            pair = self._value_arm(value_arm, const_arm)
            if pair is not None:
                # `if (c) { v = b; } else { v = K; }`, or the same with returns.
                # When HL materialised a Boolean before testing it, a ternary
                # retains that boundary. An OR would jump directly to the arm.
                if (
                    isinstance(value_arm, IRAssign)
                    and isinstance(value_arm.target, IRLocal)
                    and re.fullmatch(r"var[0-9]+", value_arm.target.name)
                    and not const_on_true
                    and pair[0]
                    and isinstance(stmt.condition, IRBoolExpr)
                    and stmt.condition.op == IRBoolExpr.CompareType.AND
                    and isinstance(nxt, IRConditional)
                    and self._tests_first(nxt.condition, value_arm.target)
                    and isinstance(const_arm, IRAssign)
                ):
                    value = IRTernary(code, stmt.condition, pair[1], const_arm.expr, value_arm.target.type)
                    return IRAssign(code, value_arm.target, value), 1
                combined = self._combine(stmt.condition, const_on_true, pair[0], pair[1])
                if isinstance(value_arm, IRReturn):
                    return IRReturn(code, combined), 1
                assert isinstance(value_arm, IRAssign)
                return IRAssign(code, value_arm.target, combined), 1
            if (
                isinstance(const_arm, IRReturn)
                and isinstance(value_arm, IRAssign)
                and isinstance(value_arm.target, IRLocal)
                and isinstance(nxt, IRReturn)
                and nxt.value == value_arm.target
                and isinstance(value_arm.expr, IRExpression)
                and self._is_bool(value_arm.expr)
                and (const := self._bool_const(const_arm.value)) is not None
            ):
                # `if (c) { v = b; } else { return K; } return v;`
                return IRAssign(
                    code,
                    value_arm.target,
                    self._combine(stmt.condition, const_on_true, const, value_arm.expr),
                ), 1
        if (
            isinstance(t, IRReturn)
            and (const := self._bool_const(t.value)) is not None
            and not (stmt.false_block and stmt.false_block.statements)
            and nxt is not None
        ):
            # Flattened: `if (c) { return K; } return b;` or `... v = b; return v;`
            after = stmts[i + 2] if i + 2 < len(stmts) else None
            if isinstance(nxt, IRReturn) and nxt.value is not None:
                value, span, rebuilt = nxt.value, 2, None
            elif (
                isinstance(nxt, IRAssign)
                and isinstance(nxt.target, IRLocal)
                and isinstance(after, IRReturn)
                and after.value == nxt.target
                and isinstance(nxt.expr, IRExpression)
            ):
                value, span, rebuilt = nxt.expr, 2, nxt.target
            else:
                return None
            if self._bool_const(value) is not None or not self._is_bool(value):
                return None
            value_part = IRBlock(code)
            value_part.statements = [nxt]
            if not self._const_after(stmt.true_block, value_part):
                return None
            combined = self._combine(stmt.condition, True, const, value)
            if rebuilt is None:
                return IRReturn(code, combined), span
            return IRAssign(code, rebuilt, combined), span
        return None

    @staticmethod
    def _tests_first(cond: Optional[IRExpression], target: IRLocal) -> bool:
        """The first operand of a short-circuit conjunction runs unconditionally."""
        while isinstance(cond, IRBoolExpr) and cond.op == IRBoolExpr.CompareType.AND:
            cond = cond.left
        return (
            isinstance(cond, IRBoolExpr) and cond.op == IRBoolExpr.CompareType.ISTRUE and cond.left == target
        )

    def _indexed_test(self, block: Optional[IRBlock]) -> Optional[IRStatement]:
        """Undo array lowering residue before looking for a shared guard.

        a = m.data, w = m.width, a[x + y*m.width] & mask ...
        Require the exact same width load in the index, not a later reread.
        """
        if not block:
            return None
        if len(block.statements) == 1:
            return self._single(block)
        if len(block.statements) == 2:
            # A single array access may also have been staged as a unit.
            load, branch = block.statements
            if not (
                isinstance(load, IRAssign)
                and isinstance(load.target, IRLocal)
                and isinstance(load.expr, IRArrayAccess)
                and isinstance(branch, IRConditional)
                and isinstance(branch.condition, IRBoolExpr)
                and isinstance(branch.condition.left, IRArithmetic)
                and branch.condition.left.left == load.target
                and self._only_refs(load.target, 2)
            ):
                return None
            nested = copy.copy(branch)
            nested.condition = copy.copy(branch.condition)
            nested.condition.left = copy.copy(branch.condition.left)
            nested.condition.left.left = load.expr
            return nested
        if len(block.statements) != 3:
            return None
        data, width, tail = block.statements
        if not isinstance(data, IRAssign) or not isinstance(width, IRAssign):
            return None
        if not (
            isinstance(data.target, IRLocal)
            and isinstance(data.expr, IRField)
            and isinstance(width.target, IRLocal)
            and isinstance(width.expr, IRField)
            and isinstance(data.expr.target, IRLocal)
            and isinstance(width.expr.target, IRLocal)
            and not data.expr.dynamic
            and not width.expr.dynamic
        ):
            return None
        if data.expr.target != width.expr.target or data.target == width.target:
            return None
        if isinstance(tail, IRConditional):
            cond = tail.condition
        elif isinstance(tail, IRAssign):
            cond = tail.expr
        else:
            return None
        if not isinstance(cond, IRBoolExpr) or not isinstance(cond.left, IRArithmetic):
            return None
        read = cond.left.left
        if not isinstance(read, IRArrayAccess) or read.array != data.target:
            return None
        idx = read.index
        if not (
            isinstance(idx, IRArithmetic)
            and isinstance(idx.left, IRLocal)
            and isinstance(idx.right, IRArithmetic)
            and isinstance(idx.right.left, IRLocal)
        ):
            return None
        field = idx.right.right
        if not (
            isinstance(field, IRField)
            and len(field.src_op_idxs) == 1
            and field.src_op_idxs == width.expr.src_op_idxs
            and _ir_structurally_equal(field, width.expr)
        ):
            return None
        if not self._only_refs(data.target, 2) or not self._only_refs(width.target, 1):
            return None
        # Speculate on copies. A later mismatch must leave the block intact.
        result = copy.copy(tail)
        value = copy.copy(cond)
        value.left = copy.copy(cond.left)
        value.left.left = copy.copy(read)
        value.left.left.array = data.expr
        if isinstance(result, IRConditional):
            result.condition = value
        else:
            result.expr = value
        return result

    def _checked_store(self, load: IRStatement, store: IRStatement) -> Optional[IRAssign]:
        """Keep the receiver null check ahead of a nullable field read."""
        if not (
            isinstance(load, IRAssign)
            and isinstance(load.target, IRLocal)
            and isinstance(load.expr, IRField)
            and isinstance(store, IRAssign)
            and isinstance(store.target, IRField)
            and isinstance(store.target.target, IRLocal)
            and isinstance(store.expr, IRCast)
            and store.expr.expr == load.target
            and isinstance(load.target.get_type().definition, Null)
            and load.src_op_idxs
            and store.src_op_idxs
        ):
            return None
        reg = store.target.target.reg_idx
        start, end = min(load.src_op_idxs) - 1, max(store.src_op_idxs)
        ops = self.func.func.ops
        if start < 0 or end <= start + 2 or end >= len(ops):
            return None
        if not (
            ops[start].op == "NullCheck"
            and ops[start].df["reg"].value == reg
            and ops[end].op == "SetField"
            and ops[end].df["obj"].value == reg
            and ops[end - 1].op == "SafeCast"
        ):
            return None
        for op in ops[start + 1 : end]:
            if op.op == "NullCheck":
                continue
            if op.op not in ("Field", "GetThis", "EnumField", "SafeCast") or op.df["dst"].value == reg:
                return None
        if not self._only_refs(load.target, 2):
            return None
        value = copy.copy(store.expr)
        value.expr = load.expr
        return IRAssign(self.func.code, store.target, value).adopt(load, store)

    def _guarded_comparison(self, stmt: IRConditional) -> Optional[IRAssign]:
        """if (p) { v = call(); ok = bound >= v; } else ok = false.

        Put the call first in the last comparison. Swapping >= to <= keeps
        both evaluation order and the result for unordered floats.
        """
        cmp = IRBoolExpr.CompareType
        fallback = self._single(stmt.false_block)
        if not (
            isinstance(fallback, IRAssign)
            and isinstance(fallback.target, IRLocal)
            and self._bool_const(fallback.expr) is False
            and stmt.true_block
            and len(stmt.true_block.statements) == 2
            and isinstance(stmt.condition, IRBoolExpr)
            and stmt.condition.op == cmp.AND
        ):
            return None
        call, write = stmt.true_block.statements
        if not (
            isinstance(call, IRAssign)
            and isinstance(call.target, IRLocal)
            and isinstance(call.expr, IRCall)
            and isinstance(write, IRAssign)
            and write.target == fallback.target
            and isinstance(write.expr, IRBoolExpr)
            and write.expr.op == cmp.GTE
            and write.expr.right == call.target
            and isinstance(write.expr.left, IRArithmetic)
            and call.target.get_type().kind.value == Type.Kind.F64.value
            and write.expr.left.get_type().kind.value == Type.Kind.F64.value
            and self._only_refs(call.target, 2)
        ):
            return None
        code = self.func.code
        last = IRBoolExpr(code, cmp.LTE, call.expr, write.expr.left).adopt(call, write.expr)
        value = IRBoolExpr(code, cmp.AND, stmt.condition, last)
        return IRAssign(code, write.target, value).adopt(stmt, write, fallback)

    def _same_indexed_arm(self, first: IRBlock, second: IRBlock) -> bool:
        """One traversal can attribute inlined Int/Mul ops to their parent.

        Compare a temporary copy with just those extra parent annotations
        removed. Every expression, statement endpoint and branch must agree.
        """
        ops = self.func.func.ops

        memo: Dict[Tuple[int, int], IRBlock] = {}

        def align(a: IRBlock, b: IRBlock) -> IRBlock:
            key = id(a), id(b)
            if key in memo:
                return memo[key]
            if a is b or len(a.statements) != len(b.statements):
                return a
            result = copy.copy(a)
            memo[key] = result
            result.statements = []
            for left, right in zip(a.statements, b.statements):
                node = copy.copy(left)
                if isinstance(left, (IRAssign, IRConditional)) and type(left) is type(right):
                    x, y = left.src_op_idxs, right.src_op_idxs
                    if (
                        y
                        and y < x
                        and max(y) == max(x)
                        and all(0 <= i < len(ops) and ops[i].op in ("Int", "Mul") for i in x - y)
                    ):
                        node.src_op_idxs = y
                if (
                    isinstance(node, IRConditional)
                    and isinstance(left, IRConditional)
                    and isinstance(right, IRConditional)
                ):
                    if left.true_block and right.true_block:
                        node.true_block = align(left.true_block, right.true_block)
                    if left.false_block and right.false_block:
                        node.false_block = align(left.false_block, right.false_block)
                result.statements.append(node)
            return result

        return _ir_structurally_equal(align(first, second), second)

    def _shared_guard(self, outer: IRConditional) -> Optional[IRConditional]:
        """Recover (!a || ((b ? c : true) && d)) before folding b into an OR.

        The false edge of a and the success edge of d reach the same arm.
        Keep the ternary inside the guard so its reads remain conditional.
        """
        if not outer.true_block or len(outer.true_block.statements) != 2 or not outer.false_block:
            return None
        choose, test = outer.true_block.statements
        if not isinstance(choose, IRConditional) or not isinstance(test, IRConditional):
            return None
        cmp = IRBoolExpr.CompareType
        cond = test.condition
        indexed = isinstance(cond, IRBoolExpr) and cond.op == cmp.ISTRUE
        if indexed:
            assignment = self._indexed_test(choose.true_block)
            nested = self._indexed_test(test.true_block)
            if not isinstance(assignment, IRAssign) or not isinstance(nested, IRConditional):
                return None
            if not test.false_block or not _ir_structurally_equal(test.false_block, nested.false_block):
                return None
            choose = copy.copy(choose)
            choose.true_block = IRBlock(self.func.code)
            choose.true_block.statements = [assignment]
            cond = IRBoolExpr(self.func.code, cmp.AND, cond, nested.condition)
            test = nested
        if not isinstance(cond, IRBoolExpr) or cond.op != cmp.AND or not isinstance(cond.left, IRBoolExpr):
            return None
        if cond.left.op != cmp.ISTRUE or not isinstance(cond.left.left, IRLocal):
            return None
        temp = cond.left.left
        yes, no = self._single(choose.true_block), self._single(choose.false_block)
        if not isinstance(yes, IRAssign) or not isinstance(no, IRAssign):
            return None
        if yes.target != temp or no.target != temp or self._bool_const(no.expr) is not True:
            return None
        if not isinstance(yes.expr, IRBoolExpr) or not re.fullmatch(r"var[0-9]+", temp.name):
            return None
        if not test.true_block or not test.false_block or not isinstance(cond.right, IRBoolExpr):
            return None
        if not _ir_structurally_equal(outer.false_block, test.true_block):
            if not indexed or not self._same_indexed_arm(outer.false_block, test.true_block):
                return None
        if IRElseFlattener._first_op(outer.false_block) is None:
            return None
        if not self._only_refs(temp, 3):
            return None
        code = self.func.code
        value = IRTernary(code, choose.condition, yes.expr, no.expr, temp.type)
        right = IRBoolExpr(code, cmp.AND, self._as_bool_expr(value), cond.right)
        left = IRBoolExpr(code, cmp.NOT, outer.condition)
        guard = IRBoolExpr(code, cmp.OR, left, right)
        success = outer.false_block if indexed else test.true_block
        return IRConditional(code, guard, success, test.false_block).adopt(outer, choose, yes, no, test)

    def visit_block(self, block: IRBlock) -> None:
        stmts = block.statements
        new_statements: List[IRStatement] = []
        changed = False
        i = 0
        while i < len(stmts):
            stmt = stmts[i]
            if isinstance(stmt, IRAssign) and i + 1 < len(stmts):
                folded = self._checked_store(stmt, stmts[i + 1])
                if folded is not None:
                    new_statements.append(folded)
                    i += 2
                    changed = True
                    continue
            rewritten = self._rewrite(stmts, i) if isinstance(stmt, IRConditional) else None
            if rewritten is None:
                new_statements.append(stmt)
                i += 1
                continue
            replacement, span = rewritten
            assert isinstance(stmt, IRConditional)
            arms = [*stmt.true_block.statements, *(stmt.false_block.statements if stmt.false_block else [])]
            replacement.adopt(*stmts[i : i + span], *arms)
            new_statements.append(replacement)
            i += span
            changed = True
        if changed:
            block.statements = new_statements


class IRBranchValueRecovery(_TemporaryUseRecovery):
    """Recover local expression results after the final temporary inliner."""

    def visit_block(self, block: IRBlock) -> None:
        out: List[IRStatement] = []
        for stmt in block.statements:
            if isinstance(stmt, IRConditional):
                # The last inliner may have removed a staged field read
                # between the guards. Retry only the bare nested case.
                cond = stmt.condition
                if (
                    isinstance(cond, IRBoolExpr)
                    and cond.op == IRBoolExpr.CompareType.GTE
                    and isinstance(cond.left, IRConst)
                    and cond.left.const_type == IRConst.ConstType.INT
                    and isinstance(cond.right, IRField)
                    and cond.right.get_type().kind.value == Type.Kind.I32.value
                    and stmt.true_block
                    and len(stmt.true_block.statements) == 1
                    and stmt.false_block
                    and stmt.false_block.statements
                ):
                    inner = stmt.true_block.statements[0]
                    if (
                        isinstance(inner, IRConditional)
                        and inner.true_block
                        and inner.false_block
                        and IRElseFlattener._first_op(stmt.false_block) is not None
                        and _ir_structurally_equal(stmt.false_block.statements, inner.true_block.statements)
                    ):
                        # The simple arm comparator does not handle a
                        # nested conditional. Require full tree equality,
                        # including the source positions of both copies.
                        inv = IRBoolExpr(self.func.code, IRBoolExpr.CompareType.LT, cond.left, cond.right)
                        inv.adopt(cond)
                        either = IRBoolExpr(self.func.code, IRBoolExpr.CompareType.OR, inv, inner.condition)
                        merged = IRConditional(self.func.code, either, inner.true_block, inner.false_block)
                        merged.adopt(stmt, inner)
                        stmt = merged
                self._array_fallback(stmt)
            if out and isinstance(out[-1], IRConditional) and isinstance(stmt, IRAssign):
                if self._join(out[-1], stmt):
                    stmt.adopt(out.pop())
            out.append(stmt)
        block.statements = out

    @staticmethod
    def _array_fallback(stmt: IRConditional) -> None:
        # A negated short circuit guarding a computation, with a single
        # array read as fallback. Preserve operand order under De Morgan.
        c = stmt.condition
        cmp = IRBoolExpr.CompareType
        if not (
            isinstance(c, IRBoolExpr)
            and c.op == cmp.AND
            and isinstance(c.left, IRBoolExpr)
            and c.left.op == cmp.ISFALSE
            and isinstance(c.right, IRBoolExpr)
            and c.right.op == cmp.ISFALSE
            and isinstance(c.left.left, IRLocal)
            and isinstance(c.right.left, IRField)
            and stmt.true_block
            and stmt.false_block
            and len(stmt.true_block.statements) > 1
            and len(stmt.false_block.statements) == 1
        ):
            return
        first = stmt.true_block.statements[0]
        last = stmt.true_block.statements[-1]
        fallback = stmt.false_block.statements[0]
        if not (
            isinstance(fallback, IRAssign)
            and isinstance(fallback.target, IRLocal)
            and isinstance(fallback.expr, IRArrayAccess)
            and isinstance(first, IRAssign)
            and isinstance(first.expr, IRArrayAccess)
            and isinstance(first.expr.array, IRLocal)
            and first.expr.array == fallback.expr.array
            and isinstance(first.expr.index, IRConst)
            and isinstance(fallback.expr.index, IRConst)
            and first.expr.index.const_type == fallback.expr.index.const_type == IRConst.ConstType.INT
            and first.expr.index.value == fallback.expr.index.value
            and isinstance(last, IRAssign)
            and last.target == fallback.target
        ):
            return
        stmt.condition = IRBoolExpr(
            c.code,
            cmp.OR,
            IRBoolExpr(c.code, cmp.ISTRUE, c.left.left),
            IRBoolExpr(c.code, cmp.ISTRUE, c.right.left),
        )
        stmt.true_block, stmt.false_block = stmt.false_block, stmt.true_block

    def _join(self, branch: IRConditional, use: IRAssign) -> bool:
        if not (
            isinstance(use.target, IRLocal)
            and branch.true_block
            and branch.false_block
            and len(branch.true_block.statements) == len(branch.false_block.statements) == 1
        ):
            return False
        yes, no = branch.true_block.statements[0], branch.false_block.statements[0]
        if not (
            isinstance(yes, IRAssign)
            and isinstance(no, IRAssign)
            and isinstance(yes.target, IRLocal)
            and yes.target == no.target
            and re.fullmatch(r"var[0-9]+", yes.target.name)
        ):
            return False
        temp = yes.target
        c = branch.condition
        # Keep conversions in their original lazy arms. The only consumer
        # must be the immediately following copy to another Float.
        numeric = (
            use.expr == temp
            and isinstance(yes.expr, IRCast)
            and isinstance(no.expr, IRLocal)
            and temp.get_type().kind.value == Type.Kind.F64.value
            and use.target.get_type().kind.value == Type.Kind.F64.value
            and yes.expr.get_type().kind.value == Type.Kind.F64.value
            and no.expr.get_type().kind.value == Type.Kind.F64.value
        )
        receiver = None
        if not numeric:
            # Null-preserving string conversion used as a receiver. Descend
            # only through casts and first arguments of direct calls. A literal
            # prefix of String.__add__ is the only allowed preceding argument.
            if not (
                isinstance(c, IRBoolExpr)
                and c.op == IRBoolExpr.CompareType.NULL
                and isinstance(c.left, IRLocal)
                and isinstance(yes.expr, IRConst)
                and yes.expr.const_type == IRConst.ConstType.NULL
                and isinstance(no.expr, IRCall)
                and self._direct(no.expr, "$Std.string")
                and no.expr.args == [c.left]
            ):
                return False
            node = use.expr
            while isinstance(node, IRCast):
                node = node.expr
            if not (isinstance(node, IRCall) and self._direct(node, "$Std.parseInt") and len(node.args) == 1):
                return False
            concat = node.args[0]
            if not (
                isinstance(concat, IRCall)
                and self._direct(concat, "$String.__add__")
                and len(concat.args) == 2
                and isinstance(concat.args[0], IRConst)
                and concat.args[0].const_type in (IRConst.ConstType.STRING, IRConst.ConstType.GLOBAL_STRING)
            ):
                return False
            receiver = concat.args[1]
            if not (
                isinstance(receiver, IRCall)
                and self._direct(receiver, "String.substr")
                and receiver.args
                and receiver.args[0] == temp
            ):
                return False
        if not self._only_refs(temp, 3):
            return False
        value = IRTernary(self.func.code, c, yes.expr, no.expr, temp.type)
        if receiver is None:
            use.expr = value
        else:
            receiver.args[0] = value
        return True

    def _direct(self, expr: IRExpression, name: str) -> bool:
        return (
            isinstance(expr, IRCall)
            and isinstance(expr.target, IRConst)
            and isinstance(expr.target.value, Function)
            and self.func.code.full_func_name(expr.target.value) == name
        )


class IRTernaryRecovery(TraversingIROptimizer):
    """Recovers the ternary operator from HL's statement-level conditional write.

    HashLink has no ternary opcode; `cond ? a : b` lowers to a full
    `if (cond) { x = a; } else { x = b; }` (or `if (cond) return a; else
    return b;`). When both branches are a single assignment to the *same*
    target, this rewrites the conditional into `x = (cond ? a : b)`; when both
    branches are a bare return, into `return (cond ? a : b)`. The result is an
    IRTernary expression — pseudo.py only renders it, no pattern matching
    there.

    Only runs when the two branch expressions are side-effect-free and the
    shared target is a plain local: the ternary evaluates both arms' reads
    unconditionally at the same point, so a throwing/calling arm would change
    behavior if moved out of its branch.
    """

    def visit_block(self, block: IRBlock) -> None:
        new_statements: List[IRStatement] = []
        i = 0
        statements = block.statements
        while i < len(statements):
            stmt = statements[i]
            # `x ?? default`: `if (x != null) { <yield x>; }` (empty else)
            # immediately followed by `<yield default>` at the same level.
            if i + 1 < len(statements):
                coal = self._try_null_coalesce(stmt, statements[i + 1])
                if coal is not None:
                    dbg_print(f"IRTernaryRecovery (??): {stmt} + {statements[i + 1]} -> {coal}")
                    new_statements.append(coal)
                    i += 2
                    continue
                # `cond ? a : b` with a fallthrough else: `if (cond) { return/
                # assign a; }` (empty else) then `return/assign b;`.
                fall = self._try_fallthrough_ternary(stmt, statements[i + 1])
                if fall is not None:
                    dbg_print(f"IRTernaryRecovery (fallthrough): {stmt} + {statements[i + 1]} -> {fall}")
                    new_statements.append(fall)
                    i += 2
                    continue
            # `if (v != null) { x = v; } else { x = d; }` is `x = v ?? d`.
            coal_else = self._try_null_coalesce_else(stmt)
            if coal_else is not None:
                dbg_print(f"IRTernaryRecovery (?? else): {stmt} -> {coal_else}")
                new_statements.append(coal_else)
                i += 1
                continue
            # `if (c) { v = A; } else { return B; } return v;` -> `return c ? A : B`
            # (and the mirror with the assign in the else). The temp is
            # compiler-generated (single assignment, immediately returned), so
            # folding it away is exact. Only pure arms.
            if i + 1 < len(statements):
                tail = self._try_conditional_return_temp(stmt, statements[i + 1])
                if tail is not None:
                    dbg_print(f"IRTernaryRecovery (return-temp): {stmt} + {statements[i + 1]} -> {tail}")
                    new_statements.append(tail)
                    i += 2
                    continue
            recovered = self._try_recover(stmt)
            if recovered is not None:
                dbg_print(f"IRTernaryRecovery: {stmt} -> {recovered}")
                new_statements.append(recovered)
            else:
                new_statements.append(stmt)
            i += 1
        block.statements = new_statements

    def _try_fallthrough_ternary(
        self, cond_stmt: IRStatement, fallthrough: IRStatement
    ) -> Optional[IRStatement]:
        """Recover `cond ? a : b` from `if (cond) { return/assign a; }` (empty
        else) immediately followed by `return/assign b`. This is the form HL
        emits when the false arm falls through rather than living in an
        explicit `else` block. Both arms must be pure (a throwing/calling arm
        moved out of its branch would change behavior)."""
        if not isinstance(cond_stmt, IRConditional):
            return None
        if cond_stmt.false_block and cond_stmt.false_block.statements:
            return None
        true_stmts = cond_stmt.true_block.statements if cond_stmt.true_block else []
        if len(true_stmts) != 1:
            return None
        in_branch = true_stmts[0]
        if isinstance(in_branch, IRReturn) and isinstance(fallthrough, IRReturn):
            if in_branch.value is None or fallthrough.value is None:
                return None
            if not (self._safe_arm(in_branch.value) and self._safe_arm(fallthrough.value)):
                return None
            # `return c` materialises its bool through a joined register; two
            # direct `return true` / `return false` arms are `if (c) return true;
            # return false;` in the source, and a recompile of `return c` would
            # change the CFG.
            if (
                self._bool_const(in_branch.value) is not None
                and self._bool_const(fallthrough.value) is not None
            ):
                return None
            expr = self._make_ternary(
                cond_stmt.condition, in_branch.value, fallthrough.value, self._type_index(in_branch.value)
            )
            out = IRReturn(self.func.code, expr)
            out.adopt(cond_stmt, fallthrough)
            return out
        if isinstance(in_branch, IRAssign) and isinstance(fallthrough, IRAssign):
            if not (
                isinstance(in_branch.target, IRLocal) and _same_value(in_branch.target, fallthrough.target)
            ):
                return None
            if not (self._safe_arm(in_branch.expr) and self._safe_arm(fallthrough.expr)):
                return None
            expr = self._make_ternary(
                cond_stmt.condition, in_branch.expr, fallthrough.expr, in_branch.target.type
            )
            out = IRAssign(self.func.code, in_branch.target, expr)
            return out
        return None

    def _try_conditional_return_temp(
        self, stmt: IRStatement, following: IRStatement
    ) -> Optional[IRStatement]:
        """Recover `if (c) { v = A; } else { return B; } return v;` into
        `return c ? A : B` (and the mirror with the assign in the else).

        The temp `v` is compiler-generated — assigned exactly once in the
        branch and read only by the trailing return — so folding it away is
        exact. Both produced arms must be pure.
        """
        if not isinstance(stmt, IRConditional) or not isinstance(following, IRReturn):
            return None
        if following.value is None:
            return None
        true_stmts = stmt.true_block.statements if stmt.true_block else []
        false_stmts = stmt.false_block.statements if stmt.false_block else []
        if len(true_stmts) != 1 or len(false_stmts) != 1:
            return None
        t, f = true_stmts[0], false_stmts[0]
        # Identify the assigning branch and the returning branch.
        assign_side: Optional[IRAssign] = None
        return_side: Optional[IRReturn] = None
        assign_is_true = False
        if isinstance(t, IRAssign) and isinstance(f, IRReturn):
            assign_side, return_side, assign_is_true = t, f, True
        elif isinstance(f, IRAssign) and isinstance(t, IRReturn):
            assign_side, return_side, assign_is_true = f, t, False
        else:
            return None
        if return_side.value is None:
            return None
        # The assign target must be a compiler temp (`varN`) read only by the
        # trailing return — an explicit user variable stays an assignment.
        target = assign_side.target
        if not (isinstance(target, IRLocal) and target.name.startswith("var") and target.name[3:].isdigit()):
            return None
        if not _same_value(following.value, target):
            return None
        if not (self._safe_arm(assign_side.expr) and self._safe_arm(return_side.value)):
            return None
        then_expr = assign_side.expr if assign_is_true else return_side.value
        else_expr = return_side.value if assign_is_true else assign_side.expr
        expr = self._make_ternary(stmt.condition, then_expr, else_expr, self._type_index(then_expr))
        out = IRReturn(self.func.code, expr)
        out.adopt(stmt, following)
        return out

    def _try_null_coalesce(self, cond_stmt: IRStatement, fallthrough: IRStatement) -> Optional[IRStatement]:
        """Recover `value ?? default` from `if (value != null) { return/assign
        value; }` (empty else) followed by `return/assign default`."""
        if not isinstance(cond_stmt, IRConditional):
            return None
        cond = cond_stmt.condition
        if not (isinstance(cond, IRBoolExpr) and cond.op == IRBoolExpr.CompareType.NOT_NULL):
            return None
        true_stmts = cond_stmt.true_block.statements if cond_stmt.true_block else []
        if len(true_stmts) != 1:
            return None
        if cond_stmt.false_block and cond_stmt.false_block.statements:
            return None
        value = cond.left
        if value is None:
            return None
        in_branch = true_stmts[0]
        # Match `return value;` / `x = value;` in the branch against the
        # fallthrough `return default;` / `x = default;`.
        if isinstance(in_branch, IRReturn) and isinstance(fallthrough, IRReturn):
            if in_branch.value is None or fallthrough.value is None:
                return None
            if not _same_value(self._unwrap_value(in_branch.value), self._unwrap_value(value)):
                return None
            if not self._safe_arm(value) or not self._safe_arm(fallthrough.value):
                return None
            coal = IRNullCoalesce(
                self.func.code, in_branch.value, fallthrough.value, self._type_index(in_branch.value)
            )
            out = IRReturn(self.func.code, coal)
            out.adopt(cond_stmt, fallthrough)
            return out
        if isinstance(in_branch, IRAssign) and isinstance(fallthrough, IRAssign):
            if not _same_value(in_branch.target, fallthrough.target):
                return None
            if not isinstance(fallthrough.target, IRLocal):
                return None
            if not _same_value(self._unwrap_value(in_branch.expr), self._unwrap_value(value)):
                return None
            if not self._safe_arm(value) or not self._safe_arm(fallthrough.expr):
                return None
            coal = IRNullCoalesce(self.func.code, value, fallthrough.expr, fallthrough.target.type)
            out = IRAssign(self.func.code, fallthrough.target, coal)
            out.adopt(cond_stmt, fallthrough)
            out._no_user_inline = True
            return out
        return None

    def _try_null_coalesce_else(self, cond_stmt: IRStatement) -> Optional[IRStatement]:
        """Recover `x = value ?? default` from `if (value != null) { x = value; } else { x = default; }`.

        The compiler lowers `??` to a conditional whose both arms write the same local; the
        arm that reads the tested value must match it exactly, as in `_try_null_coalesce`.
        """
        if not isinstance(cond_stmt, IRConditional):
            return None
        cond = cond_stmt.condition
        if not (isinstance(cond, IRBoolExpr) and cond.op == IRBoolExpr.CompareType.NOT_NULL):
            return None
        true_stmts = cond_stmt.true_block.statements if cond_stmt.true_block else []
        false_stmts = cond_stmt.false_block.statements if cond_stmt.false_block else []
        if len(true_stmts) != 1 or len(false_stmts) != 1:
            return None
        value = cond.left
        if value is None:
            return None
        in_branch, else_branch = true_stmts[0], false_stmts[0]
        if not (isinstance(in_branch, IRAssign) and isinstance(else_branch, IRAssign)):
            return None
        if not isinstance(else_branch.target, IRLocal):
            return None
        if not _same_value(in_branch.target, else_branch.target):
            return None
        # Exact match: a cast here may change the value (`Std.int(v)`), so it is not `v ?? d`.
        if not _same_value(in_branch.expr, value):
            return None
        # The default arm runs only when the value is null in both forms, so it may read or call.
        if not self._safe_arm(value):
            return None
        coal = IRNullCoalesce(self.func.code, value, else_branch.expr, else_branch.target.type)
        out = IRAssign(self.func.code, else_branch.target, coal)
        out.adopt(cond_stmt)
        out._no_user_inline = True
        return out

    def _unwrap_value(self, expr: IRExpression) -> IRExpression:
        """Strip representation casts so `(T)v` matches the tested `v`."""
        while isinstance(expr, IRCast):
            expr = expr.expr
        return expr

    def _bool_const(self, expr: IRExpression) -> Optional[bool]:
        """The boolean literal an arm is, if it is one."""
        if isinstance(expr, IRConst) and expr.const_type == IRConst.ConstType.BOOL:
            return bool(expr.value)
        return None

    def _make_ternary(
        self, cond: IRExpression, then_expr: IRExpression, else_expr: IRExpression, result_type: "tIndex"
    ) -> IRExpression:
        """Build a ternary, collapsing the redundant boolean forms:
        `cond ? true : false` is just `cond`, and `cond ? false : true` is
        `!cond` (inverting a comparison in place where possible)."""
        t_bool = self._bool_const(then_expr)
        f_bool = self._bool_const(else_expr)
        if t_bool is not None and f_bool is not None and t_bool != f_bool:
            if t_bool:  # cond ? true : false  ==  cond
                return cond
            # cond ? false : true  ==  !cond — invert a comparison in place.
            if isinstance(cond, IRBoolExpr) and cond.op in (
                IRBoolExpr.CompareType.LT,
                IRBoolExpr.CompareType.LTE,
                IRBoolExpr.CompareType.GT,
                IRBoolExpr.CompareType.GTE,
                IRBoolExpr.CompareType.EQ,
                IRBoolExpr.CompareType.NEQ,
                IRBoolExpr.CompareType.NULL,
                IRBoolExpr.CompareType.NOT_NULL,
                IRBoolExpr.CompareType.ULT,
                IRBoolExpr.CompareType.UGTE,
                IRBoolExpr.CompareType.NOT_LT,
                IRBoolExpr.CompareType.NOT_LTE,
                IRBoolExpr.CompareType.NOT_GT,
                IRBoolExpr.CompareType.NOT_GTE,
            ):
                inverted = copy.copy(cond)
                inverted.invert()
                return inverted
            return IRNot(self.func.code, cond)
        return IRTernary(self.func.code, cond, then_expr, else_expr, result_type)

    def _try_recover(self, stmt: IRStatement) -> Optional[IRStatement]:
        if not isinstance(stmt, IRConditional):
            return None
        true_stmts = stmt.true_block.statements if stmt.true_block else []
        false_stmts = stmt.false_block.statements if stmt.false_block else []
        if len(true_stmts) != 1 or len(false_stmts) != 1:
            return None
        t, f = true_stmts[0], false_stmts[0]
        # A nested `if` arm that is itself a recovered ternary (an `else if`
        # chain) is folded first: pre-order traversal reaches this outer
        # statement before its nested block has been rewritten. A folded arm
        # already had its own arms checked, and its condition is evaluated only
        # in this branch, exactly as in the original, so it is not re-checked.
        t_checked = f_checked = False
        if isinstance(t, IRConditional):
            folded_t = self._try_recover(t)
            if folded_t is not None:
                t, t_checked = folded_t, True
        if isinstance(f, IRConditional):
            folded_f = self._try_recover(f)
            if folded_f is not None:
                f, f_checked = folded_f, True

        # if (cond) return a; else return b;  ->  return (cond ? a : b)
        if (
            isinstance(t, IRReturn)
            and isinstance(f, IRReturn)
            and t.value is not None
            and f.value is not None
        ):
            if (t_checked or self._safe_arm(t.value)) and (f_checked or self._safe_arm(f.value)):
                expr = self._make_ternary(stmt.condition, t.value, f.value, self._type_index(t.value))
                out = IRReturn(self.func.code, expr)
                out.adopt(stmt)
                return out
            return None

        # if (cond) { x = a; } else { x = b; }  ->  x = (cond ? a : b)
        if not (isinstance(t, IRAssign) and isinstance(f, IRAssign)):
            return None
        if not (isinstance(t.target, IRLocal) and _same_value(t.target, f.target)):
            return None
        if not ((t_checked or self._safe_arm(t.expr)) and (f_checked or self._safe_arm(f.expr))):
            return None
        # `c ? a : b` writes one temp in its arms and copies it into the variable once
        # after the join; `if (c) { x = a; } else { x = b; }` copies in each arm, so
        # a ternary would add a join block the original did not have.
        if not (t_checked or f_checked) and self._copies_into(t, t.target) and self._copies_into(f, t.target):
            return None
        # The shared target's declared type is the ternary's result type.
        expr = self._make_ternary(stmt.condition, t.expr, f.expr, t.target.type)
        out = IRAssign(self.func.code, t.target, expr)
        out.adopt(stmt)
        # let constants fold into the ternary's condition.
        out._no_user_inline = True
        return out

    def _copies_into(self, assign: IRAssign, target: IRLocal) -> bool:
        """Whether `assign` came from a `Mov` into `target`'s register (a named variable
        written from a temp), as opposed to computing straight into it."""
        ops = self.func.ops
        return any(
            0 <= idx < len(ops) and ops[idx].op == "Mov" and ops[idx].df["dst"].value == target.reg_idx
            for idx in assign.src_op_idxs
        )

    def _type_index(self, expr: IRExpression) -> "tIndex":
        """Resolve an expression's type back to its tIndex (identity search over
        the code's type table). Return arms are expressions, not locals, so we
        can't read `.type` off them directly."""
        from ...core import tIndex

        resolved = expr.get_type()
        for idx, t in enumerate(self.func.code.types):
            if t is resolved:
                return tIndex(idx)
        # Unresolvable (shouldn't happen for value-returning arms); Bool is the
        # safest ternary default.
        return tIndex(
            next(i for i, t in enumerate(self.func.code.types) if t.kind.value == Type.Kind.BOOL.value)
        )

    def _safe_arm(self, expr: IRExpression) -> bool:
        """Whether a branch arm can be hoisted into an unconditional ternary
        operand — pure, with no calls/allocation/throwing reads."""
        return not _has_observable_effects(expr)


class IRArrayGrowGuardEliminator(TraversingIROptimizer):
    """
    Removes `if (idx >= arr.length) arr.__expand(idx);` guards.

    HL's compiler emits this guard in front of *every* bracket write to a
    typed array (`arr[idx] = value;`), growing the backing storage first if
    needed. `__expand` isn't a real method of `Array<T>` though — it only
    exists on the internal ArrayBytes_T/ArrayObj implementation classes —
    so rendering this guard literally produces Haxe that doesn't compile.
    Since the guard is implied by (and always paired with) an ordinary
    bracket write, it's safe to drop unconditionally rather than try to
    render it.
    """

    def visit_block(self, block: IRBlock) -> None:
        new_statements = []
        guard_removed = False

        for stmt in block.statements:
            if isinstance(stmt, IRConditional) and not (stmt.false_block and stmt.false_block.statements):
                true_stmts = stmt.true_block.statements if stmt.true_block else []
                if (
                    len(true_stmts) == 1
                    and isinstance(true_stmts[0], IRCall)
                    and isinstance(true_stmts[0].target, IRConst)
                    and isinstance(true_stmts[0].target.value, Function)
                    and self.func.code.partial_func_name(true_stmts[0].target.value) == "__expand"
                    # Only the array implementation's own `__expand` is a compiler guard: another
                    # class's (`BytesBuffer`) is an inline method's real source.
                    and self.func.code.full_func_name(true_stmts[0].target.value).startswith("hl.types.Array")
                    # Keep the guard when __expand is called on `this`: that's the
                    # array impl class's own setDyn body (real source), not a
                    # compiler-inserted guard fronting a user's `arr[i] = v`.
                    and not (
                        true_stmts[0].args
                        and isinstance(true_stmts[0].args[0], IRLocal)
                        and true_stmts[0].args[0].name == "this"
                    )
                ):
                    if DEBUG:
                        dbg_print(f"IRArrayGrowGuardEliminator: Removing __expand guard: {stmt}")
                    guard_removed = True
                    continue
            new_statements.append(stmt)

        if guard_removed:
            new_statements = self._fold_backing_array(new_statements)
        block.statements = new_statements

    def _fold_backing_array(self, statements: List[IRStatement]) -> List[IRStatement]:
        """`t = arr.array; ...; t[i] = v` (what is left of a bracket write once its guard is gone) is
        `arr[i] = v`: written through the backing array it would skip the growing the guard did. The
        statements between only compute the value, so the read of `arr.array` can move down to the store."""
        folded = list(statements)
        index = 0
        while index < len(folded):
            stmt = folded[index]
            if (
                isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and isinstance(stmt.expr, IRField)
                and stmt.expr.field_name == "array"
                and stmt.target.reg_idx is not None
                and stmt.target.reg_idx not in self.func._user_reg_indices
            ):
                # The temp is the backing array of one write: nothing after it may read it, and the
                # statements between only compute the value.
                at = next(
                    (
                        k
                        for k in range(index + 1, len(folded))
                        if isinstance(folded[k], IRAssign)
                        and isinstance(cast(IRAssign, folded[k]).target, IRArrayAccess)
                        and cast(IRArrayAccess, cast(IRAssign, folded[k]).target).array == stmt.target
                    ),
                    None,
                )
                store = cast(IRAssign, folded[at]) if at is not None else None
                if (
                    store is not None
                    and isinstance(store.target, IRArrayAccess)
                    and all(
                        _count_mentions(folded[k], stmt.target) == 0
                        for k in range(index + 1, at or 0)
                        if k != at
                    )
                    and all(_count_mentions(later, stmt.target) == 0 for later in folded[(at or 0) + 1 :])
                    and _count_mentions(store.expr, stmt.target) == 0
                    and _count_mentions(store.target.index, stmt.target) == 0
                ):
                    store.target.array = stmt.expr
                    store.adopt(stmt)
                    del folded[index]
                    continue
            index += 1
        return folded


class IRArrayObjBoundsCheckCollapser(TraversingIROptimizer):
    """
    Collapses HL's compiler-emitted null-safe bounds check for reading an
    `Array<T>` of objects (backed by ArrayObj) into a plain bracket access:

        if (idx >= arr.length) x = null; else x = (T) arr.array[idx];
        ->
        x = arr[idx];

    `.array` is ArrayObj's internal backing-storage field — not a real,
    user-visible field of `Array<T>` — so rendering it literally produces
    Haxe that doesn't recompile. The collapse is semantics-preserving:
    Haxe's `Array<T>.__get` already returns null for an out-of-range index,
    which is exactly what the guard being removed was open-coding.
    """

    def visit_block(self, block: IRBlock) -> None:
        changed = True
        while changed:
            changed = False
            stmts = block.statements
            for idx, stmt in enumerate(stmts):
                match = self._try_collapse(stmts, idx)
                if match is None:
                    continue
                assign, consumed = match
                if DEBUG:
                    dbg_print(f"IRArrayObjBoundsCheckCollapser: {stmt} -> {assign}")
                block.statements = [
                    assign if k == idx else s for k, s in enumerate(stmts) if k == idx or k not in consumed
                ]
                changed = True
                break

    def _is_temp(self, local: IRLocal) -> bool:
        return local.reg_idx is not None and local.reg_idx not in self.func._user_reg_indices

    def _is_guard_default(self, expr: IRExpression) -> bool:
        """The value HL substitutes for an out-of-range read.

        Object arrays yield null; the primitive `ArrayBytes` specializations
        yield the element type's zero. Haxe's own `Array<T>` accessor returns
        exactly the same value, which is what makes dropping the guard safe.
        """
        if not isinstance(expr, IRConst):
            return False
        if expr.const_type == IRConst.ConstType.NULL:
            return True
        value = expr.value
        value = getattr(value, "value", value)
        return value in (0, 0.0, False)

    def _resolve(self, expr: IRExpression, defs: Dict[str, IRExpression]) -> IRExpression:
        """See through the temps HL hoists the guard's operands into."""
        seen: Set[int] = set()
        while isinstance(expr, IRLocal) and expr.name in defs and id(expr) not in seen:
            seen.add(id(expr))
            expr = defs[expr.name]
        return expr

    def _outer_defs(self, stmts: List[IRStatement], idx: int) -> Dict[str, IRExpression]:
        """Temp definitions visible to the guard, nearest definition winning."""
        defs: Dict[str, IRExpression] = {}
        for stmt in stmts[:idx]:
            if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal):
                if self._is_temp(stmt.target):
                    defs[stmt.target.name] = stmt.expr
                else:
                    defs.pop(stmt.target.name, None)
        return defs

    def _array_base(self, expr: IRExpression, defs: Dict[str, IRExpression]) -> Optional[IRExpression]:
        """The `Array<T>` an indexed access ultimately targets.

        Object arrays index HL's internal `.array` storage (and the primitive
        specializations their `.bytes`), reached either inline or through a
        temp. Anything else is already the array itself and must stay as
        written — resolving it further would name whatever expression the
        array happened to come from.
        """
        if isinstance(expr, IRField) and expr.field_name in ("array", "bytes"):
            return expr.target
        if isinstance(expr, IRLocal):
            resolved = self._resolve(expr, defs)
            if isinstance(resolved, IRField) and resolved.field_name in ("array", "bytes"):
                return resolved.target
            return expr
        return None

    def _try_collapse(self, stmts: List[IRStatement], idx: int) -> Optional[Tuple[IRStatement, Set[int]]]:
        stmt = stmts[idx]
        if not isinstance(stmt, IRConditional):
            return None
        cond = stmt.condition
        if not (
            isinstance(cond, IRBoolExpr)
            and cond.op in (IRBoolExpr.CompareType.GTE, IRBoolExpr.CompareType.UGTE)
        ):
            return None

        true_stmts = stmt.true_block.statements if stmt.true_block else []
        false_stmts = stmt.false_block.statements if stmt.false_block else []
        if len(true_stmts) != 1 or not false_stmts:
            return None
        true_stmt, last_false = true_stmts[0], false_stmts[-1]
        if not (isinstance(true_stmt, IRAssign) and isinstance(last_false, IRAssign)):
            return None
        if not self._is_guard_default(true_stmt.expr):
            return None
        if not _structurally_equal(true_stmt.target, last_false.target):
            return None

        outer_defs = self._outer_defs(stmts, idx)
        # The taken branch materializes the element through its own temps
        # (backing storage, raw element, cast); every one of them must be a
        # temp definition, or this is not compiler-emitted guard code.
        branch_defs = dict(outer_defs)
        for inner in false_stmts[:-1]:
            if not (
                isinstance(inner, IRAssign)
                and isinstance(inner.target, IRLocal)
                and self._is_temp(inner.target)
            ):
                return None
            branch_defs[inner.target.name] = inner.expr

        cast_elem_type: Optional[tIndex] = None
        value = self._resolve(last_false.expr, branch_defs)
        while isinstance(value, IRCast):
            cast_elem_type = value.target_type_idx
            value = self._resolve(value.expr, branch_defs)
        if not isinstance(value, IRArrayAccess):
            return None
        # Without a cast the element has the type the raw read gave it (a Float array's `F64`).
        cast_elem_type = cast_elem_type or value.elem_type_idx

        if cond.left is None or cond.right is None:
            return None
        base = self._array_base(value.array, branch_defs)
        length = self._resolve(cond.right, outer_defs)
        if base is None or not (isinstance(length, IRField) and length.field_name == "length"):
            return None
        if not _structurally_equal(length.target, base):
            return None
        if not _structurally_equal(
            self._resolve(cond.left, outer_defs), self._resolve(value.index, branch_defs)
        ):
            return None

        new_access = IRArrayAccess(self.func.code, base, value.index, cast_elem_type)
        assign = IRAssign(self.func.code, true_stmt.target, new_access)
        assign.adopt(stmt, *false_stmts)
        # The hoisted length read exists only for the guard; drop it when the
        # collapsed access is its last reader.
        consumed: Set[int] = set()
        if isinstance(cond.right, IRLocal) and self._is_temp(cond.right):
            length_def = self._last_def(stmts, idx, cond.right)
            if length_def is not None and not self._read_after(stmts, idx, cond.right):
                consumed.add(length_def)
                assign.adopt(stmts[length_def])
        return assign, consumed

    def _last_def(self, stmts: List[IRStatement], before: int, local: IRLocal) -> Optional[int]:
        for k in range(before - 1, -1, -1):
            s = stmts[k]
            if isinstance(s, IRAssign) and isinstance(s.target, IRLocal) and s.target == local:
                return k
        return None

    def _read_after(self, stmts: List[IRStatement], idx: int, local: IRLocal) -> bool:
        used: Set[str] = set()
        for stmt in stmts[idx + 1 :]:
            if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal) and stmt.target == local:
                self._collect_used_in_expr(stmt.expr, used)
                return local.name in used
            self._collect_used_in_stmt(stmt, used)
            if local.name in used:
                return True
        return False

    def _collect_used_in_stmt(self, stmt: IRStatement, used: Set[str]) -> None:
        if isinstance(stmt, IRLocal):
            used.add(stmt.name)
        for child in stmt.get_children():
            self._collect_used_in_stmt(child, used)

    def _collect_used_in_expr(self, expr: IRExpression, used: Set[str]) -> None:
        self._collect_used_in_stmt(expr, used)


class IRArrayGuardResidueEliminator(TraversingIROptimizer):
    """
    Drops the storage reads left behind by a collapsed array access guard.

    Writing `a[i] = v` lowers to a capacity check that reads `a.length` and
    `a.bytes` (or `.array`) before the store. Once the store itself is
    recovered, those reads have no reader left, but dead-store elimination
    keeps them as bare statements because a field read on a null receiver
    faults. That fault is not lost by dropping them: the access that follows
    dereferences the very same array, in the same order.
    """

    _STORAGE_FIELDS = ("length", "bytes", "array")
    _FAULTING_OPS = (
        IRArithmetic.ArithmeticType.SDIV,
        IRArithmetic.ArithmeticType.UDIV,
        IRArithmetic.ArithmeticType.SMOD,
        IRArithmetic.ArithmeticType.UMOD,
    )

    def visit_block(self, block: IRBlock) -> None:
        statements = block.statements
        kept = [stmt for idx, stmt in enumerate(statements) if not self._is_residue(statements, idx)]
        if len(kept) != len(statements):
            block.statements = kept

    def _is_residue(self, stmts: List[IRStatement], idx: int) -> bool:
        bases = self._storage_bases(stmts[idx])
        return bool(bases) and all(self._faults_later(stmts, idx, base) for base in bases)

    def _storage_bases(self, expr: IRStatement) -> Optional[List[IRLocal]]:
        """The receivers of the storage reads `expr` consists of, if that's all it does.

        Integer arithmetic over them (the shifted element offset `a.length << 2`) is
        residue too; division is not, since it can fault on its own.
        """
        if isinstance(expr, IRField):
            if expr.field_name in self._STORAGE_FIELDS and isinstance(expr.target, IRLocal):
                return [expr.target]
            return None
        if isinstance(expr, IRArithmetic) and expr.op not in self._FAULTING_OPS:
            left, right = self._operand_bases(expr.left), self._operand_bases(expr.right)
            if left is None or right is None:
                return None
            return left + right
        return None

    def _operand_bases(self, expr: IRExpression) -> Optional[List[IRLocal]]:
        if isinstance(expr, IRLocal) or (isinstance(expr, IRConst) and not _has_observable_effects(expr)):
            return []
        return self._storage_bases(expr)

    def _faults_later(self, stmts: List[IRStatement], idx: int, base: IRLocal) -> bool:
        for later in stmts[idx + 1 :]:
            if self._dereferences(later, base):
                return True
            if self._reassigns(later, base):
                return False
        return False

    def _dereferences(self, stmt: IRStatement, base: IRLocal) -> bool:
        """Whether `stmt` faults on the same null receiver this read would."""
        if isinstance(stmt, IRArrayAccess) and _structurally_equal(stmt.array, base):
            return True
        if isinstance(stmt, IRField) and _structurally_equal(stmt.target, base):
            return True
        if isinstance(stmt, IRAssign):
            return self._dereferences(stmt.target, base) or self._dereferences(stmt.expr, base)
        if isinstance(stmt, IRBlock):
            # A nested block only runs conditionally; it cannot stand in for
            # the fault this statement would raise unconditionally.
            return False
        return any(self._dereferences(child, base) for child in stmt.get_children())

    def _reassigns(self, stmt: IRStatement, base: IRLocal) -> bool:
        if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal):
            return stmt.target == base
        return False


def _is_closure_producing_field(expr: IRExpression) -> bool:
    """True if `expr` is a field read whose value is a function/method.

    `obj.method` allocates a fresh bound-closure object on every evaluation
    (HL's InstanceClosure), unlike a data field read which just observes a
    value — so two syntactically identical `obj.method` reads are NOT the
    same value and must never be deduplicated to one.
    """
    if not isinstance(expr, IRField):
        return False
    try:
        kind = expr.get_type().kind.value
    except Exception:
        return False
    return kind in (Type.Kind.FUN.value, Type.Kind.METHOD.value)


class IRRedundantRecomputeEliminator(_ReferenceAwareOptimizer):
    """
    Rewrites `t1 = E; t2 = E;` (the same expression recomputed verbatim in the
    very next statement) into `t1 = E; t2 = t1;`.

    This undoes copy-propagation's effect on a `temp = expr; user = temp;`
    pattern when it inlined `expr` into the second assignment instead of
    leaving a plain copy: HashLink's own compiler always lowers compound
    assignment (`x += n`) to exactly that compute-then-copy shape (`Add`
    then `Mov`), so re-expanding the second assignment into a fresh `Add`
    produces extra opcodes that don't exist in the original bytecode.
    """

    def visit_block(self, block: IRBlock) -> None:
        new_statements: List[IRStatement] = []
        i = 0
        stmts = block.statements
        while i < len(stmts):
            stmt = stmts[i]
            nxt = stmts[i + 1] if i + 1 < len(stmts) else None
            if (
                nxt is not None
                and isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and isinstance(nxt, IRAssign)
                and isinstance(nxt.target, IRLocal)
                and nxt.target != stmt.target
                and not isinstance(stmt.expr, (IRLocal, IRConst))
                and not _has_observable_effects(stmt.expr)
                and not _is_closure_producing_field(stmt.expr)
                and _structurally_equal(stmt.expr, nxt.expr)
                # `v = v + 1; w = v + 1` is not a recompute: `v` changed in between
                and not _mentions_local(stmt.expr, stmt.target)
            ):
                new_statements.append(stmt)
                new_statements.append(IRAssign(self.func.code, nxt.target, stmt.target).adopt(nxt))
                i += 2
                continue
            # `t = E; return E;` (or throw) — the terminator re-evaluates E
            # independently rather than reading t (e.g. left over from a
            # condition check that reused the checked value), so t's
            # assignment is pure overhead. Safe regardless of whether t is
            # used elsewhere: a return ends this path, so nothing after it
            # on this path could have read t anyway.
            if (
                nxt is not None
                and isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and not self._is_address_taken(stmt.target)
                and not _has_observable_effects(stmt.expr)
                and not isinstance(stmt.expr, (IRLocal, IRConst))
                and isinstance(nxt, (IRReturn, IRThrow))
                and nxt.value is not None
                and _structurally_equal(stmt.expr, nxt.value)
            ):
                nxt.adopt(stmt)  # stmt is dropped; nxt (return/throw) is kept as-is below
                i += 1
                continue
            new_statements.append(stmt)
            i += 1
        block.statements = new_statements


class IRBlockFlattener(TraversingIROptimizer):
    """
    Flattens nested IRBlock structures. For example, an IRBlock child of another IRBlock
    will have its statements merged into the parent IRBlock. This simplifies the IR by
    removing unnecessary layers of blocks.

    This optimizer works by ensuring that any IRBlock child of a currently visited IRBlock
    is itself visited (and thus potentially flattened internally) before its statements
    are pulled up into the parent.
    """

    def visit_block(self, block: IRBlock) -> None:
        original_statements = list(block.statements)
        new_statements: List[IRStatement] = []

        made_structural_change = False

        for stmt in original_statements:
            if isinstance(stmt, IRBlock):
                self.visit(stmt)

                new_statements.extend(stmt.statements)
                made_structural_change = True
            else:
                new_statements.append(stmt)

        if made_structural_change or new_statements != original_statements:
            block.statements = new_statements
            dbg_print(
                f"IRBlockFlattener: Processed block. Original item count: {len(original_statements)}, New item count: {len(new_statements)}"
            )


def default_arg_regs(code: Bytecode, func: Function) -> Dict[int, Opcode]:
    """Parameter registers `func` gives a default value, with the opcode that
    loads each default.

    HL passes an optional basic-typed argument (`flag = false`) as an `hl.Ref`
    and opens the function with `if (flag == null) v = false else v = *flag`
    for each one, in order. Nothing else reads the reference: the register
    may be reused afterwards, but written before it is read.
    """
    from ..function import _op_reads, _op_writes

    fun_type = func.type.resolve(code).definition
    arity = len(fun_type.args) if isinstance(fun_type, Fun) else 0
    ops = func.ops
    found: Dict[int, Opcode] = {}
    i = 0
    while i + 2 < len(ops):
        test, load, skip = ops[i : i + 3]
        loaded = load.df.get("dst")
        if (
            test.op == "JNotNull"
            and test.df["offset"].value == 2
            and test.df["reg"].value < arity
            and loaded is not None
            and loaded.value != test.df["reg"].value
            and skip.op in ("Mov", "ToDyn")
            and skip.df["dst"].value == test.df["reg"].value
            and skip.df["src"].value == loaded.value
        ):
            # A default of a reference type (`s = ""`) is set in place, and comes before or between
            # the ones that open on a reference. An enum-typed parameter takes the constructor
            # constant itself (`pos: Direction = Direction.Down`), read with GetGlobal and copied
            # into the parameter with no Unref arm; it is a default like the others.
            if _enum_global_default(code, load):
                found[test.df["reg"].value] = load
            i += 3
            continue
        if i + 4 > len(ops):
            break
        unref = ops[i + 3]
        if not (
            test.op == "JNotNull"
            and test.df["offset"].value == 2
            and test.df["reg"].value < arity
            and load.op in ("Int", "Float", "Bool")
            and skip.op == "JAlways"
            and skip.df["offset"].value == 1
            and unref.op == "Unref"
            and unref.df["src"].value == test.df["reg"].value
            and unref.df["dst"].value == load.df["dst"].value
        ):
            break
        found[test.df["reg"].value] = load
        i += 4
    # Only a dereferenced parameter must be dead. An enum is read in place.
    pending = {reg for reg, load in found.items() if load.op != "GetGlobal"}
    while pending and i < len(ops):
        op = ops[i]
        i += 1
        read = pending.intersection(_op_reads(op))
        if read:
            for reg in read:
                del found[reg]
            pending -= read
        pending.discard(_op_writes(op))
    return found


def _enum_global_default(code: Bytecode, load: Opcode) -> bool:
    """Whether `load` is a `GetGlobal` of a parameterless enum constructor —
    the constant a `pos: Direction = Direction.Down` default compiles to."""
    from ..function import _cached_enum_global_map

    return load.op == "GetGlobal" and load.df["global"].value in _cached_enum_global_map(code)


def overriding_default_arg_regs(code: Bytecode, func: Function) -> Dict[int, Tuple[Function, Opcode]]:
    """The defaults of an abstract method, which has none of its own: it is declared with
    plain basic parameters, but the implementations that override it take each optional
    one by reference and open with the check giving the default. Each is `(implementation,
    the opcode loading it)`, from the first override giving one."""
    return _overriding_defaults(code, func)


def _abstract_stub(func: Function) -> bool:
    # An abstract method's body is `throw null`.
    return len(func.ops) == 2 and func.ops[0].op == "Null" and func.ops[1].op == "Throw"


def _overriding_defaults(code: Bytecode, func: Function) -> Dict[int, Tuple[Function, Opcode]]:
    if not _abstract_stub(func):
        return {}
    wanted = set(range(1, 16))
    owner = next(
        (
            obj
            for typ in code.types
            if isinstance(obj := typ.definition, Obj)
            and any(proto.findex.value == func.findex.value for proto in obj.protos)
        ),
        None,
    )
    if owner is None:
        return {}
    name = code.partial_func_name(func)
    found: Dict[int, Tuple[Function, Opcode]] = {}
    for typ in code.types:
        obj = typ.definition
        if not isinstance(obj, Obj) or obj is owner:
            continue
        current, hops = obj, 0
        while current.super is not None and current.super.value >= 0 and hops < 64 and current is not owner:
            parent = current.super.resolve(code).definition
            if not isinstance(parent, Obj):
                break
            current, hops = parent, hops + 1
        if current is not owner:
            continue
        for proto in obj.protos:
            impl = proto.findex.resolve(code)
            if proto.name.resolve(code) != name or not isinstance(impl, Function):
                continue
            for reg, load in default_arg_regs(code, impl).items():
                if reg in wanted:
                    found.setdefault(reg, (impl, load))
    return found


def nullable_basic_name(code: Bytecode, typ: Type) -> str:
    """The name of `typ`, or of the type a `Null<T>` wraps: what Haxe unifies the value with."""
    definition = typ.definition
    if isinstance(definition, Null):
        typ = definition.type.resolve(code)
    return disasm.type_name(code, typ)


def optional_basic_name(code: Bytecode, definition: Any) -> str:
    """The basic type an optional parameter whose type is `definition` holds (an `hl.Ref` or a `Null`), else ''."""
    if isinstance(definition, (Ref, Null)):
        return disasm.type_name(code, definition.type.resolve(code))
    return ""


def default_arg_value(code: Bytecode, load: Opcode) -> "IRConst | IREnumConstruct":
    """The constant a default-argument prologue's `load` writes.

    For a `GetGlobal` of a parameterless enum constructor this is an
    `IREnumConstruct` for that constructor, which renders as
    `EnumName.Constructor` — the spelling a `pos: Direction = Direction.Down`
    default takes."""
    if load.op == "GetGlobal":
        from ..function import _cached_enum_global_map

        construct_name, enum_type_idx = _cached_enum_global_map(code)[load.df["global"].value]
        return IREnumConstruct(code, construct_name, [], enum_type_idx)
    if load.op == "Bool":
        return IRConst(code, IRConst.ConstType.BOOL, value=load.df["value"].value)
    const_type = IRConst.ConstType.INT if load.op == "Int" else IRConst.ConstType.FLOAT
    return IRConst(code, const_type, load.df["ptr"])


class IRNullableDefaultRecovery(IROptimizer):
    """
    Recovers the default of an optional parameter that is held boxed or by
    reference-type (`?p = 10`, `s = "x"`): the compiler opens the function with
    `if (p == null) p = K`, which source code cannot spell as an assignment
    without changing the opcodes, but a default argument gives back exactly.
    """

    def optimize(self) -> None:
        fun_type = self.func.func.type.resolve(self.func.code).definition
        if not isinstance(fun_type, Fun):
            return
        stmts = self.func.block.statements
        while stmts:
            entry = self._prologue_entry(stmts[0], len(fun_type.args))
            if entry is None or entry[0].reg_idx in self.func.default_args:
                return
            param, const = entry
            assert param.reg_idx is not None
            self.func.default_args[param.reg_idx] = (param, const)
            stmts.pop(0)

    @staticmethod
    def _prologue_entry(
        stmt: IRStatement, arity: int
    ) -> Optional[Tuple[IRLocal, "IRConst | IREnumConstruct"]]:
        """`(parameter, default)` of one leading `if (p == null) p = K`."""
        if not isinstance(stmt, IRConditional) or (
            stmt.false_block is not None and stmt.false_block.statements
        ):
            return None
        cond = stmt.condition
        if not (
            isinstance(cond, IRBoolExpr)
            and cond.op == IRBoolExpr.CompareType.NULL
            and isinstance(cond.left, IRLocal)
            and cond.left.reg_idx is not None
            and cond.left.reg_idx < arity
            and cond.left.defining_op_idx is None
            and len(stmt.true_block.statements) == 1
        ):
            return None
        given = stmt.true_block.statements[0]
        if not (isinstance(given, IRAssign) and given.target == cond.left):
            return None
        value = given.expr
        while isinstance(value, IRCast) and value.coercion:  # boxing into `Null<T>`
            value = value.expr
        if isinstance(value, IREnumConstruct) and not value.args:
            # `p: SomeEnum = SomeEnum.Constructor` — a constant the signature spells.
            return cond.left, value
        if not (
            isinstance(value, IRConst)
            and value.const_type
            in (
                IRConst.ConstType.INT,
                IRConst.ConstType.FLOAT,
                IRConst.ConstType.BOOL,
                IRConst.ConstType.STRING,
                IRConst.ConstType.GLOBAL_STRING,
            )
        ):
            return None
        return cond.left, value


class IRDefaultArgumentRecovery(IROptimizer):
    """
    Recovers default argument values (see `default_arg_regs`). Drops the
    callee's prologue, records each default in `IRFunction.default_args` for
    the signature, and names the value after its parameter. At call sites of
    such functions, passes the value instead of `new hl.Ref(value)`, and
    leaves out arguments passed as `null` (the default), which Haxe rejects
    for a basic type: trailing ones are dropped, others spelled out.
    """

    def optimize(self) -> None:
        self._strip_prologue()
        if hasattr(self.func, "block"):
            self._drop_reference_copies()
            self._pass_values()

    def _drop_reference_copies(self) -> None:
        """A parameter register reused to pass the value on by reference leaves `param = ref` copies
        where flows join; the parameter is a plain value now, and the reference is dead."""
        regs = {
            reg for reg, load in default_arg_regs(self.func.code, self.func.func).items()
            if load.op != "GetGlobal"
        }
        if not regs:
            return
        pending: List[IRBlock] = [self.func.block]
        seen: Set[int] = set()
        while pending:
            block = pending.pop()
            if id(block) in seen:
                continue
            seen.add(id(block))
            block.statements = [
                stmt
                for stmt in block.statements
                if not (
                    isinstance(stmt, IRAssign)
                    and isinstance(stmt.target, IRLocal)
                    and stmt.target.reg_idx in regs
                    and isinstance(stmt.expr, IRLocal)
                    and stmt.expr is not stmt.target
                    and isinstance(stmt.expr.get_type().definition, Ref)
                )
            ]
            for stmt in block.statements:
                pending.extend(child for child in stmt.get_children() if isinstance(child, IRBlock))

    @staticmethod
    def _in_place_defaults(code: Bytecode, func: Function) -> Set[int]:
        """Only omit arguments whose constants the signature can actually spell."""
        if not func.ops or func.ops[0].op != "JNotNull":
            return set()
        from ...recovery.typeargs import optional_parameters

        regs: Set[int] = set()
        for index, param in optional_parameters(code, func).items():
            if param.shape == "ref" or param.default_op_index is None:
                continue
            load = func.ops[param.default_op_index]
            if load.op == "GetGlobal" and not _enum_global_default(code, load):
                try:
                    code.const_str(load.df["global"].value)
                except (ValueError, TypeError):
                    continue
            regs.add(index)
        return regs

    def _strip_prologue(self) -> None:
        regs = set(default_arg_regs(self.func.code, self.func.func))
        regs.update(self._in_place_defaults(self.func.code, self.func.func))
        stmts = self.func.block.statements
        # The defaults of reference types (`s = ""`) are set in place ahead of or between these.
        skipped = 0
        while regs and len(stmts) > skipped:
            entry = self._prologue_entry(stmts[skipped], regs)
            if entry is None:
                in_place = self._in_place_default_entry(stmts[skipped], regs)
                if in_place is not None:
                    # `if (p == null) p = K` written in place: an enum-typed or
                    # other reference-typed default the compiler sets directly
                    # on the parameter register. Record the constant so the
                    # signature renders `p: T = K` and drop the guard.
                    param, const = in_place
                    assert param.reg_idx is not None
                    self.func.default_args[param.reg_idx] = (param, const)
                    regs.remove(param.reg_idx)
                    stmts.pop(skipped)
                    continue
                if self._is_in_place_default(stmts[skipped]):
                    skipped += 1
                    continue
                break
            param, values, const, copies = entry
            assert param.reg_idx is not None  # matched against `regs`
            # Later splits of the register (a loop carrying the value) share the local's name.
            old_names = {value.name for value in values}
            for local in self.func.all_locals:
                if local.reg_idx == values[0].reg_idx and local.name in old_names:
                    local.name = param.name
            for value in values:
                value.name = param.name
            self.func.default_args[param.reg_idx] = (values[0], const)
            regs.remove(param.reg_idx)
            stmts.pop(skipped)
            stmts[skipped:skipped] = copies

    @staticmethod
    def _in_place_default_entry(
        stmt: IRStatement, regs: Set[int]
    ) -> Optional[Tuple[IRLocal, "IRConst | IREnumConstruct"]]:
        """`(parameter, default)` of `if (p == null) p = K` where `K` is a
        constant the signature can spell: an enum constructor
        (`pos: Direction = Direction.Down`) or a const global. Other in-place
        defaults (`s = ""`) stay for `IRNullableDefaultRecovery`."""
        if not (isinstance(stmt, IRConditional) and isinstance(stmt.condition, IRBoolExpr)):
            return None
        cond = stmt.condition
        if cond.op not in (IRBoolExpr.CompareType.NULL, IRBoolExpr.CompareType.NOT_NULL):
            return None
        if not isinstance(cond.left, IRLocal) or cond.left.reg_idx not in regs:
            return None
        arm, other = stmt.true_block, stmt.false_block
        if cond.op == IRBoolExpr.CompareType.NOT_NULL:
            arm, other = other, arm
        if not arm or not arm.statements or (other and other.statements):
            return None
        # Match the whole copy chain backwards in execution order. A map of
        # last definitions would hide overwritten writes and non-local stores.
        value: IRExpression = cond.left
        for assign in reversed(arm.statements):
            if not isinstance(assign, IRAssign) or not isinstance(assign.target, IRLocal):
                return None
            if value is cond.left:
                if assign.target.reg_idx != cond.left.reg_idx:
                    return None
            elif assign.target is not value:
                return None
            value = assign.expr
            while isinstance(value, IRCast) and value.coercion:
                value = value.expr
        if (isinstance(value, IREnumConstruct) and not value.args) or (
            isinstance(value, IRConst)
            and value.const_type
            in (
                IRConst.ConstType.INT,
                IRConst.ConstType.FLOAT,
                IRConst.ConstType.BOOL,
                IRConst.ConstType.STRING,
                IRConst.ConstType.GLOBAL_STRING,
            )
        ):
            return cond.left, value
        return None

    @staticmethod
    def _is_in_place_default(stmt: IRStatement) -> bool:
        """`if (p == null) p = K` on a parameter."""
        if not (isinstance(stmt, IRConditional) and isinstance(stmt.condition, IRBoolExpr)):
            return False
        cond = stmt.condition
        if cond.op not in (IRBoolExpr.CompareType.NULL, IRBoolExpr.CompareType.NOT_NULL):
            return False
        if not isinstance(cond.left, IRLocal) or cond.left.reg_idx is None:
            return False
        arms = [arm for arm in (stmt.true_block, stmt.false_block) if arm is not None and arm.statements]
        if len(arms) != 1 or not all(isinstance(s, IRAssign) for s in arms[0].statements):
            return False
        last = cast(IRAssign, arms[0].statements[-1])
        return isinstance(last.target, IRLocal) and last.target.reg_idx == cond.left.reg_idx

    @staticmethod
    def _prologue_entry(
        stmt: IRStatement, regs: Set[int]
    ) -> Optional[Tuple[IRLocal, Tuple[IRLocal, IRLocal], IRConst, List[IRStatement]]]:
        """`(parameter, the two value locals, default, copies)` of one
        `if (p == null) v = K else v = p.get()`. Each arm may go on to copy the value to the other
        names the debug info gives its register (`final j = v`, one per use the compiler folded
        away); the arms must copy the same, and `copies` is each distinct copy once."""
        if not isinstance(stmt, IRConditional) or stmt.false_block is None:
            return None
        cond = stmt.condition
        if not (
            isinstance(cond, IRBoolExpr)
            and cond.op in (IRBoolExpr.CompareType.NULL, IRBoolExpr.CompareType.NOT_NULL)
            and isinstance(cond.left, IRLocal)
            and cond.left.reg_idx in regs
        ):
            return None
        param = cond.left
        arms = (stmt.true_block, stmt.false_block)
        if cond.op == IRBoolExpr.CompareType.NOT_NULL:
            arms = arms[::-1]
        if any(not arm.statements for arm in arms):
            return None
        given, read = arms[0].statements[0], arms[1].statements[0]
        if not (
            isinstance(given, IRAssign)
            and isinstance(given.target, IRLocal)
            and isinstance(read, IRAssign)
            and isinstance(read.target, IRLocal)
        ):
            return None

        def copies_of(arm: IRBlock, value: IRLocal) -> Optional[List[Tuple[str, str]]]:
            found: List[Tuple[str, str]] = []
            for stmt in arm.statements[1:]:
                if not (
                    isinstance(stmt, IRAssign)
                    and isinstance(stmt.target, IRLocal)
                    and isinstance(stmt.expr, IRLocal)
                    and stmt.expr == value
                ):
                    return None
                found.append((stmt.target.name, stmt.expr.name))
            return found

        given_copies, read_copies = copies_of(arms[0], given.target), copies_of(arms[1], read.target)
        if given_copies is None or given_copies != read_copies:
            return None
        copies: List[IRStatement] = []
        seen_copies: Set[Tuple[str, str]] = set()
        for stmt, key in zip(arms[0].statements[1:], given_copies):
            if key not in seen_copies:
                seen_copies.add(key)
                copies.append(stmt)
        if (
            isinstance(given, IRAssign)
            and isinstance(given.target, IRLocal)
            and isinstance(given.expr, IRConst)
            and isinstance(read, IRAssign)
            and isinstance(read.target, IRLocal)
            and read.target == given.target
            and read.target.same_register(given.target)
            and isinstance(read.expr, IRRefGet)
            and read.expr.ref is param
        ):
            return param, (given.target, read.target), given.expr, copies
        return None

    def _scan(
        self,
        node: IRStatement,
        seen: Set[int],
        reads: Dict[int, int],
        writes: Dict[int, List[IRAssign]],
    ) -> None:
        """Count local reads (locals are shared objects, so every occurrence)
        and gather each local's writes."""
        if id(node) in seen:
            return
        seen.add(id(node))
        children = node.get_children()
        if isinstance(node, IRAssign) and isinstance(node.target, IRLocal):
            writes.setdefault(id(node.target), []).append(node)
            children = [node.expr]
        for child in children:
            if isinstance(child, IRLocal):
                reads[id(child)] = reads.get(id(child), 0) + 1
            else:
                self._scan(child, seen, reads, writes)

    def _calls(self, expr: IRStatement, found: List[IRCall]) -> None:
        """Calls in `expr`, not descending into nested blocks."""
        if isinstance(expr, IRBlock):
            return
        if isinstance(expr, IRCall):
            found.append(expr)
        for child in expr.get_children():
            self._calls(child, found)

    def _callee(self, call: IRCall, writes: Dict[int, List[IRAssign]]) -> Tuple[Optional[Function], int]:
        """The called function and the register its first argument lands in."""
        target = call.target
        if call.call_type == IRCall.CallType.CLOSURE and isinstance(target, IRLocal):
            # A local that holds one static function throughout (`final rnd = Lib.rnd`).
            held = writes.get(id(target), [])
            if (
                len(held) == 1
                and isinstance(held[0].expr, IRConst)
                and isinstance(held[0].expr.value, Function)
            ):
                return held[0].expr.value, 0
            return None, 0
        if call.call_type == IRCall.CallType.FUNC and isinstance(target, IRConst):
            return (target.value, 0) if isinstance(target.value, Function) else (None, 0)
        if call.call_type == IRCall.CallType.METHOD and isinstance(target, IRField):
            current = target.target.get_type().definition
            if isinstance(current, Virtual):
                # A value of an interface: the method is the one an implementor declares.
                interface = typeinit.interface_of_virtual(self.func.code, current)
                for implementor in interface.implementors if interface is not None else []:
                    obj: Optional[Obj] = implementor
                    while obj is not None:
                        for proto in obj.protos:
                            if proto.name.resolve(self.func.code) == target.field_name:
                                fn = proto.findex.resolve(self.func.code)
                                return (fn, 1) if isinstance(fn, Function) else (None, 0)
                        if obj.super is None or obj.super.value < 0:
                            break
                        parent = obj.super.resolve(self.func.code).definition
                        obj = parent if isinstance(parent, Obj) else None
                return None, 0
            while isinstance(current, Obj):
                for proto in current.protos:
                    if proto.name.resolve(self.func.code) == target.field_name:
                        fn = proto.findex.resolve(self.func.code)
                        return (fn, 1) if isinstance(fn, Function) else (None, 0)
                if current.super is None or current.super.value < 0:
                    break
                current = current.super.resolve(self.func.code).definition
        return None, 0

    def _pass_values(self) -> None:
        reads: Dict[int, int] = {}
        writes: Dict[int, List[IRAssign]] = {}
        self._scan(self.func.block, set(), reads, writes)
        rewritten: Dict[int, int] = {}
        self._forwards: List[IRConditional] = []
        self._visit_calls(self.func.block, set(), writes, rewritten)
        dropped: Set[int] = set()
        for key, count in rewritten.items():
            defs = writes[key]
            if count == reads.get(key) and all(isinstance(d.expr, (IRRefNew, IRConst)) for d in defs):
                dropped.update(id(d) for d in defs)
        for forward in self._forwards:
            # The unboxed copy only feeds the reference: an anonymous temp
            # holds nothing past it, so the whole forward goes with its writes.
            arms = [
                *forward.true_block.statements,
                *(forward.false_block.statements if forward.false_block else []),
            ]
            copy = next(
                s for s in arms if isinstance(s, IRAssign) and not isinstance(s.expr, (IRRefNew, IRConst))
            )
            if (
                all(id(s) in dropped for s in arms if s is not copy)
                and isinstance(copy.target, IRLocal)
                and re.fullmatch(r"var\d+", copy.target.name)
            ):
                dropped.add(id(forward))
        if dropped:
            self._drop(self.func.block, dropped, set())

    def _visit_calls(
        self, node: IRStatement, seen: Set[int], writes: Dict[int, List[IRAssign]], rewritten: Dict[int, int]
    ) -> None:
        if id(node) in seen:
            return
        seen.add(id(node))
        if isinstance(node, IRBlock):
            for j, stmt in enumerate(node.statements):
                calls: List[IRCall] = []
                self._calls(stmt, calls)
                for call in calls:
                    self._pass_call(call, node.statements, j, writes, rewritten)
        for child in node.get_children():
            if not isinstance(child, IRExpression):
                self._visit_calls(child, seen, writes, rewritten)

    def _pass_call(
        self,
        call: IRCall,
        stmts: List[IRStatement],
        j: int,
        writes: Dict[int, List[IRAssign]],
        rewritten: Dict[int, int],
    ) -> None:
        callee, first = self._callee(call, writes)
        defaults = default_arg_regs(self.func.code, callee) if callee is not None else {}
        if callee is not None:
            for reg, (_, load) in overriding_default_arg_regs(self.func.code, callee).items():
                defaults.setdefault(reg, load)
        omitted: List[int] = []
        nulls: Dict[int, IRConst] = {}
        abstract = callee is not None and _abstract_stub(callee)
        in_place = self._in_place_defaults(self.func.code, callee) if callee is not None else set()
        for i, arg in enumerate(call.args):
            load = defaults.get(i + first)
            if i + first in in_place:
                # Unlike a basic default a reference accepts a bare null in the middle.
                if self._bare_null(arg, stmts, j, writes):
                    omitted.append(i)
                continue
            if load is None and not abstract:
                continue
            value: Optional[IRExpression] = arg
            if isinstance(arg, IRLocal):
                value, typed_null = self._passed_value(arg, stmts, j, writes)
                if typed_null:
                    call.typed_null_args |= {i}
            if load is None:
                # An abstract method nothing overrides has no default to name: a
                # reference is still how the optional argument was passed.
                if isinstance(value, IRRefNew) and isinstance(value.target, IRLocal):
                    call.args[i] = value.target
                    if isinstance(arg, IRLocal):
                        rewritten[id(arg)] = rewritten.get(id(arg), 0) + 1
                elif isinstance(value, IRConst) and value.const_type == IRConst.ConstType.NULL:
                    # No implementation reads it, so any value stands for the absent one,
                    # which a basic parameter can't be given as `null`.
                    assert callee is not None
                    fun_type = callee.type.resolve(self.func.code).definition
                    basic = (
                        fun_type.args[i + first].resolve(self.func.code).definition
                        if isinstance(fun_type, Fun)
                        else None
                    )
                    if isinstance(basic, Bool):
                        call.args[i] = IRConst(self.func.code, IRConst.ConstType.BOOL, value=False)
                    elif isinstance(basic, I32):
                        call.args[i] = IRConst(self.func.code, IRConst.ConstType.INT, value=0)
                    else:
                        continue
                    if isinstance(arg, IRLocal):
                        rewritten[id(arg)] = rewritten.get(id(arg), 0) + 1
                continue
            if isinstance(value, IRRefNew) and isinstance(value.target, IRLocal):
                # The callee reads through the reference on entry, which is
                # the value the local holds at the call.
                call.args[i] = value.target
            elif isinstance(value, IRConst) and value.const_type == IRConst.ConstType.NULL:
                call.args[i] = default_arg_value(self.func.code, load)
                # Keep evidence of omission distinct from an explicit default literal.
                setattr(call.args[i], "from_omitted_ref", True)
                omitted.append(i)
                nulls[i] = value
            elif isinstance(value, IRLocal):
                call.args[i] = value
            else:
                continue
            if isinstance(arg, IRLocal):
                rewritten[id(arg)] = rewritten.get(id(arg), 0) + 1
        while omitted and omitted[-1] == len(call.args) - 1:
            call.args.pop()
            omitted.pop()
            # The parameters line up with the arguments from the front once some were left out.
            setattr(call, "omitted_trailing", getattr(call, "omitted_trailing", 0) + 1)
        # Haxe can skip a middle argument by type, unless the next value
        # could fill it. In that case a typed null keeps the slot unfilled.
        if nulls and callee is not None:
            fun_type = callee.type.resolve(self.func.code).definition
            if isinstance(fun_type, Fun):

                def is_null(arg: IRExpression) -> bool:
                    return self._bare_null(arg, stmts, j, writes)

                self._restore_skipped_nulls(call, nulls, fun_type, first, is_null)

    def _restore_skipped_nulls(
        self,
        call: IRCall,
        nulls: Dict[int, IRConst],
        fun_type: Fun,
        first: int,
        is_null: Callable[[IRExpression], bool],
    ) -> None:
        code = self.func.code

        def basic(index: int) -> str:
            return optional_basic_name(code, fun_type.args[index + first].resolve(code).definition)

        for i, null in nulls.items():
            if i >= len(call.args) or i + first >= len(fun_type.args) or not basic(i):
                continue
            wanted = basic(i)
            # A later argument that is itself a bare null says nothing about which parameter it is for.
            if any(is_null(a) for a in call.args[i + 1 :]):
                continue
            if any(
                wanted == nullable_basic_name(code, call.args[j].get_type())
                or (j + first < len(fun_type.args) and wanted == basic(j))
                for j in range(i + 1, len(call.args))
            ):
                # Some compilers lower (null : Null<Int>) directly to Null.
                # Substituting the default would emit a non-null Ref instead.
                if not isinstance(fun_type.args[i + first].resolve(code).definition, Ref):
                    continue
                call.typed_null_args |= {i}
            call.args[i] = null

    def _last_write(
        self, temp: IRLocal, stmts: List[IRStatement], j: int, writes: Dict[int, List[IRAssign]]
    ) -> Optional[int]:
        """Find the last statement that may write `temp` before this use."""
        defs = writes.get(id(temp))
        if not defs:
            return None
        for k in range(j - 1, -1, -1):
            prior = stmts[k]
            if isinstance(prior, IRAssign):
                if prior.target is temp:
                    return k
            elif not isinstance(prior, IRExpression):
                nested = self._writes_under(prior)
                if any(id(d) in nested for d in defs):
                    return k
        return None

    def _bare_null(
        self, arg: IRExpression, stmts: List[IRStatement], j: int, writes: Dict[int, List[IRAssign]]
    ) -> bool:
        """A null write must dominate the use, not merely reach it on one path."""
        if isinstance(arg, IRLocal):
            k = self._last_write(arg, stmts, j, writes)
            if k is None:
                return False
            prior = stmts[k]
            if not isinstance(prior, IRAssign):
                return False
            arg = prior.expr
        return isinstance(arg, IRConst) and arg.const_type == IRConst.ConstType.NULL

    def _passed_value(
        self, temp: IRLocal, stmts: List[IRStatement], j: int, writes: Dict[int, List[IRAssign]]
    ) -> Tuple[Optional[IRExpression], bool]:
        """Return the passed value and whether it is an explicit typed null.

        Only `if (v == null) temp = null else { x = v; temp = new Ref(x); }`
        forwards a nullable value. A typed null additionally needs a definite
        `v = null` before that test. One null alternative in a register web
        does not prove that the other paths pass null.
        """
        k = self._last_write(temp, stmts, j, writes)
        if k is not None:
            prior = stmts[k]
            if isinstance(prior, IRAssign):
                return prior.expr, False
            if isinstance(prior, IRConditional):
                forwarded = self._forwarded(prior, temp)
                if forwarded is not None:
                    self._forwards.append(prior)
                    return forwarded, self._bare_null(forwarded, stmts, k, writes)
        return None, False

    @staticmethod
    def _writes_under(node: IRStatement) -> Set[int]:
        found: Set[int] = set()
        pending: List[IRStatement] = [node]
        seen: Set[int] = set()
        while pending:
            n = pending.pop()
            if id(n) in seen or isinstance(n, IRExpression):
                continue
            seen.add(id(n))
            if isinstance(n, IRAssign):
                found.add(id(n))
            pending.extend(n.get_children())
        return found

    @staticmethod
    def _forwarded(stmt: IRConditional, temp: IRLocal) -> Optional[IRLocal]:
        cond = stmt.condition
        if not (
            isinstance(cond, IRBoolExpr)
            and cond.op in (IRBoolExpr.CompareType.NULL, IRBoolExpr.CompareType.NOT_NULL)
            and isinstance(cond.left, IRLocal)
            and stmt.false_block is not None
        ):
            return None
        source = cond.left
        null_arm, value_arm = stmt.true_block.statements, stmt.false_block.statements
        if cond.op == IRBoolExpr.CompareType.NOT_NULL:
            null_arm, value_arm = value_arm, null_arm
        if not (
            len(null_arm) == 1
            and isinstance(null_arm[0], IRAssign)
            and null_arm[0].target is temp
            and isinstance(null_arm[0].expr, IRConst)
            and null_arm[0].expr.const_type == IRConst.ConstType.NULL
            and len(value_arm) == 2
        ):
            return None
        unbox, ref = value_arm
        if (
            isinstance(ref, IRAssign)
            and ref.target is temp
            and isinstance(ref.expr, IRRefNew)
            and isinstance(unbox, IRAssign)
            and unbox.target is ref.expr.target
            and IRSelfAssignOptimizer._strip_casts(unbox.expr) is source
        ):
            return source
        return None

    def _drop(self, node: IRStatement, dropped: Set[int], seen: Set[int]) -> None:
        """Remove the statements in `dropped` from every block under `node`."""
        if id(node) in seen:
            return
        seen.add(id(node))
        if isinstance(node, IRBlock):
            node.statements = [s for s in node.statements if id(s) not in dropped]
        for child in node.get_children():
            if isinstance(child, (IRBlock, IRStatement)) and not isinstance(child, IRExpression):
                self._drop(child, dropped, seen)


class IRInterfaceCacheCollapser(TraversingIROptimizer):
    """
    Undoes HL's conversion of an object to an interface. The object keeps the
    converted value in an unnamed field, so `t = x` as an interface lowers to
    `if (x == null) t = null else { t = x.<cache>; if (t == null) { t = x;
    x.<cache> = t; } }`, which reads back as the plain assignment. `this` is
    never null, so its conversion is just the inner load and fill.
    """

    def _collapse(self, stmt: IRConditional) -> Optional[IRAssign]:
        cond = stmt.condition
        if not (
            isinstance(cond, IRBoolExpr)
            and cond.op in (IRBoolExpr.CompareType.NULL, IRBoolExpr.CompareType.NOT_NULL)
            and isinstance(cond.left, IRLocal)
        ):
            return None
        source = cond.left
        null_arm = self._tail(stmt.true_block.statements)
        value_arm = self._tail(stmt.false_block.statements) if stmt.false_block is not None else []
        if cond.op == IRBoolExpr.CompareType.NOT_NULL:
            null_arm, value_arm = value_arm, null_arm
        if not (len(null_arm) == 1 and len(value_arm) == 2):
            return None
        null_write = null_arm[0]
        if not (
            isinstance(null_write, IRAssign)
            and isinstance(null_write.target, IRLocal)
            and isinstance(null_write.expr, IRConst)
            and null_write.expr.const_type == IRConst.ConstType.NULL
        ):
            return None
        # An unread conversion may load into a different temp than the null arm clears.
        load = value_arm[0]
        temp = (
            load.target
            if isinstance(load, IRAssign) and isinstance(load.target, IRLocal)
            else null_write.target
        )
        collapsed = self._load_and_fill(load, value_arm[1], temp, source)
        if collapsed is None:
            return None
        collapsed.target = null_write.target
        return collapsed.adopt(stmt, null_write)

    def _tail(self, statements: List[IRStatement]) -> List[IRStatement]:
        """`statements` without a `continue` ending them, which stays in the loop the conversion ends:
        every path of a conversion at a loop's end leaves it that way, so one is put back after it."""
        if statements and isinstance(statements[-1], IRContinue):
            self._continued = True
            return statements[:-1]
        return statements

    def _no_else(self, fill: IRConditional) -> bool:
        return fill.false_block is None or not self._tail(fill.false_block.statements)

    def _collapse_with_copies(self, stmt: IRConditional) -> Optional[List[IRStatement]]:
        """The conversion of an object that is then copied to other variables the debug info
        names: `if (x == null) c = null else { t = x.<cache>; c = t; if (t == null) { t = x; c = t;
        x.<cache> = t } }` is `t = x; c = t`."""
        cond = stmt.condition
        if not (
            isinstance(cond, IRBoolExpr)
            and cond.op in (IRBoolExpr.CompareType.NULL, IRBoolExpr.CompareType.NOT_NULL)
            and isinstance(cond.left, IRLocal)
            and stmt.false_block is not None
        ):
            return None
        source = cond.left
        null_arm, value_arm = self._tail(stmt.true_block.statements), self._tail(stmt.false_block.statements)
        if cond.op == IRBoolExpr.CompareType.NOT_NULL:
            null_arm, value_arm = value_arm, null_arm
        if not (null_arm and len(value_arm) >= 3):
            return None
        null_write = null_arm[0]
        load, fill, copies = value_arm[0], value_arm[-1], value_arm[1:-1]
        if not (
            isinstance(null_write, IRAssign)
            and isinstance(null_write.target, IRLocal)
            and isinstance(null_write.expr, IRConst)
            and null_write.expr.const_type == IRConst.ConstType.NULL
            and isinstance(load, IRAssign)
            and isinstance(load.target, IRLocal)
            and isinstance(load.expr, IRField)
            and load.expr.target == source
            and isinstance(load.expr.get_type().definition, Virtual)
            and self._is_cache_slot(source, load.expr.field_name)
            and isinstance(fill, IRConditional)
            and isinstance(fill.condition, IRBoolExpr)
            and fill.condition.op == IRBoolExpr.CompareType.NULL
            and fill.condition.left == load.target
            and self._no_else(fill)
        ):
            return None
        temp = load.target

        def copied(statements: List[IRStatement]) -> Optional[List[Tuple[IRLocal, IRAssign]]]:
            found: List[Tuple[IRLocal, IRAssign]] = []
            for step in statements:
                if not (
                    isinstance(step, IRAssign) and isinstance(step.target, IRLocal) and step.expr == temp
                ):
                    return None
                found.append((step.target, step))
            return found

        outer = copied(copies)
        inner_statements = self._tail(fill.true_block.statements)
        if outer is None or len(inner_statements) < 3:
            return None
        # A null source leaves the converted value null in `t` and in each copy.
        null_copies = copied(null_arm[1:])
        if null_copies is not None and null_copies:
            if [t for t, _ in null_copies] != [t for t, _ in outer] or null_write.target != temp:
                return None
        elif null_arm[1:]:
            return None
        convert, store = inner_statements[0], inner_statements[-1]
        inner = copied(inner_statements[1:-1])
        if not (
            inner is not None
            and [t for t, _ in inner] == [t for t, _ in outer]
            and (null_write.target == temp or any(t == null_write.target for t, _ in outer))
            and isinstance(convert, IRAssign)
            and convert.target == temp
            and IRSelfAssignOptimizer._strip_casts(convert.expr) == source
            and isinstance(store, IRAssign)
            and isinstance(store.target, IRField)
            and store.target.target == source
            and store.target.field_name == load.expr.field_name
            and store.expr == convert.target
        ):
            return None
        head = IRAssign(self.func.code, temp, convert.expr).adopt(
            load, fill, convert, store, stmt, null_write
        )
        return [head, *(step for _, step in outer)]

    def _load_and_fill(
        self, load: IRStatement, fill: IRStatement, temp: IRLocal, source: IRLocal
    ) -> Optional[IRAssign]:
        """`t = x.<cache>; if (t == null) { t = x; x.<cache> = t; }` as `t = x`."""
        if not (
            isinstance(load, IRAssign)
            and load.target == temp
            and isinstance(load.expr, IRField)
            and load.expr.target == source
            and isinstance(load.expr.get_type().definition, Virtual)
            and self._is_cache_slot(source, load.expr.field_name)
            and isinstance(fill, IRConditional)
            and isinstance(fill.condition, IRBoolExpr)
            and fill.condition.op == IRBoolExpr.CompareType.NULL
            and fill.condition.left == temp
            and self._no_else(fill)
            and len(self._tail(fill.true_block.statements)) == 2
        ):
            return None
        convert, store = self._tail(fill.true_block.statements)
        if not (
            isinstance(convert, IRAssign)
            and isinstance(convert.target, IRLocal)
            and IRSelfAssignOptimizer._strip_casts(convert.expr) == source
            and isinstance(store, IRAssign)
            and isinstance(store.target, IRField)
            and store.target.target == source
            and store.target.field_name == load.expr.field_name
            and store.expr == convert.target
        ):
            return None
        return IRAssign(self.func.code, temp, convert.expr).adopt(load, fill, convert, store)

    def _unused_conversion(self, stmt: IRConditional) -> bool:
        """A conversion whose result is never read.

        `if (x == null) a = null else { t = x.<cache>; fill }` writes the converted
        value to `a` on one path and `t` on the other only when nothing reads it:
        a real use would join both paths in one local (see `_collapse`).
        """
        cond = stmt.condition
        if not (
            isinstance(cond, IRBoolExpr)
            and cond.op in (IRBoolExpr.CompareType.NULL, IRBoolExpr.CompareType.NOT_NULL)
            and isinstance(cond.left, IRLocal)
        ):
            return False
        null_arm = stmt.true_block.statements
        value_arm = stmt.false_block.statements if stmt.false_block is not None else []
        if cond.op == IRBoolExpr.CompareType.NOT_NULL:
            null_arm, value_arm = value_arm, null_arm
        if not (
            len(null_arm) == 1
            and len(value_arm) == 2
            and isinstance(null_arm[0], IRAssign)
            and isinstance(null_arm[0].target, IRLocal)
            and isinstance(null_arm[0].expr, IRConst)
            and null_arm[0].expr.const_type == IRConst.ConstType.NULL
            and isinstance(value_arm[0], IRAssign)
            and isinstance(value_arm[0].target, IRLocal)
            and value_arm[0].target != null_arm[0].target
        ):
            return False
        load, fill, source = value_arm[0], value_arm[1], cond.left
        if not (
            isinstance(load.expr, IRField)
            and load.expr.target == source
            and self._is_cache_slot(source, load.expr.field_name)
            and isinstance(fill, IRConditional)
            and isinstance(fill.condition, IRBoolExpr)
            and fill.condition.op == IRBoolExpr.CompareType.NULL
            and fill.condition.left == load.target
            and not (fill.false_block and fill.false_block.statements)
            and len(fill.true_block.statements) == 2
        ):
            return False
        convert, store = fill.true_block.statements
        return (
            isinstance(convert, IRAssign)
            and IRSelfAssignOptimizer._strip_casts(convert.expr) == source
            and isinstance(store, IRAssign)
            and isinstance(store.target, IRField)
            and store.target.target == source
            and store.target.field_name == load.expr.field_name
            and store.expr == convert.target
        )

    def _is_cache_slot(self, obj: IRLocal, name: str) -> bool:
        """The field has no source name: the compiler added it."""
        definition = obj.get_type().definition
        while isinstance(definition, Obj):
            for f in definition.fields:
                if f.name.resolve(self.func.code) == name:
                    return False
            if definition.super is None or definition.super.value < 0:
                break
            definition = definition.super.resolve(self.func.code).definition
        return name.startswith("__hidden")

    def visit_block(self, block: IRBlock) -> None:
        changed = False
        new_statements: List[IRStatement] = []
        stmts = block.statements
        i = 0
        while i < len(stmts):
            stmt = stmts[i]
            collapsed: Optional[IRAssign] = None
            span = 1
            self._continued = False
            if isinstance(stmt, IRConditional) and self._unused_conversion(stmt):
                changed = True
                i += 1
                continue
            if isinstance(stmt, IRConditional):
                collapsed = self._collapse(stmt)
                if collapsed is None:
                    self._continued = False
                    several = self._collapse_with_copies(stmt)
                    if several is not None:
                        new_statements.extend(several)
                        if self._continued:
                            new_statements.append(IRContinue(self.func.code, synthetic=True))
                        i += 1
                        changed = True
                        continue
            elif (
                i + 1 < len(stmts)
                and isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and isinstance(stmt.expr, IRField)
                and isinstance(stmt.expr.target, IRLocal)
                and stmt.expr.target.name == "this"
            ):
                collapsed = self._load_and_fill(stmt, stmts[i + 1], stmt.target, stmt.expr.target)
                span = 2
            if collapsed is None:
                new_statements.append(stmt)
                i += 1
                continue
            new_statements.append(collapsed)
            if self._continued:
                new_statements.append(IRContinue(self.func.code, synthetic=True))
            i += span
            changed = True
        if changed:
            block.statements = new_statements


class IRDynamicMethodInitEliminator(TraversingIROptimizer):
    """Drops a constructor's `if (this.f == null) this.f = <method f>` prologue.

    Haxe gives every constructor of a class with `dynamic` methods (its own or
    inherited) one of these per method, to bind the default body to the instance.
    Source never writes them and recompiling adds them back.
    """

    def optimize(self) -> None:
        func = self.func.func
        if self.func.code.partial_func_name(func) != "__constructor__" or not self.func.block.statements:
            return
        this_type = func.regs[0].resolve(self.func.code).definition
        if not isinstance(this_type, Obj):
            return
        dynamic_methods = self._dynamic_methods(this_type)
        statements = self.func.block.statements
        kept = [stmt for stmt in statements if not self._is_init(stmt, dynamic_methods)]
        if len(kept) != len(statements):
            self.func.block.statements = kept

    def _dynamic_methods(self, obj: Obj) -> Set[str]:
        code = self.func.code
        names: Set[str] = set()
        seen: Set[int] = set()
        current: Optional[Obj] = obj
        while current is not None and id(current) not in seen:
            seen.add(id(current))
            if not current.is_static:
                names.update(
                    binding.field.resolve_obj(code, current).name.resolve(code)
                    for binding in current.bindings
                )
            parent = (
                current.super.resolve(code).definition if current.super and current.super.value > 0 else None
            )
            current = parent if isinstance(parent, Obj) else None
        return names

    def _is_init(self, stmt: IRStatement, dynamic_methods: Set[str]) -> bool:
        if not (
            isinstance(stmt, IRConditional)
            and not stmt.false_block.statements
            and isinstance(stmt.condition, IRBoolExpr)
            and stmt.condition.op == IRBoolExpr.CompareType.NULL
        ):
            return False
        field = stmt.condition.left
        if not (
            isinstance(field, IRField)
            and field.field_name in dynamic_methods
            and isinstance(field.target, IRLocal)
            and field.target.name == "this"
        ):
            return False
        # `t = this.f; this.f = t` (or folded, `this.f = this.f`): the method bound to
        # `this` (see InstanceClosure).
        body = stmt.true_block.statements
        if len(body) == 1:
            return (
                isinstance(body[0], IRAssign)
                and _structurally_equal(body[0].target, field)
                and _structurally_equal(body[0].expr, field)
            )
        return (
            len(body) == 2
            and isinstance(body[0], IRAssign)
            and isinstance(body[0].target, IRLocal)
            and _structurally_equal(body[0].expr, field)
            and isinstance(body[1], IRAssign)
            and _structurally_equal(body[1].target, field)
            and body[1].expr == body[0].target
        )


class IREmptyConditionalNormalizer(TraversingIROptimizer):
    """
    Un-inverts `if (a >= b) {}` (both branches emptied by dead-store
    elimination, e.g. a dead bool materialization) back to `if (a < b) {}`.
    Lifting negates the bytecode jump's condition to make the fallthrough the
    true branch; with both branches empty the negation is pure residue, and
    the jump's own comparison is what the source contained (and what Haxe
    re-lowers an empty if back to).
    """

    def visit_block(self, block: IRBlock) -> None:
        for s in block.statements:
            if (
                isinstance(s, IRConditional)
                and not (s.true_block and s.true_block.statements)
                and not (s.false_block and s.false_block.statements)
                and isinstance(s.condition, IRBoolExpr)
                and s.condition.op
                in (
                    IRBoolExpr.CompareType.LT,
                    IRBoolExpr.CompareType.LTE,
                    IRBoolExpr.CompareType.GT,
                    IRBoolExpr.CompareType.GTE,
                    IRBoolExpr.CompareType.EQ,
                    IRBoolExpr.CompareType.NEQ,
                )
            ):
                s.condition.invert()


class IRElseFlattener(TraversingIROptimizer):
    """
    Flattens `if (c) { ...; return } else { A }` into `if (c) { ...; return } A`.
    When the true branch always terminates, the else block is the only
    continuation, so hoisting it exposes its statements to the sequential
    inliners. Skips DAG-shared else blocks to avoid duplicating statements.
    """

    _TERMINATORS = (IRReturn, IRThrow, IRBreak, IRContinue)
    # See IRGuardClauseNormalizer.
    make_guards = False

    def optimize(self) -> None:
        self._block_refs: Dict[int, int] = {}
        if hasattr(self.func, "block"):
            self._count_refs(self.func.block, set())
        super().optimize()

    def _count_refs(self, block: IRBlock, visited: Set[int]) -> None:
        for stmt in block.statements:
            for child in stmt.get_children():
                if isinstance(child, IRBlock):
                    self._block_refs[id(child)] = self._block_refs.get(id(child), 0) + 1
                    if id(child) not in visited:
                        visited.add(id(child))
                        self._count_refs(child, visited)

    def _terminates(self, block: Optional[IRBlock]) -> bool:
        return (
            block is not None
            and bool(block.statements)
            and isinstance(block.statements[-1], self._TERMINATORS)
        )

    def _always_terminates(self, block: Optional[IRBlock]) -> bool:
        """Whether every path through `block` ends in a return, throw, break or continue."""
        if block is None or not block.statements:
            return False
        last = block.statements[-1]
        if isinstance(last, self._TERMINATORS):
            return True
        if isinstance(last, IRBlock):
            return self._always_terminates(last)
        if isinstance(last, IRConditional):
            return self._always_terminates(last.true_block) and self._always_terminates(last.false_block)
        return False

    @staticmethod
    def _first_op(block: IRBlock) -> Optional[int]:
        """Lowest opcode index behind `block`'s statements, None if untracked."""
        best: Optional[int] = None
        seen: Set[int] = set()
        pending: List[IRStatement] = list(block.statements)
        while pending:
            node = pending.pop()
            if id(node) in seen:
                continue
            seen.add(id(node))
            if node.src_op_idxs:
                low = min(node.src_op_idxs)
                if best is None or low < best:
                    best = low
            pending.extend(node.get_children())
        return best

    def _laid_out_as_guard(self, stmt: IRConditional) -> bool:
        """Haxe lays a then-branch out before its else, so a terminator placed
        after the code it would guard was written as the `else`."""
        assert stmt.false_block is not None
        exit_op = self._first_op(stmt.false_block)
        body_op = self._first_op(stmt.true_block)
        return exit_op is None or body_op is None or exit_op < body_op

    def _invert_into_guard(self, stmt: IRConditional) -> bool:
        """Swap the branches of `if (c) { A } else { ...; return }` so the terminating
        one comes first, inverting the condition. False if it can't be inverted."""
        condition = stmt.condition
        if isinstance(condition, IRBoolExpr):
            try:
                condition.invert()
            except DecompError:
                return False
        else:
            stmt.condition = IRBoolExpr(self.func.code, IRBoolExpr.CompareType.NOT, condition)
        stmt.true_block, stmt.false_block = stmt.false_block, stmt.true_block
        return True

    def visit_block(self, block: IRBlock) -> None:
        new_statements: List[IRStatement] = []
        for stmt in block.statements:
            new_statements.append(stmt)
            if not (
                isinstance(stmt, IRConditional)
                and stmt.false_block is not None
                and stmt.false_block.statements
                and stmt.true_block.statements
            ):
                continue
            if (
                self.make_guards
                and len(stmt.false_block.statements) == 1
                and self._terminates(stmt.false_block)
                and not self._always_terminates(stmt.true_block)
                and self._block_refs.get(id(stmt.true_block), 0) <= 1
                and self._laid_out_as_guard(stmt)
                and not self._invert_into_guard(stmt)
            ):
                continue
            if self._terminates(stmt.true_block) and self._block_refs.get(id(stmt.false_block), 0) <= 1:
                new_statements.extend(stmt.false_block.statements)
                stmt.false_block = IRBlock(self.func.code)
        block.statements = new_statements


class IRGuardClauseNormalizer(IRElseFlattener):
    """
    Turns `if (c) { A } else { return; } B` into `if (!c) { return; } A B` when the
    else branch is a single return, throw, break or continue, the then branch can
    fall through, and the bytecode places the exit before `A`, the way such guards
    are written in source. Runs last: earlier passes (typed catches, for one)
    match the if/else shape.
    """

    make_guards = True


class IRCommonBlockMerger(TraversingIROptimizer):
    """
    Finds IRConditional statements where both the true and false blocks end
    with the same sequence of statements. It "hoists" this common suffix out
    of the conditional and places it after the if/else block.

    For example:
        if (cond) {
            do_a();
            common_code();
        } else {
            do_b();
            common_code();
        }

    Becomes:
        if (cond) {
            do_a();
        } else {
            do_b();
        }
        common_code();
    """

    def visit_block(self, block: IRBlock) -> None:
        made_change = False
        new_statements: List[IRStatement] = []

        for stmt in block.statements:
            if isinstance(stmt, IRConditional):
                # We can only merge if there is an 'else' block
                if not stmt.false_block or not stmt.false_block.statements:
                    new_statements.append(stmt)
                    continue

                true_stmts = stmt.true_block.statements
                false_stmts = stmt.false_block.statements

                common_suffix: List[IRStatement] = []
                # Compare statements from the end of each block
                t_idx, f_idx = len(true_stmts) - 1, len(false_stmts) - 1
                while t_idx >= 0 and f_idx >= 0:
                    # Cheap type check first: a mismatch here means the repr()s can never
                    # be equal, so we skip fully rendering large nested subtrees (e.g. a
                    # branch ending in a deeply nested IRConditional from a cascading
                    # if/elif chain) just to find out they differ.
                    if type(true_stmts[t_idx]) is not type(false_stmts[f_idx]):
                        break
                    # Structural comparison without rendering: repr()/pformat on
                    # the IR DAG re-expands shared continuation blocks and is
                    # exponential for branchy code. _ir_structurally_equal walks
                    # the pair in lockstep with memoization instead.
                    if _ir_structurally_equal(true_stmts[t_idx], false_stmts[f_idx]):
                        # Prepend to keep the order correct
                        common_suffix.insert(0, true_stmts[t_idx])
                        t_idx -= 1
                        f_idx -= 1
                    else:
                        break

                if common_suffix:
                    dbg_print(f"IRCommonBlockMerger: Found {len(common_suffix)} common statements to merge.")
                    made_change = True

                    # Truncate the original blocks
                    stmt.true_block.statements = true_stmts[: t_idx + 1]
                    stmt.false_block.statements = false_stmts[: f_idx + 1]

                    # Add the modified conditional, then the common code after it.
                    new_statements.append(stmt)
                    new_statements.extend(common_suffix)
                else:
                    new_statements.append(stmt)
            else:
                new_statements.append(stmt)

        if made_change:
            block.statements = new_statements


def _falls_through(block: IRBlock) -> bool:
    """Whether running `block` can reach its end (it doesn't always jump away)."""
    if not block.statements:
        return True
    last = block.statements[-1]
    if isinstance(last, (IRReturn, IRThrow, IRBreak, IRContinue)):
        return False
    if isinstance(last, IRBlock):
        return _falls_through(last)
    if isinstance(last, IRConditional):
        return _falls_through(last.true_block) or last.false_block is None or _falls_through(last.false_block)
    return True


def _ends_in_synthetic_continue(block: Optional[IRBlock]) -> bool:
    return (
        block is not None
        and bool(block.statements)
        and isinstance(block.statements[-1], IRContinue)
        and block.statements[-1].synthetic
    )


def fold_loop_tail(block: IRBlock) -> None:
    """Tidy the lifter's synthetic `continue`s (see `IRContinue`) in the tail positions of
    a loop body, where running off the end continues the loop anyway. When an arm that
    always continues is followed by more code, that code only runs after the other arm,
    so it moves there:

        if (c) { a; continue; } b;   ->   if (c) { a; } else { b; }

    and a trailing `continue` is dropped. Recurses into the arms of a trailing
    conditional and the cases of a trailing switch (Haxe cases don't fall through).
    Try blocks are left alone, and so are `continue`s from the source."""
    stmts = block.statements
    while _ends_in_synthetic_continue(block):
        stmts.pop()
    for i, stmt in enumerate(stmts):
        if i == len(stmts) - 1 or not isinstance(stmt, IRConditional):
            continue
        true_continues = _ends_in_synthetic_continue(stmt.true_block)
        false_continues = _ends_in_synthetic_continue(stmt.false_block)
        if true_continues == false_continues:
            continue
        if stmt.false_block is None:
            stmt.false_block = IRBlock(stmt.code)
        other = stmt.false_block if true_continues else stmt.true_block
        if not _falls_through(other):
            continue
        other.statements.extend(stmts[i + 1 :])
        del stmts[i + 1 :]
        break
    if not stmts:
        return
    last = stmts[-1]
    if isinstance(last, IRConditional):
        fold_loop_tail(last.true_block)
        if last.false_block is not None:
            fold_loop_tail(last.false_block)
    elif isinstance(last, IRSwitch):
        for case_block in last.cases.values():
            fold_loop_tail(case_block)
        if last.default is not None:
            fold_loop_tail(last.default)


class IRLoopTailContinueFolder(TraversingIROptimizer):
    """Applies `fold_loop_tail` to every loop body. The lifter already does this, but a
    `continue` arm is only recognisable once short-circuit chains have been merged into
    one condition (`if (a) { if (b) { ...; continue; } }` -> `if (a && b)`)."""

    def before_visit_statement(self, statement: IRStatement) -> None:
        body = getattr(statement, "body", None)
        if isinstance(
            statement, (IRWhileLoop, IRPrimitiveLoop, IRForEachLoop, IRIntRangeLoop)
        ) and isinstance(body, IRBlock):
            fold_loop_tail(body)


class IRRedundantContinueEliminator(TraversingIROptimizer):
    """
    Removes redundant `else { continue; }` blocks that are the last statement
    of a loop body. After the if-block, control naturally falls through to the
    end of the loop body, which is equivalent to continuing the loop, so the
    explicit else-continue is just noise. Only a conditional at the very end of
    the loop body qualifies (directly, or as the last statement of a branch of
    another conditional that is): inside a branch that more statements follow,
    the `continue` skips them.
    """

    def __init__(self, function: "IRFunction") -> None:
        super().__init__(function)
        self._tail_blocks: Set[int] = set()

    def before_visit_statement(self, statement: IRStatement) -> None:
        if isinstance(statement, (IRWhileLoop, IRPrimitiveLoop)):
            self._tail_blocks.add(id(statement.body))

    def visit_block(self, block: IRBlock) -> None:
        if id(block) not in self._tail_blocks or not block.statements:
            super().visit_block(block)
            return

        last = block.statements[-1]
        if isinstance(last, IRConditional):
            if last.false_block is not None:
                false_stmts = [s for s in last.false_block.statements if not isinstance(s, IRReturn)]
                if len(false_stmts) == 1 and isinstance(false_stmts[0], IRContinue):
                    dbg_print("IRRedundantContinueEliminator: removing trailing else { continue; }")
                    last.false_block = IRBlock(self.func.code)
                    last.false_block.statements = []
                else:
                    self._tail_blocks.add(id(last.false_block))
            self._tail_blocks.add(id(last.true_block))

        super().visit_block(block)


class IRVoidAssignOptimizer(TraversingIROptimizer):
    """
    Removes assignments to IRLocals of type Void, keeping the expression
    for its side effects and annotating the discard.
    E.g., `var_void_local:Void = some_call();` becomes `some_call();`
    """

    def visit_block(self, block: IRBlock) -> None:
        new_statements: List[IRStatement] = []
        made_change_this_pass = False

        for stmt in block.statements:
            if isinstance(stmt, IRAssign):
                target = stmt.target
                if isinstance(target, IRLocal):
                    target_type_resolved = target.type.resolve(self.func.code)
                    if target_type_resolved.kind.value == Type.Kind.VOID.value:
                        if DEBUG:
                            dbg_print(
                                f"IRVoidAssignOptimizer: Removing void assignment: {stmt} (target: {target.name})"
                            )

                        expr_being_kept = stmt.expr
                        expr_being_kept.adopt(stmt)  # opcode was tagged on the assign, not its expr
                        new_statements.append(expr_being_kept)
                        made_change_this_pass = True
                        continue
            new_statements.append(stmt)

        if made_change_this_pass:
            block.statements = new_statements


class IRDeadTempEliminator(_ReferenceAwareOptimizer):
    """Removes assignments to compiler-generated temp variables that are never read."""

    def optimize(self) -> None:
        if not hasattr(self.func, "block"):
            return
        user_names = self._collect_user_names()
        user_regs = self._collect_user_reg_indices()
        globally_used = self._collect_all_used_names(self.func.block)
        self._remove_dead(self.func.block, user_names, user_regs, globally_used)

    def _collect_user_names(self) -> Set[str]:
        names: Set[str] = set()
        if self.func.func.has_debug and self.func.func.assigns:
            for name_ref, _, *_ in self.func.func.assigns:
                names.add(name_ref.resolve(self.func.code))
        return names

    def _collect_user_reg_indices(self) -> Set[int]:
        indices: Set[int] = set()
        if self.func.func.has_debug and self.func.func.assigns:
            for _, op_idx, *_ in self.func.func.assigns:
                val = op_idx.value - 1
                if val >= 0 and val < len(self.func.ops):
                    op = self.func.ops[val]
                    try:
                        indices.add(op.df["dst"].value)
                    except KeyError:
                        pass
        return indices

    def _is_user_local(self, local: IRLocal, user_names: Set[str], user_regs: Set[int]) -> bool:
        if local.name in user_names:
            return True
        # Preserve names like `b1` that were generated to disambiguate two
        # user-named locals with different types.
        for name in user_names:
            if local.name.startswith(name) and local.name[len(name) :].isdigit():
                return True
        if local.name.startswith("var"):
            try:
                idx = int(local.name[3:])
                if idx in user_regs:
                    return True
            except ValueError:
                pass
        return False

    def _is_dead_removable(self, local: IRLocal, user_names: Set[str], user_regs: Set[int]) -> bool:
        """Return True if an unread assignment to `local` is safe to delete.

        Non-user locals are always removable. A purely synthetic `varN` temp is
        also removable even when its register index is reused by a user variable:
        the caller has already confirmed the name is never read anywhere, so the
        register-reuse protection (meant to keep live SSA-split user values) does
        not apply. User-named locals (real names, or `nameN` disambiguations) are
        never removed here.
        """
        if not self._is_user_local(local, user_names, user_regs):
            return True
        if local.name in user_names:
            return False
        for name in user_names:
            if local.name.startswith(name) and local.name[len(name) :].isdigit():
                return False
        # Only reached for `varN` names kept alive solely by register reuse.
        return bool(re.fullmatch(r"var\d+", local.name))

    def _collect_all_used_names(self, block: IRBlock, _visited: Optional[Set[int]] = None) -> Set[str]:
        # DAG-aware: shared continuation blocks are reachable from many parents,
        # so prune already-visited blocks to avoid exponential re-walks.
        if _visited is None:
            _visited = set()
        used: Set[str] = set()
        if id(block) in _visited:
            return used
        _visited.add(id(block))
        for stmt in block.statements:
            self._collect_used_in_stmt(stmt, used)
            for child in stmt.get_children():
                if isinstance(child, IRBlock):
                    used.update(self._collect_all_used_names(child, _visited))
        return used

    def _collect_used_in_stmt(self, stmt: IRStatement, used: Set[str]) -> None:
        if isinstance(stmt, IRAssign):
            self._collect_used_in_expr(stmt.expr, used)
            # For array-element assignments, the array/index expressions are still reads.
            if isinstance(stmt.target, IRArrayAccess):
                self._collect_used_in_expr(stmt.target.array, used)
                self._collect_used_in_expr(stmt.target.index, used)
            # For field-store assignments (`obj.field = value`), the object
            # expression is still a read, even though the statement as a whole
            # is a write.
            elif isinstance(stmt.target, IRField):
                self._collect_used_in_expr(stmt.target.target, used)
        elif isinstance(stmt, IRReturn) and stmt.value:
            self._collect_used_in_expr(stmt.value, used)
        elif isinstance(stmt, IRThrow):
            self._collect_used_in_expr(stmt.value, used)
        elif isinstance(stmt, IRCall):
            self._collect_used_in_expr(stmt.target, used)
            for arg in stmt.args:
                self._collect_used_in_expr(arg, used)
        elif isinstance(stmt, IRTrace):
            self._collect_used_in_expr(stmt.msg, used)
        elif isinstance(stmt, IRConditional):
            self._collect_used_in_expr(stmt.condition, used)
        elif isinstance(stmt, IRWhileLoop):
            self._collect_used_in_expr(stmt.condition, used)
        elif isinstance(stmt, IRPrimitiveLoop):
            used.update(self._collect_all_used_names(stmt.condition))
        elif isinstance(stmt, IRSwitch):
            self._collect_used_in_expr(stmt.value, used)
        else:
            # Generic fallback (e.g. IRRefSet): treat any expression child as a
            # read, so a missing case can't delete a still-needed assignment.
            for child in stmt.get_children():
                if isinstance(child, IRExpression):
                    self._collect_used_in_expr(child, used)

    def _collect_used_in_expr(self, expr: Optional[IRExpression], used: Set[str]) -> None:
        if expr is None:
            return
        if isinstance(expr, IRLocal):
            used.add(expr.name)
        elif isinstance(expr, IRArithmetic):
            self._collect_used_in_expr(expr.left, used)
            self._collect_used_in_expr(expr.right, used)
        elif isinstance(expr, IRArrayAccess):
            self._collect_used_in_expr(expr.array, used)
            self._collect_used_in_expr(expr.index, used)
        elif isinstance(expr, IRArrayLiteral):
            for element in expr.elements:
                self._collect_used_in_expr(element, used)
        elif isinstance(expr, IRBoolExpr):
            self._collect_used_in_expr(expr.left, used)
            self._collect_used_in_expr(expr.right, used)
        elif isinstance(expr, IRCast):
            self._collect_used_in_expr(expr.expr, used)
        elif isinstance(expr, IRCall):
            self._collect_used_in_expr(expr.target, used)
            for arg in expr.args:
                self._collect_used_in_expr(arg, used)
        elif isinstance(expr, IREnumConstruct):
            for arg in expr.args:
                self._collect_used_in_expr(arg, used)
        elif isinstance(expr, IREnumField):
            self._collect_used_in_expr(expr.value, used)
        elif isinstance(expr, IREnumIndex):
            self._collect_used_in_expr(expr.value, used)
        elif isinstance(expr, IRField):
            self._collect_used_in_expr(expr.target, used)
        elif isinstance(expr, IRNew):
            for arg in expr.constructor_args:
                self._collect_used_in_expr(arg, used)
        elif isinstance(expr, IRRef):
            self._collect_used_in_expr(expr.target, used)
        else:
            # Fall back to generic traversal for any expression type not
            # explicitly listed above (e.g. IRNativeArrayNew/IRNativeMapNew),
            # so a missing case here can't silently treat a real read as
            # absent and delete a still-needed assignment as dead.
            for child in expr.get_children():
                if isinstance(child, IRExpression):
                    self._collect_used_in_expr(child, used)

    def _remove_dead(
        self,
        block: IRBlock,
        user_names: Set[str],
        user_regs: Set[int],
        globally_used: Set[str],
        _visited: Optional[Set[int]] = None,
    ) -> None:
        # DAG-aware: prune already-processed shared blocks. Removing a dead temp
        # in a shared block once applies to every path that references it.
        if _visited is None:
            _visited = set()
        if id(block) in _visited:
            return
        _visited.add(id(block))
        new_stmts: List[IRStatement] = []
        for stmt in block.statements:
            if (
                isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and not self._is_address_taken(stmt.target)
                and stmt.target.name not in globally_used
                and self._is_dead_removable(stmt.target, user_names, user_regs)
            ):
                dbg_print(f"Removing dead temp assignment '{stmt.target.name}'.")
                # Preserve the entire evaluation, including nested calls and
                # exceptions from reads/casts, even when its result is dead.
                # A numeric-representation cast (Int -> Float, ...) is pure —
                # `_has_observable_effects` only flags it because a checked
                # downcast can throw — so a dead one is dropped outright.
                if _has_observable_effects(stmt.expr) and not _is_pure_numeric_cast_tree(stmt.expr):
                    if isinstance(stmt.expr, (IRField, IRArrayAccess)):
                        # A bare `o.f;` or `a[i];` is dropped by the compiler, and its null check with
                        # it: the read stays, into a variable nothing uses.
                        new_stmts.append(stmt)
                        continue
                    stmt.expr.adopt(stmt)  # opcode was tagged on the assign, not its expr
                    new_stmts.append(stmt.expr)
                continue
            new_stmts.append(stmt)
        block.statements = new_stmts
        for stmt in block.statements:
            for child in stmt.get_children():
                if isinstance(child, IRBlock):
                    self._remove_dead(child, user_names, user_regs, globally_used, _visited)


class IRDeadCodeEliminator(TraversingIROptimizer):
    """Removes statements after terminators (return, break, continue) within the same block."""

    def _body_has_break(self, block: IRBlock) -> bool:
        """Return True if the block (recursively) contains an IRBreak."""
        for stmt in block.statements:
            if isinstance(stmt, IRBreak):
                return True
            for child in stmt.get_children():
                if isinstance(child, IRBlock) and self._body_has_break(child):
                    return True
        return False

    def _is_infinite_loop(self, stmt: IRStatement) -> bool:
        if not isinstance(stmt, IRWhileLoop):
            return False
        cond = stmt.condition
        if isinstance(cond, IRBoolExpr):
            if cond.op == IRBoolExpr.CompareType.TRUE:
                return True
            if (
                cond.op == IRBoolExpr.CompareType.ISTRUE
                and isinstance(cond.left, IRConst)
                and cond.left.value is True
            ):
                return True
        return False

    def visit_block(self, block: IRBlock) -> None:
        new_stmts: List[IRStatement] = []
        terminated = False
        for stmt in block.statements:
            if terminated:
                continue
            if isinstance(stmt, IRConst):
                # A constant evaluated for nothing: the element-type marker HL
                # emits before an array allocation survives as one of these
                # once the allocation it annotated has been recovered.
                continue
            new_stmts.append(stmt)
            if isinstance(stmt, (IRReturn, IRBreak, IRContinue, IRThrow)):
                terminated = True
            elif (
                self._is_infinite_loop(stmt)
                and isinstance(stmt, IRPrimitiveLoop)
                and not self._body_has_break(stmt.body)
            ):
                terminated = True
        block.statements = new_stmts
        for stmt in block.statements:
            for child in stmt.get_children():
                if isinstance(child, IRBlock):
                    self.visit_block(child)


class IRDeadStoreEliminator(_ReferenceAwareOptimizer):
    """Removes local assignments that are overwritten before being read within a block."""

    def visit_block(self, block: IRBlock) -> None:
        def _locals_in_expr(expr: Optional[IRExpression]) -> Set[IRLocal]:
            found: Set[IRLocal] = set()
            if expr is None:
                return found
            if isinstance(expr, IRLocal):
                found.add(expr)
            elif isinstance(expr, (IRArithmetic, IRBoolExpr)):
                found.update(_locals_in_expr(expr.left))
                found.update(_locals_in_expr(expr.right))
            elif isinstance(expr, IRArrayAccess):
                found.update(_locals_in_expr(expr.array))
                found.update(_locals_in_expr(expr.index))
            elif isinstance(expr, (IRField, IRCast, IRNeg, IRNot, IRTypeOf, IRTypeKind, IREnumIndex)):
                target = getattr(expr, "target", getattr(expr, "expr", getattr(expr, "value", None)))
                found.update(_locals_in_expr(target))
            elif isinstance(expr, IRCall):
                if expr.target is not None:
                    found.update(_locals_in_expr(expr.target))
                for arg in expr.args:
                    found.update(_locals_in_expr(arg))
            elif isinstance(expr, IRNew):
                for arg in expr.constructor_args:
                    found.update(_locals_in_expr(arg))
            elif isinstance(expr, IRArrayLiteral):
                for element in expr.elements:
                    found.update(_locals_in_expr(element))
            elif isinstance(expr, IREnumConstruct):
                for arg in expr.args:
                    found.update(_locals_in_expr(arg))
            elif isinstance(expr, IREnumField):
                found.update(_locals_in_expr(expr.value))
            elif isinstance(expr, IRRef):
                found.update(_locals_in_expr(expr.target))
            else:
                # Fall back to generic traversal for any expression type not
                # explicitly listed above (e.g. IRNativeArrayNew/IRNativeMapNew)
                # so a missing case here can't silently treat a real read as
                # absent and prune a still-needed assignment as dead.
                for child in expr.get_children():
                    if isinstance(child, IRExpression):
                        found.update(_locals_in_expr(child))
            return found

        def _reads_in_stmt(stmt: IRStatement) -> Set[IRLocal]:
            reads: Set[IRLocal] = set()
            if isinstance(stmt, IRAssign):
                reads.update(_locals_in_expr(stmt.expr))
                if isinstance(stmt.target, IRArrayAccess):
                    reads.update(_locals_in_expr(stmt.target.array))
                    reads.update(_locals_in_expr(stmt.target.index))
                elif isinstance(stmt.target, IRField):
                    reads.update(_locals_in_expr(stmt.target.target))
            elif isinstance(stmt, (IRReturn, IRThrow)) and stmt.value is not None:
                reads.update(_locals_in_expr(stmt.value))
            elif isinstance(stmt, IRCall):
                if stmt.target is not None:
                    reads.update(_locals_in_expr(stmt.target))
                for arg in stmt.args:
                    reads.update(_locals_in_expr(arg))
            elif isinstance(stmt, IRTrace):
                reads.update(_locals_in_expr(stmt.msg))
            elif isinstance(stmt, IRConditional):
                reads.update(_locals_in_expr(stmt.condition))
            elif isinstance(stmt, IRWhileLoop):
                reads.update(_locals_in_expr(stmt.condition))
            elif isinstance(stmt, IRSwitch):
                reads.update(_locals_in_expr(stmt.value))
            return reads

        def _written_local(stmt: IRStatement) -> Optional[IRLocal]:
            if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal):
                return stmt.target
            return None

        # First use of `local` along every path through a statement:
        # "read" (value needed), "kill" (dead on all paths: overwritten before
        # any read, or the path terminates), or "none" (untouched).
        def _first_use(stmt: IRStatement, local: IRLocal, _visited: Optional[Set[int]] = None) -> str:
            if _visited is None:
                _visited = set()
            if id(stmt) in _visited:
                return "none"
            _visited.add(id(stmt))

            if isinstance(stmt, IRAssign):
                if _reads_in_stmt(stmt) & {local}:
                    return "read"
                if isinstance(stmt.target, IRLocal) and (
                    stmt.target == local or stmt.target.same_register(local)
                ):
                    return "kill"
                return "none"
            if isinstance(stmt, (IRBreak, IRContinue)):
                # jumps to a continuation this block-level scan can't see
                return "read"
            if isinstance(stmt, (IRReturn, IRThrow)):
                if _reads_in_stmt(stmt) & {local}:
                    return "read"
                return "kill"
            if isinstance(stmt, IRConditional):
                if _locals_in_expr(stmt.condition) & {local}:
                    return "read"
                branches = [stmt.true_block.statements]
                branches.append(stmt.false_block.statements if stmt.false_block else [])
                results = [_first_use_in_list(b, local, _visited) for b in branches]
                if "read" in results:
                    return "read"
                if all(r == "kill" for r in results):
                    return "kill"
                return "none"
            if isinstance(stmt, IRSwitch):
                if _locals_in_expr(stmt.value) & {local}:
                    return "read"
                branches = [c.statements for c in stmt.cases.values()]
                branches.append(stmt.default.statements if stmt.default else [])
                results = [_first_use_in_list(b, local, _visited) for b in branches]
                if "read" in results:
                    return "read"
                if all(r == "kill" for r in results):
                    return "kill"
                return "none"
            if isinstance(stmt, IRExpression):
                return "read" if local in _locals_in_expr(stmt) else "none"
            # Loops, try/catch and anything else with nested blocks: any
            # occurrence at all is conservatively a read.
            if _reads_in_stmt(stmt) & {local}:
                return "read"
            for child in stmt.get_children():
                child_stmts = child.statements if isinstance(child, IRBlock) else [child]
                for s in child_stmts:
                    if _first_use(s, local, set()) != "none":
                        return "read"
            return "none"

        def _first_use_in_list(stmts: List[IRStatement], local: IRLocal, _visited: Set[int]) -> str:
            for s in stmts:
                r = _first_use(s, local, _visited)
                if r != "none":
                    return r
            return "none"

        user_names = self._collect_user_names()
        user_regs = self._collect_user_reg_indices()

        new_stmts = []
        for i, stmt in enumerate(block.statements):
            target = _written_local(stmt)
            if (
                target is not None
                and not self._is_address_taken(target)
                and isinstance(stmt, IRAssign)
                and not _has_observable_effects(stmt.expr)
                and _first_use_in_list(block.statements[i + 1 :], target, set()) == "kill"
                and not self._is_user_local(target, user_names, user_regs)
            ):
                if DEBUG:
                    dbg_print(f"IRDeadStoreEliminator: removing dead store {stmt}")
                continue
            new_stmts.append(stmt)

        block.statements = new_stmts
        for stmt in block.statements:
            for child in stmt.get_children():
                if isinstance(child, IRBlock):
                    self.visit_block(child)

    def _collect_user_names(self) -> Set[str]:
        names: Set[str] = set()
        if self.func.func.has_debug and self.func.func.assigns:
            for name_ref, _, *_ in self.func.func.assigns:
                names.add(name_ref.resolve(self.func.code))
        return names

    def _collect_user_reg_indices(self) -> Set[int]:
        indices: Set[int] = set()
        if self.func.func.has_debug and self.func.func.assigns:
            for _, op_idx, *_ in self.func.func.assigns:
                val = op_idx.value - 1
                if val >= 0 and val < len(self.func.ops):
                    op = self.func.ops[val]
                    try:
                        indices.add(op.df["dst"].value)
                    except KeyError:
                        pass
        return indices

    def _is_user_local(self, local: IRLocal, user_names: Set[str], user_regs: Set[int]) -> bool:
        if local.name in user_names:
            return True
        for name in user_names:
            if local.name.startswith(name) and local.name[len(name) :].isdigit():
                return True
        if local.name.startswith("var"):
            try:
                idx = int(local.name[3:])
                if idx in user_regs:
                    return True
            except ValueError:
                pass
        return False


class IRSequentialTempFolder(_ReferenceAwareOptimizer):
    """Folds a simple local assignment into the very next assignment to the same local.

    Patterns like `var1 = this.bytes; var1 = Native.f(var1, ...)` are simplified
    to `var1 = Native.f(this.bytes, ...)` and the first assignment is dropped.
    The source expression must be side-effect free and must not reference the
    target local.
    """

    def visit_block(self, block: IRBlock) -> None:
        changed = True
        while changed:
            changed = False
            i = 0
            while i < len(block.statements) - 1:
                stmt = block.statements[i]
                nxt = block.statements[i + 1]
                if not (
                    isinstance(stmt, IRAssign)
                    and isinstance(stmt.target, IRLocal)
                    and not self._is_address_taken(stmt.target)
                    and not self._reads_address_taken(stmt.expr)
                    and self._is_simple_expr(stmt.expr)
                    and not self._expr_uses_local(stmt.expr, stmt.target)
                    and isinstance(nxt, IRAssign)
                    and isinstance(nxt.target, IRLocal)
                    and nxt.target == stmt.target
                ):
                    i += 1
                    continue
                replaced = self._replace_local_in_expr(nxt.expr, stmt.target, stmt.expr)
                if not replaced:
                    # The next RHS may also use the local through its target (e.g. array index).
                    if isinstance(nxt.target, IRArrayAccess):
                        replaced |= self._replace_local_in_expr(nxt.target.array, stmt.target, stmt.expr)
                        replaced |= self._replace_local_in_expr(nxt.target.index, stmt.target, stmt.expr)
                    if not replaced:
                        i += 1
                        continue
                nxt.adopt(stmt)  # stmt is dropped, folded into nxt's RHS
                block.statements.pop(i)
                changed = True
        for stmt in block.statements:
            for child in stmt.get_children():
                if isinstance(child, IRBlock):
                    self.visit_block(child)

    def _is_simple_expr(self, expr: IRExpression) -> bool:
        return not _has_observable_effects(expr)

    def _expr_uses_local(self, expr: IRExpression, local: IRLocal) -> bool:
        if expr == local:
            return True
        return any(
            self._expr_uses_local(child, local)
            for child in expr.get_children()
            if isinstance(child, IRExpression)
        )

    def _replace_local_in_expr(self, expr: IRExpression, local: IRLocal, replacement: IRExpression) -> bool:
        if isinstance(expr, (IRRef, IRRefNew)):
            return False
        if expr == local:
            return True
        made_change = False
        # get_children returns a list of child statements/expressions.  We only
        # mutate expression children.
        children = expr.get_children()
        for i, child in enumerate(children):
            if not isinstance(child, IRExpression):
                continue
            if child == local:
                # Use the type-specific setter to keep the IR node intact.
                if self._set_child(expr, i, replacement):
                    made_change = True
                continue
            if self._replace_local_in_expr(child, local, replacement):
                made_change = True
        return made_change

    def _set_child(self, parent: IRExpression, index: int, value: IRExpression) -> bool:
        children = parent.get_children()
        if index >= len(children):
            return False
        child = children[index]
        if isinstance(parent, (IRArithmetic, IRBoolExpr)):
            if child is parent.left:
                parent.left = value
                return True
            if child is parent.right:
                parent.right = value
                return True
        elif isinstance(parent, IRCall):
            for j, arg in enumerate(parent.args):
                if arg is child:
                    parent.args[j] = value
                    return True
        elif isinstance(parent, IRField):
            if child is parent.target:
                parent.target = value
                return True
        elif isinstance(parent, IRCast):
            if child is parent.expr:
                parent.expr = value
                return True
        elif isinstance(parent, (IRNeg, IRNot, IRTypeOf, IRTypeKind, IREnumIndex)):
            attr = "expr" if hasattr(parent, "expr") else "value"
            if getattr(parent, attr) is child:
                setattr(parent, attr, value)
                return True
        elif isinstance(parent, IRArrayAccess):
            if child is parent.array:
                parent.array = value
                return True
            if child is parent.index:
                parent.index = value
                return True
        elif isinstance(parent, IREnumConstruct):
            for j, arg in enumerate(parent.args):
                if arg is child:
                    parent.args[j] = value
                    return True
        elif isinstance(parent, IREnumField):
            if child is parent.value:
                parent.value = value
                return True
        elif isinstance(parent, IRArrayLiteral):
            for j, element in enumerate(parent.elements):
                if element is child:
                    parent.elements[j] = value
                    return True
        elif isinstance(parent, IRNativeArrayNew):
            if child is parent.size:
                parent.size = value
                return True
        elif isinstance(parent, IRNew):
            for j, arg in enumerate(parent.constructor_args):
                if arg is child:
                    parent.constructor_args[j] = value
                    return True
        return False


class IRDeadAssignmentEliminator(_ReferenceAwareOptimizer):
    """Removes assignments to locals that are never read before being redefined.

    Performs a structured backward liveness sweep keyed by local *name* (HL IR
    may split a single local into several objects).  Each block is processed
    with a live-out set so that assignments feeding into later statements,
    sibling branches, loop conditions, or code after a loop are never dropped.
    """

    def optimize(self) -> None:
        if not hasattr(self.func, "block"):
            return
        self._block_live: Dict[int, Tuple[Set[str], Set[str]]] = {}
        self._process_block(self.func.block, set())

    def _local_name(self, local: IRLocal) -> str:
        return local.name

    def _process_block(self, block: IRBlock, live_out: Set[str], mutate: bool = True) -> Set[str]:
        block_id = id(block)
        if mutate:
            cached = self._block_live.get(block_id)
            if cached is not None:
                cached_out, cached_in = cached
                if live_out.issubset(cached_out):
                    return cached_in
                live_out = cached_out | live_out

        live: Set[str] = set(live_out)
        new_stmts: List[IRStatement] = []

        for stmt in reversed(block.statements):
            uses, defs = self._stmt_uses_and_defs(stmt, live, mutate=mutate)
            if (
                mutate
                and isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and not self._is_address_taken(stmt.target)
                and self._local_name(stmt.target) not in live
            ):
                if self._is_user_local_name(self._local_name(stmt.target)):
                    # Preserve dead stores to user-named locals so the source
                    # round-trip stays faithful to the original bytecode.
                    new_stmts.append(stmt)
                elif _has_observable_effects(stmt.expr):
                    if isinstance(stmt.expr, (IRField, IRArrayAccess)):
                        new_stmts.append(stmt)  # a bare `o.f;` is dropped by the compiler, null check and all
                    else:
                        # Keep the side effects as a bare expression statement.
                        stmt.expr.adopt(stmt)  # opcode was tagged on the assign, not its expr
                        new_stmts.append(stmt.expr)
                # else: drop the dead assignment entirely for compiler temps.
                # For kept statements, still update liveness; dropped ones don't.
                live.difference_update(defs)
                live.update(uses)
                continue
            if mutate:
                new_stmts.append(stmt)
            live.difference_update(defs)
            live.update(uses)

        if mutate:
            block.statements = list(reversed(new_stmts))
            self._block_live[block_id] = (live_out, live)
        return live

    def _stmt_uses_and_defs(
        self, stmt: IRStatement, live_after_stmt: Set[str], mutate: bool = True
    ) -> Tuple[Set[str], Set[str]]:
        uses: Set[str] = set()
        defs: Set[str] = set()

        if isinstance(stmt, IRAssign):
            uses.update(self._locals_in_expr(stmt.expr))
            if isinstance(stmt.target, IRArrayAccess):
                uses.update(self._locals_in_expr(stmt.target.array))
                uses.update(self._locals_in_expr(stmt.target.index))
            elif isinstance(stmt.target, IRField):
                uses.update(self._locals_in_expr(stmt.target.target))
            elif isinstance(stmt.target, IRLocal):
                defs.add(self._local_name(stmt.target))
        elif isinstance(stmt, (IRReturn, IRThrow)) and stmt.value is not None:
            uses.update(self._locals_in_expr(stmt.value))
        elif isinstance(stmt, IRCall):
            if stmt.target is not None:
                uses.update(self._locals_in_expr(stmt.target))
            for arg in stmt.args:
                uses.update(self._locals_in_expr(arg))
        elif isinstance(stmt, IRTrace):
            uses.update(self._locals_in_expr(stmt.msg))
        elif isinstance(stmt, (IRConditional, IRWhileLoop)):
            uses.update(self._locals_in_expr(stmt.condition))
        elif isinstance(stmt, IRSwitch):
            uses.update(self._locals_in_expr(stmt.value))
        else:
            # Generic fallback (e.g. IRRefSet): expression children are reads.
            for child in stmt.get_children():
                if isinstance(child, IRExpression):
                    uses.update(self._locals_in_expr(child))

        # Recursively process nested blocks with the correct live-out sets.
        if isinstance(stmt, IRConditional):
            child_out = set(live_after_stmt)
            true_in = (
                self._process_block(stmt.true_block, child_out, mutate=mutate) if stmt.true_block else set()
            )
            false_in = (
                self._process_block(stmt.false_block, child_out, mutate=mutate) if stmt.false_block else set()
            )
            uses.update(true_in)
            uses.update(false_in)
        elif isinstance(stmt, IRWhileLoop):
            body_in = self._process_loop_body(
                stmt.body,
                live_after_stmt,
                self._locals_in_expr(stmt.condition),
                mutate=mutate,
            )
            uses.update(body_in)
        elif isinstance(stmt, IRPrimitiveLoop):
            cond_uses: Set[str] = set()
            body_in = self._process_loop_body(stmt.body, live_after_stmt, cond_uses, mutate=mutate)
            uses.update(body_in)
            uses.update(cond_uses)
        elif isinstance(stmt, IRForEachLoop):
            array_uses = self._locals_in_expr(stmt.array) if hasattr(stmt, "array") else set()
            body_in = self._process_loop_body(stmt.body, live_after_stmt, array_uses, mutate=mutate)
            uses.update(body_in)
            uses.update(array_uses)
        elif isinstance(stmt, IRIntRangeLoop):
            header_uses = self._locals_in_expr(stmt.start) | self._locals_in_expr(stmt.end)
            body_in = self._process_loop_body(stmt.body, live_after_stmt, header_uses, mutate=mutate)
            uses.update(body_in)
            uses.update(header_uses)
        elif isinstance(stmt, IRSwitch):
            child_out = set(live_after_stmt)
            for case_block in stmt.cases.values():
                uses.update(self._process_block(case_block, child_out, mutate=mutate))
            if stmt.default is not None:
                uses.update(self._process_block(stmt.default, child_out, mutate=mutate))
        elif isinstance(stmt, IRTryCatch):
            child_out = set(live_after_stmt)
            try_in = self._process_block(stmt.try_block, child_out, mutate=mutate)
            catch_in = self._process_block(stmt.catch_block, child_out, mutate=mutate)
            uses.update(try_in)
            uses.update(catch_in)
            for _, extra_block in stmt.extra_catches:
                uses.update(self._process_block(extra_block, child_out, mutate=mutate))

        return uses, defs

    def _process_loop_body(
        self,
        body: IRBlock,
        live_after: Set[str],
        header_uses: Set[str],
        mutate: bool = True,
    ) -> Set[str]:
        """Process a loop body to a fixed point so loop-carried assignments live.

        We must not mutate ``body`` until the live-in set stabilises, because the
        first backward pass would otherwise drop loop-carried assignments whose
        uses appear earlier in the source order (later in reverse).
        """
        if not mutate:
            return self._compute_block_live_in(body, live_after | header_uses)

        child_out = live_after | header_uses
        while True:
            body_in = self._compute_block_live_in(body, child_out)
            next_out = live_after | header_uses | body_in
            if next_out == child_out:
                break
            child_out = next_out
        return self._process_block(body, child_out)

    def _compute_block_live_in(self, block: IRBlock, live_out: Set[str]) -> Set[str]:
        """Return the live-in set for ``block`` without mutating it."""
        live: Set[str] = set(live_out)
        for stmt in reversed(block.statements):
            uses, defs = self._stmt_uses_and_defs(stmt, live, mutate=False)
            live.difference_update(defs)
            live.update(uses)
        return live

    def _is_user_local_name(self, name: str) -> bool:
        if not self.func.func.has_debug or not self.func.func.assigns:
            return False
        user_names = {name_ref.resolve(self.func.code) for name_ref, _, *_ in self.func.func.assigns}
        if name in user_names:
            return True
        for un in user_names:
            if name.startswith(un) and name[len(un) :].isdigit():
                return True
        return False

    def _locals_in_expr(self, expr: Optional[IRExpression]) -> Set[str]:
        found: Set[str] = set()
        if expr is None:
            return found
        if isinstance(expr, IRLocal):
            found.add(self._local_name(expr))
        elif isinstance(expr, (IRArithmetic, IRBoolExpr)):
            found.update(self._locals_in_expr(expr.left))
            found.update(self._locals_in_expr(expr.right))
        elif isinstance(expr, IRArrayAccess):
            found.update(self._locals_in_expr(expr.array))
            found.update(self._locals_in_expr(expr.index))
        elif isinstance(expr, (IRField, IRCast, IRNeg, IRNot, IRTypeOf, IRTypeKind, IREnumIndex)):
            target = getattr(expr, "target", getattr(expr, "expr", getattr(expr, "value", None)))
            found.update(self._locals_in_expr(target))
        elif isinstance(expr, IRCall):
            if expr.target is not None:
                found.update(self._locals_in_expr(expr.target))
            for arg in expr.args:
                found.update(self._locals_in_expr(arg))
        elif isinstance(expr, IRNew):
            for arg in expr.constructor_args:
                found.update(self._locals_in_expr(arg))
        elif isinstance(expr, IRArrayLiteral):
            for element in expr.elements:
                found.update(self._locals_in_expr(element))
        elif isinstance(expr, IREnumConstruct):
            for arg in expr.args:
                found.update(self._locals_in_expr(arg))
        elif isinstance(expr, IREnumField):
            found.update(self._locals_in_expr(expr.value))
        elif isinstance(expr, IRRef):
            found.update(self._locals_in_expr(expr.target))
        elif isinstance(expr, IRRefNew):
            found.update(self._locals_in_expr(expr.target))
        else:
            # Generic fallback (e.g. IRNativeArrayNew, IRRefGet): a missing case
            # here must not hide a read and let a live assignment be dropped.
            for child in expr.get_children():
                if isinstance(child, IRExpression):
                    found.update(self._locals_in_expr(child))
        return found


class IRConstructorFolder(TraversingIROptimizer):
    """Folds `new X; __constructor__(x, args...)` into `new X(args...)`."""

    TARGET_OPCODES = {"New"}

    def _fold_across_conditional(self, block: IRBlock) -> bool:
        """`if (c) { v = new X; .. } else { return }  X.__constructor__(v, args)`: the compiler
        allocates `v` in the arm that goes on and calls the constructor once the arms have joined."""
        statements = block.statements
        for index, stmt in enumerate(statements):
            if isinstance(stmt, IRConditional):
                arms: List[Optional[IRBlock]] = [stmt.true_block, stmt.false_block]
                tested: IRStatement = stmt.condition
            elif isinstance(stmt, IRSwitch):
                arms = [*stmt.cases.values(), stmt.default]
                tested = stmt.value
            else:
                continue
            live = [arm for arm in arms if arm is not None and not self._ends_the_flow(arm)]
            if len(live) != 1 or len([arm for arm in arms if arm is None or self._ends_the_flow(arm)]) < 1:
                continue
            arm = live[0]
            for k, inner in enumerate(arm.statements):
                if not (
                    isinstance(inner, IRAssign)
                    and isinstance(inner.target, IRLocal)
                    and isinstance(inner.expr, IRNew)
                    and not inner.expr.constructor_args
                ):
                    continue
                local = inner.target
                if any(_mentions_local(later, local) for later in arm.statements[k + 1 :]):
                    continue
                if _mentions_local(tested, local):
                    continue
                for j in range(index + 1, len(statements)):
                    ctor_args = self._match_constructor_call(statements[j], local)
                    if ctor_args is not None:
                        inner.expr.constructor_args = ctor_args
                        typed = getattr(statements[j], "typed_null_args", None)
                        if typed:
                            inner.expr.typed_null_args = frozenset(k - 1 for k in typed)
                        inner.adopt(statements[j])
                        del arm.statements[k]
                        statements[j] = inner
                        return True
                    if _mentions_local(statements[j], local):
                        break
                break
        return False

    def _fold_string_alloc(self, block: IRBlock) -> bool:
        """`s = new String; s.bytes = b; s.length = n` is `String.__alloc__(b, n)`."""
        statements = block.statements
        for index in range(len(statements) - 2):
            alloc, first, second = statements[index : index + 3]
            if not (
                isinstance(alloc, IRAssign)
                and isinstance(alloc.target, IRLocal)
                and isinstance(alloc.expr, IRNew)
                and not alloc.expr.constructor_args
                and disasm.type_name(self.func.code, alloc.expr.get_type()) == "String"
            ):
                continue
            values: Dict[str, IRExpression] = {}
            for write in (first, second):
                if (
                    isinstance(write, IRAssign)
                    and isinstance(write.target, IRField)
                    and write.target.target == alloc.target
                    and write.target.field_name in ("bytes", "length")
                    and isinstance(write.expr, IRExpression)
                ):
                    values[write.target.field_name] = write.expr
            if set(values) != {"bytes", "length"}:
                continue
            alloc.expr.constructor_args = [values["bytes"], values["length"]]
            alloc.adopt(first)
            alloc.adopt(second)
            del statements[index + 1 : index + 3]
            return True
        return False

    @staticmethod
    def _ends_the_flow(block: IRBlock) -> bool:
        return bool(block.statements) and isinstance(block.statements[-1], (IRReturn, IRThrow))

    def visit_block(self, block: IRBlock) -> None:
        while self._fold_across_conditional(block) or self._fold_string_alloc(block):
            pass
        made_change = True
        while made_change:
            made_change = False
            new_statements: List[IRStatement] = []
            i = 0
            while i < len(block.statements):
                stmt = block.statements[i]
                if (
                    isinstance(stmt, IRAssign)
                    and isinstance(stmt.target, IRLocal)
                    and isinstance(stmt.expr, IRNew)
                    and not stmt.expr.constructor_args
                ):
                    folded = False
                    # Copies of the new instance into another variable (`var d:Dynamic = c`),
                    # which share the object and so may follow its construction.
                    aliases: List[IRStatement] = []
                    for j in range(i + 1, len(block.statements)):
                        next_stmt = block.statements[j]
                        ctor_args = self._match_constructor_call(next_stmt, stmt.target)
                        if ctor_args is not None:
                            # Keep any statements between the allocation and the
                            # constructor call (e.g. initializers for constructor
                            # arguments), and place the folded `new` after them.
                            stmt.expr.constructor_args = ctor_args
                            typed = getattr(next_stmt, "typed_null_args", None)
                            if typed:
                                stmt.expr.typed_null_args = frozenset(k - 1 for k in typed)
                            stmt.adopt(next_stmt)  # constructor-call opcode is dropped below
                            new_statements.extend(s for s in block.statements[i + 1 : j] if s not in aliases)
                            new_statements.append(stmt)
                            new_statements.extend(aliases)
                            i = j + 1
                            made_change = True
                            folded = True
                            break
                        if (
                            isinstance(next_stmt, IRAssign)
                            and isinstance(next_stmt.target, IRLocal)
                            and next_stmt.target != stmt.target
                            and next_stmt.expr == stmt.target
                        ):
                            aliases.append(next_stmt)
                            continue
                        if any(
                            isinstance(a, IRAssign)
                            and isinstance(a.target, IRLocal)
                            and self._statement_uses_local(next_stmt, a.target)
                            for a in aliases
                        ):
                            break
                        # We can only fold across statements that don't touch the
                        # freshly allocated instance. A field read of the variable the object
                        # is assigned to is the source's own `v = new X(.., v.f)`: HashLink
                        # allocates into the variable's register before evaluating the arguments,
                        # and the source reads the value the variable held before.
                        if self._statement_uses_local(next_stmt, stmt.target) and not self._reads_a_field_of(
                            next_stmt, stmt.target
                        ):
                            break
                    if folded:
                        continue
                new_statements.append(stmt)
                i += 1
            block.statements = new_statements
        for stmt in block.statements:
            for child in stmt.get_children():
                if isinstance(child, IRBlock):
                    self.visit_block(child)

    def _match_constructor_call(
        self, stmt: IRStatement, instance_local: IRLocal
    ) -> Optional[List[IRExpression]]:
        if not isinstance(stmt, IRCall):
            return None
        if stmt.call_type != IRCall.CallType.FUNC:
            return None
        if not stmt.args:
            return None
        first_arg = stmt.args[0]
        if not (isinstance(first_arg, IRLocal) and first_arg == instance_local):
            return None
        fun_const = stmt.target
        if not isinstance(fun_const, IRConst):
            return None
        if not isinstance(fun_const.value, Function):
            return None
        func_name = self.func.code.partial_func_name(fun_const.value)
        if func_name and "__constructor__" in func_name:
            return list(stmt.args[1:])
        return None

    @staticmethod
    def _reads_a_field_of(stmt: IRStatement, local: IRLocal) -> bool:
        """`other = local.field` (through casts): the only mention of `local` is the field read."""
        if not (isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal) and stmt.target != local):
            return False
        value = stmt.expr
        while isinstance(value, IRCast):
            value = value.expr
        return isinstance(value, IRField) and value.target == local

    def _statement_uses_local(self, stmt: IRStatement, local: IRLocal) -> bool:
        """Return True if stmt reads or writes the given local."""
        if isinstance(stmt, IRAssign):
            if stmt.target == local:
                return True
            return self._expr_uses_local(stmt.expr, local)
        if isinstance(stmt, IRExpression):
            return self._expr_uses_local(stmt, local)
        if isinstance(stmt, IRReturn):
            return stmt.value is not None and self._expr_uses_local(stmt.value, local)
        return False

    def _expr_uses_local(self, expr: IRStatement, local: IRLocal) -> bool:
        if expr == local:
            return True
        return any(self._expr_uses_local(child, local) for child in expr.get_children())


def _count_mentions(stmt: IRStatement, local: IRLocal) -> int:
    return (1 if stmt == local else 0) + sum(_count_mentions(child, local) for child in stmt.get_children())


def _mentions_local(stmt: IRStatement, local: IRLocal) -> bool:
    return stmt == local or any(_mentions_local(child, local) for child in stmt.get_children())


class IREnumConstructorFolder(TraversingIROptimizer):
    """Folds `t = EnumAlloc; t.param0 = a; t.param1 = b; ...` into `t = Construct(a, b, ...)`.

    HL sometimes lowers an enum construction as a bare alloc followed by
    per-field SetEnumField writes instead of a single MakeEnum. Left
    unfolded, the empty-args IREnumConstruct renders as a bare constructor
    name (valid only for a truly argument-less case) — for a construct that
    actually has params, that's a bare type/case reference assigned as a
    value, which Haxe rejects.
    """

    def visit_block(self, block: IRBlock) -> None:
        new_statements: List[IRStatement] = []
        i = 0
        stmts = block.statements
        while i < len(stmts):
            stmt = stmts[i]
            if (
                isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and isinstance(stmt.expr, IREnumConstruct)
                and not stmt.expr.args
            ):
                enum_def = stmt.expr.enum_type_idx.resolve(self.func.code).definition
                construct = None
                if isinstance(enum_def, Enum):
                    for index, c in enumerate(enum_def.constructs):
                        if (
                            disasm.enum_construct_name(self.func.code, enum_def, index)
                            == stmt.expr.construct_name
                        ):
                            construct = c
                            break
                if construct is not None and construct.params:
                    field_names = [f"param{n}" for n in range(len(construct.params))]
                    collected: Dict[str, IRExpression] = {}
                    # A field's value may be computed by statements that don't touch the new
                    # value (a switch reading another enum's parameter): the allocation has no
                    # effect of its own, so it can wait for them.
                    first = i + 1
                    while first < len(stmts) and not _mentions_local(stmts[first], stmt.target):
                        first += 1
                    if first > i + 1 and first < len(stmts):
                        stmts[i:first] = stmts[i + 1 : first] + [stmt]
                        new_statements.extend(stmts[i : first - 1])
                        i = first - 1
                    j = i + 1
                    stores: List[IRStatement] = []
                    hoisted: List[IRStatement] = []

                    def is_store(candidate: IRStatement) -> bool:
                        return (
                            isinstance(candidate, IRAssign)
                            and isinstance(candidate.target, IREnumField)
                            and candidate.target.value == stmt.target
                            and candidate.target.field_name in field_names
                            and candidate.target.field_name not in collected
                        )

                    while True:
                        while j < len(stmts) and is_store(stmts[j]):
                            field_stmt = cast(IRAssign, stmts[j])
                            collected[cast(IREnumField, field_stmt.target).field_name] = field_stmt.expr
                            stores.append(field_stmt)
                            j += 1
                        if len(collected) == len(field_names):
                            break
                        # Further stores may follow statements that never touch the value (they
                        # compute the next field). A value already collected is read where the
                        # constructor now stands instead, so it must be a plain local or constant
                        # that none of those statements mention.
                        k = j
                        while k < len(stmts) and not _mentions_local(stmts[k], stmt.target):
                            k += 1
                        if k == j or k >= len(stmts) or not is_store(stmts[k]):
                            break
                        between = stmts[j:k]
                        if not all(
                            isinstance(value, IRConst)
                            or (
                                isinstance(value, IRLocal)
                                and not any(_mentions_local(s, value) for s in between)
                            )
                            for value in collected.values()
                        ):
                            break
                        hoisted.extend(between)
                        j = k
                    if len(collected) == len(field_names):
                        stmt.expr.args = [collected[n] for n in field_names]
                        stmt.adopt(*stores)
                        new_statements.extend(hoisted)
                        new_statements.append(stmt)
                        i = j
                        continue
            new_statements.append(stmt)
            i += 1
        block.statements = new_statements
        for s in block.statements:
            for child in s.get_children():
                if isinstance(child, IRBlock):
                    self.visit_block(child)


class IRAnonObjectLiteralOptimizer(TraversingIROptimizer):
    """
    Folds `temp = {}; temp.f1 = e1; temp.f2 = e2; ...; use(temp)` into
    `use({f1: e1, f2: e2, ...})`, wherever the anonymous object has exactly
    one further reference and it's the very next statement.

    HashLink lowers every Haxe anonymous-object literal to a `{}` allocation
    followed by one field-assignment per key. `IRTraceOptimizer` already
    special-cases this for `trace()`'s implicit position argument; this pass
    generalizes it to any consumer — most notably the same `?pos:haxe.
    PosInfos` argument the compiler silently attaches to any function that
    declares one (e.g. every `haxe.PosException` subclass constructor),
    which otherwise bloats a two-line `throw new SomeException();` into six
    lines of DynObj scaffolding.
    """

    TARGET_OPCODES = {"New"}
    # Where `_set_child` can put a folded temp's value. Not a reference: `new Ref(t)`
    # takes the temp's address, which substituting would change.
    _SETTABLE_PARENTS = (
        IRArithmetic,
        IRBoolExpr,
        IRCall,
        IRField,
        IRCast,
        IRArrayAccess,
        IRNew,
        IREnumConstruct,
        IREnumField,
        IRArrayLiteral,
    )

    def _sink_allocations(self, stmts: List[IRStatement]) -> None:
        """Move an anonymous-object allocation down to its first field store.

        A field's value may be computed by statements that do not touch the object
        (an `if` choosing a closure); the allocation has no effect of its own, so
        it can wait for them and the stores can then form one literal.
        """
        i = 0
        while i < len(stmts):
            stmt = stmts[i]
            if (
                isinstance(stmt, IRAssign)
                and isinstance(stmt.target, IRLocal)
                and isinstance(stmt.expr, IRNew)
                and not stmt.expr.constructor_args
                and isinstance(stmt.expr.get_type().definition, (DynObj, Virtual))
            ):
                k = i + 1
                while k < len(stmts) and not self._stmt_uses_local(stmts[k], stmt.target):
                    k += 1
                first = stmts[k] if k < len(stmts) else None
                if (
                    k > i + 1
                    and isinstance(first, IRAssign)
                    and isinstance(first.target, IRField)
                    and first.target.target == stmt.target
                    and not any(isinstance(between, IRBlock) for between in stmts[i + 1 : k])
                ):
                    stmts.insert(k - 1, stmts.pop(i))
                    continue
            i += 1

    def visit_block(self, block: IRBlock) -> None:
        self._sink_allocations(block.statements)
        made_change = True
        while made_change:
            made_change = False
            new_statements: List[IRStatement] = []
            i = 0
            while i < len(block.statements):
                match = self._try_fold(block.statements, i)
                if match is not None:
                    consumer, consumed = match
                    new_statements.append(consumer)
                    i += consumed
                    made_change = True
                    continue
                new_statements.append(block.statements[i])
                i += 1
            block.statements = new_statements
        for stmt in block.statements:
            for child in stmt.get_children():
                if isinstance(child, IRBlock):
                    self.visit_block(child)

    def _try_fold(self, stmts: List[IRStatement], start: int) -> Optional[Tuple[IRStatement, int]]:
        stmt = stmts[start]
        if not isinstance(stmt, IRAssign) or not isinstance(stmt.target, IRLocal):
            return None
        if not isinstance(stmt.expr, IRNew) or stmt.expr.constructor_args:
            return None
        # Anonymous-object allocations show up as either a generic DynObj or,
        # when the compiler can infer the exact field set statically (as it
        # always can for the fixed fileName/lineNumber/className/methodName
        # shape of `?pos:haxe.PosInfos`), a structural Virtual type. A real
        # `new SomeClass()` allocation is always an Obj, never either of these.
        alloc_defn = stmt.expr.get_type().definition
        if not isinstance(alloc_defn, (DynObj, Virtual)):
            return None
        temp = stmt.target

        # HL allocates the object, then evaluates and stores each field in order; a
        # field's value may be computed into temps first. A literal evaluates its
        # fields in the same order, so those temps fold into the value they feed.
        stores: List[Tuple[str, IRExpression, List[Tuple[IRLocal, IRExpression]]]] = []
        pending: List[Tuple[IRLocal, IRExpression]] = []
        aliases: List[IRStatement] = []
        j = start + 1
        end = j
        while j < len(stmts):
            s = stmts[j]
            if (
                isinstance(s, IRAssign)
                and isinstance(s.target, IRLocal)
                and s.expr == temp
                and s.target != temp
                and not re.fullmatch(r"var\d+", s.target.name)
                and not pending
            ):
                # `var b = a` compiled to one register is re-emitted as a copy right after
                # the allocation, ahead of the stores that initialise the object.
                aliases.append(s)
                j += 1
                continue
            if (
                isinstance(s, IRAssign)
                and isinstance(s.target, IRField)
                and s.target.target == temp
                and isinstance(s.expr, IRExpression)
                and not self._expr_uses_local(s.expr, temp)
                and all(name != s.target.field_name for name, _, _ in stores)
            ):
                if not self._temps_fold_into(s.expr, pending, stmts, j):
                    break
                stores.append((s.target.field_name, s.expr, pending))
                pending = []
                j += 1
                end = j
                continue
            if (
                isinstance(s, IRAssign)
                and isinstance(s.target, IRLocal)
                and re.fullmatch(r"var\d+", s.target.name)
                and s.target != temp
                and isinstance(s.expr, IRExpression)
                and not self._expr_uses_local(s.expr, temp)
                and all(s.target != local for local, _ in pending)
            ):
                pending.append((s.target, s.expr))
                j += 1
                continue
            break
        j = end

        if not stores:
            return None
        moved = [s for s in stmts[start + 1 : j] if any(s is a for a in aliases)]
        if moved:
            # The copies share the object, so they can follow the stores.
            kept = [s for s in stmts[start + 1 : j] if not any(s is a for a in moved)]
            stmts[start + 1 : j] = kept + moved
            j -= len(moved)

        # The field values are only rewritten once the fold is certain.
        literal = IRObjectLiteral(self.func.code, [], alloc_defn)

        def commit() -> None:
            literal.fields = [(name, self._substitute_temps(value, temps)) for name, value, temps in stores]

        if (
            # A variable the source named keeps its declaration: folding it into its one use
            # would evaluate the object after the use's other arguments.
            re.fullmatch(r"var\d+", temp.name)
            and j < len(stmts)
            and self._count_local_refs(stmts[j], temp) == 1
            and not any(self._stmt_uses_local(later, temp) for later in stmts[j + 1 :])
            and self._substitute_use(stmts[j], temp, literal)
        ):
            commit()
            stmts[j].adopt(*stmts[start:j])  # the alloc + field-assign statements are dropped
            return stmts[j], j - start + 1

        # A dynamic object that several statements use is a `Dynamic` local grown field by field:
        # a literal in its place would be built as a typed structure of those fields instead.
        # (A field that is no identifier can only be written in a literal.)
        if isinstance(alloc_defn, DynObj) and all(name.isidentifier() for name, _, _ in stores):
            return None
        # Used more than once: the literal initialises the local. A structure type
        # (what the local is declared as) needs every one of its fields.
        if isinstance(alloc_defn, Virtual) and {name for name, _, _ in stores} != {
            field.name.resolve(self.func.code) for field in alloc_defn.fields
        }:
            return None
        commit()
        init = IRAssign(self.func.code, temp, literal)
        init.adopt(*stmts[start:j])
        return init, j - start

    def _temps_fold_into(
        self,
        value: IRExpression,
        temps: List[Tuple[IRLocal, IRExpression]],
        stmts: List[IRStatement],
        store_idx: int,
    ) -> bool:
        """Whether the temps computed for a field fold into its `value`.

        Each has to be read exactly once, by the value or by a later temp that is, in
        the order the temps were computed, where it can be replaced, and never again
        after the store.
        """
        if not temps:
            return True
        defs = {local.name: expr for local, expr in temps}
        order: List[str] = []
        replaceable = True

        def walk(expr: IRStatement, parent: Optional[IRStatement]) -> None:
            nonlocal replaceable
            if isinstance(expr, IRLocal) and expr.name in defs:
                if parent is not None and not isinstance(parent, self._SETTABLE_PARENTS):
                    replaceable = False
                walk(defs[expr.name], None)
                order.append(expr.name)
                return
            for child in expr.get_children():
                walk(child, expr)

        walk(value, None)
        if not replaceable or order != [local.name for local, _ in temps]:
            return False
        for local, _ in temps:
            for later in stmts[store_idx + 1 :]:
                if isinstance(later, IRAssign) and later.target == local:
                    if self._expr_uses_local(later.expr, local):
                        return False
                    break
                if self._stmt_uses_local(later, local):
                    return False
        return True

    def _substitute_temps(
        self, value: IRExpression, temps: List[Tuple[IRLocal, IRExpression]]
    ) -> IRExpression:
        """`value` with the temps `_temps_fold_into` accepted replaced by what they hold."""
        for local, expr in reversed(temps):
            if value == local:
                value = expr
            else:
                self._replace_in_expr(value, local, expr)
        return value

    def _substitute_use(self, stmt: IRStatement, local: IRLocal, replacement: IRExpression) -> bool:
        if isinstance(stmt, IRAssign):
            changed = False
            if stmt.expr == local:
                stmt.expr = replacement
                changed = True
            elif isinstance(stmt.expr, IRExpression) and self._replace_in_expr(stmt.expr, local, replacement):
                changed = True
            if isinstance(stmt.target, IRExpression) and stmt.target != local:
                if self._replace_in_expr(stmt.target, local, replacement):
                    changed = True
            return changed
        if isinstance(stmt, (IRReturn, IRThrow)):
            if stmt.value == local:
                stmt.value = replacement
                return True
            if stmt.value is not None:
                return self._replace_in_expr(stmt.value, local, replacement)
            return False
        if isinstance(stmt, IRExpression):
            return self._replace_in_expr(stmt, local, replacement)
        return False

    def _replace_in_expr(self, expr: IRExpression, local: IRLocal, replacement: IRExpression) -> bool:
        made_change = False
        for i, child in enumerate(expr.get_children()):
            if not isinstance(child, IRExpression):
                continue
            if child == local:
                if self._set_child(expr, i, replacement):
                    made_change = True
                continue
            if self._replace_in_expr(child, local, replacement):
                made_change = True
        return made_change

    def _set_child(self, parent: IRExpression, index: int, value: IRExpression) -> bool:
        children = parent.get_children()
        if index >= len(children):
            return False
        child = children[index]
        if isinstance(parent, (IRArithmetic, IRBoolExpr)):
            if child is parent.left:
                parent.left = value
                return True
            if child is parent.right:
                parent.right = value
                return True
        elif isinstance(parent, IRCall):
            if parent.target is child:
                parent.target = cast(Any, value)
                return True
            for j, arg in enumerate(parent.args):
                if arg is child:
                    parent.args[j] = value
                    return True
        elif isinstance(parent, IRField):
            if child is parent.target:
                parent.target = value
                return True
        elif isinstance(parent, IRCast):
            if child is parent.expr:
                parent.expr = value
                return True
        elif isinstance(parent, IRArrayAccess):
            if child is parent.array:
                parent.array = value
                return True
            if child is parent.index:
                parent.index = value
                return True
        elif isinstance(parent, IRNew):
            for j, arg in enumerate(parent.constructor_args):
                if arg is child:
                    parent.constructor_args[j] = value
                    return True
        elif isinstance(parent, IREnumConstruct):
            for j, arg in enumerate(parent.args):
                if arg is child:
                    parent.args[j] = value
                    return True
        elif isinstance(parent, IREnumField):
            if child is parent.value:
                parent.value = value
                return True
        elif isinstance(parent, IRArrayLiteral):
            for j, element in enumerate(parent.elements):
                if element is child:
                    parent.elements[j] = value
                    return True
        elif isinstance(parent, IRRef):
            if child is parent.target:
                parent.target = value
                return True
        return False

    def _count_local_refs(self, stmt: IRStatement, local: IRLocal) -> int:
        if stmt == local:
            return 1
        return sum(self._count_local_refs(child, local) for child in stmt.get_children())

    def _stmt_uses_local(self, stmt: IRStatement, local: IRLocal) -> bool:
        return self._count_local_refs(stmt, local) > 0

    def _expr_uses_local(self, expr: IRExpression, local: IRLocal) -> bool:
        return self._count_local_refs(expr, local) > 0


class IRShiftConstantOptimizer(TraversingIROptimizer):
    """
    Replaces shift-amount locals with their constant values when the local is
    assigned a constant and not yet redefined. This cleans up bytecode patterns
    like `var n = 1; x = y << n` without the broader risks of full copy
    propagation.
    """

    def _replace_shift_const(self, expr: IRExpression, const_map: Dict[IRLocal, IRConst]) -> bool:
        if isinstance(expr, IRArithmetic) and expr.op.value in ("<<", ">>", ">>>"):
            if isinstance(expr.right, IRLocal) and expr.right in const_map:
                expr.right = const_map[expr.right]
                return True
        made_change = False
        if isinstance(expr, (IRArithmetic, IRBoolExpr)):
            if expr.left is not None and self._replace_shift_const(expr.left, const_map):
                made_change = True
            if expr.right is not None and self._replace_shift_const(expr.right, const_map):
                made_change = True
        elif isinstance(expr, IRCall):
            if expr.target is not None and self._replace_shift_const(expr.target, const_map):
                made_change = True
            for arg in expr.args:
                if self._replace_shift_const(arg, const_map):
                    made_change = True
        elif isinstance(expr, IRCast):
            if self._replace_shift_const(expr.expr, const_map):
                made_change = True
        elif isinstance(expr, IRField):
            if self._replace_shift_const(expr.target, const_map):
                made_change = True
        elif isinstance(expr, IRArrayAccess):
            if self._replace_shift_const(expr.array, const_map):
                made_change = True
            if self._replace_shift_const(expr.index, const_map):
                made_change = True
        return made_change

    def _apply_to_statement(self, stmt: IRStatement, const_map: Dict[IRLocal, IRConst]) -> None:
        if isinstance(stmt, IRAssign):
            self._replace_shift_const(stmt.expr, const_map)
        elif isinstance(stmt, IRReturn):
            if stmt.value is not None:
                self._replace_shift_const(stmt.value, const_map)
        elif isinstance(stmt, IRConditional):
            self._replace_shift_const(stmt.condition, const_map)
        elif isinstance(stmt, IRPrimitiveJump):
            for attr in ("left", "right", "cond"):
                val = getattr(stmt, attr, None)
                if val is not None:
                    self._replace_shift_const(val, const_map)
        elif isinstance(stmt, IRSwitch):
            self._replace_shift_const(stmt.value, const_map)

    def visit_block(self, block: IRBlock) -> None:
        const_map: Dict[IRLocal, IRConst] = {}
        for stmt in block.statements:
            # Apply current constant mappings before updating them, so the
            # definition site itself is not rewritten.
            self._apply_to_statement(stmt, const_map)

            if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal):
                target_local = stmt.target
                const_map.pop(target_local, None)
                # Only substitute compiler-generated temporaries (`varN`):
                # user-named shift-amount variables (e.g. `x << n`) are
                # meaningful source identifiers and substituting their value
                # in destroys the symbolic shift the user actually wrote,
                # even though the bytecode result is equivalent.
                if isinstance(stmt.expr, IRConst) and re.fullmatch(r"var\d+", target_local.name):
                    const_map[target_local] = stmt.expr


def _origin_ops(stmts: List[IRStatement]) -> Set[int]:
    ops: Set[int] = set()
    stack: List[IRStatement] = list(stmts)
    while stack:
        node = stack.pop()
        ops |= node.src_op_idxs
        stack.extend(child for child in node.get_children() if child is not node)
    return ops


def _same_arm(a: List[IRStatement], b: List[IRStatement]) -> bool:
    """Two arms that read the same and come from the same bytecode.

    Merging `if (A) { T } else if (B) { T }` into `A || B` is right when `T` is one jump target
    the structurer reached twice (identical source opcodes). Two copies of `T` in the bytecode
    (`T` written out under each test, as Haxe's pattern matcher does for a default) are separate
    blocks, and one `||` would join them on recompile."""
    if not _stmt_lists_structurally_equal(a, b):
        return False
    ops_a, ops_b = _origin_ops(a), _origin_ops(b)
    return not ops_a or not ops_b or ops_a == ops_b


class IRGuardOrMerger(TraversingIROptimizer):
    """Merge `if (A) { T } else { if (B) { T } else { W } } }` into a single
    `if (A || B) { T } else { W }` when both `T` branches perform the exact
    same action.

    This is the inverse of how Haxe's `||`/`&&` short-circuiting lowers to
    bytecode: `if (A || B) X; else Y;` compiles to a nested guard where the
    "taken" branch is reachable from two jump targets. Without this merge,
    the decompiled source duplicates the action under two separate branches,
    which recompiles to different (larger) bytecode than the original.
    """

    def visit_block(self, block: IRBlock) -> None:
        new_statements: List[IRStatement] = []
        i = 0
        stmts = block.statements
        while i < len(stmts):
            stmt = stmts[i]
            if isinstance(stmt, IRConditional):
                # Re-attempt on a freshly merged conditional: a chain of N
                # nested `if`s with empty/matching elses (like
                # `if (a) { if (b) { if (c) { X } } }`) collapses fully in
                # one pass instead of one level per optimizer invocation,
                # since each merge's result can itself be the outer half of
                # the next one.
                merged_once = True
                while merged_once:
                    merged_once = False
                    for attempt in (
                        self._try_merge_else,
                        self._try_merge_true,
                        self._try_merge_and_else,
                        self._try_merge_and_no_else,
                        self._try_merge_and_empty_else,
                    ):
                        candidate = attempt(stmt)
                        if candidate is not None:
                            stmt = candidate
                            merged_once = True
                            break
                if stmt is not stmts[i]:
                    new_statements.append(stmt)
                    i += 1
                    continue
                merged2 = self._try_merge_sibling(stmt, stmts[i + 1 :])
                if merged2 is not None:
                    new_cond, consumed_siblings = merged2
                    new_statements.append(new_cond)
                    i += 1 + consumed_siblings
                    continue
                merged3 = self._try_merge_sibling_and(stmt, stmts[i + 1 :])
                if merged3 is not None:
                    new_cond, consumed_siblings = merged3
                    new_statements.append(new_cond)
                    i += 1 + consumed_siblings
                    continue
            new_statements.append(stmt)
            i += 1
        block.statements = new_statements

    def _try_merge_else(self, stmt: IRConditional) -> Optional[IRConditional]:
        """if (A) { T } else { if (B) { T } else { W } } -> if (A || B) { T } else { W }"""
        outer_true = stmt.true_block.statements
        false_stmts = stmt.false_block.statements
        if not outer_true or len(false_stmts) != 1:
            return None
        inner = false_stmts[0]
        if not isinstance(inner, IRConditional):
            return None
        if _same_arm(outer_true, inner.true_block.statements):
            or_cond = IRBoolExpr(
                self.func.code,
                IRBoolExpr.CompareType.OR,
                stmt.condition,
                inner.condition,
            )
            merged = IRConditional(self.func.code, or_cond, inner.true_block, inner.false_block)
            merged.adopt(stmt, inner)
            return merged
        return None

    def _try_merge_true(self, stmt: IRConditional) -> Optional[IRConditional]:
        """if (A) { if (B) { T } } else { T } -> if (!A || B) { T } { inner's else }

        Mirror of _try_merge_else with the nested conditional in the TRUE branch
        instead of the FALSE branch — the shape HL's short-circuit-OR lowering
        produces when the "taken" (throwing/returning) action is reached via the
        *first* condition being true, and the second check sits inside the
        "first condition false" arm instead of the other way around.

        Also handles the common staged-RHS shape where Haxe evaluates the second
        condition into a temp first::

            if (A) { t = B(); if (t) { T } } else { T }
                -> if (!A || B()) { T }

        The temp is moved (it is single-use), not duplicated, so B() runs once
        either way — only when A is false, exactly as the short-circuit requires.
        """
        outer_true = stmt.true_block.statements
        false_stmts = stmt.false_block.statements
        if not false_stmts:
            return None
        resolved = self._resolve_or_inner(outer_true)
        if resolved is None:
            return None
        inner, rhs_cond, temp_assign = resolved
        if _same_arm(false_stmts, inner.true_block.statements):
            not_a = self._invert(stmt.condition)
            or_cond = IRBoolExpr(self.func.code, IRBoolExpr.CompareType.OR, not_a, rhs_cond)
            merged = IRConditional(self.func.code, or_cond, inner.true_block, inner.false_block)
            if temp_assign is not None:
                merged.adopt(stmt, inner, temp_assign)
            else:
                merged.adopt(stmt, inner)
            return merged
        return None

    def _resolve_or_inner(
        self, outer_true: List[IRStatement]
    ) -> Optional[Tuple[IRConditional, IRExpression, Optional[IRStatement]]]:
        """Extract the inner conditional and the expression to use as the OR
        right-hand side from a short-circuit-OR true branch.

        Returns (inner_conditional, rhs_expression, temp_definition_or_None).
        The temp_definition is the staged `t = B()` assignment, when present,
        so the caller can drop it (the RHS is folded into the merged condition).
        """
        if not outer_true:
            return None
        # Bare shape: [if (B) { T }] — RHS is the inner condition itself.
        if len(outer_true) == 1:
            inner = outer_true[0]
            if isinstance(inner, IRConditional):
                return inner, inner.condition, None
            return None
        # Staged shape: [t = B(); if (t) { T }] — fold B() into the condition.
        if len(outer_true) == 2:
            temp_stmt, inner = outer_true
            if not (isinstance(temp_stmt, IRAssign) and isinstance(temp_stmt.target, IRLocal)):
                return None
            if not isinstance(inner, IRConditional):
                return None
            temp = temp_stmt.target
            cond = inner.condition
            if not self._condition_is_temp(cond, temp):
                return None
            # The temp must be read only here (single-use) so folding is a move.
            if self._count_reads(outer_true, temp) != 1:
                return None
            return inner, temp_stmt.expr, temp_stmt
        return None

    def _condition_is_temp(self, cond: IRExpression, temp: IRLocal) -> bool:
        """True if `cond` is `temp is true` / `temp` (the staged temp being tested."""
        if cond == temp:
            return True
        return isinstance(cond, IRBoolExpr) and cond.op == IRBoolExpr.CompareType.ISTRUE and cond.left == temp

    def _count_reads(self, stmts: List[IRStatement], local: IRLocal) -> int:
        """Count reads of `local` across `stmts`, ignoring a bare write to it."""
        count = 0

        def walk(e: Optional[IRExpression]) -> None:
            nonlocal count
            if e is None:
                return
            if e == local:
                count += 1
                return
            for c in e.get_children():
                if isinstance(c, IRExpression):
                    walk(c)

        for s in stmts:
            if isinstance(s, IRAssign):
                tgt = s.target
                if isinstance(tgt, IRArrayAccess):
                    walk(tgt.index)
                    walk(tgt.array)
                elif tgt == local:
                    walk(s.expr)
                    continue
                walk(s.expr)
            else:
                for c in s.get_children():
                    if isinstance(c, IRExpression):
                        walk(c)
        return count

    def _try_merge_and_else(self, stmt: IRConditional) -> Optional[IRConditional]:
        """if (A) { if (B) { X } else { Y } } else { Y } -> if (A && B) { X } else { Y }

        The shape Haxe's short-circuit-&& lowering produces when both arms of
        the inner conditional have real bodies and the outer else duplicates
        the inner else. Without this merge the decompiled source duplicates Y
        under two separate branches, recompiling to a second copy of Y.
        """
        outer_true = stmt.true_block.statements
        false_stmts = stmt.false_block.statements
        if len(outer_true) != 1 or not false_stmts:
            return None
        inner = outer_true[0]
        if not isinstance(inner, IRConditional) or not inner.false_block.statements:
            return None
        if _same_arm(false_stmts, inner.false_block.statements):
            and_cond = IRBoolExpr(self.func.code, IRBoolExpr.CompareType.AND, stmt.condition, inner.condition)
            merged = IRConditional(self.func.code, and_cond, inner.true_block, inner.false_block)
            merged.adopt(stmt, inner)
            return merged
        return None

    def _try_merge_and_no_else(self, stmt: IRConditional) -> Optional[IRConditional]:
        """if (A) { if (B) { X } } (no else anywhere) -> if (A && B) { X }

        The plain shape Haxe's flat `A && B` lowers to when neither operand
        needs inverting: unlike `_try_merge_and_else`, there's no else body on
        either side to prove equal before merging - an empty else can't
        diverge, so there's nothing to duplicate or drop by combining them.
        """
        if stmt.false_block.statements:
            return None
        outer_true = stmt.true_block.statements
        if len(outer_true) != 1:
            return None
        inner = outer_true[0]
        if not isinstance(inner, IRConditional) or inner.false_block.statements:
            return None
        and_cond = IRBoolExpr(self.func.code, IRBoolExpr.CompareType.AND, stmt.condition, inner.condition)
        merged = IRConditional(self.func.code, and_cond, inner.true_block, inner.false_block)
        merged.adopt(stmt, inner)
        return merged

    def _try_merge_and_empty_else(self, stmt: IRConditional) -> Optional[IRConditional]:
        """if (A) { if (B') { } else { X } } (empty else on both) -> if (A && B) { X }

        Haxe's `A && B` can lower with the second comparison inverted and the
        real body in its *false* arm (the empty true arm is the fall-through):
        the inner `if (code <= MAX) {} else { return ...; }` is `code > MAX`'s
        complement guarding X. Inverting B' back and AND-ing it onto A recovers
        the flat `A && B` the source wrote. Both outers must have empty else —
        if !A does something, X isn't simply gated by `A && B`."""
        if stmt.false_block.statements:
            return None
        outer_true = stmt.true_block.statements
        if len(outer_true) != 1:
            return None
        inner = outer_true[0]
        if not isinstance(inner, IRConditional):
            return None
        # Real body lives in the inner FALSE arm; inner true arm must be empty.
        if inner.true_block.statements or not inner.false_block.statements:
            return None
        if not isinstance(inner.condition, IRBoolExpr):
            return None
        inner_cond = self._invert(inner.condition)
        and_cond = IRBoolExpr(self.func.code, IRBoolExpr.CompareType.AND, stmt.condition, inner_cond)
        merged = IRConditional(self.func.code, and_cond, inner.false_block, stmt.false_block)
        merged.adopt(stmt, inner)
        return merged

    def _try_merge_sibling(
        self, stmt: IRConditional, following: List[IRStatement]
    ) -> Optional[Tuple[IRConditional, int]]:
        """if (A) { if (B) { T } REST } (empty else), followed in the parent
        block by T as the fallthrough-when-!A path -> if (!A || B) { T } { REST },
        consuming T's statements from the parent block."""
        outer_true = stmt.true_block.statements
        if stmt.false_block.statements or not outer_true:
            return None
        inner = outer_true[0]
        if not isinstance(inner, IRConditional) or inner.false_block.statements:
            return None
        inner_true = inner.true_block.statements
        if not inner_true or len(following) < len(inner_true):
            return None
        if not _same_arm(inner_true, following[: len(inner_true)]):
            return None
        not_a = self._invert(stmt.condition)
        or_cond = IRBoolExpr(self.func.code, IRBoolExpr.CompareType.OR, not_a, inner.condition)
        rest_block = IRBlock(self.func.code)
        rest_block.statements = outer_true[1:]
        merged = IRConditional(self.func.code, or_cond, inner.true_block, rest_block)
        # The consumed parent-block siblings duplicate inner_true's *content*
        # (that's the merge precondition) but are distinct compiled copies with
        # their own opcodes, same as stmt/inner themselves being replaced.
        merged.adopt(stmt, inner, *following[: len(inner_true)])
        return merged, len(inner_true)

    def _try_merge_sibling_and(
        self, stmt: IRConditional, following: List[IRStatement]
    ) -> Optional[Tuple[IRConditional, int]]:
        """if (A) { if (B) { X } else { Y } TAIL } (empty else), followed in
        the parent block by Y then TAIL again (the fallthrough-when-!A path
        repeats the else-action and shared tail-code) -> if (A && B) { X }
        else { Y } TAIL, consuming Y+TAIL's statements from the parent block.

        Also handles B's else being empty with Y living in TAIL instead, when
        X is terminal (continue/break/return/throw): since X never falls
        through, TAIL is only reachable via B-false, so it plays the same
        role as an inline else -- if (A) { if (B) { X } TAIL } (empty else),
        followed by TAIL again -> if (A && B) { X } else { TAIL }, consuming
        all of TAIL's duplicate from the parent block (there's no separate
        shared-tail remainder left over, unlike the inline-else case above).
        """
        outer_true = stmt.true_block.statements
        if stmt.false_block.statements or not outer_true:
            return None
        inner = outer_true[0]
        if not isinstance(inner, IRConditional):
            return None
        tail = outer_true[1:]
        inner_false = inner.false_block.statements
        if inner_false:
            wanted = inner_false + tail
            false_block = inner.false_block
            consumed = len(inner_false)
        elif (
            tail
            and inner.true_block.statements
            and isinstance(inner.true_block.statements[-1], (IRContinue, IRBreak, IRReturn, IRThrow))
        ):
            wanted = tail
            false_block = IRBlock(self.func.code)
            false_block.statements = tail
            consumed = len(wanted)
        else:
            return None
        if not wanted or len(following) < len(wanted):
            return None
        if not _same_arm(wanted, following[: len(wanted)]):
            return None
        and_cond = IRBoolExpr(self.func.code, IRBoolExpr.CompareType.AND, stmt.condition, inner.condition)
        merged = IRConditional(self.func.code, and_cond, inner.true_block, false_block)
        merged.adopt(stmt, inner, *following[: len(wanted)])
        return merged, consumed

    def _invert(self, cond: IRExpression) -> IRExpression:
        """Return a negated copy of a boolean expression. Flips simple
        comparisons (>= becomes <, etc.) in place on a shallow copy rather
        than wrapping with a unary NOT, which existing code doesn't expect
        to need parenthesizing."""
        if isinstance(cond, IRBoolExpr) and cond.op not in (
            IRBoolExpr.CompareType.OR,
            IRBoolExpr.CompareType.AND,
            IRBoolExpr.CompareType.NOT,
        ):
            inverted = copy.copy(cond)
            try:
                inverted.invert()
                return inverted
            except DecompError:
                pass
        return IRBoolExpr(self.func.code, IRBoolExpr.CompareType.NOT, cond)


class IRTypedCatchOptimizer(IROptimizer):
    """
    Restores typed catch clauses from HL's dynamic dispatch lowering.

    Haxe lowers `try T catch (e:X1) C1 ... catch (e:Xn) Cn` into a single
    dynamic trap whose catch block is a dispatch chain:

        t = X1.check(e); if (t) C1 else { ... t = Xn.check(e); if (t) Cn else {
        t = haxe.ValueException.check(e); if (t) { ve = cast(e, haxe.ValueException);
            t = Std.isOfType(ve.value, Xj); if (t) Cj ... else throw ve }
        else throw e }}

    (the ValueException arm unwraps values thrown via `throw value`). When
    every arm transfers control (throw/return/continue), restructuring flattens
    the chain into sequential `if (t) {...}` guards with empty else-blocks and
    the terminal throw at the same level; the walkers below accept the nested,
    flat, and mixed shapes.

    The native `Xi.check` arms and the unwrap arm's `isOfType` sub-arms are two
    copies of the same clause bodies; the unwrap copies keep the cleanest
    binding shape, so clauses are restored from them (the native arms only
    contribute the type list, cross-checked against the unwrap sub-arms).

    Further handled: clause bodies that use the caught value start with
    `v = cast(ve.value, Xi)` (or `v = ve.value`) and may reuse the catch
    register as scratch — the restored clause binds `v`; statements after the
    terminal `throw e` (the trap region's continuation, lifted into the catch
    block when the try side never falls through) are spliced back out after
    the restored try/catch.
    """

    TARGET_OPCODES = {"Trap"}

    def optimize(self) -> None:
        self._process_block(self.func.block)

    def _process_block(self, block: IRBlock) -> None:
        new_stmts: List[IRStatement] = []
        for stmt in list(block.statements):
            new_stmts.extend(self._process_stmt(stmt))
        block.statements = new_stmts

    def _process_stmt(self, stmt: IRStatement) -> List[IRStatement]:
        """Restore children first, then splice any continuation after this statement.

        A non-fallthrough try can absorb later try/catches into its continuation.
        Their dispatch registers may reuse this catch's type aliases; restoring
        them first prevents those independent definitions from looking like
        escaped aliases when restoring the enclosing catch.
        """
        if isinstance(stmt, IRTryCatch):
            self._process_block(stmt.try_block)
            self._process_block(stmt.catch_block)
            for _, extra_block in stmt.extra_catches:
                self._process_block(extra_block)
            trail = self._restore(stmt)
            return [stmt, *trail]
        if isinstance(stmt, IRConditional):
            self._process_block(stmt.true_block)
            if stmt.false_block is not None:
                self._process_block(stmt.false_block)
        elif isinstance(stmt, (IRWhileLoop, IRPrimitiveLoop, IRForEachLoop, IRIntRangeLoop)):
            self._process_block(stmt.body)
        elif isinstance(stmt, IRSwitch):
            for case_block in stmt.cases.values():
                self._process_block(case_block)
            if stmt.default is not None:
                self._process_block(stmt.default)
        return [stmt]

    def _restore(self, tc: IRTryCatch) -> List[IRStatement]:
        """Restore typed catches on `tc`. Returns continuation statements to
        splice after the try/catch (empty on no match)."""
        e = tc.catch_local
        if e is None or tc.extra_catches:
            return []
        stmts = tc.catch_block.statements
        self._dispatch_aliases: Set[IRLocal] = set()
        self._catch_all: Optional[List[IRStatement]] = None
        arms: List[Tuple[Type, IRBlock]] = []
        unwrap_arms: List[Tuple[Type, IRBlock]] = []
        direct = self._restore_direct_checks(tc, e, stmts)
        if direct is not None:
            return direct
        consumed = self._parse_check_chain(stmts, 0, e, arms, unwrap_arms)
        if consumed is None or not arms:
            return []
        # haxe.Exception-subclass catch types never arrive wrapped in a
        # ValueException, so HL emits no isOfType sub-arm for them: the unwrap
        # arm re-dispatches exactly the non-exception caught types (and is
        # absent entirely when every caught type is an exception subclass).
        non_exc_arms = [(t, b) for t, b in arms if not self._is_exception_type(t)]
        if sorted(self._type_name(t) for t, _ in unwrap_arms) != sorted(
            self._type_name(t) for t, _ in non_exc_arms
        ):
            return []
        bodies_by_name = {self._type_name(t): b for t, b in unwrap_arms}
        clauses = []
        for typ, native_body in arms:
            if self._is_exception_type(typ):
                # No unwrap copy exists; the native arm body is the clause body.
                clause = self._make_clause(typ, native_body, e, native=True)
            else:
                clause = self._make_clause(typ, bodies_by_name[self._type_name(typ)], e)
            clauses.append(clause)
        if any(clause is None for clause in clauses):
            return []
        if self._catch_all is not None:
            catch_all = self._make_catch_all(self._catch_all, e)
            if catch_all is None:
                return []
            clauses.append(catch_all)
        if any(
            self._references_local(body, alias)
            for alias in self._dispatch_aliases
            for _, body in (clause for clause in clauses if clause is not None)
        ) or any(
            self._references_local(stmt, alias)
            for alias in self._dispatch_aliases
            for stmt in stmts[consumed:]
        ):
            return []
        assert clauses[0] is not None
        first_local, first_body = clauses[0]
        tc.catch_local = first_local
        tc.catch_block = first_body
        tc.extra_catches = [clause for clause in clauses[1:] if clause is not None]
        return list(stmts[consumed:])

    # --- direct `BaseType.check` lowering (no ValueException unwrap) --------
    #
    # Older Haxe targets throw the Dynamic value itself, so the catch dispatch is
    # just `t = BaseType.check(C, e); if (t) ARM else NEXT` per typed clause,
    # ending in `throw e` or the `catch (e:Dynamic)` body. There is no
    # ValueException arm to cross-check, and clause bodies read the caught value
    # as `cast(e, C)` (the SafeCast/UnsafeCast the compiler emitted for the
    # binding), which the clause binding replaces.

    def _restore_direct_checks(
        self, tc: IRTryCatch, e: IRLocal, stmts: List[IRStatement]
    ) -> Optional[List[IRStatement]]:
        """Restore `catch (e:C)` clauses from the direct-check lowering.
        Returns the continuation statements to splice after the try/catch, or
        None when `stmts` is not that shape."""
        parsed = self._parse_direct_chain(stmts, e)
        if parsed is None or not parsed[0]:
            return None
        clauses, catch_all, consumed = parsed
        # The unwrap lowering also opens with native `X.check(e)` arms; its
        # ValueException arm and isOfType sub-chain must not be mistaken for
        # typed clauses / a catch-all body.
        if (
            any(
                self._type_name(self._instance_type(typ)) in ("haxe.ValueException", "haxe.Exception")
                for typ, _ in clauses
            )
            # A clause body or the catch-all still holding check/isOfType
            # calls or `.value` unwraps is the ValueException lowering's
            # sub-dispatch, not user code — this isn't the direct lowering.
            or any(self._contains_type_dispatch(arm.statements, e) for _, arm in clauses)
            or (catch_all is not None and self._contains_type_dispatch(catch_all, e))
        ):
            return None
        built: List[Tuple[IRLocal, IRBlock]] = []
        for typ, body in clauses:
            clause = self._make_direct_clause(typ, body, e)
            if clause is None:
                return None
            built.append(clause)
        if catch_all is not None:
            # This lowering has no wrapper. The catch-all body still reads
            # the original trap local, not a new, unrelated local named "e".
            catch_all_block = IRBlock(self.func.code)
            catch_all_block.statements = catch_all
            binding = e if self._references_local(catch_all_block, e) else IRLocal("e", e.type, e.code)
            built.append((binding, catch_all_block))
        tc.catch_local = built[0][0]
        tc.catch_block = built[0][1]
        tc.extra_catches = built[1:]
        return list(stmts[consumed:])

    def _parse_direct_chain(
        self, stmts: List[IRStatement], e: IRLocal
    ) -> Optional[Tuple[List[Tuple[Type, IRBlock]], Optional[List[IRStatement]], int]]:
        """Match `t = check(C, e); if (t) ARM else NEXT` chains. Returns
        (clauses, catch_all_body_or_None, consumed_count).

        Haxe emits the dispatch flat — `check; if (t) ARM else {}` pairs one
        after another — with the next pair continuing in the empty else slot's
        fall-through, or nested inside a non-empty else. The chain ends at
        `throw e` (no catch-all) or at the first statement that isn't a
        check-pair/throw, which is the `catch (e:Dynamic)` body. The parse only
        counts when it accounts for every statement: a trailing dispatch the
        chain didn't consume means this isn't the direct lowering (e.g. the
        ValueException unwrap lowering opens the same way)."""
        clauses: List[Tuple[Type, IRBlock]] = []
        i = 0
        while i < len(stmts):
            stmt = stmts[i]
            if isinstance(stmt, IRThrow):
                # `throw e` ends the chain only as the last statement; earlier
                # (or non-`e`) throws are the catch-all body's own code.
                if stmt.value is e and i + 1 == len(stmts):
                    return clauses, None, i + 1
                break
            if i + 1 >= len(stmts):
                break
            matched = self._match_check_pair(stmt, stmts[i + 1], e)
            if matched is None:
                break
            typ, _tname, arm, cond = matched
            else_stmts = cond.false_block.statements
            if else_stmts:
                # The rest of the chain (or the catch-all) is nested in the else.
                if (
                    len(else_stmts) == 1
                    and isinstance(else_stmts[0], IRThrow)
                    and else_stmts[0].value is e
                ):
                    clauses.append((typ, arm))
                    return clauses, None, i + 2
                sub = self._parse_direct_chain(else_stmts, e)
                if sub is not None and sub[2] == len(else_stmts):
                    sub_clauses, sub_all, _sub_consumed = sub
                    clauses.append((typ, arm))
                    clauses.extend(sub_clauses)
                    return clauses, sub_all, i + 2
                # Not a chain: the else is the catch-all body.
                clauses.append((typ, arm))
                return clauses, list(else_stmts), i + 2
            # A flat check only dispatches exclusively if the matched arm
            # cannot fall through into the following check or handler.
            if i + 2 < len(stmts) and not self._terminates(arm.statements):
                return None
            clauses.append((typ, arm))
            i += 2
        # The catch-all owns this tail; it is not also a post-try continuation.
        if not clauses:
            return None
        return clauses, stmts[i:], len(stmts)

    def _make_direct_clause(
        self, typ: Type, body: IRBlock, e: IRLocal
    ) -> Optional[Tuple[IRLocal, IRBlock]]:
        """Build one restored clause: bind the caught value to a local of `typ`
        and rewrite the body's `cast(e, typ)` reads (and stray `e` reads) to it."""
        inst = self._instance_type(typ)
        stmts = list(body.statements)
        # `v = cast(e, T)` / `v = e` as the first statement binds the caught value
        # the way `_make_clause` does for the unwrap lowering.
        source: Optional[IRLocal] = None
        rest = stmts
        if stmts:
            first = stmts[0]
            if isinstance(first, IRAssign) and isinstance(first.target, IRLocal):
                expr = first.expr
                inner = expr.expr if isinstance(expr, IRCast) else expr
                if inner is e and (expr is e or self._cast_is_type(expr, inst)):
                    source = first.target
                    rest = stmts[1:]
        # Cast nodes `cast(e, T)` where T is the caught type collapse to the
        # binding; every other read of `e` becomes the binding too (a Dyn-typed
        # read of an `e:Int` binding is impossible in valid source, and the
        # binding is the closest faithful value).
        strip: Set[int] = set()
        stack: List[Any] = list(rest)
        while stack:
            node = stack.pop()
            for child in node.get_children():
                if isinstance(child, IRCast) and child.expr is e and self._cast_is_type(child, inst):
                    strip.add(id(child))
                stack.append(child)
        if source is None and not strip and not any(self._references_local(s, e) for s in rest):
            # The body never reads the caught value: bind `e` like the native path.
            try:
                idx = self.func.code.types.index(inst)
            except ValueError:
                return None
            return IRLocal("e", tIndex(idx), self.func.code), body
        strip.add(id(e))
        return self._bind_clause(inst, source or e, rest, strip)

    def _contains_type_dispatch(self, stmts: List[IRStatement], e: IRLocal) -> bool:
        """True when `stmts` still holds catch-dispatch plumbing: a `check`/
        `isOfType` call or a `.value` unwrap read. Such a body is the unwrap
        lowering's sub-chain, not a catch-all clause."""
        stack: List[Any] = list(stmts)
        while stack:
            node = stack.pop()
            if isinstance(node, IRCall):
                target = node.target
                if isinstance(target, IRConst) and isinstance(target.value, Function):
                    fname = self.func.code.partial_func_name(target.value)
                    if fname == "check" or fname.endswith(".check") or "isOfType" in fname:
                        return True
            if self._is_value_field(node):
                return True
            stack.extend(node.get_children())
        return False

    def _cast_is_type(self, expr: IRExpression, typ: Type) -> bool:
        """True when `expr` is an IRCast whose target is `typ` (by rendered name)."""
        return (
            isinstance(expr, IRCast)
            and self._type_name(expr.get_type()) == self._type_name(typ)
        )

    # --- dispatch-chain walkers -------------------------------------------
    #
    # Both chains are sequences of `t = <call>; if (t) ARM else NEXT` pairs
    # terminated by `throw <local>`. NEXT is one of:
    #   - [throw local]            -> nested terminal
    #   - []                       -> flat continuation (next pair or the
    #                                 terminal throw follows at this level)
    #   - more pairs               -> nested continuation (must consume all)

    def _parse_check_chain(
        self,
        stmts: List[IRStatement],
        i: int,
        e: IRLocal,
        arms: List[Tuple[Type, IRBlock]],
        unwrap_arms: List[Tuple[Type, IRBlock]],
    ) -> Optional[int]:
        """Walk native `X.check(e)` arms. Returns the index just past the
        terminal `throw e`, or None if the shape breaks."""
        flat_prev_terminates = True
        last_was_unwrap = False
        while True:
            if i >= len(stmts):
                # The dispatch ends without rethrowing: an empty `catch (e:Dynamic)`.
                if arms and self._catch_all is None and flat_prev_terminates:
                    self._catch_all = []
                    return len(stmts)
                return None
            stmt = stmts[i]
            if isinstance(stmt, IRThrow) and stmt.value is e:
                return i + 1
            start = i
            type_alias, i = self._consume_type_alias(stmts, i)
            matched = None
            if i + 1 < len(stmts):
                matched = self._match_check_pair(stmts[i], stmts[i + 1], e, type_alias)
            if matched is None:
                # Neither a dispatch pair nor the terminal rethrow: the rest of
                # the chain is the `catch (e:Dynamic)` clause.
                if (
                    not arms
                    or not flat_prev_terminates
                    or self._catch_all is not None
                    or self._std_call(stmts[i], "check") is not None
                ):
                    return None
                self._catch_all = list(stmts[start:])
                if type_alias is not None:
                    self._dispatch_aliases.discard(type_alias.target)
                return len(stmts)
            typ, tname, body, cond = matched
            last_was_unwrap = tname == "haxe.ValueException"
            if tname == "haxe.ValueException":
                if unwrap_arms:
                    return None
                if self._parse_unwrap(body, e, unwrap_arms) != len(body.statements):
                    return None
            else:
                arms.append((typ, body))
            else_stmts = cond.false_block.statements
            if len(else_stmts) == 1 and isinstance(else_stmts[0], IRThrow) and else_stmts[0].value is e:
                return i + 2
            if len(else_stmts) == 0:
                # An unwrap arm ends in `throw ve` for every value no sub-arm takes.
                flat_prev_terminates = last_was_unwrap or self._terminates(body.statements)
                i += 2
                continue
            if self._parse_check_chain(else_stmts, 0, e, arms, unwrap_arms) != len(else_stmts):
                return None
            return i + 2

    def _parse_unwrap(self, body: IRBlock, e: IRLocal, sub_arms: List[Tuple[Type, IRBlock]]) -> Optional[int]:
        """Match the ValueException arm body: `ve = cast(e, haxe.ValueException)`,
        optional catch-register plumbing, then an isOfType chain. Returns the
        consumed statement count, or None."""
        stmts = body.statements
        if len(stmts) < 3:
            return None
        cast_assign = stmts[0]
        if not (
            isinstance(cast_assign, IRAssign)
            and isinstance(cast_assign.target, IRLocal)
            and isinstance(cast_assign.expr, IRCast)
            and cast_assign.expr.expr is e
            and self._type_name(cast_assign.expr.get_type()) == "haxe.ValueException"
        ):
            return None
        ve = cast_assign.target
        # Skip catch-register plumbing the wrapped path emits before the
        # isOfType chain (e.g. `e = ve.value`, kept inside loops).
        start = 1
        payload_local = None
        while start < len(stmts):
            plumbing = stmts[start]
            if (
                isinstance(plumbing, IRAssign)
                and plumbing.target is e
                and (
                    (
                        isinstance(plumbing.expr, IRField)
                        and plumbing.expr.target is ve
                        and plumbing.expr.field_name == "value"
                    )
                    or (isinstance(plumbing.expr, IRConst) and plumbing.expr.value is None)
                )
            ):
                payload_local = e if self._is_value_field(plumbing.expr) else None
                start += 1
                continue
            break
        return self._parse_isotype_chain(stmts, start, ve, sub_arms, payload_local)

    def _parse_isotype_chain(
        self,
        stmts: List[IRStatement],
        i: int,
        ve: IRLocal,
        sub_arms: List[Tuple[Type, IRBlock]],
        payload_local: Optional[IRLocal] = None,
    ) -> Optional[int]:
        """Walk `isOfType(ve.value, Xj)` sub-arms. Returns the index just past
        the terminal `throw ve` (or len(stmts) for the guard variant), or None."""
        while True:
            if i >= len(stmts):
                return None
            stmt = stmts[i]
            if isinstance(stmt, IRThrow) and stmt.value is ve:
                return i + 1
            if (
                payload_local is not None
                and isinstance(stmt, IRAssign)
                and stmt.target is payload_local
                and isinstance(stmt.expr, IRField)
                and stmt.expr.target is ve
                and stmt.expr.field_name == "value"
            ):
                # The payload register is reloaded before each sub-test.
                i += 1
                continue
            type_alias, i = self._consume_type_alias(stmts, i)
            if i + 1 >= len(stmts):
                return None
            assign = stmts[i]
            call = self._std_call(assign, "isOfType")
            if (
                call is None
                or len(call.args) != 2
                or not isinstance(assign, IRAssign)
                or not isinstance(assign.target, IRLocal)
            ):
                return None
            field, type_const = call.args
            if type_alias is not None:
                if type_const is not type_alias.target:
                    return None
                type_const = type_alias.expr
            if not (
                (
                    (isinstance(field, IRField) and field.target is ve and field.field_name == "value")
                    or (payload_local is not None and field is payload_local)
                )
                and isinstance(type_const, IRConst)
                and isinstance(type_const.value, Type)
            ):
                return None
            cond = stmts[i + 1]
            if not isinstance(cond, IRConditional):
                return None
            typ = self._const_class_type(type_const)
            if typ is None:
                return None
            cond_expr = cond.condition
            if self._is_true_cond(cond_expr, assign.target):
                sub_arms.append((typ, cond.true_block))
                else_stmts = cond.false_block.statements
                if len(else_stmts) == 1 and isinstance(else_stmts[0], IRThrow) and else_stmts[0].value is ve:
                    return i + 2
                if len(else_stmts) == 0:
                    i += 2
                    continue
                if self._parse_isotype_chain(else_stmts, 0, ve, sub_arms, payload_local) != len(else_stmts):
                    return None
                return i + 2
            extra_types = self._guard_extra_types(cond_expr, assign.target, ve, payload_local)
            if extra_types is not None:
                # Final arm as a guard: `if (!t) throw ve;` with the arm body
                # inline after it. Arms with identical bodies are merged by
                # earlier passes into `if (!t && !isOfType(..)) throw ve;`.
                then_stmts = cond.true_block.statements
                if not (
                    len(then_stmts) == 1 and isinstance(then_stmts[0], IRThrow) and then_stmts[0].value is ve
                ):
                    return None
                for extra in [typ, *extra_types]:
                    tail = IRBlock(self.func.code)
                    tail.statements = list(stmts[i + 2 :])
                    sub_arms.append((extra, tail))
                return len(stmts)
            return None

    def _guard_extra_types(
        self, cond: IRExpression, test: IRLocal, ve: IRLocal, payload_local: Optional[IRLocal]
    ) -> Optional[List[Type]]:
        """For `!test` or `!test && !isOfType(ve.value, X) && ...`, the types X of the
        extra tests (empty for the plain guard); None if `cond` is neither."""

        def negated(term: IRExpression) -> Optional[IRExpression]:
            if isinstance(term, IRBoolExpr) and term.op == IRBoolExpr.CompareType.ISFALSE:
                return term.left
            return None

        terms: List[IRExpression] = []
        todo: List[Optional[IRExpression]] = [cond]
        while todo:
            term = todo.pop(0)
            if isinstance(term, IRBoolExpr) and term.op == IRBoolExpr.CompareType.AND:
                todo[:0] = [term.left, term.right]
            elif term is not None:
                terms.append(term)
        if not terms or negated(terms[0]) is not test:
            return None
        types: List[Type] = []
        for term in terms[1:]:
            call = self._as_std_call(negated(term), "isOfType")
            if call is None or len(call.args) != 2:
                return None
            field, type_const = call.args
            if not (
                (isinstance(field, IRField) and field.target is ve and field.field_name == "value")
                or (payload_local is not None and field is payload_local)
            ):
                return None
            typ = self._const_class_type(type_const)
            if typ is None:
                return None
            types.append(typ)
        return types

    # --- arm-pair and clause helpers ---------------------------------------

    def _consume_type_alias(self, stmts: List[IRStatement], i: int) -> Tuple[Optional[IRAssign], int]:
        """Recognize the class reference load immediately preceding a dispatch test."""
        stmt = stmts[i]
        if (
            isinstance(stmt, IRAssign)
            and isinstance(stmt.target, IRLocal)
            and isinstance(stmt.expr, IRConst)
            and stmt.expr.const_type == IRConst.ConstType.GLOBAL_OBJ
            and isinstance(stmt.expr.value, Type)
            and isinstance(stmt.expr.value.definition, Obj)
            and (
                "$" in stmt.expr.value.definition.name.resolve(self.func.code)
                or self._is_basic_type_const(stmt.expr)
            )
        ):
            self._dispatch_aliases.add(stmt.target)
            return stmt, i + 1
        return None, i

    def _is_basic_type_const(self, const: IRConst) -> bool:
        defn = const.value.definition if isinstance(const.value, Type) else None
        return isinstance(defn, Obj) and defn.name.resolve(self.func.code) == "hl.BaseType"

    def _const_class_type(self, const: IRExpression) -> Optional[Type]:
        """The type a class-object constant stands for. Primitives (Int, Bool...) all load a
        global typed `hl.BaseType`; their initialiser says which one it is."""
        if not (isinstance(const, IRConst) and isinstance(const.value, Type)):
            return None
        if self._is_basic_type_const(const):
            if const.original_index is None:
                return None
            return basic_type_of_global(self.func.code, const.original_index.value)
        return const.value

    def _match_check_pair(
        self, assign: IRStatement, cond: IRStatement, e: IRLocal, type_alias: Optional[IRAssign] = None
    ) -> Optional[Tuple[Type, str, IRBlock, IRConditional]]:
        """Match `t = X.check(e); if (t) ...`."""
        call = self._std_call(assign, "check")
        if (
            call is None
            or len(call.args) != 2
            or not isinstance(assign, IRAssign)
            or not isinstance(assign.target, IRLocal)
        ):
            return None
        type_const, arg1 = call.args
        if type_alias is not None:
            if type_const is not type_alias.target:
                return None
            type_const = type_alias.expr
        if not (isinstance(type_const, IRConst) and isinstance(type_const.value, Type)):
            return None
        if arg1 is not e:
            return None
        if not (isinstance(cond, IRConditional) and self._is_true_cond(cond.condition, assign.target)):
            return None
        typ = self._const_class_type(type_const)
        if typ is None:
            return None
        return typ, self._type_name(typ), cond.true_block, cond

    def _instance_type(self, typ: Type) -> Type:
        """The instance type behind a class-object type (`$Foo` -> `Foo`); enum
        class objects have no dynamic Obj counterpart, so match the Enum by name."""
        defn = typ.definition
        if not (isinstance(defn, Obj) and defn.is_static):
            return typ
        try:
            return defn.dynamic.get_containing_type(self.func.code)
        except ValueError:
            pass
        want = self._type_name(typ)
        for candidate in self.func.code.types:
            if isinstance(candidate.definition, Enum) and self._type_name(candidate) == want:
                return candidate
        return typ

    def _make_catch_all(self, stmts: List[IRStatement], e: IRLocal) -> Optional[Tuple[IRLocal, IRBlock]]:
        """The `catch (e:Dynamic)` clause: whatever follows the last dispatch test.
        A body that reads the raw catch register would see HL's wrapper, not the
        unwrapped value the source clause binds, so such bodies are not restored."""
        body = IRBlock(self.func.code)
        body.statements = list(stmts)
        if self._references_dispatch(body, e):
            return None
        dyn = next(
            (i for i, t in enumerate(self.func.code.types) if t.kind.value == Type.Kind.DYN.value), None
        )
        if dyn is None:
            return None
        return IRLocal("e", tIndex(dyn), self.func.code), body

    def _make_clause(
        self, typ: Type, body: IRBlock, e: IRLocal, native: bool = False
    ) -> Optional[Tuple[IRLocal, IRBlock]]:
        """Return (binding_local, body) for one restored clause, or None if the
        body uses the caught value in a shape we don't recognize."""
        typ = self._instance_type(typ)
        stmts = body.statements
        # Wrapped-value clauses can retain the explicit payload-register load
        # followed by a typed cast. Bind the typed result, not the dynamic
        # exception scratch register.
        if len(stmts) >= 2:
            payload, binding = stmts[:2]
            if (
                isinstance(payload, IRAssign)
                and payload.target is e
                and self._is_value_field(payload.expr)
                and isinstance(binding, IRAssign)
                and isinstance(binding.expr, IRCast)
                and binding.expr.expr is e
            ):
                stmts = stmts[1:]
        first = stmts[0] if stmts else None
        if isinstance(first, IRAssign) and isinstance(first.target, IRLocal):
            expr = first.expr
            cast_inner = expr.expr if isinstance(expr, IRCast) else None
            bound = (
                cast_inner is not None and (self._is_value_field(cast_inner) or cast_inner is e)
            ) or self._is_value_field(expr)
            if bound:
                # `v = cast(ve.value, T)` / `v = ve.value` (unwrap bodies) or
                # `v = cast(e, T)` (native bodies of exception-subclass arms)
                # binds the caught value; the clause binds `v`. Any later use
                # of the dispatch registers in the body is scratch reuse.
                return self._bind_clause(typ, first.target, stmts[1:])
        try:
            idx = self.func.code.types.index(typ)
        except ValueError:
            return None
        if native:
            # Exception arms have no unwrap copy; when the body reads the catch
            # register inline (no binding assignment), the clause binds `e`
            # itself — but only if the body never writes it (scratch reuse).
            if self._assigns_local(body, e) or self._references_plumbing(body):
                return None
            if self._references_local(body, e):
                return self._bind_clause(typ, e, body.statements)
            return IRLocal("e", tIndex(idx), self.func.code), body
        if self._references_dispatch(body, e):
            return None
        return IRLocal("e", tIndex(idx), self.func.code), body

    def _bind_clause(
        self, typ: Type, source: IRLocal, statements: List[IRStatement], aliases: Optional[Set[int]] = None
    ) -> Tuple[IRLocal, IRBlock]:
        """A catch binding is scoped storage, not a rename of a reused HL register."""
        names = {local.name for local in self.func.all_locals}
        base = source.name if not source.name.startswith("var") else "caught"
        name, suffix = base, 1
        while name in names:
            name = f"{base}{suffix}"
            suffix += 1
        binding = IRLocal(name, tIndex(self.func.code.types.index(typ)), self.func.code)
        memo: Dict[int, Any] = {id(source): binding}
        if aliases:
            memo.update(dict.fromkeys(aliases, binding))
        body = IRBlock(self.func.code)
        body.statements = self.func._clone_value(statements, memo)
        self.func.all_locals.append(binding)
        return binding, body

    def _terminates(self, stmts: List[IRStatement]) -> bool:
        """True if control never falls out of the end of `stmts`."""
        if not stmts:
            return False
        last = stmts[-1]
        if isinstance(last, (IRReturn, IRThrow, IRBreak, IRContinue)):
            return True
        if isinstance(last, IRConditional):
            return self._terminates(last.true_block.statements) and self._terminates(
                last.false_block.statements
            )
        return False

    def _is_value_field(self, expr: IRStatement) -> bool:
        """True for `<something>.value` field reads (the ValueException payload)."""
        return isinstance(expr, IRField) and expr.field_name == "value"

    def _references_dispatch(self, stmt: IRStatement, e: IRLocal) -> bool:
        """True if stmt still reads/writes the dispatch plumbing: the catch
        register `e`, any `_.value` unwrap field, or a ValueException local."""
        return self._references_local(stmt, e) or self._references_plumbing(stmt)

    def _references_plumbing(self, stmt: IRStatement) -> bool:
        """Dispatch plumbing other than the catch register itself."""
        if self._is_value_field(stmt):
            return True
        if isinstance(stmt, IRLocal) and self._type_name(stmt.get_type()) in (
            "haxe.ValueException",
            "haxe.Exception",
        ):
            return True
        return any(self._references_plumbing(child) for child in stmt.get_children())

    def _assigns_local(self, stmt: IRStatement, local: IRLocal) -> bool:
        if isinstance(stmt, IRAssign) and stmt.target is local:
            return True
        return any(self._assigns_local(child, local) for child in stmt.get_children())

    def _references_local(self, stmt: IRStatement, local: IRLocal) -> bool:
        if stmt is local:
            return True
        return any(self._references_local(child, local) for child in stmt.get_children())

    def _is_exception_type(self, typ: Type) -> bool:
        """True if typ is or subclasses haxe.Exception/haxe.ValueException;
        such caught values are exceptions themselves and never arrive wrapped
        in a ValueException, so HL emits no unwrap sub-arm for them."""
        defn = typ.definition
        for _ in range(32):
            if not isinstance(defn, Obj):
                return False
            # Type constants often carry the static counterpart ($Foo), whose
            # super chain is the metaclass chain; walk the instance class chain.
            try:
                dyn = defn.dynamic
                if isinstance(dyn, Obj):
                    defn = dyn
            except (ValueError, AttributeError):
                pass
            if destaticify(defn.name.resolve(self.func.code)) in ("haxe.Exception", "haxe.ValueException"):
                return True
            if defn.super.value <= 0:
                return False
            try:
                defn = defn.super.resolve(self.func.code).definition
            except Exception:
                return False
        return False

    def _type_name(self, typ: Type) -> str:
        return destaticify(disasm.type_name(self.func.code, typ))

    def _std_call(self, stmt: IRStatement, want_name: str) -> Optional[IRCall]:
        """If stmt is `t = <std fn named want_name>(...)`, return the call."""
        if not (isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal)):
            return None
        return self._as_std_call(stmt.expr, want_name)

    def _as_std_call(self, call: Optional[IRExpression], want_name: str) -> Optional[IRCall]:
        """`call` itself if it is a call of a std function named `want_name`."""
        if not isinstance(call, IRCall):
            return None
        target = call.target
        if not (isinstance(target, IRConst) and isinstance(target.value, Function)):
            return None
        fname = self.func.code.partial_func_name(target.value)
        if not (fname == want_name or fname.endswith("." + want_name)):
            return None
        try:
            path = target.value.resolve_file(self.func.code).replace("\\", "/")
        except Exception:
            return None
        if "/std/" not in path:
            return None
        return call

    def _is_true_cond(self, cond: IRStatement, local: IRLocal) -> bool:
        return (
            isinstance(cond, IRBoolExpr) and cond.op == IRBoolExpr.CompareType.ISTRUE and cond.left is local
        )
