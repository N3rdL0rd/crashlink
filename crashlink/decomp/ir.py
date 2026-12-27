"""
IR node types for the decompilation pipeline.
"""

from __future__ import annotations

import threading
import re
import weakref
from enum import Enum as _Enum
from typing import Any, Dict, List, Optional, Set, Tuple, TypeVar, Union

from ..core import (
    Bytecode,
    Fun,
    Function,
    Native,
    Obj,
    Opcode,
    Ref,
    ResolvableVarInt,
    Type,
    tIndex,
)
from .. import disasm
from ..errors import DecompError
from ..opcodes import conditionals


_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")


def _strip_ansi(s: str) -> str:
    """Remove ANSI color codes, e.g. from IRBlock.pprint(), for non-terminal output."""
    return _ANSI_ESCAPE_RE.sub("", s)


# Blocks being rendered by repr()/pprint() on the current thread (an ancestor stack, to
# cut real cycles). Thread-local: decompiles run on worker threads concurrently.
_repr_state = threading.local()


def _rendering_blocks() -> Tuple[Set[int], bool]:
    """The current thread's set of blocks being rendered, and whether this call made it."""
    blocks = getattr(_repr_state, "blocks", None)
    if blocks is None:
        blocks = _repr_state.blocks = set()
        return blocks, True
    return blocks, False


_type_by_name_cache: Dict[int, Dict[str, Type]] = {}


def _get_type_in_code(code: Bytecode, name: str) -> Type:
    key = id(code)
    by_name = _type_by_name_cache.get(key)
    if by_name is None:
        by_name = {}
        for type in code.types:
            by_name.setdefault(disasm.type_name(code, type), type)
        _type_by_name_cache[key] = by_name
        # `code` isn't hashable, so the cache is keyed by id(); without cleanup a
        # freed Bytecode's id can be reused by an unrelated later instance, which
        # would then silently hit this stale entry. Evict on collection instead.
        weakref.finalize(code, _type_by_name_cache.pop, key, None)
    found = by_name.get(name)
    if found is None:
        raise DecompError(f"Type {name} not found in code")
    return found


_basic_type_globals_cache: Dict[int, Dict[int, Type]] = {}


def basic_type_of_global(code: Bytecode, gindex: int) -> Optional[Type]:
    """The primitive type (Int, Float, Bool, Dynamic...) whose runtime type object lives
    in global `gindex`, or None.

    HL boot code builds these as `o = new hl.CoreType/CoreEnum; o.__type__ = <type op>;
    SetGlobal g, o`; the global itself is typed as the opaque `hl.BaseType`, so the
    initialiser is the only place that says which primitive it stands for."""
    key = id(code)
    found = _basic_type_globals_cache.get(key)
    if found is None:
        found = {}
        for func in code.functions:
            ops = func.ops
            if not any(op.op == "SetGlobal" for op in ops) or not any(op.op == "Type" for op in ops):
                continue
            type_regs: Dict[int, Type] = {}
            holders: Dict[int, Type] = {}
            for op in ops:
                name = op.op
                if name == "Type":
                    type_regs[op.df["dst"].value] = op.df["ty"].resolve(code)
                elif name == "SetField":
                    src = op.df["src"].value
                    if src in type_regs:
                        holders[op.df["obj"].value] = type_regs[src]
                elif name == "SetGlobal":
                    src = op.df["src"].value
                    if src in holders:
                        found.setdefault(op.df["global"].value, holders[src])
        _basic_type_globals_cache[key] = found
        weakref.finalize(code, _basic_type_globals_cache.pop, key, None)
    return found.get(gindex)


_AdoptSelf = TypeVar("_AdoptSelf", bound="IRStatement")


class IRStatement:
    # Deliberately not an ABC: optimizer passes run millions of isinstance()
    # checks against IR node classes, and ABCMeta.__instancecheck__ makes each
    # of those several times slower than a plain-class check.

    def __init__(self, code: Bytecode):
        self.code = code
        self.comment: str = ""
        self.src_line: Optional[int] = None
        self.src_file_idx: Optional[int] = None
        # All original opcode indices this statement represents. Populated with a
        # single index at initial lift time; when an optimizer folds several
        # statements into one, it should call `.adopt(*originals)` so every
        # constituent opcode still resolves back to the resulting line (for
        # disasm<->pseudocode sync and per-opcode comments) instead of only
        # whichever one happened to seed the replacement statement.
        self.src_op_idxs: Set[int] = set()
        # Set by IRTempAssignmentInliner when a user-variable assignment is folded
        # into a conditional. Prevents further user-var inlining into this statement,
        # which would fold constants into conditions (e.g. `a = 4; if (a == 3)` →
        # `if (4 == 3)`) and break recompilation.
        self._no_user_inline: bool = False

    @property
    def src_op_idx(self) -> Optional[int]:
        """Primary (lowest) source opcode index. Prefer `src_op_idxs` for anything
        that needs to account for statements folded from multiple opcodes."""
        return min(self.src_op_idxs) if self.src_op_idxs else None

    @src_op_idx.setter
    def src_op_idx(self, value: Optional[int]) -> None:
        self.src_op_idxs = {value} if value is not None else set()

    def adopt(self: _AdoptSelf, *others: "IRStatement") -> _AdoptSelf:
        """Merge in the source-opcode indices of statement(s) this one replaces."""
        for o in others:
            self.src_op_idxs |= o.src_op_idxs
        return self

    def __repr__(self) -> str:
        return f"<{type(self).__name__}>"

    def get_children(self) -> List[IRStatement]:
        raise NotImplementedError(f"{type(self).__name__} must override get_children()")

    def __str__(self) -> str:
        return self.__repr__()


class IRBlock(IRStatement):
    """
    A basic unit block of IR. Contains a list of IRStatements, and can contain other IRBlocks.
    """

    def __init__(self, code: Bytecode):
        super().__init__(code)
        self.statements: List[IRStatement] = []

    def pprint(self) -> str:
        colors = [36, 31, 32, 33, 34, 35]

        depth = id(self) % len(colors)
        color = colors[depth]

        if not self.statements:
            return f"\033[{color}m[\033[0m\033[{color}m]\033[0m"

        rendering, top = _rendering_blocks()
        try:
            # Ancestor-stack guard: only collapse a block that is its own
            # ancestor (a real cycle). Shared acyclic continuations render fully.
            if id(self) in rendering:
                return f"\033[{color}m[...]\033[0m"
            rendering.add(id(self))
            try:
                # uniform indentation
                # plain join, not pformat: pformat repr()s each item twice (fit-check + render),
                # which compounds exponentially through nested block reprs
                statements = "\n".join(repr(s) for s in self.statements).replace("\n", "\n\t")
            finally:
                rendering.discard(id(self))
        finally:
            if top:
                _repr_state.blocks = None

        return f"\033[{color}m[\033[0m\n\t{statements}\n\033[{color}m]\033[0m"

    def __repr__(self) -> str:
        if not self.statements:
            return "[]"

        rendering, top = _rendering_blocks()
        try:
            # Ancestor-stack guard: only collapse a block that is its own
            # ancestor (a real cycle). Shared acyclic continuations render fully.
            if id(self) in rendering:
                return "[...]"
            rendering.add(id(self))
            try:
                statements = "\n".join(repr(s) for s in self.statements).replace("\n", "\n\t")
            finally:
                rendering.discard(id(self))
        finally:
            if top:
                _repr_state.blocks = None

        return "[\n\t" + statements + "\n]"

    def get_children(self) -> List[IRStatement]:
        return self.statements

    def __str__(self) -> str:
        return self.__repr__()


class IRExpression(IRStatement):
    """Abstract base class for expressions that produce a value"""

    def __init__(self, code: Bytecode):
        super().__init__(code)

    def get_type(self) -> Type:
        """Get the type of value this expression produces"""
        raise NotImplementedError(f"{type(self).__name__} must override get_type()")

    def get_children(self) -> List[IRStatement]:
        return []


class IRLocal(IRExpression):
    def __init__(
        self,
        name: str,
        type: tIndex,
        code: Bytecode,
        reg_idx: Optional[int] = None,
        defining_op_idx: Optional[int] = None,
    ):
        super().__init__(code)
        self.name = name
        self.type = type
        self.reg_idx = reg_idx
        self.defining_op_idx: Optional[int] = defining_op_idx
        # The debug info's name for the variable, before the lifter renamed it to keep it apart
        # from a same-named variable in another register (`e` became `e1`).
        self.debug_name: Optional[str] = None
        # Set by IRNativeArrayAllocOptimizer when this local is bound to a
        # `Native.alloc_array(ty, size)` result: the bytecode's own "Array" kind
        # carries no element-type info, but Haxe's hl.NativeArray<T> needs one,
        # so this records the `T` recovered from the allocation site for the
        # declared-type renderer to use instead of the generic Array<Dynamic>.
        self.native_elem_type: Optional[Type] = None
        # Set by IRArrayElementTypeRecovery when this local/param is an
        # ArrayObj/ArrayDyn whose element type was recovered from usage (element
        # reads, stores, or array-literal allocation). The bytecode type is
        # element-type-erased, so without this the declared type renders as
        # Array<Dynamic> and recompiles to ArrayDyn instead of a typed array.
        self.array_elem_type: Optional[Type] = None
        # Set by IRNativeMapAllocOptimizer when this local is bound to one of
        # HL's raw map-abstract allocators (e.g. `Native.hballoc()`): the
        # bytecode's Abstract type carries no usable name (see
        # IRNativeMapNew), so this records the recovered Haxe class name for
        # the declared-type renderer to use instead of the generic Abstract.
        self.native_map_class: Optional[str] = None
        # Set for the local a `case C(x)` pattern binds: it holds the enum constructor's own
        # (erased) parameter type, whatever element type later usage recovered for it.
        self.is_enum_binding: bool = False
        # Set when this I32 local feeds a `ToUFloat` conversion: HL has no
        # separate UInt register kind (it's an I32 like Int), so this is the
        # only signal that the source used `UInt` rather than `Int` — without
        # it, the conversion recompiles as the (wrong) signed `ToSFloat`.
        self.is_unsigned: bool = False
        # The live-range web this local stands for, when its register was split into
        # webs (see IRFunction._build_webs); None otherwise.
        self.web: Optional[int] = None

    def get_type(self) -> Type:
        return self.type.resolve(self.code)

    def same_register(self, other: "IRLocal") -> bool:
        """Return True if this local and `other` originate from the same VM register.

        Two webs of one register (see `IRFunction._build_webs`) are separate values that
        merely shared storage: neither redefines the other. That includes a debug-named
        variable (which has no web) and the temporaries its register held around it."""
        if self.web != other.web:
            return False
        return self.reg_idx is not None and other.reg_idx is not None and self.reg_idx == other.reg_idx

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, IRLocal):
            return False
        return (
            self.name == other.name
            and self.type.resolve(self.code) is other.type.resolve(other.code)
            and self.code is other.code
        )

    def __hash__(self) -> int:
        return hash((self.name, id(self.type.resolve(self.code)), id(self.code)))

    def __repr__(self) -> str:
        return f"<IRLocal: {self.name} {disasm.type_name(self.code, self.type.resolve(self.code))}>"


class IRArithmetic(IRExpression):
    class ArithmeticType(_Enum):
        ADD = "+"
        SUB = "-"
        MUL = "*"
        SDIV = "/"
        UDIV = "u/"
        SMOD = "%"
        UMOD = "u%"
        SHL = "<<"
        SSHR = ">>"
        USHR = ">>>"
        AND = "&"
        OR = "|"
        XOR = "^"

        @property
        def symbol(self) -> str:
            """Surface operator, independent of the opcode's signedness."""
            return self.value[1:] if self in (self.UDIV, self.UMOD) else self.value

    def __init__(
        self,
        code: Bytecode,
        left: IRExpression,
        right: IRExpression,
        op: "IRArithmetic.ArithmeticType",
    ):
        super().__init__(code)
        self.left = left
        self.right = right
        self.op = op
        self._cached_type: Optional[Type] = None
        # Lifted from Incr/Decr: source `x++`/`x--`, where `x += 1` is an Add.
        self.step = False

    def get_type(self) -> Type:
        if self._cached_type is not None:
            return self._cached_type
        node = self.left
        while isinstance(node, IRArithmetic):
            if node._cached_type is not None:
                self._cached_type = node._cached_type
                return node._cached_type
            node = node.left
        result = node.get_type()
        self._cached_type = result
        return result

    def get_children(self) -> List[IRStatement]:
        return [self.left, self.right]

    def __repr__(self) -> str:
        return f"<IRArithmetic: {self.left} {self.op.value} {self.right}>"


class IRNeg(IRExpression):
    """Represents numeric negation, e.g. `-x` (lifted from the `Neg` opcode)."""

    def __init__(self, code: Bytecode, expr: IRExpression):
        super().__init__(code)
        self.expr = expr

    def get_type(self) -> Type:
        return self.expr.get_type()

    def get_children(self) -> List[IRStatement]:
        return [self.expr]

    def __repr__(self) -> str:
        return f"<IRNeg: -{self.expr}>"


class IRNot(IRExpression):
    """Represents boolean negation, e.g. `!x` (lifted from the `Not` opcode)."""

    def __init__(self, code: Bytecode, expr: IRExpression):
        super().__init__(code)
        self.expr = expr

    def get_type(self) -> Type:
        return self.expr.get_type()

    def get_children(self) -> List[IRStatement]:
        return [self.expr]

    def __repr__(self) -> str:
        return f"<IRNot: !{self.expr}>"


class IRTypeOf(IRExpression):
    """Represents fetching a value's runtime type, e.g. `Type.getDynamic(x)` (lifted from `GetType`)."""

    def __init__(self, code: Bytecode, expr: IRExpression, dst_type: tIndex):
        super().__init__(code)
        self.expr = expr
        self.dst_type_idx = dst_type

    def get_type(self) -> Type:
        return self.dst_type_idx.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        return [self.expr]

    def __repr__(self) -> str:
        return f"<IRTypeOf: Type.getDynamic({self.expr})>"


class IRTypeKind(IRExpression):
    """Represents reading a runtime type's kind tag, e.g. `t.kind` (lifted from `GetTID`)."""

    def __init__(self, code: Bytecode, expr: IRExpression, dst_type: tIndex):
        super().__init__(code)
        self.expr = expr
        self.dst_type_idx = dst_type

    def get_type(self) -> Type:
        return self.dst_type_idx.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        return [self.expr]

    def __repr__(self) -> str:
        return f"<IRTypeKind: {self.expr}.kind>"


class IRAssign(IRStatement):
    """Assignment of an expression result to a target (local variable, field, etc.)"""

    _loop_bound_copy: bool = False

    def __init__(self, code: Bytecode, target: IRExpression, expr: IRExpression):
        super().__init__(code)
        is_global_target = isinstance(target, IRConst) and target.const_type == IRConst.ConstType.GLOBAL_OBJ
        if not isinstance(target, (IRLocal, IRField, IRArrayAccess, IREnumField)) and not is_global_target:
            raise DecompError(
                f"Invalid target for IRAssign: {type(target).__name__}. "
                "Must be IRLocal, IRField, IRArrayAccess, IREnumField, or a GLOBAL_OBJ IRConst (SetGlobal)."
            )
        # Keep render-time constant substitution from undoing guard recovery.
        self._keep_guard_input: bool = False
        self.target = target
        self.expr = expr

    def get_children(self) -> List[IRStatement]:
        return [self.target, self.expr]

    def __repr__(self) -> str:
        expr_type_str = ""
        if isinstance(self.expr, IRExpression):
            expr_type_str = f" ({disasm.type_name(self.code, self.expr.get_type())})"
        return f"<IRAssign: {self.target} = {self.expr}{expr_type_str}>"


class IRStoreExpr(IRExpression):
    """An assignment used as a value, `(target = value)`: it stores and then yields what it stored.

    HL keeps a chained assignment's value in one register that every store and the final
    consumer read, so `a = b = 1` is one `Int` followed by two stores."""

    def __init__(self, code: Bytecode, assign: "IRAssign"):
        super().__init__(code)
        self.assign = assign

    @property
    def target(self) -> IRExpression:
        return self.assign.target

    @property
    def value(self) -> IRExpression:
        return self.assign.expr

    def get_type(self) -> Type:
        return self.assign.expr.get_type()

    def get_children(self) -> List[IRStatement]:
        return [self.assign.target, self.assign.expr]

    def __repr__(self) -> str:
        return f"<IRStoreExpr: ({self.assign.target} = {self.assign.expr})>"


class IRPostIncrement(IRExpression):
    """`target++` / `target--` used as a value: it yields what the field held and then bumps it."""

    def __init__(self, code: Bytecode, target: Union["IRField", "IRArrayAccess"], delta: int):
        super().__init__(code)
        self.target = target
        self.delta = delta

    def get_type(self) -> Type:
        return self.target.get_type()

    def get_children(self) -> List[IRStatement]:
        return [self.target]

    def __repr__(self) -> str:
        return f"<IRPostIncrement: {self.target}{'++' if self.delta > 0 else '--'}>"


class IRPreIncrement(IRPostIncrement):
    """`++target` / `--target` used as a value: it bumps the field first and yields the new value."""

    def __repr__(self) -> str:
        return f"<IRPreIncrement: {'++' if self.delta > 0 else '--'}{self.target}>"


class IRCall(IRExpression):
    """Function call expression"""

    typed_null_args: frozenset[int] = frozenset()

    class CallType(_Enum):
        FUNC = "func"
        NATIVE = "native"
        THIS = "this"
        CLOSURE = "closure"
        METHOD = "method"

    def __init__(
        self,
        code: Bytecode,
        call_type: "IRCall.CallType",
        target: "IRConst|IRLocal|IRField|None",
        args: List[IRExpression],
    ):
        super().__init__(code)
        self.call_type = call_type
        self.target = target
        self.args = args
        # A closure called through a Dynamic value (a `haxe.Constraints.Function`): HL returns
        # Dynamic whatever the function's own type, which the callee may have lost by inlining.
        self.dynamic_callee = False
        # `(check, call)` opcode indices when the receiver (a method's object, a
        # closure's function value) was null-checked at `check` on its way into
        # the call at `call`: HL evaluates and checks the receiver before any
        # argument, so whatever ran strictly between the two ran after it, and
        # moving it into an argument keeps that order.
        self.receiver_checked: Optional[Tuple[int, int]] = None
        if self.call_type == IRCall.CallType.THIS and self.target is not None:
            raise DecompError("THIS calls must have a None target")
        if self.call_type != IRCall.CallType.CLOSURE and isinstance(self.target, IRLocal):
            raise DecompError("Non-CLOSURE calls must not have a local target")

    def get_type(self) -> Type:
        """The type of the value the call returns."""
        if self.call_type == IRCall.CallType.THIS or self.target is None:
            return _get_type_in_code(self.code, "Obj")
        if self.dynamic_callee:
            return _get_type_in_code(self.code, "Dyn")
        callee = self.target.get_type().definition
        if isinstance(callee, Fun):
            return callee.ret.resolve(self.code)
        return _get_type_in_code(self.code, "Dyn")

    def get_children(self) -> List[IRStatement]:
        children: List[IRStatement] = []
        if self.target is not None:
            children.append(self.target)
        children.extend(self.args)
        return children

    def __repr__(self) -> str:
        return f"<IRCall: {self.target}({', '.join([str(arg) for arg in self.args])})>"


class IRInlineCall(IRExpression):
    """A call to an inline function no longer in the bytecode, rebuilt from its
    inlined copies (see `decomp.inline_calls`): `Owner.name(args)`."""

    def __init__(self, code: Bytecode, owner: str, name: str, args: List[IRExpression], ret: Type):
        super().__init__(code)
        self.owner = owner
        self.name = name
        self.args = args
        self.ret = ret

    def get_type(self) -> Type:
        return self.ret

    def get_children(self) -> List[IRStatement]:
        return list(self.args)

    def __repr__(self) -> str:
        return f"<IRInlineCall: {self.owner}.{self.name}({', '.join(str(a) for a in self.args)})>"


class IRBoolExpr(IRExpression):
    """Base class for boolean expressions"""

    class CompareType(_Enum):
        EQ = "=="
        NEQ = "!="
        LT = "<"
        LTE = "<="
        GT = ">"
        GTE = ">="
        ULT = "u<"
        UGTE = "u>="
        NOT_LT = "not <"
        NOT_LTE = "not <="
        NOT_GT = "not >"
        NOT_GTE = "not >="
        NULL = "is null"
        NOT_NULL = "is not null"
        ISTRUE = "is true"
        ISFALSE = "is false"
        TRUE = "true"
        FALSE = "false"
        NOT = "not"
        # Synthesized short-circuit combinators (see IRGuardOrMerger); `left`
        # and `right` are themselves full boolean expressions, not operands.
        OR = "or"
        AND = "and"

    def __init__(
        self,
        code: Bytecode,
        op: "IRBoolExpr.CompareType",
        left: Optional[IRExpression] = None,
        right: Optional[IRExpression] = None,
    ):
        super().__init__(code)
        self.op = op
        self.left = left
        self.right = right

    def get_type(self) -> Type:
        # Boolean expressions always return bool type
        return _get_type_in_code(self.code, "Bool")

    def invert(self) -> None:
        # Ordered comparisons are not complements on floats: NaN makes all
        # four false. Preserve an explicit negation instead of swapping < / >=.
        cmp = IRBoolExpr.CompareType
        negated = {cmp.NOT_LT: cmp.LT, cmp.NOT_LTE: cmp.LTE, cmp.NOT_GT: cmp.GT, cmp.NOT_GTE: cmp.GTE}
        if self.op in negated:
            self.op = negated[self.op]
            return
        if self.op in (cmp.ULT, cmp.UGTE):
            self.op = cmp.UGTE if self.op == cmp.ULT else cmp.ULT
            return
        if self.op in negated.values() and any(
            operand is not None
            and operand.get_type().kind.value in (Type.Kind.F32.value, Type.Kind.F64.value)
            for operand in (self.left, self.right)
        ):
            self.op = next(negative for negative, ordered in negated.items() if ordered == self.op)
            return
        if self.op == IRBoolExpr.CompareType.NOT:
            raise DecompError("Cannot invert NOT operation")
        elif self.op in (cmp.AND, cmp.OR):
            # De Morgan: !(a && b) == !a || !b. Inverting is its own inverse, so a failure
            # on the right undoes the left and leaves this expression as it was.
            left, right = self.left, self.right
            if not (isinstance(left, IRBoolExpr) and isinstance(right, IRBoolExpr)):
                raise DecompError(f"Cannot invert {self.op} of non-boolean operands")
            left.invert()
            try:
                right.invert()
            except DecompError:
                left.invert()
                raise
            self.op = cmp.OR if self.op == cmp.AND else cmp.AND
        elif self.op == IRBoolExpr.CompareType.TRUE:
            self.op = IRBoolExpr.CompareType.FALSE
        elif self.op == IRBoolExpr.CompareType.FALSE:
            self.op = IRBoolExpr.CompareType.TRUE
        elif self.op == IRBoolExpr.CompareType.ISTRUE:
            self.op = IRBoolExpr.CompareType.ISFALSE
        elif self.op == IRBoolExpr.CompareType.ISFALSE:
            self.op = IRBoolExpr.CompareType.ISTRUE
        elif self.op == IRBoolExpr.CompareType.NULL:
            self.op = IRBoolExpr.CompareType.NOT_NULL
        elif self.op == IRBoolExpr.CompareType.NOT_NULL:
            self.op = IRBoolExpr.CompareType.NULL
        elif self.op == IRBoolExpr.CompareType.EQ:
            self.op = IRBoolExpr.CompareType.NEQ
        elif self.op == IRBoolExpr.CompareType.NEQ:
            self.op = IRBoolExpr.CompareType.EQ
        elif self.op == IRBoolExpr.CompareType.LT:
            self.op = IRBoolExpr.CompareType.GTE
        elif self.op == IRBoolExpr.CompareType.GTE:
            self.op = IRBoolExpr.CompareType.LT
        elif self.op == IRBoolExpr.CompareType.GT:
            self.op = IRBoolExpr.CompareType.LTE
        elif self.op == IRBoolExpr.CompareType.LTE:
            self.op = IRBoolExpr.CompareType.GT
        else:
            raise DecompError(f"Unknown IRBoolExpr type: {self.op}")

    def get_children(self) -> List[IRStatement]:
        children: List[IRStatement] = []
        if self.left is not None:
            children.append(self.left)
        if self.right is not None:
            children.append(self.right)
        return children

    def __repr__(self) -> str:
        if self.op in [IRBoolExpr.CompareType.NULL, IRBoolExpr.CompareType.NOT_NULL]:
            return f"<IRBoolExpr: {self.left} {self.op.value}>"
        elif self.op == IRBoolExpr.CompareType.NOT:
            return f"<IRBoolExpr: {self.op.value} {self.left}>"
        elif self.op in [IRBoolExpr.CompareType.TRUE, IRBoolExpr.CompareType.FALSE]:
            return f"<IRBoolExpr: {self.op.value}>"
        elif self.op in [IRBoolExpr.CompareType.ISTRUE, IRBoolExpr.CompareType.ISFALSE]:
            return f"<IRBoolExpr: {self.left} {self.op.value}>"
        return f"<IRBoolExpr: {self.left} {self.op.value} {self.right}>"


class IRConst(IRExpression):
    """Represents a constant value expression"""

    class ConstType(_Enum):
        INT = "int"
        FLOAT = "float"
        BOOL = "bool"
        BYTES = "bytes"
        STRING = "string"
        NULL = "null"
        FUN = "fun"
        GLOBAL_OBJ = "obj"
        GLOBAL_STRING = "global_string"

    def __init__(
        self,
        code: Bytecode,
        const_type: "IRConst.ConstType",
        idx: Optional[ResolvableVarInt] = None,
        value: Optional[bool | int | str] = None,
    ):
        super().__init__(code)
        self.const_type = const_type
        self.value: Any = value
        self.original_index = idx

        if const_type == IRConst.ConstType.GLOBAL_STRING:
            if not isinstance(value, str):
                raise DecompError("IRConst with type GLOBAL_STRING must have a string value")
            self.value = value
            return

        if const_type == IRConst.ConstType.INT and idx is None and value is not None:
            return

        if const_type == IRConst.ConstType.BOOL:
            if value is None:
                raise DecompError("IRConst with type BOOL must have a value")
            self.value = value
        elif const_type == IRConst.ConstType.NULL:
            self.value = None
        else:
            if idx is None:
                raise DecompError("IRConst must have an index")
            self.value = idx.resolve(code)

    def get_type(self) -> Type:
        if self.const_type == IRConst.ConstType.INT:
            return _get_type_in_code(self.code, "I32")
        elif self.const_type == IRConst.ConstType.FLOAT:
            return _get_type_in_code(self.code, "F64")
        elif self.const_type == IRConst.ConstType.BOOL:
            return _get_type_in_code(self.code, "Bool")
        elif self.const_type == IRConst.ConstType.BYTES:
            return _get_type_in_code(self.code, "Bytes")
        elif self.const_type in [
            IRConst.ConstType.STRING,
            IRConst.ConstType.GLOBAL_STRING,
        ]:
            return _get_type_in_code(self.code, "String")
        elif self.const_type == IRConst.ConstType.NULL:
            return _get_type_in_code(self.code, "Null")  # FIXME: null is of a type...
        elif self.const_type == IRConst.ConstType.FUN:
            if not (isinstance(self.value, Function) or isinstance(self.value, Native)):
                raise DecompError(
                    f"Expected function index to resolve to a function or native, got {self.value}"
                )
            res = self.value.type.resolve(self.code)
            if isinstance(res, Type):
                return res
            raise DecompError(f"Expected function return to resolve to a type, got {res}")
        elif self.const_type == IRConst.ConstType.GLOBAL_OBJ:
            assert isinstance(self.value, Type)
            return self.value
        else:
            raise DecompError(f"Unknown IRConst type: {self.const_type}")

    def __repr__(self) -> str:
        if isinstance(self.value, Function):
            return f"<IRConst: {disasm.func_header(self.code, self.value)}>"
        elif self.const_type == IRConst.ConstType.GLOBAL_STRING:
            return f'<IRConst: "{self.value}">'
        return f"<IRConst: {self.value}>"


class IRConditional(IRStatement):
    """A conditional statement"""

    def __init__(
        self,
        code: Bytecode,
        condition: IRExpression,
        true_block: IRBlock,
        false_block: IRBlock,
    ):
        super().__init__(code)
        self.condition = condition
        self.true_block = true_block
        self.false_block = false_block

    def invert(self) -> None:
        self.true_block, self.false_block = self.false_block, self.true_block
        if isinstance(self.condition, IRBoolExpr):
            self.condition.invert()
        else:
            old_cond = self.condition
            self.condition = IRBoolExpr(self.code, IRBoolExpr.CompareType.NOT, old_cond)

    def get_children(self) -> List[IRStatement]:
        return [self.condition, self.true_block, self.false_block]

    def __repr__(self) -> str:
        return f"<IRConditional: if {self.condition} then\n\t{self.true_block}\nelse\n\t{self.false_block}>"


class IRPrimitiveLoop(IRStatement):
    """2-block simplistic loop. Has no differentiation between while/for/comprehension, this should be done in later IR layers."""

    def __init__(self, code: Bytecode, condition: IRBlock, body: IRBlock):
        super().__init__(code)
        self.condition = condition
        self.body = body

    def get_children(self) -> List[IRStatement]:
        return [self.condition, self.body]

    def __repr__(self) -> str:
        return f"<IRPrimitiveLoop: cond -> {self.condition}\n body -> {self.body}>"


class IRBreak(IRStatement):
    """Break statement"""

    def __init__(self, code: Bytecode):
        super().__init__(code)

    def get_children(self) -> List[IRStatement]:
        return []

    def __repr__(self) -> str:
        return "<IRBreak>"


class IRContinue(IRStatement):
    """Continue statement. `synthetic` marks one the lifter wrote out for a plain jump
    back to the loop header that other code follows (see `IRFunction._lift_block`);
    optimizers may restructure those away, unlike a `continue` from the source."""

    def __init__(self, code: Bytecode, synthetic: bool = False):
        super().__init__(code)
        self.synthetic = synthetic

    def get_children(self) -> List[IRStatement]:
        return []

    def __repr__(self) -> str:
        return "<IRContinue>"


class IRReturn(IRStatement):
    """Return statement"""

    def __init__(self, code: Bytecode, value: Optional[IRExpression] = None):
        super().__init__(code)
        self.value = value

    def get_children(self) -> List[IRStatement]:
        return [self.value] if self.value is not None else []

    def __repr__(self) -> str:
        return f"<IRReturn: {self.value}>"


class IRThrow(IRStatement):
    """Throw statement"""

    def __init__(self, code: Bytecode, value: IRExpression):
        super().__init__(code)
        self.value = value

    def get_children(self) -> List[IRStatement]:
        return [self.value]

    def __repr__(self) -> str:
        return f"<IRThrow: {self.value}>"


class IRTrace(IRStatement):
    """Represents a simplified trace call.

    `extra_args` holds the additional `trace(msg, a, b)` arguments that HL
    lowers into the position object's `customParams` array. They are real
    argument expressions, not position metadata, so they stay visible to
    traversals (`get_children`) that decide which locals are live.
    """

    def __init__(
        self,
        code: Bytecode,
        msg: IRExpression,
        pos_info: Dict[str, Any],
        extra_args: Optional[List[IRExpression]] = None,
    ):
        super().__init__(code)
        self.msg = msg
        self.pos_info = pos_info  # e.g., {"fileName": "Test.hx", "lineNumber": 12}
        self.extra_args: List[IRExpression] = extra_args or []

    def get_children(self) -> List[IRStatement]:
        return [self.msg, *self.extra_args]

    def __repr__(self) -> str:
        pos_str = ", ".join(f"{k}: {v}" for k, v in self.pos_info.items())
        args_str = "".join(f", {arg}" for arg in self.extra_args)
        return f"<IRTrace: msg={self.msg}{args_str}, pos={{ {pos_str} }}>"


class IRTryCatch(IRStatement):
    """Structured try/catch statement."""

    def __init__(
        self,
        code: Bytecode,
        try_block: IRBlock,
        catch_block: IRBlock,
        catch_local: Optional[IRLocal] = None,
        explicit_catch_type: bool = False,
        extra_catches: Optional[List[Tuple["IRLocal", "IRBlock"]]] = None,
    ):
        super().__init__(code)
        self.try_block = try_block
        self.catch_block = catch_block
        self.catch_local = catch_local
        # Additional `catch (_:T) {...}` clauses after the primary one
        # (restored multi-catch, see IRTypedCatchOptimizer): (binding local,
        # body) pairs; each local carries the clause's restored type.
        self.extra_catches: List[Tuple["IRLocal", "IRBlock"]] = list(extra_catches or [])
        # Haxe's codegen for a catch clause differs depending on whether the
        # source wrote an explicit `catch (e: Dynamic)` or just `catch (e)`,
        # even though both infer the same type — see
        # IRFunction._catch_has_explicit_type for the bytecode fingerprint.
        self.explicit_catch_type = explicit_catch_type

    def get_children(self) -> List[IRStatement]:
        children: List[IRStatement] = [self.try_block, self.catch_block]
        if self.catch_local is not None:
            children.insert(0, self.catch_local)
        children.extend(block for _, block in self.extra_catches)
        return children

    def __repr__(self) -> str:
        return f"<IRTryCatch: try\n\t{self.try_block}\ncatch ({self.catch_local})\n\t{self.catch_block}>"


class IREnumPattern(IRStatement):
    """A proven constructor pattern; slots are bindings, nested patterns, literals or wildcards."""

    def __init__(self, code: Bytecode, enum_type: tIndex, constructor_index: int):
        super().__init__(code)
        self.enum_type = enum_type
        self.constructor_index = constructor_index
        self.slots: Dict[int, IRLocal | IREnumPattern | IRConst] = {}

    def get_children(self) -> List[IRStatement]:
        return list(self.slots.values())

    def __repr__(self) -> str:
        return f"<IREnumPattern: {self.constructor_index} {self.slots}>"


class IRSwitch(IRStatement):
    """Switch statement.

    `cases` holds one body per case, keyed by that case's first value. Further values that
    share the body (`case a, b:`) live in `case_aliases` under the same key, so passes that
    walk case bodies see each one exactly once.
    """

    def __init__(
        self,
        code: Bytecode,
        value: IRExpression,
        cases: Dict[IRConst, IRBlock],
        default: IRBlock,
        case_aliases: Optional[Dict[IRConst, List[IRConst]]] = None,
    ):
        super().__init__(code)
        self.value = value
        self.cases = cases
        self.default = default
        self.case_aliases: Dict[IRConst, List[IRConst]] = case_aliases if case_aliases is not None else {}
        # Proven constructor patterns, separate from ordinary constant case keys.
        self.enum_patterns: Dict[IRConst, IREnumPattern] = {}

    def case_values(self, key: IRConst) -> List[IRConst]:
        """Every value that selects the body stored under `key`, in source order."""
        return [key, *self.case_aliases.get(key, ())]

    def get_children(self) -> List[IRStatement]:
        return [self.value, self.default, *self.cases.values(), *self.enum_patterns.values()]

    def __repr__(self) -> str:
        cases = ""
        for case, block in self.cases.items():
            values = ", ".join(str(value) for value in self.case_values(case))
            cases += f"\n\t{values}: {block}"
        cases += f"\n\tdefault: {self.default}"
        return f"<IRSwitch: {self.value}{cases}>"


class IRPrimitiveJump(IRExpression):
    """An unlifted jump to be handled by further optimization stages."""

    def __init__(
        self,
        code: Bytecode,
        op: Opcode,
        left: Optional[IRExpression] = None,
        right: Optional[IRExpression] = None,
        cond: Optional[IRExpression] = None,
        exit_on_true: bool = True,
    ):
        super().__init__(code)
        self.op = op
        self.left = left
        self.right = right
        self.cond = cond
        self.exit_on_true = exit_on_true  # either edge can be the jump-out, not just the false edge
        assert op.op in conditionals

    def get_type(self) -> Type:
        return _get_type_in_code(self.code, "Bool")

    def __repr__(self) -> str:
        return f"<IRPrimitiveJump: {self.op}>"


class IRWhileLoop(IRStatement):
    """
    Represents a while loop: while (condition) { body }
    """

    condition: IRExpression
    body: IRBlock

    def __init__(self, code: Bytecode, condition: IRExpression, body: IRBlock):
        super().__init__(code)

        condition_actual_type = condition.get_type()
        if condition_actual_type.kind.value != Type.Kind.BOOL.value:
            cond_type_name_str = disasm.type_name(code, condition_actual_type)
            if cond_type_name_str != "Dyn":  # Allow Dyn as it can implicitly convert
                raise DecompError(
                    f"IRWhileLoop condition must be a Bool or Dyn-typed expression, got {cond_type_name_str}"
                )

        self.condition = condition
        self.body = body
        self.comment = ""

    def get_children(self) -> List[IRStatement]:
        children: List[IRStatement] = []
        children.append(self.condition)
        children.append(self.body)
        return children

    def __repr__(self) -> str:
        body_repr = repr(self.body).replace("\n", "\n\t")
        return f"<IRWhileLoop: while ({self.condition}) {{\n\t{body_repr}\n}}>"

    def __str__(self) -> str:
        return self.__repr__()


class IRForEachLoop(IRStatement):
    """
    Represents a Haxe for-each loop: for (elem in array) { body }
    """

    elem: IRLocal
    array: IRExpression
    body: IRBlock
    # True when the loop was rebuilt from an unrolled run, so its literal never existed in the bytecode.
    rerolled: bool

    def __init__(self, code: Bytecode, elem: IRLocal, array: IRExpression, body: IRBlock):
        super().__init__(code)
        self.elem = elem
        self.array = array
        self.body = body
        self.comment = ""
        self.rerolled = False

    def get_children(self) -> List[IRStatement]:
        return [self.elem, self.array, self.body]

    def __repr__(self) -> str:
        body_repr = repr(self.body).replace("\n", "\n\t")
        return f"<IRForEachLoop: for ({self.elem} in {self.array}) {{\n\t{body_repr}\n}}>"

    def __str__(self) -> str:
        return self.__repr__()


class IRIntRangeLoop(IRStatement):
    """
    Represents a Haxe int-range for loop: for (elem in start...end) { body }
    """

    elem: IRLocal
    start: IRExpression
    end: IRExpression
    body: IRBlock

    def __init__(
        self,
        code: Bytecode,
        elem: IRLocal,
        start: IRExpression,
        end: IRExpression,
        body: IRBlock,
    ):
        super().__init__(code)
        self.elem = elem
        self.start = start
        self.end = end
        self.body = body
        self.comment = ""

    def get_children(self) -> List[IRStatement]:
        return [self.elem, self.start, self.end, self.body]

    def __repr__(self) -> str:
        body_repr = repr(self.body).replace("\n", "\n\t")
        return f"<IRIntRangeLoop: for ({self.elem} in {self.start}...{self.end}) {{\n\t{body_repr}\n}}>"

    def __str__(self) -> str:
        return self.__repr__()


class IRField(IRExpression):
    """Represents an object field access expression, e.g., `obj.field`"""

    def __init__(self, code: Bytecode, target: IRExpression, field_name: str, field_type: tIndex):
        super().__init__(code)
        self.target = target
        self.field_name = field_name
        self.field_type_idx = field_type
        # Set when this field access is a method closure lifted from a
        # VirtualClosure opcode; see IRFunction._lift_ops_into_block.
        self.virtual_dispatch_fun: Optional["Function"] = None
        # For a CallMethod/CallThis target: the function the method-table slot
        # resolves to. Its declaring class is the receiver type that keeps the
        # call virtual on recompile (a subclass-typed receiver would devirtualise
        # a method the subclass does not override into a direct Call).
        self.call_method_fun: Optional["Function"] = None
        # Set for a DynGet/DynSet: the compiler saw the receiver as Dynamic, whatever type its
        # register has (`var d:Dynamic = this` reads through `this` itself).
        self.dynamic = False

    def get_type(self) -> Type:
        return self.field_type_idx.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        if self.target is not None and isinstance(self.target, IRStatement):
            return [self.target]
        return []

    def __repr__(self) -> str:
        return f"<IRField: {self.target}.{self.field_name}>"


class IRBoundClosure(IRExpression):
    """A closure over a synthesized/anonymous function bound to a captured object (InstanceClosure with no resolvable method name)."""

    def __init__(self, code: Bytecode, fun: Function, obj: IRExpression):
        super().__init__(code)
        self.fun = fun
        self.fun_const = IRConst(code, IRConst.ConstType.FUN, idx=fun.findex)
        self.obj = obj
        # The values of an anonymous capture context this closure was bound to, once the
        # renderer has taken the context apart (see pseudo._hoist_closure_contexts).
        self.captures: Optional[List[IRExpression]] = None
        # Set when the closure is the unwrapped inner value of a Dynamic-typed
        # function adapter (see opt.dynclosures): an arrow lambda would infer its
        # types from the adapted signature, so it renders as `function` instead.
        self.prefer_function_form: bool = False

    def get_type(self) -> Type:
        return self.fun.type.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        if self.captures is not None:
            return [self.fun_const, *self.captures]
        return [self.fun_const, self.obj]

    def __repr__(self) -> str:
        return f"<IRBoundClosure: {self.fun_const}({self.obj}, ...)>"


class IRNew(IRExpression):
    """Represents object allocation, e.g., `new MyClass()` or `{}`"""

    typed_null_args: frozenset[int] = frozenset()

    def __init__(
        self,
        code: Bytecode,
        alloc_type: tIndex,
        constructor_args: Optional[List[IRExpression]] = None,
    ):
        super().__init__(code)
        self.alloc_type_idx = alloc_type
        self.constructor_args = constructor_args or []

    def get_type(self) -> Type:
        return self.alloc_type_idx.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        return [a for a in self.constructor_args if isinstance(a, IRStatement)]

    def __repr__(self) -> str:
        type_name = disasm.type_name(self.code, self.get_type())
        if type_name == "DynObj":
            return "<IRNew: {}>"
        args_str = ", ".join(repr(a) for a in self.constructor_args) if self.constructor_args else ""
        return f"<IRNew: new {type_name}({args_str})>"


class IRNativeArrayNew(IRExpression):
    """
    Represents allocating a raw HL native array with a known element type, e.g.
    `new hl.NativeArray<Int>(3)` (lifted from `Native.alloc_array(ty, size)` by
    IRNativeArrayAllocOptimizer). `array_type` is the tIndex of the bytecode's
    own (element-type-erased) "Array" kind, used for type compatibility with the
    rest of the array-handling IR (GetArray/SetArray/ArraySize all expect it);
    `elem_type` is only used for rendering the Haxe generic parameter.
    """

    def __init__(self, code: Bytecode, array_type: tIndex, elem_type: Type, size: IRExpression):
        super().__init__(code)
        self.array_type_idx = array_type
        self.elem_type = elem_type
        self.size = size

    def get_type(self) -> Type:
        return self.array_type_idx.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        return [self.size] if isinstance(self.size, IRStatement) else []

    def __repr__(self) -> str:
        elem_name = disasm.type_name(self.code, self.elem_type)
        return f"<IRNativeArrayNew: new hl.NativeArray<{elem_name}>({self.size})>"


class IRNativeMapNew(IRExpression):
    """
    Represents allocating one of HL's raw map abstracts via its no-arg native
    allocator, e.g. `new hl.types.BytesMap()` (lifted from `Native.hballoc()`
    by IRNativeMapAllocOptimizer). The bytecode's Abstract type carries no
    usable name (disasm.type_name falls back to the generic "Abstract" for
    every abstract kind), so `haxe_class_name` is recovered from the native's
    own name instead and used purely for rendering; `abstract_type` is the
    actual bytecode type, kept for type compatibility with the rest of the IR.
    """

    def __init__(self, code: Bytecode, abstract_type: tIndex, haxe_class_name: str):
        super().__init__(code)
        self.abstract_type_idx = abstract_type
        self.haxe_class_name = haxe_class_name

    def get_type(self) -> Type:
        return self.abstract_type_idx.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        return []

    def __repr__(self) -> str:
        return f"<IRNativeMapNew: new {self.haxe_class_name}()>"


class IRBytesNew(IRExpression):
    """Represents `new hl.Bytes(size)`, lifted from the std `alloc_bytes` native."""

    def __init__(self, code: Bytecode, bytes_type: tIndex, size: IRExpression):
        super().__init__(code)
        self.bytes_type_idx = bytes_type
        self.size = size

    def get_type(self) -> Type:
        return self.bytes_type_idx.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        return [self.size] if isinstance(self.size, IRStatement) else []

    def __repr__(self) -> str:
        return f"<IRBytesNew: new hl.Bytes({self.size})>"


class IRTernary(IRExpression):
    """A ternary conditional expression, `cond ? then : otherwise`.

    Recovered from HL's `if (cond) { x = then; } else { x = otherwise; }`
    statement-level lowering. This is an *expression*: it produces a value and
    can appear anywhere an expression is expected, which is what lets a
    conditional write become `x = cond ? a : b` or `return cond ? a : b`.
    """

    def __init__(
        self,
        code: Bytecode,
        condition: IRExpression,
        then_expr: IRExpression,
        else_expr: IRExpression,
        result_type: tIndex,
    ):
        super().__init__(code)
        self.condition = condition
        self.then_expr = then_expr
        self.else_expr = else_expr
        self.result_type = result_type

    def get_type(self) -> Type:
        return self.result_type.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        return [self.condition, self.then_expr, self.else_expr]

    def __repr__(self) -> str:
        return f"<IRTernary: {self.condition} ? {self.then_expr} : {self.else_expr}>"


class IRNullCoalesce(IRExpression):
    """The null-default operator, `value ?? default`.

    Recovered from HL's lowering `if (value != null) ... value ... else
    ... default ...`: equivalent to `(value == null) ? default : value`, but
    rendered in Haxe's native `??` form. Distinct from a plain IRTernary
    because the value appears on both sides of the condition — collapsing it
    to `??` is what makes the common `x ?? fallback` idiom readable.
    """

    def __init__(self, code: Bytecode, value: IRExpression, default: IRExpression, result_type: tIndex):
        super().__init__(code)
        self.value = value
        self.default = default
        self.result_type = result_type

    def get_type(self) -> Type:
        return self.result_type.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        return [self.value, self.default]

    def __repr__(self) -> str:
        return f"<IRNullCoalesce: {self.value} ?? {self.default}>"


class IRCast(IRExpression):
    """Represents a type cast, e.g., `(MyType)value`"""

    def __init__(self, code: Bytecode, target_type: tIndex, expr: IRExpression):
        super().__init__(code)
        self.target_type_idx = target_type
        self.expr = expr
        # Written as `cast e`: the value takes whatever type its context asks for.
        self.untyped = False
        # An UnsafeCast (not a SafeCast): the compiler read a Dynamic<T> as T, unchecked.
        self.unsafe = False
        # A ToDyn/ToVirtual/ToInt/ToSFloat/ToUFloat conversion: a register move the
        # compiler emits for a value it already knows has the target shape, never a
        # runtime-checked SafeCast. Set by the IR builder; optimizers may rely on it
        # being unable to throw.
        self.coercion = False
        # The value type recovered for a map this casts out of Dynamic (see `recovery.typeargs`).
        self.map_value: Optional[str] = None
        # Set when this cast is a `ToUFloat` (unsigned int -> float): HL has no
        # separate UInt, so the conversion itself is the only evidence the source
        # used `UInt`; the source local's `is_unsigned` flag does not survive
        # inlining, this one does.
        self.is_unsigned: bool = False

    def get_type(self) -> Type:
        return self.target_type_idx.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        return [self.expr]

    def __repr__(self) -> str:
        type_name = disasm.type_name(self.code, self.get_type())
        return f"<IRCast: ({type_name}){self.expr}>"


class IRClassCast(IRExpression):
    """`cast(value, Class)` for a class or interface: the compiler spells the check out as a
    `hl.BaseType.check` test and a `throw "Cast error"` (there is no opcode for it)."""

    def __init__(self, code: Bytecode, value: IRExpression, class_ref: IRExpression):
        super().__init__(code)
        self.value = value
        self.class_ref = class_ref

    def get_type(self) -> Type:
        return _get_type_in_code(self.code, "Dyn")

    def get_children(self) -> List[IRStatement]:
        return [self.value, self.class_ref]

    def __repr__(self) -> str:
        return f"<IRClassCast: cast({self.value}, {self.class_ref})>"


class IRDowncast(IRExpression):
    """`Std.downcast(value, Class)`: the class test of `hl.BaseType.check` selecting the value or null."""

    def __init__(self, code: Bytecode, value: IRExpression, class_ref: IRExpression):
        super().__init__(code)
        self.value = value
        self.class_ref = class_ref

    def get_type(self) -> Type:
        return _get_type_in_code(self.code, "Dyn")

    def get_children(self) -> List[IRStatement]:
        return [self.value, self.class_ref]

    def __repr__(self) -> str:
        return f"<IRDowncast: Std.downcast({self.value}, {self.class_ref})>"


class IRStringConvert(IRExpression):
    """Converts a value to its string representation at this evaluation point."""

    def __init__(self, code: Bytecode, value: IRExpression):
        super().__init__(code)
        self.value = value

    def get_type(self) -> Type:
        return _get_type_in_code(self.code, "String")

    def get_children(self) -> List[IRStatement]:
        return [self.value]

    def __repr__(self) -> str:
        return f"<IRStringConvert: string({self.value})>"


class IRArrayLiteral(IRExpression):
    """Represents a Haxe array literal, e.g. [1, 2, 3]."""

    def __init__(
        self,
        code: Bytecode,
        elements: List[IRExpression],
        container_type: Optional[Type] = None,
    ):
        super().__init__(code)
        self.elements = elements
        # The literal's type is the container, never its element type. Preserve
        # the allocation wrapper's return type even after it is folded away.
        self.container_type = container_type
        # The recovered element type (a resolved Type) for this array literal,
        # set by IRArrayElementTypeRecovery from the alloc_array type argument
        # or from the element expressions. Used to type the target local/param.
        self.recovered_elem_type: Optional[Type] = None

    def get_type(self) -> Type:
        if self.container_type is not None:
            return self.container_type
        return _get_type_in_code(self.code, "Dyn")

    def get_children(self) -> List[IRStatement]:
        return [e for e in self.elements]

    def __repr__(self) -> str:
        return f"<IRArrayLiteral: [{', '.join(repr(e) for e in self.elements)}]>"


class IRPosInfos(IRExpression):
    """The `?pos:haxe.PosInfos` argument the compiler fills in at a call site: `fileName`,
    `lineNumber`, `className` and `methodName` of the call. Source never writes it, so a call
    whose position is the enclosing function's own leaves it out (see `pseudo._call_args`);
    anywhere else it prints as the literal it stands for."""

    def __init__(
        self, code: Bytecode, fields: List[Tuple[str, IRExpression]], original: IRExpression, typ: Type
    ):
        super().__init__(code)
        self.fields = fields
        self.original = original  # the expression this replaced, rendered when it is not elided
        self.typ = typ

    def get_type(self) -> Type:
        return self.typ

    def get_children(self) -> List[IRStatement]:
        return [self.original]

    def value_of(self, name: str) -> Any:
        for key, value in self.fields:
            if key == name and isinstance(value, IRConst):
                return getattr(value.value, "value", value.value)
        return None

    def __repr__(self) -> str:
        return f"<IRPosInfos: {self.original!r}>"


class IRObjectLiteral(IRExpression):
    """Represents a Haxe anonymous object literal, e.g. `{ foo: 1, bar: "x" }`.

    HashLink always lowers these to `{}` (an empty DynObj allocation) followed
    by one field-assignment statement per key — including the `?pos:haxe.
    PosInfos` argument the compiler silently attaches to functions that
    declare one (most visibly `haxe.PosException` subclasses), so recovering
    this at IRAnonObjectLiteralOptimizer time keeps e.g. `throw new
    SomeException()` from ballooning into six lines of DynObj scaffolding.
    """

    def __init__(self, code: Bytecode, fields: List[Tuple[str, IRExpression]], allocated: Any = None):
        super().__init__(code)
        self.fields = fields
        # The type definition the allocation had: a `Virtual` when the compiler built the literal
        # as a typed structure of exactly its own fields (it knows the shape statically), `DynObj`
        # when it built a dynamic object and converted it to the structure afterwards.
        self.allocated = allocated

    def get_type(self) -> Type:
        return _get_type_in_code(self.code, "Dyn")

    def get_children(self) -> List[IRStatement]:
        return [v for _, v in self.fields]

    def __repr__(self) -> str:
        inner = ", ".join(f"{k}: {v!r}" for k, v in self.fields)
        return f"<IRObjectLiteral: {{{inner}}}>"


class IRArrayAccess(IRExpression):
    """Represents an array/memory access expression, e.g., `arr[idx]`"""

    def __init__(
        self,
        code: Bytecode,
        array: IRExpression,
        index: IRExpression,
        elem_type: Optional[tIndex] = None,
    ):
        super().__init__(code)
        self.array = array
        self.index = index
        self.elem_type_idx = elem_type
        # Set for raw hl.Bytes memory accesses (GetMem/GetI16/GetI8 and their
        # Set counterparts) to the HL.Bytes accessor method's value suffix
        # (e.g. "UI8", "UI16", "I32", "F32", "F64"). hl.Bytes's `arr[idx]`
        # bracket syntax only actually exists for `getUI8`/`setUI8` — every
        # other width requires calling the named method explicitly — so the
        # renderer needs this to know which form is valid. None for ordinary
        # typed-array accesses (GetArray/SetArray), where the wrapper's own
        # `@:arrayAccess` already does the right thing for any element type.
        self.bytes_access_kind: Optional[str] = None

    def get_type(self) -> Type:
        if self.elem_type_idx:
            return self.elem_type_idx.resolve(self.code)
        # The elements of a typed array are as its class says (`ArrayBytes_Int` holds Int).
        array_type = self.array.get_type().definition
        if isinstance(array_type, Obj):
            name = array_type.name.resolve(self.code)
            element = {
                "hl.types.ArrayBytes_Int": "I32",
                "hl.types.ArrayBytes_Float": "F64",
                "hl.types.ArrayBytes_Bool": "Bool",
                "hl.types.ArrayBytes_hl_F32": "F32",
                "hl.types.ArrayBytes_Single": "F32",
            }.get(name)
            if element is not None:
                return _get_type_in_code(self.code, element)
        return _get_type_in_code(self.code, "Void")

    def get_children(self) -> List[IRStatement]:
        return [self.array, self.index]

    def __repr__(self) -> str:
        return f"<IRArrayAccess: {self.array}[{self.index}]>"


class IRRef(IRExpression):
    """Represents a reference/address-of expression, e.g., `&var`"""

    def __init__(self, code: Bytecode, target: IRExpression):
        super().__init__(code)
        self.target = target

    def get_type(self) -> Type:
        return _get_type_in_code(self.code, "Void")

    def get_children(self) -> List[IRStatement]:
        return [self.target]

    def __repr__(self) -> str:
        return f"<IRRef: &{self.target}>"


class IRRefNew(IRExpression):
    """Represents `new hl.Ref(value)`"""

    def __init__(self, code: Bytecode, target: IRExpression):
        super().__init__(code)
        self.target = target

    def get_type(self) -> Type:
        return _get_type_in_code(self.code, "Ref")

    def get_children(self) -> List[IRStatement]:
        return [self.target]

    def __repr__(self) -> str:
        return f"<IRRefNew: new Ref({self.target})>"


class IRRefGet(IRExpression):
    """Represents reading the value stored in an `hl.Ref`, e.g. `r.get()`"""

    def __init__(self, code: Bytecode, ref: IRExpression):
        super().__init__(code)
        self.ref = ref

    def get_type(self) -> Type:
        ref_type = self.ref.get_type()
        if isinstance(ref_type.definition, Ref):
            return ref_type.definition.type.resolve(self.code)
        return ref_type

    def get_children(self) -> List[IRStatement]:
        return [self.ref]

    def __repr__(self) -> str:
        return f"<IRRefGet: {self.ref}.get()>"


class IRRefSet(IRStatement):
    """Represents writing to an `hl.Ref`, e.g. `r.set(value)`"""

    def __init__(self, code: Bytecode, ref: IRExpression, value: IRExpression):
        super().__init__(code)
        self.ref = ref
        self.value = value

    def get_type(self) -> Type:
        return _get_type_in_code(self.code, "Void")

    def get_children(self) -> List[IRStatement]:
        return [self.ref, self.value]

    def __repr__(self) -> str:
        return f"<IRRefSet: {self.ref}.set({self.value})>"


class IREnumConstruct(IRExpression):
    """Represents enum construction, e.g., `Rgb(255, 255, 0)`"""

    def __init__(
        self,
        code: Bytecode,
        construct_name: str,
        args: List[IRExpression],
        enum_type: tIndex,
    ):
        super().__init__(code)
        self.construct_name = construct_name
        self.args = args
        self.enum_type_idx = enum_type

    def get_type(self) -> Type:
        return self.enum_type_idx.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        return list(self.args)

    def __repr__(self) -> str:
        args_str = ", ".join(str(a) for a in self.args)
        return f"<IREnumConstruct: {self.construct_name}({args_str})>"


class IREnumIndex(IRExpression):
    """Represents getting the index of an enum value"""

    def __init__(self, code: Bytecode, value: IRExpression):
        super().__init__(code)
        self.value = value

    def get_type(self) -> Type:
        return _get_type_in_code(self.code, "I32")

    def get_children(self) -> List[IRStatement]:
        return [self.value]

    def __repr__(self) -> str:
        return f"<IREnumIndex: indexof({self.value})>"


class IREnumField(IRExpression):
    """Represents accessing a field of an enum construct, e.g., extracting `r` from `Rgb(r, g, b)`"""

    def __init__(
        self,
        code: Bytecode,
        value: IRExpression,
        field_name: str,
        field_type: tIndex,
        constructor_index: Optional[int] = None,
    ):
        super().__init__(code)
        self.value = value
        self.field_name = field_name
        self.field_type_idx = field_type
        # Only EnumField carries this operand. SetEnumField must not invent it.
        self.constructor_index = constructor_index
        # The pattern variable a switch case binds this read to (see IREnumSwitchOptimizer): the
        # read is spelled as that variable instead of `Type.enumParameters(e)[i]`.
        self.binding: Optional["IRLocal"] = None

    def get_type(self) -> Type:
        return self.field_type_idx.resolve(self.code)

    def get_children(self) -> List[IRStatement]:
        return [self.value]

    def __repr__(self) -> str:
        return f"<IREnumField: {self.value}.{self.field_name}>"


class IRUnliftedOpcode(IRExpression):
    """Represents an opcode that has not been lifted into a higher-level IR statement."""

    def __init__(self, code: Bytecode, op: Opcode, dst_type_idx: Optional[tIndex] = None):
        super().__init__(code)
        self.op = op
        self.dst_type_idx = dst_type_idx

    def get_type(self) -> Type:
        """
        Returns the type of the destination register, or Void if not applicable.
        """
        if self.dst_type_idx:
            return self.dst_type_idx.resolve(self.code)
        return _get_type_in_code(self.code, "Void")

    def get_children(self) -> List[IRStatement]:
        return []

    def __repr__(self) -> str:
        return f"<IRUntranslatedOpcode: {self.op.op}>"


class IRNativeStub(IRStatement):
    """Placeholder for a raw native function entry that has no HL bytecode."""

    def __init__(self, code: Bytecode, native: "Native"):
        super().__init__(code)
        self.native = native

    def get_type(self) -> Type:
        return _get_type_in_code(self.code, "Void")

    def get_children(self) -> List[IRStatement]:
        return []

    def __repr__(self) -> str:
        return f"<IRNativeStub: {self.native.name.resolve(self.code)}>"
