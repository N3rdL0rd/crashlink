"""Fold Dynamic-typed closure adapters back into the function values they adapt.

Haxe wraps a `function(): Dynamic` / `function(Dynamic): Void` passed where a
basic-typed function is expected in a null-guarded adapter closure
(`v == null ? null : adapter(v)`). The decompiler prints the adapted value and
the adapter as separate temporaries; the source passed the function itself and
the compiler inserts both again, so the temporaries fold back into the call
that receives them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, Optional, Tuple

from ...core import Fun, Function, Type
from ..inline_calls import _argument_types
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
from .inliner import _ReferenceAwareOptimizer, _ScopedLocalLifetime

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
    # A forwarding lambda with an arbitrary conversion is not a Dynamic
    # bridge. Only the erased slots of the bound function may differ.
    inner = signature.args[0].resolve(code).definition
    if not isinstance(inner, Fun) or len(inner.args) + 1 != len(signature.args):
        return False
    adapted = False
    for source, target in zip((*inner.args, inner.ret), (*signature.args[1:], signature.ret)):
        if source.value != target.value:
            if source.resolve(code).kind.value != Type.Kind.DYN.value:
                return False
            adapted = True
    if not adapted:
        return False
    params = [local.name for local in helper.locals[: len(signature.args)]]
    statements = list(helper.block.statements)
    returns_void = (
        statements
        and isinstance(statements[-1], IRReturn)
        and (
            statements[-1].value is None
            or (
                isinstance(statements[-1].value, IRConst)
                and statements[-1].value.const_type == IRConst.ConstType.NULL
            )
        )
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
    for i, arg in enumerate(value.args):
        if i + 1 >= len(params):
            return False
        unwrapped = _unwrap_casts(arg)
        if not (isinstance(unwrapped, IRLocal) and unwrapped.name == params[i + 1]):
            return False
    if len(value.args) != len(params) - 1:
        return False
    # The bound parameter must not be rebound inside the helper.
    for stmt in _walk(helper.block):
        if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal) and stmt.target.name == params[0]:
            return False
    return True


def _walk(node: Optional[IRStatement]):
    if node is None:
        return
    yield node
    for child in node.get_children():
        yield from _walk(child)


class IRDynamicClosureAdapterFold(_ReferenceAwareOptimizer):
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

        # A bridge invokes its bound function, never constructs a closure.
        # Reject other helpers before recursively decompiling them.
        if not any(op.op == "CallClosure" for op in fun.ops) or any(
            op.op == "InstanceClosure" for op in fun.ops
        ):
            return False
        try:
            helper = IRFunction(self.func.code, fun)
        except Exception:
            return False
        return _is_forwarding_adapter(helper)

    def optimize(self) -> None:
        self._counts: Optional[Dict[str, Tuple[int, int]]] = None
        super().optimize()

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

    def visit_block(self, block: IRBlock) -> None:
        # Track definitions in source order. Only a single, later, unconditional
        # argument use can consume a fresh closure without duplicating its identity.
        inner: Dict[str, Tuple[int, IRBoundClosure]] = {}
        guards: Dict[str, Tuple[int, IRLocal, IRBoundClosure]] = {}
        aliases: Dict[str, Tuple[int, str]] = {}
        drop = set()
        for pos, stmt in enumerate(block.statements):
            found = self._guard(stmt)
            if found is not None:
                target, src, bound = found
                if src.name in inner:
                    guards[target.name] = (pos, src, bound)
                continue
            if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal):
                if isinstance(stmt.expr, IRBoundClosure):
                    inner[stmt.target.name] = (pos, stmt.expr)
                    continue
                if isinstance(stmt.expr, IRLocal) and stmt.expr.name in guards:
                    aliases[stmt.target.name] = (pos, stmt.expr.name)
                    continue
            if not guards:
                continue
            # Don't sink the definition under a branch, short circuit or loop.
            call = (
                stmt.expr
                if isinstance(stmt, IRAssign)
                else stmt.value
                if isinstance(stmt, IRReturn)
                else stmt
            )
            if not isinstance(call, (IRCall, IRInlineCall)):
                continue
            for i, arg in enumerate(call.args):
                if not isinstance(arg, IRLocal):
                    continue
                alias = aliases.get(arg.name)
                name = alias[1] if alias else arg.name
                if name not in guards:
                    continue
                guard_pos, src, bound = guards[name]
                start, closure = inner[src.name]
                if start >= guard_pos or (alias and alias[0] <= guard_pos):
                    continue
                if isinstance(call, IRCall):
                    # A Dynamic argument context won't reconstruct the bridge.
                    slots = _argument_types(self.func.code, call)
                    if i >= len(slots) or slots[i] is not arg.get_type():
                        continue
                # Count the whole function: a local defined in an arm can be
                # read again by the enclosing block after the join.
                if self._counts is None:
                    self._counts = self._read_write_counts(self.func.block)
                counts = self._counts
                if counts.get(name) != (1, 2) or counts.get(src.name) != (2, 1):
                    continue
                if alias and counts.get(arg.name) != (1, 1):
                    continue
                if not isinstance(closure.obj, IRLocal) or self._is_address_taken(closure.obj):
                    continue
                if any(
                    isinstance(node, (IRAssign, IRStoreExpr))
                    and isinstance(node.target, IRLocal)
                    and _ScopedLocalLifetime.aliases(node.target, closure.obj)
                    for j in range(start + 1, pos + 1)
                    for node in _walk(block.statements[j])
                ):
                    continue
                if not self._is_adapter(bound.fun):
                    continue
                # Arrow inference would lose the Dynamic signature needed to
                # regenerate the compiler's adapter.
                closure.prefer_function_form = True
                call.args[i] = closure
                stmt.adopt(block.statements[start], block.statements[guard_pos])
                drop.update((start, guard_pos))
                if alias:
                    stmt.adopt(block.statements[alias[0]])
                    drop.add(alias[0])
        if drop:
            block.statements = [s for j, s in enumerate(block.statements) if j not in drop]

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
