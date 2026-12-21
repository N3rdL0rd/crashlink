"""Fold Dynamic-typed closure adapters back into the function values they adapt.

Haxe wraps a `function(): Dynamic` / `function(Dynamic): Void` passed where a
basic-typed function is expected in a null-guarded adapter closure
(`v == null ? null : adapter(v)`). The decompiler prints the adapted value and
the adapter as separate temporaries; the source passed the function itself and
the compiler inserts both again, so the temporaries fold back into the call
that receives them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from ...core import Function, Fun
from ..ir import (
    IRArithmetic,
    IRAssign,
    IRBlock,
    IRBoundClosure,
    IRBoolExpr,
    IRCall,
    IRConditional,
    IRConst,
    IRCast,
    IRExpression,
    IRInlineCall,
    IRLocal,
    IRReturn,
    IRStatement,
    IRStoreExpr,
)
from . import TraversingIROptimizer

if TYPE_CHECKING:
    from ..function import IRFunction


def _unwrap_casts(expr: IRExpression) -> IRExpression:
    while isinstance(expr, IRCast):
        expr = expr.expr
    return expr


def _is_forwarding_adapter(helper: "IRFunction") -> bool:
    """Whether `helper` only forwards its arguments to the function it is bound to.

    The body is one call of the first parameter with the remaining parameters in
    order (each optionally cast for the erased Dynamic signature), either
    returned (optionally cast) or discarded before a `return;`."""
    code = helper.code
    signature = helper.func.type.resolve(code).definition
    if not isinstance(signature, Fun) or not signature.args or not helper.locals:
        return False
    params = [local.name for local in helper.locals[: len(signature.args)]]
    statements = list(helper.block.statements)
    returns_void = (
        statements
        and isinstance(statements[-1], IRReturn)
        and (statements[-1].value is None or (
            isinstance(statements[-1].value, IRConst)
            and statements[-1].value.const_type == IRConst.ConstType.NULL
        ))
    )
    if returns_void:
        statements = statements[:-1]
    if len(statements) != 1:
        return False
    only = statements[0]
    if isinstance(only, IRReturn):
        value = _unwrap_casts(only.value) if only.value is not None else None
    elif isinstance(only, IRCall):
        value = only
    else:
        return False
    if not isinstance(value, IRCall) or not isinstance(value.target, IRLocal):
        return False
    if value.target.name != params[0]:
        return False
    forwarded: List[IRExpression] = []
    for i, arg in enumerate(value.args):
        if i + 1 >= len(params):
            return False
        unwrapped = _unwrap_casts(arg)
        if not (isinstance(unwrapped, IRLocal) and unwrapped.name == params[i + 1]):
            return False
        forwarded.append(arg)
    if len(value.args) != len(params) - 1:
        return False
    # The bound parameter must not be rebound inside the helper.
    for stmt in _walk(helper.block):
        if (
            isinstance(stmt, IRAssign)
            and isinstance(stmt.target, IRLocal)
            and stmt.target.name == params[0]
        ):
            return False
    return True


def _walk(node: Optional[IRStatement]):
    if node is None:
        return
    yield node
    for child in node.get_children():
        yield from _walk(child)


class IRDynamicClosureAdapterFold(TraversingIROptimizer):
    """Substitute the adapted function for the adapter temporaries at its call sites."""

    TARGET_OPCODES = {"InstanceClosure"}

    def __init__(self, function: "IRFunction"):
        super().__init__(function)
        self._adapters: Dict[int, bool] = {}

    def _is_adapter(self, fun: Function) -> bool:
        findex = fun.findex.value
        cached = self._adapters.get(findex)
        if cached is None:
            cached = self._adapters[findex] = self._check_adapter(fun)
        return cached

    def _check_adapter(self, fun: Function) -> bool:
        from ..function import IRFunction

        if not fun.ops:
            return False
        try:
            helper = IRFunction(self.func.code, fun)
        except Exception:
            return False
        return _is_forwarding_adapter(helper)

    def optimize(self) -> None:
        changed = True
        while changed:
            changed = False
            for block in [n for n in _walk(self.func.block) if isinstance(n, IRBlock)]:
                if self._fold_block(block):
                    changed = True

    # -- pattern matching ----------------------------------------------------

    def _guard(self, stmt: IRStatement):
        """`t = v == null ? null : adapter(v)` as (target, inner local, adapter closure)."""
        if not (
            isinstance(stmt, IRConditional)
            and isinstance(stmt.condition, IRBoolExpr)
            and stmt.condition.op == IRBoolExpr.CompareType.NULL
            and isinstance(stmt.condition.left, IRLocal)
        ):
            return None
        null_arm, call_arm = stmt.true_block.statements, stmt.false_block.statements
        if not (len(null_arm) == 1 and len(call_arm) == 1):
            return None
        a, b = null_arm[0], call_arm[0]
        if not (
            isinstance(a, IRAssign)
            and isinstance(b, IRAssign)
            and isinstance(a.target, IRLocal)
            and a.target == b.target
            and isinstance(a.expr, IRConst)
            and a.expr.const_type == IRConst.ConstType.NULL
            and isinstance(b.expr, IRBoundClosure)
            and b.expr.obj == stmt.condition.left
        ):
            return None
        return a.target, stmt.condition.left, b.expr

    def _fold_block(self, block: IRBlock) -> bool:
        # Locals bound to a closure value, and the null-guarded adapter results.
        inner: Dict[str, IRBoundClosure] = {}
        guards: Dict[str, Tuple[IRLocal, IRBoundClosure, IRConditional]] = {}
        aliases: Dict[str, str] = {}
        for stmt in block.statements:
            if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal):
                if isinstance(stmt.expr, IRBoundClosure):
                    inner[stmt.target.name] = stmt.expr
                elif isinstance(stmt.expr, IRLocal) and stmt.expr.name in guards:
                    aliases[stmt.target.name] = stmt.expr.name
            found = self._guard(stmt)
            if found is not None:
                target, src, bound = found
                guards[target.name] = (src, bound, stmt)

        # Call arguments that are a guarded adapter result (possibly through one alias).
        uses: List[Tuple[IRCall | IRInlineCall, int, str, str]] = []  # call, arg index, arg name, guard name
        for stmt in block.statements:
            for node in _walk(stmt):
                if not isinstance(node, (IRCall, IRInlineCall)):
                    continue
                for i, arg in enumerate(node.args):
                    if not isinstance(arg, IRLocal):
                        continue
                    guard_name = aliases.get(arg.name, arg.name)
                    if guard_name in guards:
                        uses.append((node, i, arg.name, guard_name))
        if not uses:
            return False

        # Every use of each involved name must be accounted for: the guard's two
        # writes, the alias copy, and the call arguments being folded.
        counts = self._read_write_counts(block)
        by_guard: Dict[str, List[Tuple[IRCall | IRInlineCall, int]]] = {}
        for call, i, arg_name, guard_name in uses:
            by_guard.setdefault(guard_name, []).append((call, i))
        removable: List[Tuple[str, IRConditional, Optional[str], str]] = []
        for guard_name, call_uses in by_guard.items():
            src, bound, cond_stmt = guards[guard_name]
            alias_name = next((a for a, g in aliases.items() if g == guard_name), None)
            # Reads of the guard target: the alias copy plus any direct call uses.
            direct_uses = sum(1 for _, _, arg_name, g in uses if g == guard_name and arg_name == guard_name)
            if counts.get(guard_name, (0, 0))[0] != direct_uses + (1 if alias_name else 0):
                continue
            if counts.get(guard_name, (0, 0))[1] != 2:
                continue
            if alias_name is not None and counts.get(alias_name, (0, 0)) != (len(call_uses) - direct_uses, 1):
                continue
            if not self._is_adapter(bound.fun):
                continue
            inner_name = src.name
            inner_expr = inner.get(inner_name)
            if inner_expr is None or counts.get(inner_name, (0, 0)) != (2, 1):
                continue
            # An arrow lambda would infer its parameter and return types from the
            # adapted signature, losing the Dynamic typing the compiler's adapter
            # bridge needs; the function form keeps the declared types.
            inner_expr.prefer_function_form = True
            removable.append((guard_name, cond_stmt, alias_name, inner_name))
        if not removable:
            return False

        for guard_name, cond_stmt, alias_name, inner_name in removable:
            src, bound, _ = guards[guard_name]
            inner_expr = inner[inner_name]
            for call, i, arg_name, g in uses:
                if g == guard_name:
                    call.args[i] = inner_expr
            block.statements.remove(cond_stmt)
            if alias_name is not None:
                block.statements = [
                    s
                    for s in block.statements
                    if not (
                        isinstance(s, IRAssign)
                        and isinstance(s.target, IRLocal)
                        and s.target.name == alias_name
                        and isinstance(s.expr, IRLocal)
                        and s.expr.name == guard_name
                    )
                ]
            # The inner closure's definition is dead once the guard is gone.
            block.statements = [
                s
                for s in block.statements
                if not (
                    isinstance(s, IRAssign)
                    and isinstance(s.target, IRLocal)
                    and s.target.name == inner_name
                    and s.expr is inner_expr
                )
            ]
        return True

    @staticmethod
    def _read_write_counts(block: IRBlock) -> Dict[str, Tuple[int, int]]:
        """Read/write counts per local name in `block`.

        Locals are shared objects across the whole function, so occurrences are
        counted per visit, not per node identity: the same `IRLocal` read twice
        (a null check and an adapter's bound object) counts twice."""
        reads: Dict[str, int] = {}
        writes: Dict[str, int] = {}

        def walk(s: Optional[IRStatement]) -> None:
            if s is None:
                return
            if isinstance(s, IRAssign) and isinstance(s.target, IRLocal):
                writes[s.target.name] = writes.get(s.target.name, 0) + 1
                walk(s.expr)
                return
            if isinstance(s, IRStoreExpr):
                if isinstance(s.assign.target, IRLocal):
                    writes[s.assign.target.name] = writes.get(s.assign.target.name, 0) + 1
                else:
                    walk(s.assign.target)
                walk(s.assign.expr)
                return
            if isinstance(s, IRLocal):
                reads[s.name] = reads.get(s.name, 0) + 1
                return
            if isinstance(s, IRArithmetic):
                walk(s.left)
                walk(s.right)
                return
            for child in s.get_children():
                if isinstance(child, IRBlock):
                    for stmt in child.statements:
                        walk(stmt)
                else:
                    walk(child)

        walk(block)
        return {name: (reads.get(name, 0), writes.get(name, 0)) for name in {*reads, *writes}}
