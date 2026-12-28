"""
The rendering core: expression and statement rendering (one mutually recursive unit).
"""

from __future__ import annotations

import re
from typing import Optional, List, Set, Dict, Tuple, cast, Any, Iterator
from .annotate import annotate_expression, annotate_type
from .doc import OPEN, CLOSE, mark, marking, strip
from .symbols import SymbolRef
from ..core import (
    Bytecode,
    Obj,
    Ref,
    Type,
    Function,
    Fun,
    Native,
    Enum,
    destaticify,
    is_static_name,
    gIndex,
    Virtual,
    Dyn,
    Null,
    fIndex,
)
from .. import disasm
from ..errors import MalformedBytecode
from ..recovery import abstracts, typeargs, interfaces
from ..recovery.typeargs import class_generics
from ..decomp import (
    IRBreak,
    IRContinue,
    IRCast,
    IRClassCast,
    IRDowncast,
    IRNativeStub,
    IRField,
    IRBoundClosure,
    IRStoreExpr,
    IRPostIncrement,
    IRPreIncrement,
    IRFunction,
    IRBlock,
    IRNew,
    IRStringConvert,
    IRStatement,
    IRExpression,
    IRAssign,
    IRLocal,
    IRConst,
    IRArithmetic,
    IRNeg,
    IRNot,
    IRTypeOf,
    IRTypeKind,
    IRBoolExpr,
    IRCall,
    IRConditional,
    IRTrace,
    IRTryCatch,
    IRUnliftedOpcode,
    IRArrayAccess,
    IRRef,
    IRRefNew,
    IRPosInfos,
    IRRefGet,
    IRRefSet,
    IRArrayLiteral,
    IRObjectLiteral,
    IREnumConstruct,
    IREnumIndex,
    IREnumField,
    IRWhileLoop,
    IRForEachLoop,
    IRIntRangeLoop,
    IRNativeArrayNew,
    IRNativeMapNew,
    IRBytesNew,
    IRPrimitiveLoop,
    IRReturn,
    IRThrow,
    IRPrimitiveJump,
    IRSwitch,
    IRTernary,
    IRNullCoalesce,
)
from ..decomp.ir import IREnumPattern, IRInlineCall, basic_type_of_global
from ..decomp.opt.clean import (
    default_arg_regs,
    default_arg_value,
    nullable_basic_name,
    optional_basic_name,
    overriding_default_arg_regs,
)
from ..decomp.opt.switches import conjuncts, parse_enum_match
from ..decomp.inline_calls import is_inline_template
from .naming import (
    _BASIC_TYPE_NAMES,
    _method_registry,
    _basic_type_globals,
    _rtti_member_meta,
    _containing_class_for,
    _containing_class_name,
    global_name,
    _std_property_accessor_name,
    _is_std_private_type,
    _is_std_call,
    _is_std_function,
    _std_private_access,
    _call_needs_private_access,
    _func_name_parts,
    _is_constructor_call,
    _std_func_name,
    _std_call_name,
    _is_arrayobj_alloc_call,
    _is_string_alloc_call,
    _std_native_api,
    _std_native_value,
    _native_binding_name,
)
from .casts import (
    _is_map_read,
    _is_int_kind,
    _TYPEKIND_NAMES,
    _NON_NULLABLE_KINDS,
    _constant_null_compare,
    _literal_key,
    _is_dynamic_int_read,
    _return_annotation,
    _widens_typed_array,
    _strip_casts,
    _NULLABLE_BASIC_KINDS,
    _checked_dynamic_cast,
    _spell_dynamic_cast,
    _ascribe_literal_for_dynamic,
    _ARRAY_WRAPPERS,
    _erased_array_into_typed,
    _array_literal_ascription,
    _type_i64_literals,
    _literal_array_types,
    _literal_element_types,
)
from .enums import (
    _is_expression_switch,
    _switch_enum,
    _same_value,
    _switch_is_exhaustive,
    _detect_enum_value_from_cases,
    _unbound_reads,
    _pattern_captures,
)
from .closures import (
    _is_lambda_text,
    _inline_closure,
    _lambda_text,
    _CTX_MARK,
    _written_after,
    _CTX_REF,
    _unshadow_captures,
    _function_header,
    _split_params,
    _unwrap_span,
    _plain_sub,
    _closure_adapter,
    _inline_anonymous,
)
from .hierarchy import (
    _has_array_access,
    _instance_method,
    _is_static_function,
    _static_owner_path,
    _static_member_path,
    _abstract_ref,
    _PRIVATE_STD_ABSTRACT_PROPERTIES,
    _abstract_constructor_body,
    _is_super_call,
    _find_receiver_local,
    _is_ancestor,
    _is_dynamic_method,
    _is_static_dynamic_method,
    _method_overrides,
    _virtual_receiver_static_types,
    _find_constructor,
    _method_slot_text,
    _constraint_text,
    _type_variable_name,
    _own_type_variables,
    _erased_parameters,
    _declared_by_interface,
    _in_override_chain,
)
from .strings import (
    _indent_str,
    _grouped,
    _elided_position,
    _with_comment,
    _flatten_string_concat,
    _render_interpolated,
)
from .locals import (
    _collect_assigned_names,
    _null_guarded_ref_source,
    _is_simple_render_expr,
    _is_single_use_render_expr,
    _dead_pure_temps,
    _free_locals_in_expr,
    _source_redefined_before_use,
    _read_write_counts,
    _redefined_locals,
    _redefined_before_expression,
    _contains_call,
    _contains_loop_continue,
    _unused_static_aliases,
    _all_statements,
    _contains_local_name,
    _local_def,
    _param_def,
    _plan_declarations,
    _collect_foreach_elem_names,
    _collect_catch_local_names,
    _find_defining_assignment,
    _memoized_local_reads,
    _collect_locals,
    _separate_unrelated_same_names,
    _map_values_stored,
    _more_specific_value,
    _tag_map_allocations,
)


HAXE_VERSION: Tuple[int, int] = (4, 3)
"""The Haxe version the rendered source has to compile with: `a ?? b` needs 4.3, `Std.isOfType` 4.2."""


def _render_typekind_comparison(
    left_expr: IRExpression,
    right_expr: IRExpression,
    code: Bytecode,
    ir_function: Optional[IRFunction],
) -> Optional[Tuple[str, str]]:
    """
    If one side is `IRTypeKind` and the other is a mapped integer constant,
    render the type-kind read as `t.kind` (no cast) and the constant as the
    corresponding `hl.TypeKind` enum abstract member name.
    """
    type_kind_expr: Optional[IRTypeKind] = None
    const_expr: Optional[IRConst] = None

    if isinstance(left_expr, IRTypeKind) and isinstance(right_expr, IRConst):
        type_kind_expr = left_expr
        const_expr = right_expr
    elif isinstance(right_expr, IRTypeKind) and isinstance(left_expr, IRConst):
        type_kind_expr = right_expr
        const_expr = left_expr

    if type_kind_expr is None or const_expr is None or const_expr.const_type != IRConst.ConstType.INT:
        return None

    kind_name = _TYPEKIND_NAMES.get(
        int(const_expr.value.value if hasattr(const_expr.value, "value") else const_expr.value)
    )
    if kind_name is None:
        return None

    base = _expression_to_haxe(type_kind_expr.expr, code, ir_function)
    return f"{base}.kind", kind_name


# Haxe operator precedence (higher number = tighter binding).  Used to emit
# parentheses only where precedence would otherwise change the meaning.
_HAXE_OP_PRECEDENCE = {
    "||": 1,
    "&&": 2,
    # Unlike C, Haxe binds the bitwise operators tighter than the comparisons (`a & b == c` is
    # `(a & b) == c`), and gives &, |, ^ one tier, left to right.
    "==": 3,
    "!=": 3,
    "<": 3,
    "<=": 3,
    ">": 3,
    ">=": 3,
    "|": 4,
    "^": 4,
    "&": 4,
    "<<": 7,
    ">>": 7,
    ">>>": 7,
    "+": 8,
    "-": 8,
    "*": 9,
    "/": 9,
    # ...and `%` tighter than `*` and `/`: `a * b % c` is `a * (b % c)`.
    "%": 10,
}


# Operators that are not associative/distributive with same-tier siblings on
# their right: a - (b + c) != a - b + c, a / (b * c) != a / b * c.
_HAXE_NON_ASSOC_OPS = {"-", "/", "%"}


# &, |, ^ share a precedence tier but aren't cross-associative: a & (b | c) != (a & b) | c.
# Same-operator chains (a & b & c) ARE associative and stay flat.
_HAXE_BITWISE_OPS = {"&", "|", "^"}


def _expr_to_haxe_with_precedence(
    expr: Optional[IRExpression],
    code: Bytecode,
    ir_function: Optional[IRFunction],
    parent_op: str,
    is_right: bool = False,
) -> str:
    """Render an expression, wrapping it in parentheses if its operator is
    lower-precedence than the parent's and would otherwise bind incorrectly.
    For the right operand of a non-associative op, same-tier children also
    need parens since flattening would silently change the value."""
    rendered = _expression_to_haxe(expr, code, ir_function)
    if _is_lambda_text(rendered):
        return _grouped(rendered, expr, code)
    if re.match(r"\s*cast\s", strip(rendered)):
        return f"({rendered})"  # `cast x` takes the rest of the operator chain with it
    # A conversion that renders as its operand (Int to Float) binds like the operand.
    outer = expr
    # ISTRUE renders as its operand too. Look through nested transparent
    # wrappers so an OR tested inside an AND keeps its parentheses.
    while True:
        if isinstance(expr, IRBoolExpr) and expr.op == IRBoolExpr.CompareType.ISTRUE:
            expr = expr.left
        elif isinstance(expr, IRCast) and strip(rendered) == strip(
            _expression_to_haxe(expr.expr, code, ir_function)
        ):
            expr = expr.expr
        else:
            break
    if isinstance(expr, IRArithmetic):
        child_prec = _HAXE_OP_PRECEDENCE.get(expr.op.symbol, 10)
        parent_prec = _HAXE_OP_PRECEDENCE.get(parent_op, 10)
        needs_parens = (
            child_prec < parent_prec
            or (
                is_right
                and child_prec == parent_prec
                # `a * (b / c)` is not `a * b / c`, and a Float sum or product regroups differently.
                and (
                    parent_op in _HAXE_NON_ASSOC_OPS
                    or expr.op.symbol in _HAXE_NON_ASSOC_OPS
                    or expr.get_type().kind.value in (Type.Kind.F32.value, Type.Kind.F64.value)
                )
            )
            or (
                is_right
                and parent_op in _HAXE_BITWISE_OPS
                and expr.op.symbol in _HAXE_BITWISE_OPS
                and expr.op.symbol != parent_op
            )
        )
        if needs_parens:
            return _grouped(rendered, outer, code)
    elif isinstance(expr, IRBoolExpr) and expr.op in (
        IRBoolExpr.CompareType.OR,
        IRBoolExpr.CompareType.AND,
    ):
        child_sym = "||" if expr.op == IRBoolExpr.CompareType.OR else "&&"
        child_prec = _HAXE_OP_PRECEDENCE.get(child_sym, 10)
        parent_prec = _HAXE_OP_PRECEDENCE.get(parent_op, 10)
        if child_prec < parent_prec:
            return _grouped(rendered, outer, code)
    return rendered


def _null_operand(expr: Optional[IRExpression], code: Bytecode, ir_function: Optional[IRFunction]) -> str:
    """The operand of a null test; a lambda (`(x) -> x`) takes the `== null` into its body
    unless grouped."""
    rendered = _expression_to_haxe(expr, code, ir_function)
    if expr is not None:
        # A Dynamic value tested as the type it was read at (`Dynamic<Array<Dynamic>>`'s field).
        rendered = _spell_dynamic_cast(expr, rendered, code)
    return f"({rendered})" if _is_lambda_text(rendered) else rendered


def _null_test(
    expr: Optional[IRExpression], code: Bytecode, ir_function: Optional[IRFunction], op: str
) -> str:
    """`expr == null` / `expr != null`. A basic type is never null (an inlined `isNull<T>`
    on an `Int`), and Haxe rejects the comparison on a static target: it's a constant."""
    if isinstance(expr, (IRLocal, IRConst)) and expr.get_type().kind.value in _NON_NULLABLE_KINDS:
        return "false" if op == "==" else "true"
    operand = _null_operand(expr, code, ir_function)
    inner_basic = (
        expr.expr if isinstance(expr, IRCast) and expr.get_type().kind.value == Type.Kind.NULL.value else None
    )
    if inner_basic is not None and inner_basic.get_type().kind.value in _NON_NULLABLE_KINDS:
        # A basic value boxed to `Null<T>` and tested for null: the box is what the test is about.
        basic = disasm._haxe_annotation(code, inner_basic.get_type())
        if not strip(operand).startswith("(") and basic in ("Int", "Float", "Bool", "Single"):
            operand = f"({operand} : Null<{basic}>)"
    elif isinstance(expr, (IRArrayAccess, IRField)) and expr.get_type().kind.value in _NON_NULLABLE_KINDS:
        # A basic value read out of a container, tested for null: the container hands it back boxed.
        basic = disasm._haxe_annotation(code, expr.get_type())
        if not strip(operand).startswith("(") and basic in ("Int", "Float", "Bool", "Single"):
            operand = f"({operand} : Null<{basic}>)"
    element = _strip_casts(expr) if expr is not None else None
    if (
        isinstance(element, (IRArrayAccess, IRCall))
        and element.get_type().kind.value == Type.Kind.DYN.value
        and re.fullmatch(r"[\w.]+\[.*\]", strip(operand))
    ):
        # An element read as Dynamic, tested for null: of a typed array of a basic type Haxe would
        # reject the comparison.
        operand = f"({operand} : Dynamic)"
    return f"{operand} {op} null"


def _float_beside_ternary(
    left_expr: Optional[IRExpression], right_expr: Optional[IRExpression], left: str, right: str
) -> Tuple[str, str]:
    """An Int compared with a Float conditional (`a >= (x < 0.0 ? -x : x)`, an inlined `Math.abs`):
    Haxe gives the conditional the Int's type and rejects its Float branches, unless the Int is a Float."""
    if left_expr is None or right_expr is None:
        return left, right
    floats = (Type.Kind.F64.value, Type.Kind.F32.value)

    def kind(expr: IRExpression) -> int:
        # An Int widened to Float by the compiler is written as the Int itself.
        if isinstance(expr, IRCast) and expr.get_type().kind.value in floats:
            return expr.expr.get_type().kind.value
        return expr.get_type().kind.value

    left_kind, right_kind = kind(left_expr), kind(right_expr)
    if left_kind == Type.Kind.I32.value and right_kind in floats and " ? " in right:
        return f"({left} : Float)", right
    if right_kind == Type.Kind.I32.value and left_kind in floats and " ? " in left:
        return left, f"({right} : Float)"
    return left, right


def _is_xml_node_type(expr: Optional[IRExpression], code: Bytecode) -> bool:
    """`xml.nodeType`: its `XmlType` is an enum abstract over the Int the bytecode holds."""
    return (
        isinstance(expr, IRField)
        and expr.field_name == "nodeType"
        and not expr.dynamic
        and disasm.type_name(code, expr.target.get_type()) in ("Xml", "haxe.xml.Xml")
    )


def _cast_erased_array(
    arg: IRExpression,
    rendered: str,
    ir_function: Optional[IRFunction],
    code: Bytecode,
    any_local: bool = False,
) -> str:
    """`cast` an array handed to a call whose declaration may have lost its element type: a parameter
    or a captured variable of an erased method, or an element of an array of arrays."""
    if (
        (
            (isinstance(arg, IRLocal) and arg.name in getattr(ir_function, "_erased_params", ()))
            # A variable the closure captured is declared where it was made, maybe erased.
            or isinstance(arg, (IREnumField, IRArrayAccess))
            # A constructor's array parameter is typed in the enum, which the array may not match.
            or (any_local and isinstance(arg, IRLocal) and arg.array_elem_type is None)
            or (any_local and isinstance(arg, (IRField, IRCall)))
            # A value of an erased container (a map's `get`), typed by the compiler's own cast.
            or (
                isinstance(arg, IRCast)
                and isinstance(arg.expr, IRCall)
                and arg.expr.get_type().kind.value == Type.Kind.DYN.value
            )
        )
        and disasm.type_name(code, arg.get_type()) == "hl.types.ArrayObj"
        and not strip(rendered).startswith("cast ")
    ):
        return f"cast {rendered}"
    return rendered


def _has_top_level_logic(text: str, comparisons: bool = False) -> bool:
    """Whether `text` joins operands with `&&` or `||` (or, with `comparisons`, a comparison) outside
    any brackets or string."""
    depth = 0
    quote = ""
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif depth == 0 and (
            text[i : i + 2] in ("&&", "||")
            or (comparisons and ch == " " and re.match(r" (?:==|!=|<=|>=|<|>) ", text[i : i + 4]))
        ):
            return True
        i += 1
    return False


def _paren_comparison_operand(
    expr: Optional[IRExpression], code: Bytecode, ir_function: Optional[IRFunction]
) -> str:
    """Render a comparison operand, parenthesizing it when it's itself a
    comparison — `<`/`==` are left-associative in Haxe, so `a < b == c < d`
    parses as `((a<b)==c)<d`, not `(a<b)==(c<d)`."""
    rendered = _expression_to_haxe(expr, code, ir_function)
    if _is_lambda_text(rendered) or re.match(r"\s*cast\s", strip(rendered)):
        return f"({rendered})"
    if _has_top_level_logic(rendered, comparisons=True):
        # `a == b || c` would compare `a == b`, not `a == (b || c)`; comparisons are left-associative.
        return f"({rendered})"
    if isinstance(expr, IRBoolExpr) and expr.op in (
        IRBoolExpr.CompareType.LT,
        IRBoolExpr.CompareType.LTE,
        IRBoolExpr.CompareType.GT,
        IRBoolExpr.CompareType.GTE,
        IRBoolExpr.CompareType.EQ,
        IRBoolExpr.CompareType.NEQ,
        IRBoolExpr.CompareType.ULT,
        IRBoolExpr.CompareType.UGTE,
    ):
        return f"({rendered})"
    return rendered


def _null_guarded_copy(
    stmt: IRConditional, code: Bytecode, ir_function: Optional[IRFunction]
) -> Optional[IRAssign]:
    """`v = x` for `if (x == null) v = null else v = <x as it renders>`."""
    condition = stmt.condition
    if not (
        isinstance(condition, IRBoolExpr)
        and condition.op in (IRBoolExpr.CompareType.NULL, IRBoolExpr.CompareType.NOT_NULL)
        and isinstance(condition.left, IRLocal)
        and stmt.false_block is not None
    ):
        return None
    null_arm, copy_arm = stmt.true_block, stmt.false_block
    if condition.op == IRBoolExpr.CompareType.NOT_NULL:
        null_arm, copy_arm = copy_arm, null_arm
    if len(null_arm.statements) != 1 or len(copy_arm.statements) != 1:
        return None
    nulled, copied = null_arm.statements[0], copy_arm.statements[0]
    if not (
        isinstance(nulled, IRAssign)
        and isinstance(copied, IRAssign)
        and isinstance(nulled.target, IRLocal)
        and nulled.target == copied.target
        and isinstance(nulled.expr, IRConst)
        and nulled.expr.const_type == IRConst.ConstType.NULL
        and isinstance(copied.expr, IRBoundClosure)
    ):
        return None
    if _expression_to_haxe(copied.expr, code, ir_function) != condition.left.name:
        return None
    return IRAssign(code, copied.target, condition.left)


def _calls_into_another_class(expr: IRCall, code: Bytecode, ir_function: Optional[IRFunction]) -> bool:
    """Whether a call's callee is declared by a class other than the one being rendered."""
    if ir_function is None:
        return False
    here = code.full_func_name(ir_function.func).rpartition(".")[0].replace("$", "")
    target = expr.target
    if isinstance(target, IRConst) and isinstance(target.value, Function):
        owner = code.full_func_name(target.value).rpartition(".")[0].replace("$", "")
    elif isinstance(target, IRField):
        definition = target.target.get_type().definition
        if not isinstance(definition, Obj):
            return False
        owner = definition.name.resolve(code).replace("$", "")
    else:
        return False
    return owner != here


def _reads_through_dynamic(expr: IRExpression, ir_function: Optional[IRFunction]) -> bool:
    """Whether the field read (or method call) `expr` is made off a Dynamic local: the compiler types
    the result Dynamic."""
    if ir_function is None:
        return False
    root: IRExpression = expr
    while isinstance(root, (IRField, IRCall)):
        if isinstance(root, IRCall):
            if not isinstance(root.target, IRField):
                return False
            root = root.target
        root = root.target if isinstance(root, IRField) else root
    while isinstance(root, IRCast):
        root = root.expr
    if isinstance(root, IRArrayAccess):
        # An element of an erased array is a Dynamic value, and so is one of a structure's array
        # fields (the structure type keeps its arrays as `Array<Dynamic>`).
        try:
            array = root.array
            if isinstance(array, IRField) and isinstance(array.target.get_type().definition, Virtual):
                return True
            return root.get_type().kind.value == Type.Kind.DYN.value
        except Exception:
            return False
    if not isinstance(root, IRLocal):
        return False
    return (
        root.is_enum_binding  # an enum constructor's (erased) parameter
        or root.name in getattr(ir_function, "_dynamic_names", ())
        or root.name in getattr(ir_function, "_declared_dynamic", ())
    )


def _arithmetic_on_dynamic(expr: IRExpression, ir_function: Optional[IRFunction]) -> bool:
    """Whether the arithmetic `expr` has an operand read off a Dynamic value."""
    pending: List[IRStatement] = [expr]
    while pending:
        node = pending.pop()
        if isinstance(node, IRField) and _reads_through_dynamic(node, ir_function):
            return True
        pending.extend(node.get_children())
    return False


def _chain_default(code: Bytecode, dynamic: Optional[Obj], name: str, local_idx: int) -> Optional[str]:
    """The default a method's first declaring class gives parameter `local_idx`, for an override that
    opens without one: Haxe wants the optional parameters of the two to agree."""
    if dynamic is None:
        return None
    root = typeargs.method_root(code, dynamic, name)
    if root is None or root is dynamic:
        return None
    proto = next((p for p in root.protos if p.name.resolve(code) == name), None)
    if proto is None:
        return None
    # One lift recovers every parameter. Cache the constants, not the rendered text:
    # symbol markers belong to the current rendering only.
    cache: Dict[int, Dict[int, IRExpression]] = code.__dict__.setdefault("_chain_defaults", {})
    key = proto.findex.value
    if key not in cache:
        base = proto.findex.resolve(code)
        values: Dict[int, IRExpression] = {}
        if isinstance(base, Function):
            try:
                root_ir = IRFunction(code, base)
            except Exception:
                # An unliftable base cannot supply defaults for its overrides.
                pass
            else:
                values = {reg: value for reg, (_, value) in root_ir.default_args.items()}
        cache[key] = values
    value = cache[key].get(local_idx)
    return _expression_to_haxe(value, code) if value is not None else None


def _writes_to(name: str, root: IRStatement) -> List[IRAssign]:
    """Every assignment to the local `name` below `root`."""
    found: List[IRAssign] = []
    pending: List[IRStatement] = [root]
    while pending:
        node = pending.pop()
        if isinstance(node, IRAssign) and isinstance(node.target, IRLocal) and node.target.name == name:
            found.append(node)
        pending.extend(node.get_children())
    return found


def _literal_conforms_to(literal: IRObjectLiteral, target: Virtual, code: Bytecode) -> bool:
    """Whether `literal` written under `target`'s expected type reproduces the structure the
    compiler built it as (`literal.allocated`).

    A literal typed by the structure it converts to takes each written field's type from that
    structure and may leave out only fields the structure defaults (the nullable ones); a literal
    built under `cast` inferred its fields from the values instead (`1` is Int, `null` is Dynamic),
    which is exactly what the `cast` preserves."""
    allocated = literal.allocated
    if not isinstance(allocated, Virtual):
        return False
    target_fields = {f.name.resolve(code): f for f in target.fields}
    for f in allocated.fields:
        name = f.name.resolve(code)
        expected = target_fields.get(name)
        if expected is None or expected.type.value != f.type.value:
            return False
    written = {name for name, _ in literal.fields}
    # The bare literal is typed by the structure the context expects, which
    # Haxe only does when the literal writes every field that structure has:
    # any omission compiles the literal as a dynamic object (`new DynObj` +
    # `DynSet`) instead of the typed structure the original allocated, so the
    # `cast` that bypasses the check must stay. (HL records no `?` on fields,
    # so "optional in the source" can't be read off the structure at all.)
    return written == set(target_fields)


def _array_field_elem_type(expr: IRField, code: Bytecode) -> Optional[Type]:
    """The element type an erased array field was recovered to hold, if any."""
    try:
        owner = expr.target.get_type().definition
    except Exception:
        return None
    if isinstance(owner, Virtual):
        return disasm.erased_array_slots(code).get(("field", id(owner), expr.field_name))
    if isinstance(owner, Obj):
        return code._global_field_elem_types.get((owner.name.resolve(code), expr.field_name))
    return None


def _cast_pushed(expr: IRCall, rendered: str, ir_function: Optional[IRFunction], code: Bytecode) -> str:
    """The value `array.push(value)` pushes, cast where it is a structure or object of another type than
    the array's elements: the structure's own signatures carry types the class's methods do not."""
    if strip(rendered).startswith("cast "):
        return rendered
    into = _strip_casts(expr.args[0])
    pushed = _strip_casts(expr.args[1])
    declared_types = getattr(ir_function, "_local_types", {})
    if isinstance(into, IRField) and isinstance(pushed, IRObjectLiteral):
        # A literal pushed into an array field whose structure has more fields than the literal gives.
        # One the field's element type accounts for needs no cast: it is built as that structure.
        elem = _array_field_elem_type(into, code)
        if (
            elem is not None
            and isinstance(elem.definition, Virtual)
            and _literal_conforms_to(pushed, elem.definition, code)
        ):
            return rendered
        return f"cast {rendered}"
    if not isinstance(into, IRLocal) or not isinstance(pushed.get_type().definition, (Obj, Virtual)):
        return rendered
    if (
        isinstance(pushed, IRObjectLiteral)
        and into.array_elem_type is not None
        and isinstance(into.array_elem_type.definition, Virtual)
        and _literal_conforms_to(pushed, into.array_elem_type.definition, code)
    ):
        return rendered
    declared_array = declared_types.get(into.name, "")
    element = declared_array[declared_array.index("<") + 1 : -1] if "<" in declared_array else ""
    if (
        into.array_elem_type is not None
        and isinstance(into.array_elem_type.definition, Virtual)
        and isinstance(pushed.get_type().definition, Virtual)
        and pushed.get_type().definition is not into.array_elem_type.definition
    ):
        return f"cast {rendered}"  # another structure type than the array holds
    if declared_array.startswith(("Array<{", "std.Array<{")) and not (
        # A structure of the very type the array holds needs no cast.
        isinstance(pushed, IRLocal) and declared_types.get(pushed.name) == element
    ):
        return f"cast {rendered}"
    return rendered


#: Std functions by name, with the positions of the parameters declared as an enum abstract.
_ENUM_ABSTRACT_PARAMS: Dict[str, Tuple[int, ...]] = {
    "hl.Format.decodeJPG": (6,),
    "hl.Format.decodePNG": (6,),
    "sys.ssl.Digest.make": (1,),
    "hl.UI.dialog": (2,),
}


def _is_null_const(expr: IRExpression) -> bool:
    return isinstance(expr, IRConst) and expr.const_type == IRConst.ConstType.NULL


def _call_args(expr: IRCall, code: Bytecode, ir_function: Optional[IRFunction], skip: int = 0) -> List[str]:
    """Rendered arguments of a call. HL passes an optional basic argument as an
    `hl.Ref` (null when omitted); Haxe source leaves an omitted trailing one out, and
    gives a declared basic parameter the value rather than a reference to it."""
    pos_comment = ""
    call_args = expr.args[skip:]
    # A typed array passed on as an erased `Array<Dynamic>` argument is a run-time conversion
    # that Haxe only makes through an explicit cast; an implicit one would keep the element type.
    rendered = [
        f"(cast {_expression_to_haxe(arg, code, ir_function)} : Array<Dynamic>)"
        if _widens_typed_array(arg, code)
        else _expression_to_haxe(arg, code, ir_function)
        for arg in call_args
    ]
    position = _elided_position(call_args[-1], ir_function, code) if call_args else None
    if position is not None:
        # The compiler fills the position in; source leaves it out, and the position stays as a comment.
        call_args = call_args[:-1]
        rendered = rendered[:-1]
        comment = f"/* pos: {position} */"
        pos_comment = comment
    if expr.target is None:
        return _with_comment(rendered, pos_comment)
    signature = expr.target.get_type().definition
    if not isinstance(signature, Fun):
        return _with_comment(rendered, pos_comment)
    # Parameters line up with the arguments from the end of the full argument list, before an
    # elided position is dropped from it.
    offset = len(signature.args) - len(expr.args) - getattr(expr, "omitted_trailing", 0) + skip
    if offset < 0:
        return _with_comment(rendered, pos_comment)
    params = [arg.resolve(code).definition for arg in signature.args[offset : offset + len(call_args)]]
    if isinstance(expr.target, IRConst) and isinstance(expr.target.value, Function):
        # A std parameter declared as an enum abstract takes its value (a String or an Int constant)
        # only through a cast.
        for position in _ENUM_ABSTRACT_PARAMS.get(
            code.full_func_name(expr.target.value).replace("$", ""), ()
        ):
            index = position - offset
            if 0 <= index < len(rendered) and not strip(rendered[index]).startswith(("cast ", "(cast ")):
                rendered[index] = f"cast {rendered[index]}"
    if (
        isinstance(expr.target, IRConst)
        and isinstance(expr.target.value, Function)
        and not _is_std_function(expr.target.value, code)
    ):
        # A structure handed to a Dynamic parameter, which the callee's source declares with a structure
        # of its own: the two are different types.
        for i, arg in enumerate(call_args):
            if (
                i < len(params)
                and isinstance(params[i], Dyn)
                and isinstance(_strip_casts(arg), IRLocal)
                and isinstance(_strip_casts(arg).get_type().definition, Virtual)
                and not strip(rendered[i]).startswith(("cast ", "(cast "))
            ):
                rendered[i] = f"cast {rendered[i]}"
    if (
        isinstance(expr.target, IRConst)
        and isinstance(expr.target.value, Function)
        and code.full_func_name(expr.target.value) == "hl.types.ArrayObj.push"
        and len(expr.args) == 2
        and skip <= 1
    ):
        rendered[1 - skip] = _cast_pushed(expr, rendered[1 - skip], ir_function, code)
    if (
        isinstance(expr.target, IRConst)
        and isinstance(expr.target.value, Function)
        and code.full_func_name(expr.target.value) == "hl.types.ArrayObj.concat"
        and len(expr.args) == 2
        and skip <= 1
    ):
        # An array joined to one of another element type (the compiler cast one of them).
        receiver, joined = (_strip_casts(arg) for arg in expr.args)
        if isinstance(receiver, IRLocal) and isinstance(joined, IRLocal):
            declared = getattr(ir_function, "_local_types", {})
            if declared.get(receiver.name) != declared.get(joined.name) and not strip(
                rendered[1 - skip]
            ).startswith("cast "):
                rendered[1 - skip] = f"cast {rendered[1 - skip]}"
    # An erased `Array<Dynamic>` handed to another class: its method may take the array with an element
    # type that class recovered, which this one can't see; an untyped cast takes the parameter's own.
    foreign = _calls_into_another_class(expr, code, ir_function)
    declared = getattr(ir_function, "_local_types", {})
    for i, arg in enumerate(call_args):
        if not (
            i < len(params)
            and isinstance(params[i], Obj)
            and re.search(r"Array|List", disasm.type_name(code, signature.args[offset + i].resolve(code)))
        ):
            continue
        if isinstance(arg, IRLocal):
            # A value bound by an enum pattern has no declaration of its own: erased as well.
            erased = foreign and declared.get(arg.name) in ("Array<Dynamic>", "haxe.ds.List<Dynamic>")
            erased = erased or (
                (arg.is_enum_binding or arg.name not in declared)
                and arg.array_elem_type is None
                and declared.get(arg.name) in (None, "Array<Dynamic>")
            )
        else:
            # A structure's field is erased wherever the call is.
            from_structure = isinstance(arg, IRField) and isinstance(
                arg.target.get_type().definition, Virtual
            )
            erased = (foreign or from_structure) and (
                isinstance(arg, IRField) and disasm._haxe_annotation(code, arg.get_type()) == "Array<Dynamic>"
            )
        if erased and not strip(rendered[i]).startswith(("cast ", "(cast ")):
            rendered[i] = f"cast {rendered[i]}"
    if isinstance(expr.target, IRConst) and isinstance(expr.target.value, Function):
        # Arguments of one type variable `T` must unify: of two different classes the call names
        # none, so Haxe takes the first as `T` and rejects the other. The first one stands as Dynamic.
        grouped: Dict[int, List[int]] = {}
        for position, variable in typeargs.type_variables(code, expr.target.value).items():
            if 0 <= position - offset < len(call_args):
                grouped.setdefault(variable, []).append(position - offset)
        for positions in grouped.values():
            kinds = {
                disasm._haxe_annotation(code, _strip_casts(call_args[p]).get_type())
                for p in positions
                if isinstance(_strip_casts(call_args[p]).get_type().definition, Obj)
            }
            if len(positions) > 1 and len(kinds) > 1:
                rendered[positions[0]] = f"({rendered[positions[0]]} : Dynamic)"
            elif (
                len(positions) > 1
                and rendered[positions[0]].strip() != "null"
                and any(rendered[p].strip() == "null" for p in positions)
            ):
                # A basic value first, `null` after it: `T` is the nullable basic type, which the
                # first argument has to be said to be, or Haxe binds `T` to the basic type.
                basic = disasm._haxe_annotation(code, _strip_casts(call_args[positions[0]]).get_type())
                if basic in ("Int", "Float", "Bool"):
                    rendered[positions[0]] = f"({rendered[positions[0]]} : Null<{basic}>)"
    for i, arg in enumerate(call_args):
        # A literal handed straight to a structure parameter must name no more fields than it has;
        # the source passed a value of a wider structure, which a cast on the literal stands for.
        literal = _strip_casts(arg)
        if isinstance(literal, IRObjectLiteral) and isinstance(params[i], Virtual):
            declared = {f.name.resolve(code) for f in cast(Virtual, params[i]).fields}
            if {name for name, _ in literal.fields} - declared:
                rendered[i] = f"cast ({rendered[i]})"
    for i, arg in enumerate(call_args):
        if not isinstance(params[i], Dyn):
            continue
        rendered[i] = _ascribe_literal_for_dynamic(arg, rendered[i], code)
        annotation = _checked_dynamic_cast(arg, code)
        if annotation is None:
            continue
        target = arg.get_type().definition
        if "<" in annotation and any(
            j != i and _strip_casts(other).get_type().definition is target
            for j, other in enumerate(call_args)
        ):
            # Another argument may fix a type parameter at the same type with other type
            # arguments than the erased `<Dynamic>` the cast would name.
            continue
        rendered[i] = _spell_dynamic_cast(arg, rendered[i], code)
    typed_nulls = (
        frozenset(k - skip for k in expr.typed_null_args)
        if skip and expr.typed_null_args
        else expr.typed_null_args
    )
    for i, arg in enumerate(call_args):
        if i in typed_nulls:
            param = params[i]
            if isinstance(param, Ref):
                inner = param.type.resolve(code)
                rendered[i] = f"(null : Null<{disasm._haxe_annotation(code, inner)}>)"
            continue
        rendered[i] = _cast_erased_array(arg, rendered[i], ir_function, code)
        if not isinstance(arg.get_type().definition, Ref):
            continue
        # A reference made for this call only stands for the value it holds.
        made = arg
        if isinstance(arg, IRLocal) and ir_function is not None:
            defining = _find_defining_assignment(arg.name, ir_function.block)
            if defining is None:
                # Made inside a loop or branch: the only write to it in the function.
                writes = _writes_to(arg.name, ir_function.block)
                defining = writes[0] if len(writes) == 1 else None
            if isinstance(defining, IRAssign) and isinstance(defining.expr, IRRefNew):
                made = defining.expr
        guarded = (
            _null_guarded_ref_source(arg, ir_function.block)
            if isinstance(arg, IRLocal) and ir_function is not None
            else None
        )
        if guarded is not None and isinstance(params[i], Ref):
            rendered[i] = _expression_to_haxe(guarded, code, ir_function)
        elif isinstance(made, IRRefNew) and isinstance(params[i], Ref):
            rendered[i] = _expression_to_haxe(made.target, code, ir_function)
        elif not isinstance(params[i], Ref):
            rendered[i] = f"{rendered[i]}.get()"
    # A Ref can be a required parameter. For a resolved function, require
    # evidence from the callee before treating a null reference as omitted.
    through_dynamic = expr.dynamic_callee or (isinstance(expr.target, IRField) and expr.target.dynamic)
    callee_defaults = None
    if isinstance(expr.target, IRConst) and isinstance(expr.target.value, Function):
        callee_defaults = {
            reg: found[1] for reg, found in overriding_default_arg_regs(code, expr.target.value).items()
        }
        callee_defaults.update(default_arg_regs(code, expr.target.value))

    def omitted_ref(i: int) -> bool:
        return (
            not through_dynamic
            and i not in typed_nulls
            and isinstance(params[i], Ref)
            and _is_null_const(call_args[i])
            and (callee_defaults is None or offset + i in callee_defaults)
        )

    while rendered and omitted_ref(len(rendered) - 1):
        rendered.pop()

    # An omitted optional basic argument that later arguments follow: the callee's own default stands in
    # for it, since `null` is not accepted for a basic type.
    if callee_defaults:
        for k in range(len(rendered)):
            if omitted_ref(k) and optional_basic_name(code, params[k]):
                entry = callee_defaults[offset + k]
                rendered[k] = _expression_to_haxe(default_arg_value(code, entry), code, ir_function)

    # An omitted optional argument before required ones is left out too, which Haxe resolves
    # by type; `null` is not accepted for a basic type. Only when no later argument could be
    # taken for it, i.e. none has the same type.
    def _basic(param: object) -> str:
        return optional_basic_name(code, param)

    # A bare null would fill the optional Bool. Type the first following
    # null so Haxe skips the Bool. Only handle a single omitted Ref with
    # one or two trailing nullable numbers and a resolved direct target.
    if (
        callee_defaults
        and expr.call_type == IRCall.CallType.FUNC
        and not through_dynamic
        and len(rendered) == len(params) == len(call_args)
        and not getattr(expr, "omitted_trailing", 0)
    ):
        for k in range(max(0, len(params) - 3), len(params) - 1):
            arg = call_args[k]
            if (
                isinstance(params[k], Ref)
                and _basic(params[k]) == "Bool"
                and isinstance(arg, IRConst)
                and arg.const_type == IRConst.ConstType.BOOL
                and getattr(arg, "from_omitted_ref", False)
                and not any(index >= k for index in typed_nulls)
                and not any(isinstance(p, Ref) for p in params[:k])
                and all(
                    isinstance(params[j], Null)
                    and _basic(params[j]) in ("I32", "F64")
                    and _is_null_const(call_args[j])
                    for j in range(k + 1, len(params))
                )
                and offset + k in callee_defaults
            ):
                name = "Int" if _basic(params[k + 1]) == "I32" else "Float"
                typed = f"(null : Null<{name}>)"
                return _with_comment(rendered[:k] + [typed] + rendered[k + 2 :], pos_comment)

    kept = []
    for i, text in enumerate(rendered):
        if (
            omitted_ref(i)
            # A later bare `null` could be taken for this parameter, leaving the one it was for unfilled.
            and not any(
                isinstance(later := call_args[j], IRConst) and later.const_type == IRConst.ConstType.NULL
                for j in range(i + 1, len(rendered))
            )
            and all(
                _basic(params[i]) != nullable_basic_name(code, call_args[j].get_type())
                for j in range(i + 1, len(rendered))
            )
            and all(_basic(params[i]) != _basic(params[j]) for j in range(i + 1, len(rendered)))
        ):
            continue
        kept.append(text)
    return _with_comment(kept, pos_comment)


def _store_chain(expr: "IRStoreExpr", code: Bytecode, ir_function: Optional[IRFunction]) -> str:
    """`a = b = value` for a chain of assignment expressions, without the outer parentheses."""
    value = expr.value
    value_str = (
        _store_chain(value, code, ir_function)
        if isinstance(value, IRStoreExpr)
        else _expression_to_haxe(value, code, ir_function)
    )
    return f"{_expression_to_haxe(expr.target, code, ir_function)} = {value_str}"


def _receiver_text(expr: IRExpression, code: Bytecode, ir_function: Optional[IRFunction]) -> str:
    """Render an array or field receiver. A Dynamic value the compiler typed by a cast to a class
    keeps that type named: without it a read of its field or element is typed through Dynamic."""
    text = _expression_to_haxe(expr, code, ir_function)
    if (
        isinstance(expr, IRCast)
        and not expr.untyped
        and expr.expr.get_type().kind.value == Type.Kind.DYN.value
        and isinstance(expr.get_type().definition, Obj)
        and not strip(text).startswith(("cast ", "(cast "))
    ):
        return f"({text} : {typeargs.refine_map(disasm._haxe_annotation(code, expr.get_type()), expr.map_value)})"
    return f"({text})" if _needs_receiver_parens(text) else text


def _resolve_array_access(
    expr: "IRArrayAccess", code: Bytecode, ir_function: Optional[IRFunction]
) -> Tuple[str, str, Optional[str]]:
    """Return (array_str, index_str, method_kind) for rendering an IRArrayAccess.

    method_kind is None when ordinary `array[index]` bracket syntax is valid
    (a typed-array wrapper's own `@:arrayAccess`, or hl.Bytes's only actual
    bracket overload, the 1-byte `getUI8`/`setUI8`). Otherwise it's the
    hl.Bytes accessor suffix ("UI16", "I32", "F32", "F64") the caller must
    render as an explicit `.getX(...)`/`.setX(..., ...)` call instead, since
    hl.Bytes has no `@:arrayAccess` overload for those widths.
    """
    if isinstance(expr.array, IRLocal):
        arr_str = expr.array.name
    else:
        arr_str = _receiver_text(expr.array, code, ir_function)
    idx_str = _expression_to_haxe(expr.index, code, ir_function)
    # ArrayObj/ArrayDyn stores element data in a `.array` backing field, exposed
    # via a plain `Field .array` read (unlike `.bytes`, no index shift). Strip
    # it so `wrapper.array[i] = v` renders as the public `wrapper[i] = v`.
    if isinstance(expr.array, IRField) and expr.array.field_name == "array":
        try:
            wrapper_type = disasm.type_name(code, expr.array.target.get_type())
        except IndexError:
            # Corrupt bytecode: the receiver's type/name table index is out of
            # range — treat it as an ordinary access, not an ArrayObj wrapper.
            wrapper_type = None
        if wrapper_type in ("hl.types.ArrayObj", "hl.types.ArrayDyn"):
            return _expression_to_haxe(expr.array.target, code, ir_function), idx_str, None
    # HashLink stores array data in a `.bytes` field and indexes by element
    # size. `this.bytes` inside an ArrayBytes impl indexes the BytesAccess<T>
    # backing buffer directly, so keep `.bytes[idx]`. A user-facing array local
    # only exposes its own bracket operator, so strip `.bytes` → `arr[idx]`.
    if (
        isinstance(expr.array, IRField)
        and expr.array.field_name == "bytes"
        and isinstance(expr.index, IRArithmetic)
        and expr.index.op.value == "<<"
        and isinstance(expr.index.right, IRConst)
    ):
        target = expr.array.target
        keep_bytes = (isinstance(target, IRLocal) and target.name == "this") or (
            disasm.type_name(code, target.get_type()) == "String"
        )
        if keep_bytes:
            arr_str = _expression_to_haxe(expr.array, code, ir_function)
            kind = getattr(expr, "bytes_access_kind", None)
            if kind and kind != "UI8" and disasm.type_name(code, target.get_type()) == "String":
                # hl.Bytes indexes by byte; only its own accessor reads a wider element.
                return arr_str, _expression_to_haxe(expr.index, code, ir_function), kind
        else:
            arr_str = _expression_to_haxe(target, code, ir_function)
        idx_str = _expression_to_haxe(expr.index.left, code, ir_function)
        return arr_str, idx_str, None
    # Raw hl.Bytes temporaries that feed ArrayBase.alloc* are upgraded to
    # hl.BytesAccess<T>; render `bytes[idx << n]` as `bytes[idx]`.
    if (
        isinstance(expr.array, IRLocal)
        and disasm._haxe_annotation(code, expr.array.get_type()).startswith("hl.BytesAccess")
        and isinstance(expr.index, IRArithmetic)
        and expr.index.op.value == "<<"
        and isinstance(expr.index.right, IRConst)
    ):
        return (
            expr.array.name,
            _expression_to_haxe(expr.index.left, code, ir_function),
            None,
        )
    kind = getattr(expr, "bytes_access_kind", None)
    if kind and kind != "UI8":
        return arr_str, idx_str, kind
    return arr_str, idx_str, None


def _expression_for_type(
    expr: IRExpression, typ: Type, code: Bytecode, ir_function: Optional[IRFunction]
) -> str:
    value = _expression_to_haxe(expr, code, ir_function)
    if typ.kind.value == Type.Kind.BYTES.value and disasm.type_name(code, expr.get_type()) == "String":
        return f"(@:privateAccess ({value}).bytes)"
    return value


def _expression_to_haxe(
    expr: Optional[IRStatement],
    code: Bytecode,
    ir_function: Optional[IRFunction] = None,
) -> str:
    text = _render_expression(expr, code, ir_function)
    if marking() and isinstance(expr, IRExpression):
        return annotate_type(expr, annotate_expression(expr, text, code, ir_function), code)
    return text


def _retype_capture_aliases(body: str, captured: List[str], ir_function: Optional[IRFunction]) -> str:
    """A local a lambda body copies out of its capture context is declared erased (`Array<Dynamic>`)
    in the helper; the variable it was captured from has the real type, and a store through the
    erased view takes a different (checked) path than the typed array the source wrote to."""
    declared = getattr(ir_function, "_local_types", {})

    def retype(m: "re.Match[str]") -> str:
        index = int(m.group(3))
        outer = declared.get(strip(captured[index])) if index < len(captured) else None
        if outer and outer.startswith("Array<") and outer != "Array<Dynamic>":
            return f"{m.group(1)}: {outer} = {m.group(2)}"
        return m.group(0)

    return re.sub(
        rf"(\bvar \w+): Array<Dynamic> = ((?:{OPEN}.)?{_CTX_MARK}(\d+){_CTX_MARK}(?:{CLOSE})?)(?=;)",
        retype,
        body,
    )


def _capture_receiver_type(expr: IRBoundClosure, code: Bytecode) -> Optional[str]:
    """Recover the static receiver type from the actual environment slot."""
    signature = expr.fun.type.resolve(code).definition
    if not isinstance(signature, Fun) or not signature.args or not expr.captures:
        return None
    env = signature.args[0].resolve(code).definition
    if not isinstance(env, Enum) or len(env.constructs) != 1 or len(env.constructs[0].params) != 2:
        return None
    slot = env.constructs[0].params[0].resolve(code).definition
    current = expr.captures[0].get_type().definition
    seen: Set[int] = set()
    while isinstance(current, Obj) and id(current) not in seen:
        if current is slot:
            name = current.name.resolve(code)
            return name if re.fullmatch(r"[a-zA-Z_]\w*(?:\.\w+)*", name) else None
        seen.add(id(current))
        if current.super.value < 0:
            break
        current = current.super.resolve(code).definition
    return None


def _reverse_numeric_reads(left: IRExpression, right: IRExpression) -> bool:
    """HL tests b < a for a > b. Only swap when source positions prove order."""

    def span(expr: IRExpression) -> Optional[Tuple[int, int]]:
        if not (
            isinstance(expr, IRArithmetic)
            and expr.op == IRArithmetic.ArithmeticType.MUL
            and expr.get_type().kind.value == Type.Kind.F64.value
            and expr.src_op_idxs
        ):
            return None
        sites = set(expr.src_op_idxs)
        pending: List[IRStatement] = [expr]
        while pending:
            node = pending.pop()
            if isinstance(node, (IRLocal, IRConst)):
                continue
            if not isinstance(node, (IRArithmetic, IRCast, IRField)) or not node.src_op_idxs:
                return None
            sites.update(node.src_op_idxs)
            pending.extend(node.get_children())
        return min(sites), max(sites)

    if isinstance(left, IRField) and isinstance(right, IRField):
        if all(
            isinstance(e.target, IRLocal)
            and not e.dynamic
            and e.src_op_idxs
            and e.get_type().kind.value == Type.Kind.I32.value
            for e in (left, right)
        ):
            return max(right.src_op_idxs) < min(left.src_op_idxs)
        return False
    a, b = span(left), span(right)
    return a is not None and b is not None and b[1] < a[0]


def _render_expression(
    expr: Optional[IRStatement],
    code: Bytecode,
    ir_function: Optional[IRFunction] = None,
) -> str:
    assert expr is not None, "Found empty statement!"

    if isinstance(expr, IRLocal):
        if ir_function is not None:
            subs = getattr(ir_function, "_render_subs", None)
            if subs and expr in subs:
                # Render substitutions contain only bare local/constant atoms.
                return str(subs[expr][0])
        return expr.name

    elif isinstance(expr, IRConst):
        if isinstance(expr.value, Function):  # crashlink.core.Function
            func = expr.value
            # For function constants, use their partial name or findex
            name: Optional[str] = code.partial_func_name(func)
            if not name or name == "<none>":
                name = None
            is_std = _is_std_function(func, code)
            if name and "." in name and not is_std:
                return name
            if is_std and name and "." not in name:
                # A std static used as a value (`var rd = Std.random`) is named through its class.
                full = code.full_func_name(func) or ""
                std_name = _std_call_name(func, code)
                if std_name and re.search(r"(^|\.)\$[^.]+\.[^.]+$", full):
                    return std_name
            # Static wrappers often drop the class from the partial name; use
            # the full name so method/closure references are qualified.
            if not is_std:
                parts = _func_name_parts(func, code)
                if parts:
                    class_name, method_name = parts
                    fun_type = func.type.resolve(code).definition
                    if isinstance(fun_type, Fun) and fun_type.args:
                        first_arg_type = fun_type.args[0].resolve(code)
                        first_arg_type_name = destaticify(disasm.type_name(code, first_arg_type))
                        is_static_member = (
                            (code.full_func_name(func) or "")
                            .rsplit(".", 1)[0]
                            .rsplit(".", 1)[-1]
                            .startswith("$")
                        )
                        if (
                            first_arg_type_name == class_name
                            and ir_function is not None
                            and not is_static_member
                        ):
                            receiver = _find_receiver_local(class_name, ir_function, code)
                            if receiver:
                                return f"{receiver}.{method_name}"
                    return f"{class_name}.{method_name}"
            if name and is_std and "." not in name:
                # A std static used as a value (`Reflect.compareMethods(String.fromCharCode, ..)`).
                std_name = _std_call_name(func, code)
                if std_name and "." in std_name:
                    return std_name
            if name:
                return name
            inline = _inline_anonymous(func, code, ir_function)
            if inline is not None:
                return inline
            return f"__anon_{func.findex.value}"
        elif isinstance(expr.value, str):
            # Control characters are escaped (not just `"`) so an embedded
            # raw newline can't split the literal across physical lines -
            # otherwise a `/`-heavy remainder (e.g. base64) on the next line
            # reads as a real `//` comment instead of string data.
            return '"' + disasm._escape_str(expr.value, '"') + '"'
        elif isinstance(expr.value, bool):
            return "true" if expr.value else "false"
        elif expr.value is None:  # For IRConst.ConstType.NULL
            return "null"
        elif isinstance(expr.value, Type):
            if isinstance(expr.original_index, gIndex):
                # A global holding a class/enum's runtime type object — the base
                # of `Std.isOfType(x, C)`, `Type.resolveClass`, static-field
                # access (`C.field` lowers to GetGlobal C + Field), etc. Recover
                # the source-level name (`C`) instead of the opaque
                # `untyped $globalN()` fallback whenever the global's type is a
                # named class or enum.
                basic = _basic_type_globals(code).get(expr.original_index.value)
                if basic is not None:
                    return basic
                defn = expr.value.definition
                if isinstance(defn, Obj) and defn.name.resolve(code) == "hl.BaseType":
                    # The runtime type object of a primitive: Std.isOfType(x, Int), catch (e:Bool)...
                    basic = basic_type_of_global(code, expr.original_index.value)
                    basic_name = _BASIC_TYPE_NAMES.get(basic.kind.value) if basic is not None else None
                    if basic_name is not None:
                        return basic_name
                if isinstance(defn, (Obj, Enum)):
                    abstract = abstracts.abstract_of(code, defn) if isinstance(defn, Obj) else None
                    if abstract is not None:
                        return _abstract_ref(abstract, code, ir_function)
                    try:
                        resolved = defn.name.resolve(code)
                    except IndexError:
                        # Corrupt bytecode: the class/enum name's string index is
                        # out of range — keep the `$global` fallback below.
                        resolved = None
                    if resolved:
                        return destaticify(resolved)
                # Otherwise a genuine raw HL global with no source-level name.
                # Mirrors Haxe's `untyped $name(...)` idiom (zero-arg call to
                # read — see e.g. `get_allTypes()` in hl/_std/Type.hx).
                return f"untyped ${global_name(expr)}()"
            # Types as runtime values are used internally by the HashLink stdlib.
            # There is no direct Haxe equivalent, so emit null as a placeholder.
            return "null"
        elif isinstance(expr.value, Native):
            return _std_native_value(expr.value, code) or f"Native.{_native_binding_name(expr.value, code)}"
        elif expr.const_type == IRConst.ConstType.INT:
            val = expr.value.value if hasattr(expr.value, "value") else expr.value
            val = int(val)
            if val >= 0x80000000:
                val = val - 0x100000000
            return str(val)
        return str(expr.value)

    elif isinstance(expr, IRArithmetic):
        symbol = expr.op.symbol
        left = _expr_to_haxe_with_precedence(expr.left, code, ir_function, symbol)
        right = _expr_to_haxe_with_precedence(expr.right, code, ir_function, symbol, is_right=True)
        arithmetic = IRArithmetic.ArithmeticType
        if expr.get_type().kind.value == Type.Kind.I64.value:
            if expr.op in (arithmetic.SDIV, arithmetic.SMOD):
                return f"({left} : hl.I64) {symbol} ({right} : hl.I64)"
            if expr.op in (arithmetic.UDIV, arithmetic.UMOD):
                # Haxe has no UInt64. For a positive divisor, dividing half
                # the unsigned dividend gives a signed-safe quotient estimate
                # that needs at most one correction. A high-bit divisor fits
                # at most once. Flipping the sign bit gives unsigned ordering.
                result = "q" if expr.op == arithmetic.UDIV else "r"
                return (
                    "(function(a:hl.I64, b:hl.I64):hl.I64 { "
                    "var q:hl.I64 = 0; var r:hl.I64 = 0; "
                    "var sign:hl.I64 = (1 : hl.I64) << 63; "
                    "if (b != (0 : hl.I64)) { "
                    "if (b < (0 : hl.I64)) { "
                    "q = (a ^ sign) >= (b ^ sign) ? (1 : hl.I64) : (0 : hl.I64); r = a - q * b; "
                    "} else { "
                    "q = ((a >>> 1) / b) << 1; r = a - q * b; "
                    "if ((r ^ sign) >= (b ^ sign)) { q++; r -= b; } "
                    "} } "
                    f"return {result}; }})( {left}, {right} )"
                )
        if expr.op == arithmetic.UDIV and _is_int_kind(expr.get_type()):
            # UInt division is floating-point in Haxe. Std.int() cannot convert
            # quotients >= 2^31 back to their original I32 bit pattern. Widen
            # each operand once, zero-extend its low 32 bits, divide as I64,
            # then explicitly narrow the quotient without a float conversion.
            left = f"((({left} : hl.I64) << 32) >>> 32)"
            right = f"((({right} : hl.I64) << 32) >>> 32)"
            return f"(({left} / {right}) : hl.I64).toInt()"
        if _is_int_kind(expr.get_type()) and expr.op in (
            arithmetic.SDIV,
            arithmetic.SMOD,
            arithmetic.UMOD,
        ):
            # HL stores UInt in I32 registers. Explicit operand types prevent
            # signedness from being lost (or leaking in from another use) —
            # except where the operand is already written as an Int-typed
            # local or literal, where the annotation says nothing.
            operand_type = "UInt" if expr.op == arithmetic.UMOD else "Int"

            def annotate(operand: IRExpression, rendered: str) -> str:
                if operand_type == "Int" and _is_int_kind(operand.get_type()):
                    if isinstance(operand, (IRConst, IRLocal)):
                        return rendered
                return f"({rendered} : {operand_type})"

            result = f"{annotate(expr.left, left)} {symbol} {annotate(expr.right, right)}"
            if expr.op == arithmetic.SDIV:
                # Haxe recognizes Std.int(integer / integer) as integer division.
                return f"Std.int({result})"
            return result
        if expr.get_type().kind.value == Type.Kind.I32.value and symbol in ("-", "*"):
            # Haxe types arithmetic on a Dynamic operand as Float; the bytecode read it as an Int.
            left, right = (
                f"({text} : Int)"
                if _is_dynamic_int_read(operand)
                or (
                    isinstance(operand, IRField)
                    and operand.get_type().kind.value == Type.Kind.I32.value
                    and _reads_through_dynamic(operand, ir_function)
                )
                else text
                for operand, text in ((expr.left, left), (expr.right, right))
            )
        if expr.get_type().kind.value == Type.Kind.I64.value:
            left, right = _type_i64_literals(expr.left, expr.right, left, right)
        return f"{left} {symbol} {right}"

    elif isinstance(expr, IRNeg):
        inner = _expression_to_haxe(expr.expr, code, ir_function)
        if (
            isinstance(expr.expr, IRArithmetic)
            or strip(inner).startswith("-")
            or re.match(r"\s*cast\s", strip(inner))
        ):
            inner = f"({inner})"  # `--1` would lex as a decrement
        return f"-{inner}"

    elif isinstance(expr, IRNot):
        inner = _expression_to_haxe(expr.expr, code, ir_function)
        if isinstance(expr.expr, (IRArithmetic, IRBoolExpr)) or _has_top_level_logic(inner, comparisons=True):
            inner = f"({inner})"
        return f"!{inner}"

    elif isinstance(expr, IRTypeOf):
        inner = _expression_to_haxe(expr.expr, code, ir_function)
        return f"hl.Type.getDynamic({inner})"

    elif isinstance(expr, IRTypeKind):
        # `hl.Type.kind` is `hl.TypeKind`, an enum abstract over Int that doesn't
        # implicitly unify with Int (our dst register's real, lifted type) — an
        # explicit untyped cast is needed so e.g. `var x: Int = ...` type-checks.
        inner = _expression_to_haxe(expr.expr, code, ir_function)
        return f"cast {inner}.kind"

    elif isinstance(expr, IRBoolExpr):
        op_map = {
            IRBoolExpr.CompareType.EQ: "==",
            IRBoolExpr.CompareType.NEQ: "!=",
            IRBoolExpr.CompareType.LT: "<",
            IRBoolExpr.CompareType.LTE: "<=",
            IRBoolExpr.CompareType.GT: ">",
            IRBoolExpr.CompareType.GTE: ">=",
        }
        swap_map = {  # operand-swap equivalents: a op b == b swap_op a
            IRBoolExpr.CompareType.EQ: IRBoolExpr.CompareType.EQ,
            IRBoolExpr.CompareType.NEQ: IRBoolExpr.CompareType.NEQ,
            IRBoolExpr.CompareType.LT: IRBoolExpr.CompareType.GT,
            IRBoolExpr.CompareType.LTE: IRBoolExpr.CompareType.GTE,
            IRBoolExpr.CompareType.GT: IRBoolExpr.CompareType.LT,
            IRBoolExpr.CompareType.GTE: IRBoolExpr.CompareType.LTE,
        }
        negated_ops = {
            IRBoolExpr.CompareType.NOT_LT: "<",
            IRBoolExpr.CompareType.NOT_LTE: "<=",
            IRBoolExpr.CompareType.NOT_GT: ">",
            IRBoolExpr.CompareType.NOT_GTE: ">=",
        }
        if expr.op in negated_ops:
            symbol = negated_ops[expr.op]
            left = _expr_to_haxe_with_precedence(expr.left, code, ir_function, symbol)
            right = _expr_to_haxe_with_precedence(expr.right, code, ir_function, symbol, is_right=True)
            return f"!({left} {symbol} {right})"
        if expr.op in (IRBoolExpr.CompareType.ULT, IRBoolExpr.CompareType.UGTE):
            symbol = "<" if expr.op == IRBoolExpr.CompareType.ULT else ">="
            left = _expression_to_haxe(expr.left, code, ir_function)
            right = _expression_to_haxe(expr.right, code, ir_function)
            if expr.left is not None and expr.left.get_type().kind.value == Type.Kind.I64.value:
                sign = "((1 : hl.I64) << 63)"
                return f"(({left} : hl.I64) ^ {sign}) {symbol} (({right} : hl.I64) ^ {sign})"
            return f"({left} : UInt) {symbol} ({right} : UInt)"
        if expr.op == IRBoolExpr.CompareType.NULL:
            return _null_test(expr.left, code, ir_function, "==")
        elif expr.op == IRBoolExpr.CompareType.NOT_NULL:
            return _null_test(expr.left, code, ir_function, "!=")
        elif expr.op == IRBoolExpr.CompareType.ISTRUE:
            return _expression_to_haxe(expr.left, code, ir_function)
        elif expr.op == IRBoolExpr.CompareType.ISFALSE:
            inner = _expression_to_haxe(expr.left, code, ir_function)
            if isinstance(expr.left, (IRArithmetic, IRBoolExpr)) or _has_top_level_logic(
                inner, comparisons=True
            ):
                inner = f"({inner})"
            return f"!{inner}"
        elif expr.op == IRBoolExpr.CompareType.NOT:
            return f"!({_expression_to_haxe(expr.left, code, ir_function)})"
        elif expr.op == IRBoolExpr.CompareType.TRUE:
            return "true"
        elif expr.op == IRBoolExpr.CompareType.FALSE:
            return "false"
        elif expr.op in (IRBoolExpr.CompareType.OR, IRBoolExpr.CompareType.AND):
            sym = "||" if expr.op == IRBoolExpr.CompareType.OR else "&&"
            matched = _enum_match_prefix(expr, code, ir_function) if sym == "&&" else None
            if matched is not None:
                return matched
            left = _expr_to_haxe_with_precedence(expr.left, code, ir_function, sym)
            right = _expr_to_haxe_with_precedence(expr.right, code, ir_function, sym)
            return f"{left} {sym} {right}"
        elif expr.left and expr.right and expr.op in op_map:
            # Normalize: constants on the right side for natural-reading output.
            actual_op: IRBoolExpr.CompareType = expr.op
            left_expr, right_expr = expr.left, expr.right
            if (
                isinstance(left_expr, IRConst)
                and not isinstance(right_expr, IRConst)
                and actual_op in swap_map
            ):
                left_expr, right_expr = right_expr, left_expr
                actual_op = swap_map[actual_op]
            if actual_op == IRBoolExpr.CompareType.LT and _reverse_numeric_reads(left_expr, right_expr):
                left_expr, right_expr = right_expr, left_expr
                actual_op = IRBoolExpr.CompareType.GT
            constant = _constant_null_compare(left_expr, right_expr, actual_op)
            if constant is not None:
                return constant
            typekind_render = _render_typekind_comparison(left_expr, right_expr, code, ir_function)
            if typekind_render is not None:
                left, right = typekind_render
            else:
                # Comparison operands of an equality/relational op need parens:
                # `a < b == c < d` would otherwise parse as `((a<b)==c)<d`.
                left = _spell_dynamic_cast(
                    left_expr, _paren_comparison_operand(left_expr, code, ir_function), code
                )
                right = _spell_dynamic_cast(
                    right_expr, _paren_comparison_operand(right_expr, code, ir_function), code
                )
                left, right = _type_i64_literals(left_expr, right_expr, left, right)
                left, right = _float_beside_ternary(left_expr, right_expr, left, right)
                if (
                    isinstance(left_expr, IRLocal)
                    and left_expr.get_type().kind.value == Type.Kind.I32.value
                    and isinstance(right_expr, IRField)
                    and re.fullmatch(r"\$?Xml", disasm.type_name(code, right_expr.target.get_type()))
                ):
                    right = f"(cast {right} : Int)"  # `Xml.Element` is an XmlType, which is no Int
            if (
                actual_op in (IRBoolExpr.CompareType.EQ, IRBoolExpr.CompareType.NEQ)
                and isinstance(right_expr, IRConst)
                and right_expr.const_type == IRConst.ConstType.NULL
                and isinstance(left_expr, IRCast)
                and left_expr.get_type().kind.value == Type.Kind.NULL.value
                and left_expr.expr.get_type().kind.value
                in (Type.Kind.I32.value, Type.Kind.F64.value, Type.Kind.BOOL.value)
            ):
                # A primitive compared with null goes through `Null<T>`; bare `i == null`
                # is an error on static targets.
                left = f"({left} : {disasm._haxe_annotation(code, left_expr.get_type())})"
            return f"{left} {op_map[actual_op]} {right}"
        elif expr.left:
            raise NotImplementedError(f"Unhandled unary IRBoolExpr op: {expr.op} on {expr.left}")
        else:
            raise NotImplementedError(f"Unhandled IRBoolExpr: {expr}")

    elif isinstance(expr, IRTernary):
        # `cond ? a : b`. Parenthesize the condition when it's a compound
        # boolean so it reads correctly against the `?`.
        cond = _expression_to_haxe(expr.condition, code, ir_function)
        then = _expression_to_haxe(expr.then_expr, code, ir_function)
        otherwise = _expression_to_haxe(expr.else_expr, code, ir_function)
        return f"({cond} ? {then} : {otherwise})"

    elif isinstance(expr, IRNullCoalesce):
        # `value ?? default`. The null test is the guard of the unboxing, so an unboxing cast on the
        # left (which would turn a null into zero before the test) is not part of the source.
        operand = expr.value
        while isinstance(operand, IRCast) and operand.get_type().kind.value in (
            Type.Kind.I32.value,
            Type.Kind.F64.value,
            Type.Kind.BOOL.value,
        ):
            operand = operand.expr
        value = _expression_to_haxe(operand, code, ir_function)
        default = _expression_to_haxe(expr.default, code, ir_function)
        if strip(value) == "null":
            # `null` is never a basic value, so the default is the whole expression.
            return default
        if HAXE_VERSION >= (4, 3):
            return f"({value} ?? {default})"
        # `??` needs Haxe 4.3; a conditional reads the same on every 4.x. A value that is more than a
        # variable or a field path is evaluated once, as the argument of a lambda.
        if re.fullmatch(r"[\w.]+", strip(value)):
            return f"({value} != null ? {value} : {default})"
        return f"((coalesced) -> coalesced != null ? coalesced : {default})({value})"

    elif isinstance(expr, IRField):
        # Render the field base without render-time substitutions: substituting
        # a different local here would change the object the field is read from.
        if isinstance(expr.target, IRLocal):
            target_str = expr.target.name
        else:
            target_str = _receiver_text(expr.target, code, ir_function)
        target_type = expr.target.get_type()
        type_name = disasm.type_name(code, target_type)
        if isinstance(expr.target, IRCast) and isinstance(target_type.definition, Virtual):
            # A class or Dynamic value viewed as an interface to read one of its fields: the value itself has no such field.
            # A class converted to one of its interfaces caches the conversion, which only naming the interface repeats.
            source_def = expr.target.expr.get_type().definition
            interface = (
                interfaces.conversion(code, source_def, target_type.definition)
                if isinstance(source_def, Obj)
                else None
            )
            annotation = (
                disasm.type_to_haxe(interface.name)
                if interface is not None
                else disasm._haxe_annotation(code, target_type)
            )
            target_str = f"(cast {target_str} : {typeargs.refine_map(annotation, expr.target.map_value)})"
        if isinstance(target_type.definition, Obj) and is_static_name(type_name):
            if expr.dynamic:
                # `var d:Dynamic = Cls; d.field`: the class object read through Dynamic.
                class_name = _static_owner_path(code, target_type.definition, type_name, ir_function)
                return f"({class_name} : Dynamic).{expr.field_name}"
            # A typed HL static-storage access must stay statically visible to
            # Haxe's DCE; a Dynamic alias can discard the referenced field.
            return _std_private_access(
                _static_member_path(code, target_type.definition, type_name, expr.field_name, ir_function),
                target_type.definition,
                expr.field_name,
                code,
                ir_function,
            )
        if (
            isinstance(target_type.definition, Virtual)
            and not any(f.name.resolve(code) == expr.field_name for f in target_type.definition.fields)
            and not target_str.startswith("(")
        ):
            # A field the structure type does not declare (one the program adds to its rows by name) is
            # reached through Dynamic.
            return f"({target_str} : Dynamic).{expr.field_name}"
        if expr.dynamic and (
            isinstance(target_type.definition, Obj) or disasm.type_name(code, expr.get_type()) == "Dyn"
        ):
            # The compiler read a field through Dynamic. A null or structural receiver would
            # otherwise type the access statically, so keep the Dynamic cast. A read the compiler
            # typed itself (a method closure of a structure) is not one the cast belongs to.
            return f"({target_str} : Dynamic).{expr.field_name}"
        element_of = (
            expr.target.array
            if isinstance(expr.target, IRArrayAccess)
            else expr.target.target.target
            if isinstance(expr.target, IRCall)
            and isinstance(expr.target.target, IRField)
            and expr.target.target.field_name in ("getDyn", "get")
            else None
        )
        if (
            isinstance(element_of, IRLocal)
            and element_of.name in getattr(ir_function, "_generic_array_params", ())
            and not target_str.startswith("(")
        ) or (
            target_type.kind.value == Type.Kind.DYN.value
            and (isinstance(expr.target, IRArrayAccess) or re.fullmatch(r"[\w.]+\[[^\[\]]+\]", target_str))
            and not target_str.startswith("(")
        ):
            # An element of an array of a type variable is read as Dynamic: Haxe knows no field on `T`.
            return f"({target_str} : Dynamic).{expr.field_name}"
        if type_name == "String" and expr.field_name == "bytes":
            return f"(@:privateAccess {target_str}.bytes)"
        # Public Array<T> hides the fields of its concrete HL representation.
        # Retained reads still need to evaluate that field (including a possible
        # null fault), not become invalid `array.bytes` source or disappear.
        backing_type = None
        if type_name.startswith("hl.types.ArrayBytes_") and expr.field_name in ("bytes", "size"):
            backing_type = disasm.type_to_haxe(type_name).replace("Array<", "hl.types.ArrayBytes<", 1)
        elif type_name == "hl.types.ArrayObj" and expr.field_name == "array":
            backing_type = "hl.types.ArrayObj<Dynamic>"
        elif type_name == "hl.types.ArrayDyn" and expr.field_name in ("array", "allowReinterpret"):
            backing_type = "hl.types.ArrayDyn"
        if backing_type is not None:
            return f"(@:privateAccess (cast {target_str} : {backing_type}).{expr.field_name})"
        # Static field access on a class type constant: Type.field -> Class.field
        if isinstance(expr.target, IRConst) and isinstance(expr.target.value, Type):
            defn = expr.target.value.definition
            if isinstance(defn, Obj):
                return _std_private_access(
                    _static_member_path(code, defn, defn.name.resolve(code), expr.field_name, ir_function),
                    defn,
                    expr.field_name,
                    code,
                    ir_function,
                )
        # Enum constructor parameters are not real Haxe fields. Cast to Dynamic.
        if isinstance(target_type.definition, Enum) and expr.field_name.startswith("param"):
            return f"({target_str} : Dynamic).{expr.field_name}"
        # A std class's private field (an inlined `BytesBuffer.addByte` reads `pos`).
        if isinstance(target_type.definition, Obj):
            return _std_private_access(
                f"{target_str}.{expr.field_name}", target_type.definition, expr.field_name, code, ir_function
            )
        if strip(target_str) == "{}":
            return f"({{}} : Dynamic).{expr.field_name}"  # a bare `{}.x` isn't an expression
        return f"{target_str}.{expr.field_name}"

    elif isinstance(expr, IRBoundClosure):
        # InstanceClosure captures the current environment value, not the
        # mutable local holding it. Bind it now so later local assignments do
        # not retarget the closure, while mutations of that environment remain
        # visible to every closure sharing it.
        if expr.captures is not None:
            ctx_entry = getattr(ir_function, "_ctx_closure_bodies", {}).get(expr.fun.findex.value)
            if ctx_entry is not None:
                getattr(ir_function, "_inlined_closures", set()).add(expr.fun.findex.value)
                captured = [_expression_to_haxe(c, code, ir_function) for c in expr.captures]
                params, body = ctx_entry
                alias = getattr(ir_function, "_receiver_alias", None)
                if (
                    alias
                    and len(captured) == 2
                    and strip(captured[0]) == "this"
                    and f"{_CTX_MARK}0{_CTX_MARK}" in body
                    and alias not in body
                    and not any(alias in p for p in params)
                ):
                    receiver = _capture_receiver_type(expr, code)
                    if receiver and getattr(ir_function, "_receiver_used", None) in (None, receiver):
                        captured[0] = alias
                        setattr(ir_function, "_receiver_used", receiver)
                body = _unshadow_captures(body, captured)
                body = _retype_capture_aliases(body, captured, ir_function)
                body = re.sub(
                    rf"(?:{OPEN}.)?{_CTX_MARK}(\d+){_CTX_MARK}(?:{CLOSE})?",
                    lambda m: captured[int(m.group(1))],
                    body,
                )
                return _lambda_text(params[1:], body, expr.fun.type.resolve(code).definition, code)
        # The function is the head of a `.bind`, so it takes the environment as its first parameter and
        # has to stay a typed helper rather than become a lambda.
        previous = getattr(ir_function, "_bind_head", False)
        setattr(ir_function, "_bind_head", True)
        try:
            fun_str = _expression_to_haxe(expr.fun_const, code, ir_function)
        finally:
            setattr(ir_function, "_bind_head", previous)
        obj_str = _expression_to_haxe(expr.obj, code, ir_function)
        fun_type = expr.fun.type.resolve(code).definition
        extra_args = fun_type.args[1:] if isinstance(fun_type, Fun) else []
        adapted = _closure_adapter(expr, obj_str, code, ir_function)
        if adapted is not None:
            return adapted
        # A lambda reads its captured local when it runs; the closure bound the value when it was
        # made, so a later write to the local needs the `bind` form (a lambda would box the variable).
        stale = _written_after(expr, ir_function)
        if not stale and getattr(expr, "prefer_function_form", False):
            # An arrow would infer its types from the adapted signature and lose the Dynamic
            # typing the adapter bridge needs; the `function` form keeps the declared types.
            forced = _inline_block_closure(expr, obj_str, len(extra_args), code, ir_function)
            if forced is not None:
                return forced
        inline = None if stale else _inline_closure(expr, obj_str, len(extra_args), code, ir_function)
        if inline is not None:
            return inline
        block = None if stale else _inline_block_closure(expr, obj_str, len(extra_args), code, ir_function)
        if block is not None:
            return block
        context_bind = _context_bind(expr, code, ir_function)
        if context_bind is not None:
            return context_bind
        forwarded = _forwarded_bind(expr, obj_str, code, ir_function)
        if forwarded is not None:
            # `Type.method.bind(a, _)`: the compiler wraps the function in a helper that only calls it.
            return forwarded
        bind_args = ", ".join([obj_str] + ["_"] * len(extra_args))
        return f"({fun_str}).bind({bind_args})"

    elif isinstance(expr, IRArrayAccess):
        arr_str, idx_str, method_kind = _resolve_array_access(expr, code, ir_function)
        if method_kind is not None:
            return f"{arr_str}.get{method_kind}({idx_str})"
        if idx_str == "0" and strip(arr_str) in getattr(ir_function, "_unboxed_captures", ()):
            return arr_str  # the variable itself: its capture box is not part of the source
        if isinstance(expr.index, IRArithmetic) and _arithmetic_on_dynamic(expr.index, ir_function):
            idx_str = f"Std.int({idx_str})"  # arithmetic on Dynamic fields is a Float to Haxe
        return f"{arr_str}[{idx_str}]"

    elif isinstance(expr, IRClassCast):
        return f"cast({_expression_to_haxe(expr.value, code, ir_function)}, {_expression_to_haxe(expr.class_ref, code, ir_function)})"

    elif isinstance(expr, IRDowncast):
        class_text = _expression_to_haxe(expr.class_ref, code, ir_function)
        if strip(class_text) == "hl.types.ArrayBase":
            class_text = "Array"  # the class object `Array` reaches HashLink as its base class
        return f"Std.downcast({_expression_to_haxe(expr.value, code, ir_function)}, {class_text})"

    elif isinstance(expr, IRPostIncrement):
        target_text = _expression_to_haxe(expr.target, code, ir_function)
        step = "++" if expr.delta > 0 else "--"
        prefix, suffix = (step, "") if isinstance(expr, IRPreIncrement) else ("", step)
        unwrapped = _unwrap_span(target_text)
        access = "(@:privateAccess "
        if unwrapped.startswith(access) and unwrapped.endswith(")"):
            return f"{access}{prefix}{unwrapped[len(access) : -1]}{suffix})"
        return f"{prefix}{target_text}{suffix}"

    elif isinstance(expr, IRStoreExpr):
        return f"({_store_chain(expr, code, ir_function)})"

    elif isinstance(expr, IRArrayLiteral):
        if id(expr) in getattr(ir_function, "_unboxed_literals", ()):
            return _expression_to_haxe(expr.elements[0], code, ir_function)
        elements = ", ".join(_expression_to_haxe(e, code, ir_function) for e in expr.elements)
        literal = f"[{elements}]"
        ascription = _array_literal_ascription(expr, code)
        return f"({literal} : {ascription})" if ascription is not None else literal

    elif isinstance(expr, IRObjectLiteral):
        fields = ", ".join(
            f"{_literal_key(k)}: {_expression_to_haxe(v, code, ir_function)}" for k, v in expr.fields
        )
        return f"{{ {fields} }}" if fields else "{}"

    elif isinstance(expr, IRRef):
        # TODO: handle IRRef more cleanly
        inner = _expression_to_haxe(expr.target, code, ir_function)
        return inner

    elif isinstance(expr, IRPosInfos):
        return _expression_to_haxe(expr.original, code, ir_function)

    elif isinstance(expr, IRStringConvert):
        return f"Std.string({_expression_to_haxe(expr.value, code, ir_function)})"

    elif isinstance(expr, IRRefNew):
        # A reference takes the address of the VM local, not its current
        # render-time substitution (which may be a constant or computation).
        inner = (
            expr.target.name
            if isinstance(expr.target, IRLocal)
            else _expression_to_haxe(expr.target, code, ir_function)
        )
        return f"new hl.Ref({inner})"

    elif isinstance(expr, IRRefGet):
        ref_str = _expression_to_haxe(expr.ref, code, ir_function)
        return f"{ref_str}.get()"

    elif isinstance(expr, IREnumConstruct):
        # Qualified with the enum: a bare constructor only resolves where Haxe can infer
        # the enum from context, which a Dynamic or generic argument does not give it.
        # (A synthesized anonymous enum, see disasm.type_name, is qualified the same way,
        # so its construct isn't taken for whatever real global shares the name.)
        construct_name = expr.construct_name
        enum_def = expr.enum_type_idx.resolve(code).definition
        if isinstance(enum_def, Enum):
            construct_name = f"{destaticify(disasm._enum_name(code, enum_def))}.{construct_name}"
        if expr.args:
            params: List[Any] = []
            if isinstance(enum_def, Enum):
                params = next(
                    (
                        c.params
                        for c in enum_def.constructs
                        # A synthesized enum (a closure's context) has one nameless constructor.
                        if c.name.resolve(code) == expr.construct_name or len(enum_def.constructs) == 1
                    ),
                    [],
                )
            synthesized = isinstance(enum_def, Enum) and all(
                c.name.resolve(code) != expr.construct_name for c in enum_def.constructs
            )
            rendered_args = []
            for i, a in enumerate(expr.args):
                arg = _expression_to_haxe(a, code, ir_function)
                if (
                    i < len(params)
                    and not synthesized
                    and params[i].resolve(code).kind.value == Type.Kind.DYN.value
                    and a.get_type().kind.value != Type.Kind.DYN.value
                    and arg != "null"
                ):
                    # A generic constructor's parameter is erased to Dynamic; Haxe would infer the
                    # argument's own type (`Option<Int>`) for the value, which the erased `Option<Dynamic>`
                    # signatures it is passed to and returned from do not accept.
                    arg = f"({arg} : Dynamic)"
                elif (
                    i < len(params)
                    and params[i].resolve(code).kind.value == Type.Kind.FUN.value
                    and "Array<" in disasm._haxe_annotation(code, params[i].resolve(code))
                    and arg != "null"
                ):
                    # A function over arrays, stored in an enum whose own signature has them erased:
                    # the method's recovered `Array<T>` parameters do not unify with `Array<Dynamic>`.
                    arg = f"cast {arg}" if re.fullmatch(r"[\w.]+", strip(arg)) else f"cast ({arg})"
                else:
                    arg = _cast_erased_array(a, arg, ir_function, code, any_local=not synthesized)
                rendered_args.append(arg)
            return f"{construct_name}({', '.join(rendered_args)})"
        return construct_name

    elif isinstance(expr, IREnumIndex):
        inner = _expression_to_haxe(expr.value, code, ir_function)
        return f"Type.enumIndex({inner})"

    elif isinstance(expr, IREnumField):
        if expr.binding is not None:
            return expr.binding.name
        if (
            isinstance(expr.value, IRLocal)
            and expr.value.name in (getattr(ir_function, "_ctx_param", None) or ())
            and expr.field_name.startswith("param")
        ):
            return f"{_CTX_MARK}{int(expr.field_name.removeprefix('param'))}{_CTX_MARK}"
        inner = _expression_to_haxe(expr.value, code, ir_function)
        index = int(expr.field_name.removeprefix("param"))
        enum_def = expr.value.get_type().definition
        if isinstance(enum_def, Enum) and len(enum_def.constructs) == 1:
            # The only constructor needs no index test: the compiler read the parameter straight
            # from the value, which only a pattern match on it does in source.
            slots = ["_"] * len(enum_def.constructs[0].params)
            slots[index] = "__param"
            name = disasm.enum_construct_name(code, enum_def, 0)
            # Qualified: a bare constructor name can be shadowed by a type of the same name.
            name = f"{destaticify(disasm._enum_name(code, enum_def))}.{name}"
            return f"(switch ({inner}) {{ case {name}({', '.join(slots)}): __param; }})"
        raw = f"Type.enumParameters({inner})[{index}]"
        # The parameter list is Array<Dynamic>; give the read back the field's own type, or an
        # expression such as `a[0] + param[0]` is typed as Dynamic arithmetic (Float).
        annotation = disasm._haxe_annotation(code, expr.get_type())
        if annotation in ("Dynamic", "Array<Dynamic>", "Void") or "<" in annotation.split("Array<", 1)[0]:
            return raw
        return f"({raw} : {annotation})"

    elif isinstance(expr, IRInlineCall):
        args_str = ", ".join(_expression_to_haxe(a, code, ir_function) for a in expr.args)
        return f"{expr.owner}.{expr.name}({args_str})"
    elif isinstance(expr, IRCall):
        callee_str: str
        if (
            expr.target is not None
            and isinstance(expr.target, IRConst)
            and isinstance(expr.target.value, Function)
        ):
            func = expr.target.value
            partial = code.partial_func_name(func)
            # Rewrite String.__add__ to Haxe's + operator (or interpolation).
            if _is_std_function(func, code) and partial == "__add__" and len(expr.args) == 2:
                if code.full_func_name(func) == "$Std.__add__":
                    # Dynamic addition: the result stays Dynamic even with a String operand, so
                    # keep one side Dynamic or Haxe types `"4" + b` as String at its use.
                    left, right = expr.args
                    operands = []
                    for operand in (left, right):
                        text = _expression_to_haxe(operand, code, ir_function)
                        if operand.get_type().kind.value != Type.Kind.DYN.value:
                            # A String operand beside a Dynamic one is a String concatenation; only
                            # two Dynamic operands add through Std.__add__.
                            text = f"({text} : Dynamic)"
                        operands.append(text)
                    return f"({operands[0]} + {operands[1]})"
                rendered = _render_string_concat(expr, code, ir_function)
                if rendered is not None:
                    return rendered
            # `Reflect.makeVarArgs(f)` is an extern generic over the function's return type; the
            # compiler calls the private `_makeVarArgs` with `f` adapted to return Dynamic.
            if (
                _is_std_function(func, code)
                and code.full_func_name(func) == "$Reflect._makeVarArgs"
                and len(expr.args) == 1
            ):
                return f"Reflect.makeVarArgs({_expression_to_haxe(expr.args[0], code, ir_function)})"
            # `cast(v, C)` and `Std.isOfType(v, C)` on a class reach `hl.BaseType.check` with the
            # class object as receiver; source has no such call, `Std.isOfType` is the same test.
            if (
                _is_std_function(func, code)
                and code.full_func_name(func) == "hl.BaseType.check"
                and len(expr.args) == 2
            ):
                cls = _expression_to_haxe(expr.args[0], code, ir_function)
                is_name = "isOfType" if HAXE_VERSION >= (4, 2) else "is"
                return f"Std.{is_name}({_expression_to_haxe(expr.args[1], code, ir_function)}, {cls})"

        # An abstract's members are statics of its `_Impl_` class, which source can't
        # name: go back to the abstract's own syntax.
        if isinstance(expr.target, IRConst) and isinstance(expr.target.value, Function):
            abstract = abstracts.abstract_of_function(code, expr.target.value)
            if abstract is not None:
                return _render_abstract_call(expr, expr.target.value, abstract, code, ir_function)

        # HashLink emits array push/pop as static calls on the internal array
        # implementation classes. Render them as the instance methods Haxe expects.
        if (
            expr.target is not None
            and isinstance(expr.target, IRConst)
            and isinstance(expr.target.value, Function)
            and _is_std_function(expr.target.value, code)
            and expr.args
        ):
            partial = code.partial_func_name(expr.target.value)
            if partial in ("push", "pop"):
                instance = _try_instance_method_call(expr.target.value, expr.args[0], code, ir_function)
                if instance is not None:
                    rest = expr.args[1:] if partial == "push" else []
                    args_str = ", ".join(_expression_to_haxe(arg, code, ir_function) for arg in rest)
                    if partial == "push" and len(expr.args) == 2:
                        args_str = _cast_pushed(expr, args_str, ir_function, code)
                    return f"{instance}({args_str})"
            # ArrayDyn/ArrayObj length may be accessed via a static get_length helper.
            if partial == "get_length" and len(expr.args) == 1:
                arr = _expression_to_haxe(expr.args[0], code, ir_function)
                return f"{arr}.length"

        # Render HL array getDyn/setDyn method calls as plain index reads/writes
        # — but only when the receiver actually has a real `@:arrayAccess` for
        # it. Concrete typed arrays (Array<Int>, Array<Float>, ...) implement
        # `[]` via exactly these methods, so collapsing is just undoing that.
        # The abstract `hl.types.ArrayBase`/`ArrayAccess` base classes (used
        # when the concrete element type isn't known statically) define no
        # such operator at all — bracket syntax on them doesn't compile.
        if isinstance(expr.target, IRField) and _has_array_access(expr.target.target.get_type(), code):
            if expr.target.field_name in ("getDyn", "get") and len(expr.args) == 1:
                arr = _expression_to_haxe(expr.target.target, code, ir_function)
                idx = _expression_to_haxe(expr.args[0], code, ir_function)
                return f"{arr}[{idx}]"
            if expr.target.field_name in ("setDyn", "set") and len(expr.args) == 2:
                arr = _expression_to_haxe(expr.target.target, code, ir_function)
                idx = _expression_to_haxe(expr.args[0], code, ir_function)
                val = _expression_to_haxe(expr.args[1], code, ir_function)
                return f"{arr}[{idx}] = {val}"

        accessor_call = expr.target.expr if isinstance(expr.target, IRCast) else expr.target
        if isinstance(accessor_call, IRField):
            prop = disasm.structure_accessor_name(
                code, accessor_call.target.get_type(), accessor_call.field_name, len(expr.args)
            )
            if prop is not None:
                obj = _expression_to_haxe(accessor_call.target, code, ir_function)
                if not expr.args:
                    return f"{obj}.{prop}"
                return f"{obj}.{prop} = {_expression_to_haxe(expr.args[0], code, ir_function)}"

        if expr.call_type == IRCall.CallType.THIS and expr.target is None:
            callee_str = "this.unknownMethod"
        elif expr.target:
            # Static constructor calls wrap HL's New/Call pair.  Replace them
            # with a plain `new Type(...)` expression (or `super()` when inside
            # a constructor).
            if (
                isinstance(expr.target, IRConst)
                and isinstance(expr.target.value, Function)
                and _is_constructor_call(expr.target.value, code)
            ):
                ctor_expr = _rewrite_constructor_call(expr, code, ir_function)
                if ctor_expr is not None:
                    return ctor_expr

            # Instance method calls are emitted as `obj.method(args)` rather
            # than `method(obj, args)`, which avoids shadowing issues and is
            # valid Haxe syntax. This also covers std static wrappers like
            # ArrayBytes.__expand(this, len) -> this.__expand(len).
            if isinstance(expr.target, IRConst) and isinstance(expr.target.value, Function) and expr.args:
                instance_method = _try_instance_method_call(
                    expr.target.value, expr.args[0], code, ir_function
                )
                if instance_method:
                    rest_args = expr.args[1:]
                    if (
                        instance_method.endswith(".blit")
                        and code.full_func_name(expr.target.value).startswith("hl.types.Array")
                        and len(rest_args) == 4
                    ):
                        # `blit` is a member of the class behind `Array`, not of `Array` itself.
                        blit_args = [_expression_to_haxe(arg, code, ir_function) for arg in rest_args]
                        if not strip(blit_args[1]).startswith("cast "):
                            blit_args[1] = f"cast {blit_args[1]}"
                        # (An `ArrayDyn` wraps its array: it is not an `ArrayBase` and must keep its own class.)
                        blit_class = (
                            "hl.types.ArrayDyn"
                            if code.full_func_name(expr.target.value).startswith("hl.types.ArrayDyn.")
                            else "hl.types.ArrayBase"
                        )
                        return f"(cast {instance_method[: -len('.blit')]} : {blit_class}).blit({', '.join(blit_args)})"
                    # get_X()/set_X(v) calls into a std-lib property accessor
                    # collapse to `obj.X` / `obj.X = v` sugar, since the
                    # accessor method itself is private and can't be called
                    # directly.
                    prop_name = _std_property_accessor_name(expr.target.value, code, len(rest_args))
                    if prop_name is not None:
                        obj_str = instance_method.rsplit(".", 1)[0]
                        if not rest_args:
                            if isinstance(expr.get_type().definition, Obj) and disasm.type_name(
                                code, expr.get_type()
                            ).startswith("hl.types.Array"):
                                # The property may be an abstract over an array (`Exception.stack` is
                                # a `CallStack`); the bytecode only knows the array it wraps.
                                return f"(cast {obj_str}.{prop_name} : {_return_annotation(code, expr.target.value, expr.get_type())})"
                            return f"{obj_str}.{prop_name}"
                        return (
                            f"{obj_str}.{prop_name} = {_expression_to_haxe(rest_args[0], code, ir_function)}"
                        )
                    callee_str = instance_method
                    args_str = ", ".join(
                        _call_args(expr, code, ir_function, skip=len(expr.args) - len(rest_args))
                    )
                    rendered_call = f"{callee_str}({args_str})"
                    if _call_needs_private_access(expr.target.value, code):
                        return f"(@:privateAccess {rendered_call})"
                    return rendered_call

            # Anonymous ArrayObj alloc factory: render `alloc(arr)` instead of a
            # synthetic StdFuncs stub. Qualify as `ArrayObj.alloc` when used
            # outside the ArrayObj class itself.
            if (
                isinstance(expr.target, IRConst)
                and isinstance(expr.target.value, Function)
                and _is_arrayobj_alloc_call(expr.target.value, expr, code)
            ):
                arg_str = _expression_to_haxe(expr.args[0], code, ir_function)
                if _containing_class_name(ir_function, code) == "hl.types.ArrayObj":
                    return f"alloc({arg_str})"
                return f"cast hl.types.ArrayObj.alloc({arg_str})"

            # String.__alloc__(bytes, length) is rendered as the source idiom.
            # Inside String.hx methods it's unqualified; elsewhere keep the class.
            if (
                isinstance(expr.target, IRConst)
                and isinstance(expr.target.value, Function)
                and _is_string_alloc_call(expr.target.value, expr, code)
            ):
                bytes_str = _expression_to_haxe(expr.args[0], code, ir_function)
                len_str = _expression_to_haxe(expr.args[1], code, ir_function)
                if _containing_class_name(ir_function, code) == "String":
                    return f"__alloc__({bytes_str}, {len_str})"
                return f"(@:privateAccess String.__alloc__({bytes_str}, {len_str}))"

            if (
                expr.call_type == IRCall.CallType.METHOD
                and isinstance(expr.target, IRField)
                and expr.target.field_name == "blit"
                and len(expr.args) == 4
                and disasm.type_name(code, expr.target.target.get_type()).startswith("hl.types.Array")
            ):
                # `blit` is a member of the class behind `Array`, not of `Array` itself.
                blit_args = [_expression_to_haxe(arg, code, ir_function) for arg in expr.args]
                if not strip(blit_args[1]).startswith("cast "):
                    blit_args[1] = f"cast {blit_args[1]}"
                receiver = _expression_to_haxe(expr.target.target, code, ir_function)
                blit_class = (
                    "hl.types.ArrayDyn"
                    if disasm.type_name(code, expr.target.target.get_type()) == "hl.types.ArrayDyn"
                    else "hl.types.ArrayBase"
                )
                return f"(cast {receiver} : {blit_class}).blit({', '.join(blit_args)})"

            # A CallMethod whose receiver local is typed as a subclass that does
            # not override the method would recompile to a direct Call
            # (devirtualised). Name the declaring class on the receiver instead:
            # `(recv : Declaring).method(...)` keeps the CallMethod.
            widened_method = _widen_virtual_method_receiver(expr, code, ir_function)
            if widened_method is not None:
                args_str = ", ".join(_call_args(expr, code, ir_function))
                return f"{widened_method}({args_str})"

            callee_str = _expression_to_haxe(expr.target, code, ir_function)
            if strip(callee_str) == "null":
                # A constant-propagated optional callback (an inlined `?onDone`): Haxe
                # only calls it once the type says it's a function, which the call gives.
                params = ", ".join(disasm._haxe_annotation(code, arg.get_type()) for arg in expr.args)
                ret = disasm._haxe_annotation(code, expr.get_type())
                callee_str = f"(null : ({params}) -> {ret})"
            elif expr.dynamic_callee and expr.target.get_type().kind.value != Type.Kind.DYN.value:
                # Called through Dynamic, the call returns Dynamic, not the function's own type.
                callee_str = f"({callee_str} : Dynamic)"
            elif expr.call_type == IRCall.CallType.CLOSURE:
                # A function read out of Dynamic at its type (`iterable.iterator`), then called.
                callee_str = _spell_dynamic_cast(expr.target, callee_str, code)
            # Std functions used as direct call targets can usually be rendered
            # with their Haxe-qualified name (e.g. Std.random, Math.random)
            # instead of a synthetic extern stub.
            if (
                isinstance(expr.target, IRConst)
                and isinstance(expr.target.value, Function)
                and _is_std_function(expr.target.value, code)
            ):
                std_name = _std_call_name(expr.target.value, code)
                if std_name:
                    # Inside a class, static calls to the same class need no
                    # package qualifier (e.g. ArrayDyn.concat returns
                    # `alloc(..., true)` rather than `hl.types.ArrayDyn.alloc`).
                    if "." in std_name:
                        call_class, call_method = std_name.rsplit(".", 1)
                        if _containing_class_name(ir_function, code) == call_class:
                            callee_str = call_method
                        else:
                            callee_str = std_name
                    else:
                        callee_str = std_name
                else:
                    callee_str = f"StdFuncs.{_std_func_name(expr.target.value, code)}"
        else:
            raise ValueError(f"IRCall missing target or unhandled type: {expr.call_type}")

        if isinstance(expr.target, IRConst) and isinstance(expr.target.value, Native):
            signature = expr.target.value.type.resolve(code).definition
            if not isinstance(signature, Fun) or len(signature.args) != len(expr.args):
                raise ValueError("Native call does not match its recovered signature")
            arg_strs = [
                _expression_for_type(arg, typ.resolve(code), code, ir_function)
                for arg, typ in zip(expr.args, signature.args)
            ]
            std_api = _std_native_api(expr.target.value, code)
            if std_api is not None:
                owner, method, is_static, is_public = std_api
                for position in _ENUM_ABSTRACT_PARAMS.get(f"{owner}.{method}", ()):
                    if position < len(arg_strs) and not strip(arg_strs[position]).startswith("cast "):
                        arg_strs[position] = f"cast {arg_strs[position]}"
                call = None
                if is_static:
                    call = f"{owner}.{method}({', '.join(arg_strs)})"
                elif arg_strs:
                    call = f"{_wrap_receiver(arg_strs[0])}.{method}({', '.join(arg_strs[1:])})"
                if call is not None:
                    if f"{owner}.{method}" == "hl.UI.loop":
                        return f"(cast {call} : Int)"  # an enum abstract over Int
                    return call if is_public else f"(@:privateAccess {call})"
            args_str = ", ".join(arg_strs)
        else:
            args_str = ", ".join(_call_args(expr, code, ir_function))
        # HashLink's internal ArrayBase.alloc* helpers return ArrayBytes_* types
        # that are not directly assignable to Array<T> locals. Insert a cast so
        # the decompiled output recompiles without changing the underlying call.
        call_name = ""
        if (
            expr.target is not None
            and isinstance(expr.target, IRConst)
            and isinstance(expr.target.value, Function)
        ):
            call_name = (
                code.full_func_name(expr.target.value) or code.partial_func_name(expr.target.value) or ""
            )
        if "ArrayBase.alloc" in call_name:
            return f"cast {callee_str}({args_str})"
        if call_name == "hl.UI.loop":
            # Returns an enum abstract over Int.
            return f"(cast {callee_str}({args_str}) : Int)"
        if call_name.endswith("ArrayDyn.alloc") and len(expr.args) == 2:
            value = _expression_to_haxe(expr.args[0], code, ir_function)
            source_type = expr.args[0].get_type()
            if disasm._haxe_annotation(code, source_type).startswith("Array<"):
                # Public erased arrays are ArrayDyn wrappers. The native
                # allocation helper accepts their ArrayBase storage instead.
                value = f"(@:privateAccess (cast {value} : hl.types.ArrayDyn).array)"
            flag = _expression_to_haxe(expr.args[1], code, ir_function)
            if isinstance(expr.args[1].get_type().definition, Ref):
                flag = f"({flag}).get()"
            return f"cast {callee_str}({value}, {flag})"
        unwrapped_callee = _unwrap_span(callee_str)
        if (
            isinstance(expr.target, IRField)
            and unwrapped_callee.startswith("(@:privateAccess ")
            and unwrapped_callee.endswith(")")
        ):
            # A private method: calling the wrapped field would call a closure of it.
            return f"(@:privateAccess {unwrapped_callee[len('(@:privateAccess ') : -1]}({args_str}))"
        if _is_lambda_text(callee_str):
            callee_str = f"({callee_str})"
        elif (
            expr.call_type == IRCall.CallType.CLOSURE
            and expr.target is not None
            and unwrapped_callee.startswith("new ")
            and isinstance(expr.target.get_type().definition, Fun)
        ):
            # A constructed abstract over a function isn't callable itself (`@:callable` is
            # lost); the function it holds is.
            callee_str = f"({callee_str} : {disasm._haxe_annotation(code, expr.target.get_type())})"
        result = f"{callee_str}({args_str})"
        if (
            isinstance(expr.target, IRConst)
            and isinstance(expr.target.value, Function)
            and _call_needs_private_access(expr.target.value, code)
            # `__`-prefixed internals render as our own `StdFuncs` extern stub,
            # which is public and needs no annotation.
            and _std_call_name(expr.target.value, code) is not None
        ):
            return f"(@:privateAccess {result})"
        return result

    elif isinstance(expr, IRUnliftedOpcode):
        regs = ir_function.func.regs if ir_function is not None else []
        try:
            op_str = disasm.pseudo_from_op(expr.op, 0, regs, code, terse=True)
        except (KeyError, IndexError, ValueError, MalformedBytecode):
            # Lifted/reconstructed streams carry placeholder register types and
            # corrupt operands index past their table; fall back to the
            # exception-guarded compact printer.
            op_str = disasm.fmt_op_compact(
                code, regs, expr.op, 0, func=ir_function.func if ir_function else None
            )
        return f"/* UNLIFTED OPCODE: {expr.op.op} {op_str} */"

    elif isinstance(expr, IRNew):
        type_name = disasm.type_name(code, expr.get_type())
        if type_name == "DynObj":
            return "{}"
        if type_name == "String" and len(expr.constructor_args) == 2:
            # A string allocated from its bytes and length (what `String.__alloc__` does).
            bytes_str, length_str = (_expression_to_haxe(a, code, ir_function) for a in expr.constructor_args)
            return f"(@:privateAccess String.__alloc__({bytes_str}, {length_str}))"
        if type_name.startswith("Virtual["):
            # A structure whose fields are stored one by one (a literal that could not be
            # folded): an empty literal does not satisfy the structure.
            return "cast {}" if type_name != "Virtual[]" else "{}"
        elif type_name == "hl.types.ArrayObj" and not expr.constructor_args:
            # `new ArrayObj()` is Haxe's `new Array<T>()`; a literal `[]` allocates the native
            # array and wraps it instead. The context (the local's declared Array<T>) gives T.
            # ArrayDyn (`new Array<Dynamic>()`) uses a different allocation
            # pattern, so leave it as `new Array<Dynamic>()`.
            return "new Array()"
        elif type_name in ("haxe.Int64", "haxe._Int64.___Int64") and len(expr.constructor_args) == 2:
            # The abstract's backing class takes (high, low); source builds one with `make`.
            return f"haxe.Int64.make({', '.join(_expression_to_haxe(a, code, ir_function) for a in expr.constructor_args)})"
        else:
            ctor_args = [_expression_to_haxe(a, code, ir_function) for a in expr.constructor_args]
            plain_args = list(ctor_args)
            ctor_owner = expr.get_type().definition
            ctor = _find_constructor(code, ctor_owner) if isinstance(ctor_owner, Obj) else None
            ctor_sig = ctor.type.resolve(code).definition if ctor is not None else None
            if isinstance(ctor_sig, Fun) and len(ctor_sig.args) == len(expr.constructor_args) + 1:
                for i, a in enumerate(expr.constructor_args):
                    if isinstance(ctor_sig.args[i + 1].resolve(code).definition, Dyn):
                        ctor_args[i] = _ascribe_literal_for_dynamic(a, ctor_args[i], code)
            for i, a in enumerate(expr.constructor_args):
                ctor_args[i] = _cast_erased_array(
                    a, ctor_args[i], ir_function, code, any_local=isinstance(a, IRCall)
                )
            if (
                ctor is not None
                and expr.constructor_args
                and isinstance(ctor_sig, Fun)
                and len(ctor_sig.args) >= len(expr.constructor_args) + 1
            ):
                # Optional basic parameters arrive as references, as for any call.
                index = fIndex()
                index.value = ctor.findex.value
                ctor_call = IRCall(
                    code,
                    IRCall.CallType.FUNC,
                    IRConst(code, IRConst.ConstType.FUN, idx=index),
                    [IRConst(code, IRConst.ConstType.NULL), *expr.constructor_args],
                )
                typed = expr.typed_null_args
                if typed:
                    ctor_call.typed_null_args = frozenset(k + 1 for k in typed)
                # Trailing optional arguments the program left out are not in the list: the parameters still line up.
                setattr(ctor_call, "omitted_trailing", len(ctor_sig.args) - 1 - len(expr.constructor_args))
                with_refs = _call_args(ctor_call, code, ir_function, skip=1)
                if len(with_refs) == len(ctor_args):
                    ctor_args = [r if r != p else c for r, c, p in zip(with_refs, ctor_args, plain_args)]
                else:
                    # Arguments left out: only where the constructor declares each omitted one's default.
                    own_defaults = default_arg_regs(code, ctor)
                    sig_args = ctor_sig.args
                    omitted_ok = all(
                        (k + 1) in own_defaults
                        for k, a in enumerate(expr.constructor_args)
                        if k not in typed
                        and _is_null_const(a)
                        and isinstance(sig_args[k + 1].resolve(code).definition, Ref)
                    )
                    if omitted_ok:
                        ctor_args = with_refs
            args_str = ", ".join(ctor_args)
            rendered = f"new {typeargs.refine_map(disasm.STD_WRAPPED.get(type_name) or disasm.type_to_haxe(type_name), getattr(expr, 'map_value', None))}{disasm.generic_arguments(code, expr.get_type())}({args_str})"
            owner = expr.get_type().definition
            # A private constructor of a std class (an inlined `JsonParser.parse`).
            return (
                _std_private_access(rendered, owner, "new", code, ir_function)
                if isinstance(owner, Obj)
                else rendered
            )

    elif isinstance(expr, IRNativeArrayNew):
        elem_haxe_type = disasm._haxe_annotation(code, expr.elem_type)
        size_str = _expression_to_haxe(expr.size, code, ir_function)
        return f"new hl.NativeArray<{elem_haxe_type}>({size_str})"

    elif isinstance(expr, IRNativeMapNew):
        return f"new {expr.haxe_class_name}()"

    elif isinstance(expr, IRBytesNew):
        return f"new hl.Bytes({_expression_to_haxe(expr.size, code, ir_function)})"

    elif isinstance(expr, IRCast):
        if expr.untyped:
            return f"cast ({_expression_to_haxe(expr.expr, code, ir_function)})"
        target_name = disasm.type_name(code, expr.get_type())
        # `(T)null` for a non-nullable primitive T (a HL verifier-satisfying
        # placeholder, e.g. pre-growing an Array<Int>'s backing storage) isn't
        # valid Haxe on static targets — it is the explicit conversion of null, which reads as
        # the type's own default value and compiles to the same Null + SafeCast.
        if isinstance(expr.expr, IRConst) and expr.expr.const_type == IRConst.ConstType.NULL:
            default_literal = {"I32": "Int", "F32": "Single", "F64": "Float", "Bool": "Bool"}.get(target_name)
            if default_literal is not None:
                return f"cast(null, {default_literal})"
            if isinstance(expr.get_type().definition, Obj):
                return "cast null"  # a SafeCast of the Dynamic null to a class
        source_name = disasm.type_name(code, expr.expr.get_type())
        if expr.unsafe and isinstance(expr.expr, IRField) and expr.expr.dynamic:
            # An unchecked read of a Dynamic<T> field: the compiler types the read through Dynamic<T>.
            field = expr.expr
            if isinstance(field.target, IRLocal):
                target_str = field.target.name
            else:
                target_str = _expression_to_haxe(field.target, code, ir_function)
            return f"(({target_str} : Dynamic<{disasm._haxe_annotation(code, expr.get_type())}>).{field.field_name})"
        widened = expr.expr
        if (
            isinstance(widened, IRCast)
            and not widened.untyped
            and not expr.unsafe
            and not isinstance(widened.expr, IRConst)
            and widened.get_type().kind.value == Type.Kind.F64.value
            and widened.expr.get_type().kind.value == Type.Kind.I32.value
            and (
                expr.get_type().kind.value == Type.Kind.DYN.value
                or isinstance(expr.get_type().definition, Null)
            )
        ):
            # An Int widened to a Float and boxed at once: only the ascription makes the Int a Float,
            # a bare Int would be boxed as one.
            return f"({_expression_to_haxe(widened.expr, code, ir_function)} : Float)"
        inner = _expression_to_haxe(expr.expr, code, ir_function)
        if (
            expr.is_unsigned
            and target_name in ("F32", "F64")
            and source_name == "I32"
            and not strip(inner).startswith(("cast ", "(cast "))
        ):
            # `ToUFloat`: the source used `UInt` (HL keeps it in an I32 register), which
            # converts to Float unsigned; a bare Int operand would recompile to `ToSFloat`.
            return f"({inner} : UInt)"
        boxed = expr.expr
        if (
            (
                source_name in {"I32", "F32", "F64", "Bool", "U8", "U16"}
                or isinstance(boxed.get_type().definition, Null)
            )
            and isinstance(expr.get_type().definition, (Obj, Virtual))
            and not (isinstance(boxed, IRConst) and boxed.const_type == IRConst.ConstType.NULL)
        ):
            # A basic value read as a structure (the unreachable arm of a generic body the compiler
            # specialised): no static type conversion exists, so the cast is the unchecked one.
            return f"cast {inner}" if re.fullmatch(r"[\w.]+", strip(inner)) else f"cast ({inner})"
        if (
            expr.unsafe
            and isinstance(boxed, IRCall)
            and isinstance(boxed.target, IRConst)
            and isinstance(boxed.target.value, Function)
            and typeargs.return_variable(code, boxed.target.value) is not None
        ):
            # The compiler's own cast of a call that returns a type variable: the context fixes it.
            return inner
        if (
            not expr.unsafe
            and expr.get_type().kind.value != Type.Kind.DYN.value
            and isinstance(boxed, IRCast)
            and not boxed.untyped
            and boxed.get_type().kind.value == Type.Kind.DYN.value
            and boxed.expr.get_type().kind.value in _NULLABLE_BASIC_KINDS
        ):
            # A value converted out of Dynamic right after being boxed into it: the compiler folded
            # a Dynamic local or field into its value but kept it typed Dynamic.
            inner = f"({_expression_to_haxe(boxed.expr, code, ir_function)} : Dynamic)"
        elif expr.get_type().kind.value in _NULLABLE_BASIC_KINDS:
            # A `Null<T>` read out of Dynamic (a `Null<T>` field or return of a type parameter),
            # then unboxed: the read is a conversion of its own, which a `T` context would skip.
            inner = _spell_dynamic_cast(boxed, inner, code)
        if target_name == "I32" and source_name in {"F32", "F64"}:
            if expr.coercion or expr.unsafe:
                # ToInt (Std.int's conversion) or an unchecked cast: `Std.int` re-emits it.
                return f"Std.int({inner})"
            # SafeCast F32/F64->I32 is the run-time `cast(e, Int)`; `Std.int` would
            # compile to ToInt (or fold a literal to an Int constant).
            return f"cast({inner}, Int)"
        if target_name in ("F32", "F64") and source_name == "I32" and isinstance(expr.expr, IRConst):
            if expr.coercion:
                # ToSFloat/ToUFloat of an integer literal: the ascription re-emits the
                # widening (`(3 : Float)` -> ToSFloat); `cast 3` would box the Int as-is.
                return f"({inner} : Single)" if target_name == "F32" else f"({inner} : Float)"
            if not expr.unsafe:
                # SafeCast I32->F32/F64: only the typed `cast(e, T)` re-emits the SafeCast;
                # `cast 3` compiles to a bare ToDyn of the Int and `(: Single)` to ToSFloat.
                haxe_name = "Single" if target_name == "F32" else "Float"
                return f"cast({inner}, {haxe_name})"
            return f"cast {inner}"
        if target_name == "I32" and source_name == "I64":
            # `Int64.low` of an inlined std call: the cast truncates to the low 32 bits.
            return f"{inner}.toInt()" if re.fullmatch(r"\w+", strip(inner)) else f"({inner} : hl.I64).toInt()"
        if target_name in {"I32", "F64", "Bool"} and source_name not in {
            "I32",
            "F32",
            "F64",
            "I64",
            "U8",
            "U16",
            "Bool",
        }:
            # From Dynamic, `Null<T>` or an object this is the run-time conversion (null reads as
            # zero, a mismatched value throws); an implicit one vanishes in a Dynamic context.
            haxe_name = {"I32": "Int", "F64": "Float", "Bool": "Bool"}[target_name]
            return f"cast({inner}, {haxe_name})"
        target_inner = expr.get_type().definition
        if (
            isinstance(target_inner, Null)
            and target_inner.type.resolve(code).kind.value == Type.Kind.I64.value
            and expr.expr.get_type().kind.value == Type.Kind.I32.value
        ):
            # An Int reaches a nullable 64-bit integer only through `cast`, a single SafeCast;
            # `(v : hl.I64)` would widen it first (ToInt), then box it.
            operand = inner if re.fullmatch(r"[\w.]+", strip(inner)) else f"({inner})"
            return f"(cast {operand} : Null<hl.I64>)"
        target_def, source_def = expr.get_type().definition, expr.expr.get_type().definition
        if (
            isinstance(target_def, Virtual)
            and isinstance(expr.expr, IRObjectLiteral)
            and isinstance(expr.expr.allocated, Virtual)
            and expr.expr.allocated is not target_def
        ):
            # The compiler built the literal as a structure of exactly its own fields, then
            # converted it to the structure the context wants. A literal under an expected
            # structure is built dynamically instead, so only `cast` leaves it typed by itself —
            # unless the structure it was built as is the one the expected type would give it
            # anyway (every written field at the target's own type, only defaulted fields left
            # out), where the bare literal recompiles to the same two steps.
            if _literal_conforms_to(expr.expr, target_def, code):
                return inner
            return f"cast {inner}"
        if isinstance(target_def, Null) != isinstance(source_def, Null) or (
            isinstance(target_def, Null) and isinstance(source_def, Null)
        ):
            # A boxed number read as another number type (`Null<Float>` as `Null<Int>`) is a
            # run-time conversion Haxe will not make implicitly; through Dynamic it will.
            target_basic = target_def.type.resolve(code) if isinstance(target_def, Null) else expr.get_type()
            source_basic = (
                source_def.type.resolve(code) if isinstance(source_def, Null) else expr.expr.get_type()
            )
            numeric = {Type.Kind.I32.value, Type.Kind.F32.value, Type.Kind.F64.value}
            if (
                target_basic.kind.value != source_basic.kind.value
                and target_basic.kind.value in numeric
                and source_basic.kind.value in numeric
            ):
                if isinstance(target_def, Null) and isinstance(source_def, Null):
                    # A single SafeCast: the boxed value was held in a Dynamic variable the
                    # compiler aliased to it. Converting it directly (also through `(v : Dynamic)`)
                    # unboxes, converts and reboxes it; only a variable keeps it typed Dynamic.
                    return f"{{ var dyn: Dynamic = {inner}; dyn; }}"
                return f"({inner} : Dynamic)"
        if (
            isinstance(target_def, Virtual)
            and isinstance(expr.expr, IRObjectLiteral)
            and {name for name, _ in expr.expr.fields} - {f.name.resolve(code) for f in target_def.fields}
            # A structure type can't name a field that isn't an identifier (`"a-b"`).
            and all(name.isidentifier() for name, _ in expr.expr.fields)
        ):
            # A fresh literal may not carry fields its expected structure lacks; typing it
            # as its own wider structure first makes the narrowing an ordinary subtype use.
            members = " ".join(
                f"var {name}: {disasm._haxe_annotation(code, value.get_type())};"
                for name, value in expr.expr.fields
            )
            return f"({inner} : {{ {members} }})"
        if (
            isinstance(target_def, Virtual)
            and isinstance(source_def, Virtual)
            and target_def is not source_def
            and isinstance(expr.expr, IRCast)
            and not expr.expr.untyped
            and isinstance(expr.expr.expr.get_type().definition, Obj)
        ):
            # A class converted to one structure, then to another (`Iterable<Int>`, then the
            # erased `Iterable<A>` of a generic parameter): the context only gives the last
            # one, so the first is ascribed or the class would convert to the last directly.
            return f"({inner} : {disasm._haxe_annotation(code, expr.expr.get_type())})"
        if (
            target_name == "hl.types.ArrayObj"
            and source_name == "hl.types.ArrayDyn"
            and not _is_std_call(expr.expr)
        ):
            # The one conversion between the two a `T` array makes: it is a cast, never implicit.
            # (A std function returning `Array<T>` hands back an ArrayDyn that the compiler converts
            # for its caller; the source has no cast there.)
            return f"(cast ({inner}))"
        if target_name in _ARRAY_WRAPPERS and (
            source_name in _ARRAY_WRAPPERS or source_name == "hl.types.ArrayBase"
        ):
            # ArrayObj/ArrayDyn are one Haxe `Array<T>`; the element type comes from the context,
            # and `(cast x : Array<Dynamic>)` would pin it to Dynamic.
            return inner
        if (
            isinstance(target_def, Obj)
            and (
                (
                    isinstance(source_def, Obj)
                    and target_def is not source_def
                    and not _is_ancestor(code, target_def, source_def)
                )
                or isinstance(source_def, Virtual)  # a structural value only reaches a class via `cast`
                or (
                    source_name
                    == "Dyn"  # an implicit Dynamic->class conversion vanishes when a type parameter is fixed by another argument (`eq(null, cast dyn)`)
                    and isinstance(expr.expr, IRCall)
                    and expr.expr.call_type
                    == IRCall.CallType.FUNC  # an erased result of a user function, not a native or field read
                    # a generic target would be rendered with its type argument pinned to Dynamic, which Haxe rejects
                    and "<" not in disasm.type_to_haxe(target_name)
                )
            )
            and not strip(inner).startswith("cast ")  # already unchecked, typed by its context
        ):
            # A downcast (`Entity` to `en.Hero`) is only implicit from Dynamic; from a
            # class it needs `cast`, which compiles to the same SafeCast.
            # `cast (v : T).m()` reads as the typed cast `cast (v : T)`, so group the operand.
            operand = f"({inner})" if strip(inner).startswith("(") else inner
            return f"(cast {operand} : {disasm.type_to_haxe(target_name)}{disasm.generic_arguments(code, expr.get_type())})"
        return inner

    elif isinstance(expr, IRPrimitiveJump):  # Should be gone, but as a fallback
        return f"/* GOTO_LIKE({expr.op.op}) */"

    # Fallback for unknown expressions
    return f"/* <UnknownExpr: {type(expr).__name__}> */"


def _inverted_bool_expr_to_haxe(expr: IRBoolExpr, code: Bytecode, ir_function: Optional[IRFunction]) -> str:
    op_map = {
        IRBoolExpr.CompareType.EQ: "!=",
        IRBoolExpr.CompareType.NEQ: "==",
        IRBoolExpr.CompareType.LT: ">=",
        IRBoolExpr.CompareType.LTE: ">",
        IRBoolExpr.CompareType.GT: "<=",
        IRBoolExpr.CompareType.GTE: "<",
    }
    if expr.op == IRBoolExpr.CompareType.NULL:
        return _null_test(expr.left, code, ir_function, "!=")
    if expr.op == IRBoolExpr.CompareType.NOT_NULL:
        return _null_test(expr.left, code, ir_function, "==")
    if expr.op == IRBoolExpr.CompareType.ISTRUE:
        return f"!{_expression_to_haxe(expr.left, code, ir_function)}"
    if expr.op == IRBoolExpr.CompareType.ISFALSE:
        return _expression_to_haxe(expr.left, code, ir_function)
    if expr.op == IRBoolExpr.CompareType.TRUE:
        return "false"
    if expr.op == IRBoolExpr.CompareType.FALSE:
        return "true"
    ordered_symbols = {
        IRBoolExpr.CompareType.LT: "<",
        IRBoolExpr.CompareType.LTE: "<=",
        IRBoolExpr.CompareType.GT: ">",
        IRBoolExpr.CompareType.GTE: ">=",
    }
    if (
        expr.op in ordered_symbols
        and expr.left is not None
        and expr.right is not None
        and any(
            operand.get_type().kind.value in (Type.Kind.F32.value, Type.Kind.F64.value)
            for operand in (expr.left, expr.right)
        )
    ):
        # Inverting an ordered float comparison is not its complement: with NaN every
        # ordered comparison is false, while the negation is true (the `JNotLt` +
        # `Bool false` + `JTrue` materialization of `!(a < b)`). Rendering the
        # complement (`a >= b`) recompiles to `JSGte` and flips the NaN case, which
        # is exactly the cooldown-shaped check `!(now < readyAt)`.
        symbol = ordered_symbols[expr.op]
        left = _expr_to_haxe_with_precedence(expr.left, code, ir_function, symbol)
        right = _expr_to_haxe_with_precedence(expr.right, code, ir_function, symbol, is_right=True)
        return f"!({left} {symbol} {right})"
    if expr.left and expr.right and expr.op in op_map:
        swap_map = {
            IRBoolExpr.CompareType.EQ: IRBoolExpr.CompareType.EQ,
            IRBoolExpr.CompareType.NEQ: IRBoolExpr.CompareType.NEQ,
            IRBoolExpr.CompareType.LT: IRBoolExpr.CompareType.GT,
            IRBoolExpr.CompareType.LTE: IRBoolExpr.CompareType.GTE,
            IRBoolExpr.CompareType.GT: IRBoolExpr.CompareType.LT,
            IRBoolExpr.CompareType.GTE: IRBoolExpr.CompareType.LTE,
        }
        actual_op: IRBoolExpr.CompareType = expr.op
        left_expr, right_expr = expr.left, expr.right
        if isinstance(left_expr, IRConst) and not isinstance(right_expr, IRConst) and actual_op in swap_map:
            left_expr, right_expr = right_expr, left_expr
            actual_op = swap_map[actual_op]
        constant = _constant_null_compare(left_expr, right_expr, actual_op)
        if constant is not None:
            return "true" if constant == "false" else "false"
        left = _expression_to_haxe(left_expr, code, ir_function)
        right = _expression_to_haxe(right_expr, code, ir_function)
        left, right = _type_i64_literals(left_expr, right_expr, left, right)
        left, right = _float_beside_ternary(left_expr, right_expr, left, right)
        return f"{left} {op_map[actual_op]} {right}"
    # Inverting a NaN-safe `!(a < b)` gives back the ordered comparison itself.
    ordered = {
        IRBoolExpr.CompareType.NOT_LT: "<",
        IRBoolExpr.CompareType.NOT_LTE: "<=",
        IRBoolExpr.CompareType.NOT_GT: ">",
        IRBoolExpr.CompareType.NOT_GTE: ">=",
    }
    if expr.op in ordered:
        symbol = ordered[expr.op]
        left = _expr_to_haxe_with_precedence(expr.left, code, ir_function, symbol)
        right = _expr_to_haxe_with_precedence(expr.right, code, ir_function, symbol, is_right=True)
        return f"{left} {symbol} {right}"
    if expr.op == IRBoolExpr.CompareType.NOT and expr.left is not None:
        inner = _expression_to_haxe(expr.left, code, ir_function)
        compound = isinstance(expr.left, IRBoolExpr) and expr.left.op in (
            IRBoolExpr.CompareType.AND,
            IRBoolExpr.CompareType.OR,
        )
        return f"({inner})" if compound else inner
    if (
        expr.op in (IRBoolExpr.CompareType.AND, IRBoolExpr.CompareType.OR)
        and isinstance(expr.left, IRBoolExpr)
        and isinstance(expr.right, IRBoolExpr)
    ):
        # De Morgan: !(a && b) is !a || !b. An inverted `&&` operand becomes an `||`, which
        # needs parentheses once it sits inside the `&&` an inverted `||` turns into.
        joiner = "||" if expr.op == IRBoolExpr.CompareType.AND else "&&"
        parts = []
        for side in (expr.left, expr.right):
            text = _inverted_bool_expr_to_haxe(side, code, ir_function)
            if joiner == "&&" and side.op == IRBoolExpr.CompareType.AND:
                text = f"({text})"
            parts.append(text)
        return f"{parts[0]} {joiner} {parts[1]}"
    return f"!({_expression_to_haxe(expr, code, ir_function)})"


def _value_type_class_arms(
    code: Bytecode, switch: IRSwitch, key: IRConst, body: IRBlock
) -> Optional[List[Tuple[str, IRBlock]]]:
    """Recover literal TClass cases from their class-object comparison ladder.

    Only split when the capture disappears completely and the final fallback
    is exactly the switch default. Retain the original order of the tests.
    """
    from .locals import _find_assignment_recursive

    pattern = switch.enum_patterns.get(key)
    if pattern is None or len(switch.case_values(key)) != 1 or len(pattern.slots) != 1:
        return None
    binding = pattern.slots.get(0)
    enum = pattern.enum_type.resolve(code)
    if not isinstance(binding, IRLocal) or not isinstance(enum.definition, Enum):
        return None
    if (
        disasm.type_name(code, enum) != "ValueType"
        or disasm.enum_construct_name(code, enum.definition, pattern.constructor_index) != "TClass"
    ):
        return None
    classes = {"hl.types.$ArrayBase": "Array", "$String": "String"}
    arms: List[Tuple[str, IRBlock]] = []
    for _ in range(2):
        if len(body.statements) != 1 or not isinstance(body.statements[0], IRConditional):
            return None
        test = body.statements[0]
        cond = test.condition
        if not isinstance(cond, IRBoolExpr) or cond.op != IRBoolExpr.CompareType.NEQ:
            return None
        if not isinstance(cond.left, IRConst) or cond.left.const_type != IRConst.ConstType.GLOBAL_OBJ:
            return None
        if cond.right != binding or test.false_block is None or test.true_block is None:
            return None
        name = classes.pop(disasm.type_name(code, cond.left.get_type()), None)
        if name is None or _contains_local_name(binding.name, test.false_block):
            return None
        if _find_assignment_recursive(binding.name, test.false_block) is not None:
            return None
        arms.append((name, test.false_block))
        body = test.true_block

    if not switch.default or len(switch.default.statements) != 1 or len(body.statements) != 1:
        return None
    a, b = body.statements[0], switch.default.statements[0]
    if not isinstance(a, IRAssign) or not isinstance(b, IRAssign):
        return None
    if not isinstance(a.target, IRLocal) or a.target != b.target or a.target == binding:
        return None
    if not isinstance(a.expr, IRConst) or not isinstance(b.expr, IRConst):
        return None
    if a.expr.const_type not in (IRConst.ConstType.FLOAT, IRConst.ConstType.INT):
        return None
    if a.expr.const_type != b.expr.const_type or repr(a.expr.value) != repr(b.expr.value):
        return None
    return arms


def _generate_statements(
    statements: List[IRStatement],
    code: Bytecode,
    ir_function: IRFunction,
    indent_level: int,
    # Track declared variables in the current scope to decide between "var x =" and "x ="
    # This is a simplification; a proper symbol table would be more robust.
    declared_vars_in_scope: set[str],
    inline_declarations: Optional[Dict[IRStatement, Tuple[str, str]]] = None,
    render_subs: Optional[Dict[IRLocal, Tuple[str, Set[IRLocal]]]] = None,
    op_to_line: Optional[Dict[int, int]] = None,
    base_offset: int = 0,
    unused_static_aliases: Optional[Set[str]] = None,
    sunk_declarations: Optional[Dict[IRStatement, List[Tuple[str, str, Optional[str]]]]] = None,
) -> List[str]:
    output_lines: List[str] = []
    indent = _indent_str(indent_level)
    if inline_declarations is None:
        inline_declarations = {}
    if render_subs is None:
        render_subs = {}
    if op_to_line is None:
        op_to_line = {}
    if unused_static_aliases is None:
        unused_static_aliases = _unused_static_aliases(ir_function.block, code)

    # Recurse while sharing the op→line map; base_offset + current length is the
    # absolute line where the child's lines will land (they're extended in next).
    def _gen(
        stmts: List[IRStatement],
        indent_lvl: int,
        decls: set[str],
        subs: Dict[IRLocal, Tuple[str, Set[IRLocal]]],
    ) -> List[str]:
        return _generate_statements(
            stmts,
            code,
            ir_function,
            indent_lvl,
            decls,
            inline_declarations=inline_declarations,
            render_subs=subs,
            op_to_line=op_to_line,
            base_offset=base_offset + len(output_lines),
            unused_static_aliases=unused_static_aliases,
            sunk_declarations=sunk_declarations,
        )

    prev_render_subs = getattr(ir_function, "_render_subs", None)
    ir_function._render_subs = render_subs

    dead_temps = getattr(ir_function, "_dead_pure_temps", None)
    if dead_temps is None:
        dead_temps = _dead_pure_temps(ir_function.block)
        setattr(ir_function, "_dead_pure_temps", dead_temps)

    for stmt_index, stmt in enumerate(statements):
        # The first mention can be a discarded read in a dead assignment.
        if sunk_declarations and stmt in sunk_declarations:
            for decl_name, decl_type, decl_init in sunk_declarations[stmt]:
                init_str = f" = {decl_init}" if decl_init else ""
                output_lines.append(
                    f"{indent}var {_local_def(decl_name, ir_function)}: {decl_type}{init_str};"
                )
                declared_vars_in_scope.add(decl_name)
        if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal):
            if stmt.target.name in unused_static_aliases or stmt.target.name in dead_temps:
                continue
        stmt_start_line = len(output_lines)
        # Substitutions are valid for the statement's own expressions unless a
        # local they depend on is overwritten before that expression is evaluated.
        # For loops, any assignment in the body invalidates pre-loop substitutions
        # because the condition is re-evaluated after the body runs.
        if isinstance(stmt, (IRWhileLoop, IRPrimitiveLoop, IRForEachLoop, IRIntRangeLoop)):
            redefined_before = _redefined_locals(stmt)
        else:
            redefined_before = _redefined_before_expression(stmt)
        for key in list(render_subs.keys()):
            if key in redefined_before or render_subs[key][1] & redefined_before:
                del render_subs[key]

        if isinstance(stmt, IRConditional) and stmt in inline_declarations:
            local_name, type_str = inline_declarations[stmt]
            output_lines.append(f"{indent}var {_local_def(local_name, ir_function)}: {type_str};")
            declared_vars_in_scope.add(local_name)
            stmt_start_line = len(output_lines)

        if isinstance(stmt, IRBlock):  # Nested block, usually from if/else/loop bodies
            # HaxeBlock's content is generated by recursively calling _generate_statements
            # The parent (if/while) handles the "{" and "}"
            output_lines.extend(
                _gen(
                    stmt.statements,
                    indent_level,
                    declared_vars_in_scope.copy(),
                    render_subs.copy(),
                )
            )
        elif isinstance(stmt, IRAssign) and stmt in inline_declarations:
            # Emit as `var name: type = value;` at its natural position.
            local_name, type_str = inline_declarations[stmt]

            # IR optimizers own value elimination. Keep the declaration even
            # when a later expression can be substituted: field/address reads
            # deliberately retain the local and substitutions can expire.
            value_str = _expression_to_haxe(stmt.expr, code, ir_function)
            if _is_xml_node_type(stmt.expr, code):
                value_str = f"cast {value_str}"  # an enum abstract over Int, read into an Int
            if (
                type_str.startswith(("CrashlinkStructs.", "{"))
                and isinstance(_strip_casts(stmt.expr), IRLocal)
                and not strip(value_str).startswith("cast ")
                and (
                    type_str.startswith("CrashlinkStructs.")
                    or getattr(ir_function, "_local_types", {})
                    .get(getattr(_strip_casts(stmt.expr), "name", ""), "")
                    .startswith("{")
                    and getattr(ir_function, "_local_types", {}).get(
                        getattr(_strip_casts(stmt.expr), "name", "")
                    )
                    != type_str
                )
            ):
                # A recursive structure's typedef is not the structure written out.
                value_str = f"cast {value_str}"
            if type_str.startswith("hl.BytesAccess") and not strip(value_str).startswith("cast "):
                value_str = f"cast {value_str}"
            if type_str.startswith("Array<") and type_str != "Array<Dynamic>":
                value_str = _erased_array_into_typed(value_str, stmt.expr, code)
            declared_from = _strip_casts(stmt.expr)
            if (
                isinstance(declared_from, (IRField, IRLocal, IRBoundClosure))
                and declared_from.get_type().kind.value == Type.Kind.FUN.value
                and "Array<Dynamic>" in type_str
                and re.fullmatch(r"[\w.]+", strip(value_str))
            ):
                # A method whose array parameters have an element type of their own, held as the erased
                # function type the bytecode records.
                value_str = f"cast {value_str}"
            if (
                isinstance(declared_from, IRCall)
                and re.match(r"haxe\.ds\.\w+Map<", type_str)
                and not type_str.endswith("Dynamic>")
                and (
                    _is_map_read(declared_from, code)
                    # A user method returning a map: its own declaration is erased the same way.
                    or (
                        isinstance(declared_from.target, IRConst)
                        and isinstance(declared_from.target.value, Function)
                        and not _is_std_function(declared_from.target.value, code)
                    )
                )
                and not strip(value_str).startswith(("cast ", "(cast "))
            ):
                # A map's own `get` hands back its value type, which the local declares differently
                # (a map of maps whose inner type was recovered at the use).
                value_str = f"cast {value_str}"
            if (
                type_str == "Dynamic"
                and (
                    isinstance(stmt.expr, IRConst)
                    and isinstance(stmt.expr.value, Type)
                    or isinstance(stmt.expr, IRField)
                    and isinstance(stmt.expr.get_type().definition, Fun)
                )
                # An `Array<T>` result that the bytecode types as the erased ArrayBase
                # (`slice`) is not assignable to that class in Haxe; let it infer.
                or type_str in ("hl.types.ArrayBase", "hl.types.ArrayAccess")
                # A std private type (`haxe.ds.List.ListNode`) can't be named outside its module.
                or _is_std_private_type(stmt.target.get_type(), code)
            ):
                output_lines.append(f"{indent}var {_local_def(local_name, ir_function)} = {value_str};")
            else:
                output_lines.append(
                    f"{indent}var {_local_def(local_name, ir_function)}: {type_str} = {value_str};"
                )
            declared_vars_in_scope.add(local_name)

        elif (
            isinstance(stmt, IRAssign)
            and isinstance(stmt.target, IRConst)
            and stmt.target.const_type == IRConst.ConstType.GLOBAL_OBJ
            and isinstance(stmt.target.original_index, gIndex)
        ):
            # Raw HL globals (from SetGlobal) have no source-level name and
            # aren't real Haxe fields, so they can't be written with normal
            # `x = y;` syntax. Haxe's actual idiom for this is the one-arg
            # `untyped $name(value)` call form (see `untyped $allTypes(...)`
            # in hl/_std/Type.hx), which is what this mirrors.
            value_str = _expression_to_haxe(stmt.expr, code, ir_function)
            output_lines.append(f"{indent}untyped ${global_name(stmt.target)}({value_str});")

        elif isinstance(stmt, IRAssign):
            # hl.Bytes has no `@:arrayAccess` setter for anything but the
            # 1-byte `setUI8` — `bytes[idx] = value` for any wider element
            # (Int/Single/Float) doesn't compile, so this needs the explicit
            # `bytes.setX(idx, value)` call form instead.
            if isinstance(stmt.target, IRArrayAccess):
                arr_str, idx_str, method_kind = _resolve_array_access(stmt.target, code, ir_function)
                if method_kind is not None:
                    value_str = _expression_to_haxe(stmt.expr, code, ir_function)
                    output_lines.append(f"{indent}{arr_str}.set{method_kind}({idx_str}, {value_str});")
                    if stmt.comment:
                        output_lines[-1] += f" // {stmt.comment}"
                    continue
            # HashLink's String is backed by a private `.bytes` field. For reads
            # we hide it so String usage looks natural, but assignments to it
            # need to render as `this.bytes = ...` to be valid Haxe. When the
            # source value is another String's `.bytes` field, expose it as well.
            if (
                isinstance(stmt.target, IRField)
                and stmt.target.field_name == "bytes"
                and disasm.type_name(code, stmt.target.target.get_type()) == "String"
            ):
                target_str = f"{_expression_to_haxe(stmt.target.target, code, ir_function)}.bytes"
                value_expr = stmt.expr
                if (
                    isinstance(value_expr, IRField)
                    and value_expr.field_name == "bytes"
                    and disasm.type_name(code, value_expr.target.get_type()) == "String"
                ):
                    value_str = f"{_expression_to_haxe(value_expr.target, code, ir_function)}.bytes"
                else:
                    value_str = _expression_to_haxe(value_expr, code, ir_function)
            else:
                target_str = _expression_to_haxe(stmt.target, code, ir_function)
                value_str = (
                    _store_chain(stmt.expr, code, ir_function)
                    if isinstance(stmt.expr, IRStoreExpr)
                    else _expression_to_haxe(stmt.expr, code, ir_function)
                )
                if isinstance(stmt.target, IRLocal) and isinstance(_strip_casts(stmt.expr), IRLocal):
                    declared_types = getattr(ir_function, "_local_types", {})
                    target_type = declared_types.get(stmt.target.name, "")
                    source_type = declared_types.get(getattr(_strip_casts(stmt.expr), "name", ""), "")
                    if (
                        target_type != source_type
                        and target_type.startswith(("{", "CrashlinkStructs."))
                        and source_type.startswith(("{", "CrashlinkStructs."))
                        and not strip(value_str).startswith("cast ")
                    ):
                        value_str = f"cast {value_str}"  # two structure types are not each other
                    elif (
                        isinstance(_strip_casts(stmt.expr).get_type().definition, Virtual)
                        and target_type not in ("", "Dynamic")
                        and not target_type.startswith(("{", "CrashlinkStructs."))
                        and not strip(value_str).startswith(("cast ", "(cast "))
                    ):
                        value_str = f"cast {value_str}"  # a structure is no class or interface
                if (
                    isinstance(stmt.target, IRField)
                    and isinstance(stmt.expr, IRLocal)
                    and stmt.expr.array_elem_type is None
                    and disasm.type_name(code, stmt.expr.get_type()) == "hl.types.ArrayObj"
                    and not strip(value_str).startswith("cast ")
                ):
                    # An erased array stored into a field whose array type was recovered.
                    owner = stmt.target.target.get_type().definition
                    if isinstance(owner, Obj):
                        recovered = None
                        elem_types = getattr(code, "_global_field_elem_types", {})
                        # The field may belong to a superclass, where its element type was recovered.
                        walked: Optional[Obj] = owner
                        while walked is not None and recovered is None:
                            recovered = elem_types.get((walked.name.resolve(code), stmt.target.field_name))
                            super_type = (
                                walked.super.resolve(code).definition if walked.super.value >= 0 else None
                            )
                            walked = (
                                super_type
                                if isinstance(super_type, Obj) and super_type is not walked
                                else None
                            )
                        # An inherited field is typed by a class that may not have been rendered yet.
                        inherited = recovered is None and not any(
                            f.name.resolve(code) == stmt.target.field_name for f in owner.fields
                        )
                        if inherited or (
                            recovered is not None and disasm._haxe_annotation(code, recovered) != "Dynamic"
                        ):
                            value_str = f"cast {value_str}"
                if (
                    isinstance(stmt.target, IRField)
                    and isinstance(stmt.expr, IRLocal)
                    and stmt.expr.name in getattr(ir_function, "_erased_map_params", ())
                    and not strip(value_str).startswith("cast ")
                ):
                    # A parameter an interface declares with an erased map, stored into a field that
                    # recovered the map's value type.
                    value_str = f"cast {value_str}"
                if (
                    isinstance(stmt.target, IRField)
                    and isinstance(stmt.expr, IRField)
                    and isinstance(stmt.expr.target.get_type().definition, Virtual)
                    and disasm.type_name(code, stmt.expr.get_type()) == "hl.types.ArrayObj"
                    and not strip(value_str).startswith("cast ")
                ):
                    value_str = (
                        f"cast {value_str}"  # a structure's array field is erased; the class field's is not
                    )
                if isinstance(stmt.target, IRLocal) and (
                    stmt.target.array_elem_type is not None
                    or getattr(ir_function, "_local_types", {}).get(stmt.target.name, "Array<Dynamic>")
                    not in ("Array<Dynamic>", "Dynamic")
                    and getattr(ir_function, "_local_types", {})
                    .get(stmt.target.name, "")
                    .startswith("Array<")
                ):
                    value_str = _erased_array_into_typed(value_str, stmt.expr, code)
                copied = stmt.expr
                while isinstance(copied, IRCast):
                    copied = copied.expr
                if isinstance(stmt.target, IRLocal) and isinstance(copied, IRLocal):
                    # A register copied into one declared as an array from one declared as a boxed
                    # basic value (the same dynamic value, read as either): Haxe has no conversion.
                    declared = getattr(ir_function, "_local_types", {})
                    to_type, from_type = declared.get(stmt.target.name, ""), declared.get(copied.name, "")
                    if (
                        (to_type.startswith("Array<")) != (from_type.startswith("Array<"))
                        and (to_type.startswith("Array<") or from_type.startswith("Null<"))
                        and to_type not in ("Dynamic", "")
                        and from_type not in ("Dynamic", "")
                    ):
                        value_str = f"cast {value_str}"
            if (
                isinstance(stmt.target, IRLocal)
                and isinstance(copied, (IRField, IRLocal, IRBoundClosure))
                and copied.get_type().kind.value == Type.Kind.FUN.value
                and "Array<Dynamic>" in getattr(ir_function, "_local_types", {}).get(stmt.target.name, "")
                and re.fullmatch(r"[\w.]+", strip(value_str))
            ):
                # A method whose array parameters have an element type of their own, held as the erased
                # function type the bytecode records.
                value_str = f"cast {value_str}"
            if isinstance(stmt.target, IRLocal) and isinstance(copied, IRCall) and _is_map_read(copied, code):
                # A map's own `get` hands back its value type, which the local may declare differently
                # (a map of maps whose inner type was recovered at the use).
                declared_target = getattr(ir_function, "_local_types", {}).get(stmt.target.name, "")
                if (
                    re.match(r"haxe\.ds\.\w+Map<", declared_target)
                    and not declared_target.endswith("Dynamic>")
                    and not strip(value_str).startswith(("cast ", "(cast "))
                ):
                    value_str = f"cast {value_str}"
            if isinstance(stmt.target, IRArrayAccess) and isinstance(stmt.target.array, IRLocal):
                # A native array's element type is a structure; one with other fields only unifies
                # through a cast (`hl.NativeArray<T>` is written with exactly `T`).
                declared_array = getattr(ir_function, "_local_types", {}).get(stmt.target.array.name, "")
                if declared_array.startswith("hl.NativeArray<{") and declared_array.endswith("}>"):
                    element = declared_array[len("hl.NativeArray<") : -1]
                    stored = stmt.expr
                    while isinstance(stored, IRCast):
                        stored = stored.expr
                    stored_type = (
                        getattr(ir_function, "_local_types", {}).get(stored.name)
                        if isinstance(stored, IRLocal)
                        else disasm._haxe_annotation(code, stmt.expr.get_type())
                    )
                    if not strip(value_str).startswith(("cast ", "(cast ")) and stored_type != element:
                        value_str = f"cast {value_str}"
            # A private field can't be written through `(@:privateAccess x.f)`: the
            # metadata has to cover the whole assignment.
            access = ""
            unwrapped_target = _unwrap_span(target_str)
            if unwrapped_target.startswith("(@:privateAccess ") and unwrapped_target.endswith(")"):
                access = "@:privateAccess "
                target_str = unwrapped_target[len("(@:privateAccess ") : -1]
            elif isinstance(stmt.target, IRField) and (
                stmt.target.field_name,
                disasm.type_name(code, stmt.target.target.get_type()),
            ) in (("length", "String"), ("host", "sys.net.Host"), ("ip", "sys.net.Host")):
                # Read-only outside the class (`(default, null)`).
                access = "@:privateAccess "

            # Compare locals by name since splitting can create different instances.
            def _same_local(a: Optional[IRStatement], b: Optional[IRStatement]) -> bool:
                return isinstance(a, IRLocal) and isinstance(b, IRLocal) and a.name == b.name

            _compound_ops = {
                IRArithmetic.ArithmeticType.ADD: "+=",
                IRArithmetic.ArithmeticType.SUB: "-=",
                IRArithmetic.ArithmeticType.MUL: "*=",
                IRArithmetic.ArithmeticType.SDIV: "/=",
                IRArithmetic.ArithmeticType.SMOD: "%=",
            }

            # Detect x++ / x-- patterns: target = target ± 1
            def _const_int_value(expr: IRConst) -> Optional[int]:
                if expr.const_type != IRConst.ConstType.INT:
                    return None
                val = expr.value.value if hasattr(expr.value, "value") else expr.value
                return int(val)

            def _same_receiver(a: IRExpression, b: IRExpression) -> bool:
                if isinstance(a, IRLocal) and isinstance(b, IRLocal):
                    return a.name == b.name
                # A static field's receiver is its class's global object.
                return (
                    isinstance(a, IRConst)
                    and isinstance(b, IRConst)
                    and a.const_type == b.const_type == IRConst.ConstType.GLOBAL_OBJ
                    and a.value is b.value
                )

            def _field_eq(a: IRStatement, b: IRStatement) -> bool:
                return (
                    isinstance(a, IRField)
                    and isinstance(b, IRField)
                    and a.field_name == b.field_name
                    and _same_receiver(a.target, b.target)
                )

            def _plain_index(expr: IRExpression) -> bool:
                if isinstance(expr, (IRLocal, IRConst)):
                    return True
                return (
                    isinstance(expr, IRArithmetic)
                    and expr.op == IRArithmetic.ArithmeticType.SHL
                    and _plain_index(expr.left)
                    and _plain_index(expr.right)
                )

            def _element_eq(a: IRStatement, b: IRStatement) -> bool:
                # x[i]++ reads and writes one element: both sides must render as the same array element.
                return (
                    isinstance(a, IRArrayAccess)
                    and isinstance(b, IRArrayAccess)
                    and isinstance(a.array, (IRLocal, IRField))
                    and isinstance(b.array, (IRLocal, IRField))
                    and _plain_index(a.index)
                    and _plain_index(b.index)
                    and strip(_expression_to_haxe(a, code, ir_function)) == strip(target_str)
                    and strip(_expression_to_haxe(b, code, ir_function)) == strip(target_str)
                )

            if (
                isinstance(stmt.expr, IRArithmetic)
                and stmt.expr.step
                and isinstance(stmt.expr.right, IRConst)
                and _const_int_value(stmt.expr.right) == 1
                and stmt.expr.op in (IRArithmetic.ArithmeticType.ADD, IRArithmetic.ArithmeticType.SUB)
                and (
                    (isinstance(stmt.target, IRLocal) and _same_local(stmt.expr.left, stmt.target))
                    or (isinstance(stmt.target, IRField) and _field_eq(stmt.expr.left, stmt.target))
                    or (isinstance(stmt.target, IRArrayAccess) and _element_eq(stmt.expr.left, stmt.target))
                )
            ):
                op_sym = "++" if stmt.expr.op == IRArithmetic.ArithmeticType.ADD else "--"
                output_lines.append(f"{indent}{access}{target_str}{op_sym};")
            # Detect x += y and o.f += y patterns: target = target op expr
            elif (
                isinstance(stmt.expr, IRArithmetic)
                and (
                    (isinstance(stmt.target, IRLocal) and _same_local(stmt.expr.left, stmt.target))
                    or (isinstance(stmt.target, IRField) and _field_eq(stmt.expr.left, stmt.target))
                )
                and stmt.expr.op in _compound_ops
                and not (
                    stmt.expr.op in (IRArithmetic.ArithmeticType.SDIV, IRArithmetic.ArithmeticType.SMOD)
                    and _is_int_kind(stmt.expr.get_type())
                )
            ):
                rhs_str = _expression_to_haxe(stmt.expr.right, code, ir_function)
                output_lines.append(f"{indent}{access}{target_str} {_compound_ops[stmt.expr.op]} {rhs_str};")
            elif (
                isinstance(stmt.target, IRLocal)
                or (isinstance(stmt.target, IRField) and strip(target_str).startswith("this."))
            ) and strip(value_str) == strip(target_str):
                pass  # the conversion that made it a different value is not in the source; `x = x` is an error
            else:
                output_lines.append(f"{indent}{access}{target_str} = {value_str};")

        elif isinstance(stmt, IRTrace):
            args = [_expression_to_haxe(stmt.msg, code, ir_function)]
            args.extend(_expression_to_haxe(arg, code, ir_function) for arg in stmt.extra_args)
            pos_info_str = ", ".join(f"{k}: {v!r}" for k, v in stmt.pos_info.items())
            output_lines.append(f"{indent}trace({', '.join(args)}); // {{ {pos_info_str} }}")

        elif isinstance(stmt, IRUnliftedOpcode):
            try:
                op_str = disasm.pseudo_from_op(stmt.op, 0, ir_function.func.regs, code, terse=True)
            except (KeyError, IndexError, ValueError, MalformedBytecode):
                # Lifted/reconstructed streams carry placeholder register types and
                # corrupt operands index past their table; fall back to the
                # exception-guarded compact printer.
                op_str = disasm.fmt_op_compact(code, ir_function.func.regs, stmt.op, 0, func=ir_function.func)
            output_lines.append(f"{indent}// UNLIFTED OPCODE: {stmt.op.op} {op_str}")

        elif isinstance(stmt, IRNativeStub):
            name = ir_function.code.full_func_name(ir_function.func)
            if name and name != "<none>.<none>":
                output_lines.append(f"{indent}// native stub: {name}")
            else:
                native_name = getattr(stmt.native, "name", None)
                if native_name is not None:
                    native_name = native_name.resolve(ir_function.code)
                output_lines.append(f"{indent}// native stub: {native_name or '?'}")

        elif isinstance(stmt, IRConditional) and (
            null_guarded_copy := _null_guarded_copy(stmt, code, ir_function)
        ):
            # `v = x == null ? null : x` once the converting closure is dropped: the source
            # assigned `x`, and the compiler adds the same guard when it converts it.
            output_lines.extend(_gen([null_guarded_copy], indent_level, declared_vars_in_scope, render_subs))
        elif isinstance(stmt, IRConditional):
            true_stmts = stmt.true_block.statements if stmt.true_block else []
            false_stmts = stmt.false_block.statements if stmt.false_block else []

            # Simplify: if (cond) { continue; } else { break; }  →  if (!cond) { break; }
            # Also handles: if (cond) { break; } else { continue; } → if (cond) { break; }
            def _is_single(stmts: List[IRStatement], typ: type) -> bool:
                return len(stmts) == 1 and isinstance(stmts[0], typ)

            if _is_single(true_stmts, IRContinue) and _is_single(false_stmts, IRBreak):
                inv_cond = (
                    _inverted_bool_expr_to_haxe(stmt.condition, code, ir_function)
                    if isinstance(stmt.condition, IRBoolExpr)
                    else f"!({_expression_to_haxe(stmt.condition, code, ir_function)})"
                )
                output_lines.append(f"{indent}if ({inv_cond}) {{")
                output_lines.append(f"{indent}    break;")
                output_lines.append(f"{indent}}}")
            elif _is_single(true_stmts, IRBreak) and _is_single(false_stmts, IRContinue):
                cond_str = _expression_to_haxe(stmt.condition, code, ir_function)
                output_lines.append(f"{indent}if ({cond_str}) {{")
                output_lines.append(f"{indent}    break;")
                output_lines.append(f"{indent}}}")
            elif not true_stmts and false_stmts:
                # Empty true block: flip condition and show false block as the body
                if isinstance(stmt.condition, IRBoolExpr):
                    inv_cond = _inverted_bool_expr_to_haxe(stmt.condition, code, ir_function)
                else:
                    inv_cond = f"!({_expression_to_haxe(stmt.condition, code, ir_function)})"
                false_subs = render_subs.copy()
                output_lines.append(f"{indent}if ({inv_cond}) {{")
                output_lines.extend(
                    _gen(
                        false_stmts,
                        indent_level + 1,
                        declared_vars_in_scope.copy(),
                        false_subs,
                    )
                )
                output_lines.append(f"{indent}}}")
                declared_vars_in_scope.update(_collect_assigned_names(false_stmts))
                for key in list(render_subs.keys()):
                    if key not in false_subs:
                        del render_subs[key]
            else:
                cond_str = _expression_to_haxe(stmt.condition, code, ir_function)
                output_lines.append(f"{indent}if ({cond_str}) {{")
                true_subs = render_subs.copy()
                output_lines.extend(
                    _gen(
                        true_stmts,
                        indent_level + 1,
                        declared_vars_in_scope.copy(),
                        true_subs,
                    )
                )
                # If the true block ends with a control-flow statement, the else is unnecessary.
                true_ends_with_cf = bool(true_stmts) and isinstance(
                    true_stmts[-1], (IRBreak, IRContinue, IRReturn)
                )
                false_subs = render_subs.copy()
                if false_stmts and not true_ends_with_cf:
                    output_lines.append(f"{indent}}} else {{")
                    output_lines.extend(
                        _gen(
                            false_stmts,
                            indent_level + 1,
                            declared_vars_in_scope.copy(),
                            false_subs,
                        )
                    )
                    output_lines.append(f"{indent}}}")
                elif false_stmts and true_ends_with_cf:
                    output_lines.append(f"{indent}}}")
                    # Render former else block as plain statements (no else keyword needed)
                    output_lines.extend(
                        _gen(
                            false_stmts,
                            indent_level,
                            declared_vars_in_scope.copy(),
                            false_subs,
                        )
                    )
                else:
                    output_lines.append(f"{indent}}}")
                declared_vars_in_scope.update(_collect_assigned_names(true_stmts))
                declared_vars_in_scope.update(_collect_assigned_names(false_stmts))
                valid_keys = set(render_subs.keys()) & set(true_subs.keys())
                if false_stmts:
                    valid_keys &= set(false_subs.keys())
                for key in list(render_subs.keys()):
                    if key not in valid_keys:
                        del render_subs[key]

        elif isinstance(stmt, IRWhileLoop):
            rendered_as_do_while = False
            if (
                isinstance(stmt.condition, IRBoolExpr)
                and stmt.condition.op == IRBoolExpr.CompareType.TRUE
                and stmt.body.statements
            ):
                last_stmt = stmt.body.statements[-1]
                tail_condition = None
                body_end = len(stmt.body.statements) - 1
                if (
                    isinstance(last_stmt, IRConditional)
                    and isinstance(last_stmt.condition, IRBoolExpr)
                    and len(last_stmt.true_block.statements) == 1
                    and isinstance(last_stmt.true_block.statements[0], IRBreak)
                    and (not last_stmt.false_block or not last_stmt.false_block.statements)
                ):
                    tail_condition = _inverted_bool_expr_to_haxe(last_stmt.condition, code, ir_function)
                elif isinstance(last_stmt, IRBreak) and len(stmt.body.statements) >= 2:
                    tail = stmt.body.statements[-2]
                    if (
                        isinstance(tail, IRConditional)
                        and isinstance(tail.condition, IRBoolExpr)
                        and len(tail.true_block.statements) == 1
                        and isinstance(tail.true_block.statements[0], IRContinue)
                        and (not tail.false_block or not tail.false_block.statements)
                    ):
                        tail_condition = _expression_to_haxe(tail.condition, code, ir_function)
                        body_end -= 1
                # An earlier continue currently skips the tail test. In a do-while
                # it would evaluate that test, possibly changing values or effects.
                if tail_condition is not None and not any(
                    _contains_loop_continue(body_stmt) for body_stmt in stmt.body.statements[:body_end]
                ):
                    output_lines.append(f"{indent}do {{")
                    body_subs = render_subs.copy()
                    output_lines.extend(
                        _gen(
                            stmt.body.statements[:body_end],
                            indent_level + 1,
                            declared_vars_in_scope.copy(),
                            body_subs,
                        )
                    )
                    output_lines.append(f"{indent}}} while ({tail_condition});")
                    rendered_as_do_while = True
                    for key in list(render_subs.keys()):
                        if key not in body_subs:
                            del render_subs[key]

            if not rendered_as_do_while:
                cond_str = _expression_to_haxe(stmt.condition, code, ir_function)
                output_lines.append(f"{indent}while ({cond_str}) {{")
                body_subs = render_subs.copy()
                output_lines.extend(
                    _gen(
                        stmt.body.statements,
                        indent_level + 1,
                        declared_vars_in_scope.copy(),
                        body_subs,
                    )
                )
                output_lines.append(f"{indent}}}")
                for key in list(render_subs.keys()):
                    if key not in body_subs:
                        del render_subs[key]

        elif isinstance(stmt, IRPrimitiveLoop):  # Fallback if not optimized to IRWhileLoop
            output_lines.append(f"{indent}// Primitive Loop (condition first, then body)")
            output_lines.append(f"{indent}{{ // Condition Block")
            cond_subs = render_subs.copy()
            output_lines.extend(
                _gen(
                    stmt.condition.statements,
                    indent_level + 1,
                    declared_vars_in_scope.copy(),
                    cond_subs,
                )
            )
            output_lines.append(f"{indent}}}")
            output_lines.append(f"{indent}{{ // Body Block")
            body_subs = render_subs.copy()
            output_lines.extend(
                _gen(
                    stmt.body.statements,
                    indent_level + 1,
                    declared_vars_in_scope.copy(),
                    body_subs,
                )
            )
            output_lines.append(f"{indent}}}")
            for key in list(render_subs.keys()):
                if key not in cond_subs or key not in body_subs:
                    del render_subs[key]

        elif isinstance(stmt, IRForEachLoop):
            elem_str = stmt.elem.name
            array_str = _expression_to_haxe(stmt.array, code, ir_function)
            source = stmt.array
            while isinstance(source, IRCast):  # a Dynamic-to-array cast prints as its operand
                source = source.expr
            # An element of a field whose declaration says `Array<Dynamic>` is Dynamic as well.
            from_erased_field = isinstance(source, IRArrayAccess) and (
                (
                    isinstance(source.array, IRField)
                    and disasm._haxe_annotation(code, source.array.get_type()) == "Array<Dynamic>"
                )
                # An element of an erased local array (an array of arrays) is Dynamic as well.
                or (
                    isinstance(source.array, IRLocal)
                    and getattr(ir_function, "_local_types", {}).get(source.array.name) == "Array<Dynamic>"
                )
            )
            elem_annotation = disasm._haxe_annotation(code, stmt.elem.get_type())
            erased_local = (
                isinstance(source, IRLocal)
                and elem_annotation != "Dynamic"
                and not elem_annotation.startswith("Array<")
                and isinstance(stmt.elem.get_type().definition, Obj)
                and disasm.type_name(code, source.get_type()) == "hl.types.ArrayObj"
                and (
                    getattr(ir_function, "_local_types", {}).get(source.name) == "Array<Dynamic>"
                    or source.name in getattr(ir_function, "_erased_params", ())
                )
            )
            if erased_local:
                # An object array declared `Array<Dynamic>` hands out Dynamic elements: calls on them
                # would dispatch dynamically (and miss the optional arguments a typed call fills in).
                array_str = f"(cast {array_str} : Array<{elem_annotation}>)"
            elif (isinstance(source, (IRField, IRCall)) and _reads_through_dynamic(source, ir_function)) or (
                isinstance(source, IRLocal) and source.name in getattr(ir_function, "_dynamic_names", ())
            ):
                # A field read off a Dynamic value (an element of an erased array) is Dynamic too.
                array_str = (
                    f"(cast {array_str} : Array<{disasm._haxe_annotation(code, stmt.elem.get_type())}>)"
                )
            elif not isinstance(source, IRArrayLiteral) and (
                source.get_type().kind.value == Type.Kind.DYN.value
                or strip(array_str).startswith(("cast ", "(cast "))
                or from_erased_field
            ):
                # An array out of an erased container (a `Map<Int, Array<T>>` value) or handed over by
                # `ArrayBase.alloc*`: Haxe won't iterate Dynamic, but a Dynamic value checks as any type.
                elem_type = disasm._haxe_annotation(code, stmt.elem.get_type())
                # (A `Null<Dynamic>` map value does not unify with the array type; a cast does.)
                already_cast = strip(array_str).startswith("cast ")
                array_str = (
                    f"({array_str} : Array<{elem_type}>)"
                    if already_cast
                    else f"(cast {array_str} : Array<{elem_type}>)"
                )
            if isinstance(source, IRArrayLiteral) and not stmt.rerolled:
                # Haxe unrolls `for (x in [1, 2, 3])` itself; a loop that survived in the
                # bytecode iterated a temp (an inlined `[1, 2, 3].map(f)`), so bind one.
                output_lines.append(f"{indent}var {elem_str}_src = {array_str};")
                array_str = f"{elem_str}_src"
            kept_elem = ""
            if any(_contains_local_name(elem_str, later) for later in statements[stmt_index + 1 :]):
                # The loop variable is read once the loop is over, which Haxe's scope does not allow:
                # keep the last element in a variable of the enclosing scope.
                kept_elem = elem_str
                elem_str = f"{kept_elem}_it"
                kept_type = getattr(ir_function, "_local_types", {}).get(
                    kept_elem
                ) or disasm._haxe_annotation(code, stmt.elem.get_type())
                # Set before the loop: it may not run at all.
                kept_start = {"Int": "0", "UInt": "0", "Float": "0.0", "Single": "0.0", "Bool": "false"}.get(
                    kept_type, "null"
                )
                output_lines.append(f"{indent}var {kept_elem}: {kept_type} = {kept_start};")
                declared_vars_in_scope.add(kept_elem)
            output_lines.append(f"{indent}for ({elem_str} in {array_str}) {{")
            if kept_elem:
                output_lines.append(f"{indent}    {kept_elem} = {elem_str};")
            if ir_function is not None and (
                disasm._haxe_annotation(code, stmt.elem.get_type()) == "Dynamic"
                # What an `Array<Dynamic>` declares its elements to be, whatever the bytecode knows of them.
                or (
                    isinstance(source, IRField)
                    and disasm._haxe_annotation(code, source.get_type()) == "Array<Dynamic>"
                    and not isinstance(source.target, IRConst)
                )
                or (
                    isinstance(source, IRLocal)
                    and (
                        source.is_enum_binding
                        or source.name in getattr(ir_function, "_erased_params", ())
                        or getattr(ir_function, "_local_types", {}).get(source.name) == "Array<Dynamic>"
                    )
                )
            ):
                dynamic_names = getattr(ir_function, "_dynamic_names", None)
                if dynamic_names is None:
                    dynamic_names = set()
                    setattr(ir_function, "_dynamic_names", dynamic_names)
                dynamic_names.add(elem_str)
                if kept_elem:
                    dynamic_names.add(kept_elem)
            body_subs = render_subs.copy()
            output_lines.extend(
                _gen(
                    stmt.body.statements,
                    indent_level + 1,
                    declared_vars_in_scope.copy(),
                    body_subs,
                )
            )
            output_lines.append(f"{indent}}}")
            for key in list(render_subs.keys()):
                if key not in body_subs:
                    del render_subs[key]

        elif isinstance(stmt, IRIntRangeLoop):
            elem_str = stmt.elem.name
            start_str = _expression_to_haxe(stmt.start, code, ir_function)
            end_str = _expression_to_haxe(stmt.end, code, ir_function)
            output_lines.append(f"{indent}for ({elem_str} in {start_str}...{end_str}) {{")
            body_subs = render_subs.copy()
            output_lines.extend(
                _gen(
                    stmt.body.statements,
                    indent_level + 1,
                    declared_vars_in_scope.copy(),
                    body_subs,
                )
            )
            output_lines.append(f"{indent}}}")
            for key in list(render_subs.keys()):
                if key not in body_subs:
                    del render_subs[key]

        elif isinstance(stmt, IRRefSet):
            ref_str = _expression_to_haxe(stmt.ref, code, ir_function)
            value_str = _expression_to_haxe(stmt.value, code, ir_function)
            output_lines.append(f"{indent}{ref_str}.set({value_str});")

        elif isinstance(stmt, IRReturn):
            if stmt.value:
                if (
                    isinstance(stmt.value, IRLocal)
                    and stmt.value.type.resolve(code).kind.value == Type.Kind.VOID.value
                ):
                    output_lines.append(
                        f"{indent}return; // implicit void return from reg{ir_function.locals.index(stmt.value) + 1}"
                    )
                else:
                    val_str = _expression_to_haxe(stmt.value, code, ir_function)
                    if getattr(ir_function, "_free_return", False) and not strip(val_str).startswith("cast "):
                        val_str = (
                            f"cast {val_str}"
                            if re.fullmatch(r"[\w.]+", strip(val_str))
                            else f"cast ({val_str})"
                        )
                    returned = _strip_casts(stmt.value)
                    if (
                        isinstance(stmt.value, IRCast)
                        and isinstance(stmt.value.get_type().definition, Virtual)
                        and isinstance(returned, (IRArrayAccess, IRCall))
                        and returned.get_type().kind.value == Type.Kind.DYN.value
                        and not strip(val_str).startswith(("cast ", "(cast "))
                    ):
                        # An element of an erased array is typed by the array's own structure, which the
                        # declared structure may differ from.
                        val_str = f"cast {val_str}"
                    signature = ir_function.func.type.resolve(code).definition
                    if (
                        isinstance(stmt.value, IRArrayAccess)
                        and isinstance(stmt.value.array, IRLocal)
                        and getattr(ir_function, "_local_types", {})
                        .get(stmt.value.array.name, "")
                        .startswith("Array<{")
                        and isinstance(signature, Fun)
                        and isinstance(signature.ret.resolve(code).definition, Virtual)
                        and not strip(val_str).startswith(("cast ", "(cast "))
                    ):
                        # An element of an array of one structure returned as another: the two are not each other.
                        val_str = f"cast {val_str}"
                    output_lines.append(f"{indent}return {val_str};")
            else:
                output_lines.append(f"{indent}return;")

        elif isinstance(stmt, IRThrow):
            # `throw` takes Dynamic: a value thrown as the type it was read at keeps its cast.
            val_str = _spell_dynamic_cast(
                stmt.value, _expression_to_haxe(stmt.value, code, ir_function), code
            )
            output_lines.append(f"{indent}throw {val_str};")

        elif isinstance(stmt, IRSwitch):
            value_str = _expression_to_haxe(stmt.value, code, ir_function)
            enum_type: Optional["Enum"] = None
            enum_value_str = value_str
            if isinstance(stmt.value, IREnumIndex):
                enum_value_str = _expression_to_haxe(stmt.value.value, code, ir_function)
                enum_type = cast(Optional[Enum], stmt.value.value.get_type().definition)
            elif isinstance(stmt.value.get_type().definition, Enum):
                enum_type = cast(Optional[Enum], stmt.value.get_type().definition)
            else:
                # Switch on an int that may be an enum index — detect from case blocks.
                detected = _detect_enum_value_from_cases(stmt)
                if detected is not None:
                    enum_value_str = _expression_to_haxe(detected, code, ir_function)
                    enum_type = cast(Optional[Enum], detected.get_type().definition)

            expr_switch = _is_expression_switch(stmt)
            if expr_switch is not None:
                target, case_exprs, default_expr = expr_switch
                if stmt in inline_declarations:
                    local_name, type_str = inline_declarations[stmt]
                    output_lines.append(
                        f"{indent}var {local_name}: {type_str} = switch ({enum_value_str}) {{"
                    )
                    declared_vars_in_scope.add(local_name)
                else:
                    output_lines.append(f"{indent}{target.name} = switch ({enum_value_str}) {{")
                _, tested = _switch_enum(stmt)
                for case_value, case_block in stmt.cases.items():
                    values = stmt.case_values(case_value)
                    case_str = ", ".join(
                        _case_value_to_haxe(value, enum_type, code, ir_function) for value in values
                    )
                    case_expr = case_exprs[case_value]
                    if (
                        len(values) == 1
                        and isinstance(case_expr, IREnumField)
                        and _same_value(case_expr.value, tested)
                        and case_expr.field_name.startswith("param")
                    ):
                        # The case's own capture, which `_case_value_to_haxe` names argN.
                        slot = int(case_expr.field_name.removeprefix("param"))
                        case_enum = case_expr.value.get_type().definition
                        if (
                            isinstance(case_enum, Enum)
                            and case_expr.constructor_index is not None
                            and 0 <= case_expr.constructor_index < len(case_enum.constructs)
                            and slot < len(case_enum.constructs[case_expr.constructor_index].params)
                        ):
                            expr_str = disasm.enum_param_names(
                                code, case_enum, case_expr.constructor_index, _local_names(ir_function)
                            )[slot]
                        else:
                            expr_str = f"arg{slot}"
                    else:
                        expr_str = _expression_to_haxe(case_expr, code, ir_function)
                    output_lines.append(f"{indent}    case {case_str}: {expr_str};")
                if default_expr is not None:
                    expr_str = _expression_to_haxe(default_expr, code, ir_function)
                    output_lines.append(f"{indent}    default: {expr_str};")
                output_lines.append(f"{indent}}}")
                declared_vars_in_scope.add(target.name)
                continue

            named_enum = enum_type
            if stmt.enum_patterns:
                named_enum = next(iter(stmt.enum_patterns.values())).enum_type.resolve(code).definition
            if isinstance(named_enum, Enum):
                if isinstance(stmt.value, IREnumIndex):
                    scrutinee: Optional[IRExpression] = stmt.value.value
                else:
                    scrutinee = _detect_enum_value_from_cases(stmt) or stmt.value
                declared_dynamic = {
                    *getattr(ir_function, "_declared_dynamic", ()),
                    *getattr(ir_function, "_dynamic_names", ()),
                }
                if scrutinee is not None and (
                    not isinstance(scrutinee.get_type().definition, Enum)
                    or isinstance(scrutinee, IRLocal)
                    and scrutinee.name in declared_dynamic
                ):
                    # The value is not typed as the enum its cases name (a register shared with
                    # another type), so Haxe cannot resolve the constructors they spell.
                    enum_value_str = (
                        f"({enum_value_str} : {destaticify(disasm._enum_name(code, named_enum))})"
                    )
            output_lines.append(f"{indent}switch ({enum_value_str}) {{")
            if isinstance(stmt.value, IREnumIndex):
                switch_value_expr = stmt.value.value
            elif enum_type is not None:
                # Use the detected enum expression as the switch value for param matching.
                detected2 = _detect_enum_value_from_cases(stmt)
                switch_value_expr = detected2 if detected2 is not None else stmt.value
            else:
                switch_value_expr = stmt.value
            case_subs: List[Dict[IRLocal, Tuple[str, Set[IRLocal]]]] = []
            for case_value, case_block in stmt.cases.items():
                arms = _value_type_class_arms(code, stmt, case_value, case_block)
                if arms is not None:
                    for class_name, arm in arms:
                        output_lines.append(f"{indent}    case TClass({class_name}):")
                        branch_subs = render_subs.copy()
                        output_lines.extend(
                            _gen(arm.statements, indent_level + 2, declared_vars_in_scope.copy(), branch_subs)
                        )
                        case_subs.append(branch_subs)
                    continue
                pattern = stmt.enum_patterns.get(case_value)
                unbound: Optional[Set[str]] = getattr(ir_function, "_unbound_reads", None)
                if unbound is None and ir_function is not None:
                    unbound = _unbound_reads(ir_function.block)
                    setattr(ir_function, "_unbound_reads", unbound)
                captures = (
                    None
                    if pattern or unbound is None
                    else _pattern_captures(case_block, switch_value_expr, unbound)
                )
                param_names = [capture for capture, _ in captures] if captures else None
                case_str = ", ".join(
                    _enum_pattern_to_haxe(stmt.enum_patterns[value], code)
                    if pattern
                    else _case_value_to_haxe(value, enum_type, code, ir_function, param_names)
                    for value in stmt.case_values(case_value)
                )
                output_lines.append(f"{indent}    case {case_str}:")
                for capture, local in captures or ():
                    if local is not None:
                        output_lines.append(f"{indent}        {local} = {capture};")
                case_statements = case_block.statements[len(param_names) if param_names else 0 :]
                branch_subs = render_subs.copy()
                output_lines.extend(
                    _gen(
                        case_statements,
                        indent_level + 2,
                        declared_vars_in_scope.copy(),
                        branch_subs,
                    )
                )
                case_subs.append(branch_subs)
                if captures:
                    for capture, local in captures:
                        declared_vars_in_scope.add(local or capture)
                else:
                    for s in case_statements:
                        if isinstance(s, IRAssign) and isinstance(s.target, IRLocal):
                            declared_vars_in_scope.add(s.target.name)
            if stmt.default and stmt.default.statements:
                output_lines.append(f"{indent}    default:")
                default_subs = render_subs.copy()
                output_lines.extend(
                    _gen(
                        stmt.default.statements,
                        indent_level + 2,
                        declared_vars_in_scope.copy(),
                        default_subs,
                    )
                )
                case_subs.append(default_subs)
                for s in stmt.default.statements:
                    if isinstance(s, IRAssign) and isinstance(s.target, IRLocal):
                        declared_vars_in_scope.add(s.target.name)
            elif _switch_enum(stmt)[0] is not None and (
                not _switch_is_exhaustive(stmt)
                # The compiler's own enums grow constructors the image predates (`Unop.OpSpread`).
                or disasm.type_name(code, _switch_enum(stmt)[1].get_type()).startswith("haxe.macro.")
            ):
                # The source had a `case _:` with nothing in it; Haxe rejects the switch without it.
                output_lines.append(f"{indent}    default:")
            output_lines.append(f"{indent}}}")
            valid_keys = set(render_subs.keys())
            for subs in case_subs:
                valid_keys &= set(subs.keys())
            for key in list(render_subs.keys()):
                if key not in valid_keys:
                    del render_subs[key]

        elif isinstance(stmt, IRTryCatch):
            # Keep the IR identifier: declarations and references are already
            # keyed by this name, and a display-only rename can shadow a
            # different typed local used by the catch body.
            catch_name = stmt.catch_local.name if stmt.catch_local and stmt.catch_local.name else "e"
            catch_type = "Dynamic"
            if stmt.catch_local:
                t = disasm.type_name(code, stmt.catch_local.get_type())
                if t and t != "Dyn":
                    # An interface (or enum) is caught by its class object, `pkg.$Name`.
                    catch_type = disasm.type_to_haxe(destaticify(t))
            output_lines.append(f"{indent}try {{")
            try_subs = render_subs.copy()
            output_lines.extend(
                _gen(
                    stmt.try_block.statements,
                    indent_level + 1,
                    declared_vars_in_scope.copy(),
                    try_subs,
                )
            )
            # An untyped `catch (e)` is `catch (e:haxe.Exception)` since Haxe 4.1, not Dynamic, so the
            # type is always written; the bytecode differs only by a dead scratch store.
            catch_decl = f"{catch_name}:{catch_type}"
            output_lines.append(f"{indent}}} catch ({catch_decl}) {{")
            # The catch variable is a fresh binding: a substitution recorded for an earlier
            # local of the same name (a dead `x = null`) must not replace its reads.
            catch_subs = {
                key: value
                for key, value in render_subs.items()
                if key.name != catch_name and catch_name not in {local.name for local in value[1]}
            }
            output_lines.extend(
                _gen(
                    stmt.catch_block.statements,
                    indent_level + 1,
                    declared_vars_in_scope.copy(),
                    catch_subs,
                )
            )
            all_subs = [try_subs, catch_subs]
            for extra_local, extra_block in stmt.extra_catches:
                extra_name = extra_local.name or "e"
                extra_haxe = disasm._haxe_annotation(code, extra_local.get_type())
                output_lines.append(f"{indent}}} catch ({extra_name}:{extra_haxe}) {{")
                extra_subs = render_subs.copy()
                all_subs.append(extra_subs)
                output_lines.extend(
                    _gen(
                        extra_block.statements,
                        indent_level + 1,
                        declared_vars_in_scope.copy(),
                        extra_subs,
                    )
                )
            output_lines.append(f"{indent}}}")
            valid_keys = set(render_subs.keys())
            for subs in all_subs:
                valid_keys &= set(subs.keys())
            for key in list(render_subs.keys()):
                if key not in valid_keys:
                    del render_subs[key]

        elif isinstance(stmt, IRBreak):
            output_lines.append(f"{indent}break;")

        elif isinstance(stmt, IRContinue):
            output_lines.append(f"{indent}continue;")

        elif isinstance(stmt, IRBoundClosure):
            pass  # a closure made and dropped (the value of a `try` used as a statement) has no effect
        elif isinstance(stmt, IRExpression):  # e.g. a standalone IRCall not assigned
            expr_str = _expression_to_haxe(stmt, code, ir_function)
            if expr_str:  # elided redundant calls (e.g. double ctor) render as ""
                output_lines.append(f"{indent}{expr_str};")

        else:
            output_lines.append(
                f"{indent}// <Unhandled IRStatement: {type(stmt).__name__}> {str(stmt)[:50]}..."
            )

        # Map every opcode this statement represents to the first line it produced
        # (absolute in the function body) — a statement folded from several opcodes
        # (see IRStatement.adopt) registers all of them, not just one, so disasm<->
        # pseudocode sync and per-opcode comments resolve for any of the originals.
        # Child statements record their own ops via _gen.
        if len(output_lines) > stmt_start_line:
            for src_op in getattr(stmt, "src_op_idxs", ()):
                op_to_line.setdefault(src_op, base_offset + stmt_start_line)

        # After rendering this statement, drop substitutions that are invalidated by
        # any assignment it performs (including in nested blocks) or by calls inside it.
        redefined_full = _redefined_locals(stmt)
        for key in list(render_subs.keys()):
            if key in redefined_full or render_subs[key][1] & redefined_full:
                del render_subs[key]
        if _contains_call(stmt):
            render_subs.clear()

        # Register simple assignments for render-time substitution into later uses.
        if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal):
            registerable = _is_simple_render_expr(stmt.expr) and not (
                # `half = var7`: the source reads `half`; printing its reads as the
                # compiler temp it was copied from only loses the name.
                isinstance(stmt.expr, IRLocal)
                and re.fullmatch(r"var\d+", stmt.expr.name)
                and not re.fullmatch(r"var\d+", stmt.target.name)
            )
            widened_dyn = (
                stmt.target.get_type().kind.value == Type.Kind.DYN.value
                and stmt.expr.get_type().kind.value != Type.Kind.DYN.value
            )  # `var d:Any = "s"`: the cast read back out of it is checked, so the temp has to stay
            if (
                not registerable
                and not widened_dyn
                and re.fullmatch(r"var\d+", stmt.target.name)
                and _is_single_use_render_expr(stmt.expr)
            ):
                counts = getattr(ir_function, "_read_write_counts", None)
                if counts is None:
                    counts = _read_write_counts(ir_function.block)
                    setattr(ir_function, "_read_write_counts", counts)
                reads, writes = counts.get(stmt.target.name, (0, 0))
                registerable = (
                    reads == 1
                    and writes == 1
                    and not stmt._keep_guard_input
                    and not _source_redefined_before_use(
                        ir_function.block,
                        stmt,
                        stmt.target.name,
                        {loc.name for loc in _free_locals_in_expr(stmt.expr)},
                    )
                )
            if registerable and not stmt._loop_bound_copy:
                free_locals = _free_locals_in_expr(stmt.expr)
                if stmt.target not in free_locals:
                    rendered_expr = _expression_to_haxe(stmt.expr, code, ir_function)
                    render_subs[stmt.target] = (rendered_expr, free_locals)

        if stmt.comment:
            # Add comment at the end of the line or on a new line
            if output_lines:
                output_lines[-1] += f" // {stmt.comment}"
            else:  # Should not happen if statement generated something
                output_lines.append(f"{indent}// {stmt.comment}")

    ir_function._render_subs = prev_render_subs
    return output_lines


def _context_bind(expr: "IRBoundClosure", code: Bytecode, ir_function: Optional[IRFunction]) -> Optional[str]:
    """`f.bind(a, _)` for a closure over a capture context whose body only calls what the context
    holds with what it holds and its own parameters.

    `f.bind(args)` evaluates the arguments into variables and calls `f` inside a closure over
    them, so all of them (and the receiver of a method value) travel in one context. The helper's
    body is `<ctx 1>.process(<ctx 0>)` or `<ctx 0>(<ctx 1>, x)`; the bound values come out in the
    order of the call, `_` stands for each parameter of the closure."""
    entry = getattr(ir_function, "_ctx_closure_bodies", {}).get(expr.fun.findex.value)
    context = expr.obj
    if entry is None or not isinstance(context, IREnumConstruct) or expr.captures is not None:
        return None
    enum_def = context.get_type().definition
    if not (isinstance(enum_def, Enum) and enum_def.name.value == 0):
        return None
    # The arguments are evaluated before the closure is made and, in source, in call order: values
    # whose evaluation could be told apart from that order are not rebound.
    impure = [a for a in context.args if not isinstance(a, (IRLocal, IRConst))]
    if len(impure) > 1:
        return None
    params, body = entry
    body = strip(body)  # placeholders and callee are matched textually; spans are re-added by `captured`
    if "\n" in body or '"' in body or "'" in body or not body.endswith(")"):
        return None
    depth = 0
    for at in range(len(body) - 1, -1, -1):
        depth += {")": 1, "(": -1}.get(body[at], 0)
        if depth == 0:
            break
    callee, inner = body[:at], body[at + 1 : -1]
    if not re.fullmatch(r"[\w.$\x00]+", callee) or depth != 0:
        return None
    arguments = [part.strip() for part in _split_params(inner)] if inner.strip() else []
    captured = [_expression_to_haxe(a, code, ir_function) for a in context.args]
    used: List[int] = []
    unbound = iter(params[1:])
    slots: List[str] = []
    for argument in arguments:
        reference = _CTX_REF.fullmatch(argument)
        if reference is not None:
            used.append(int(reference.group(1)))
            slots.append(captured[used[-1]] if used[-1] < len(captured) else "")
            continue
        param = next(unbound, None)
        if param is not None and argument == strip(param):
            slots.append("_")
        else:
            return None
    if next(unbound, None) is not None:
        return None
    head = _CTX_REF.match(callee)
    if head is not None:
        used.append(int(head.group(1)))
        if used[-1] >= len(captured):
            return None
        receiver = captured[used[-1]] + callee[head.end() :]
        if _is_lambda_text(receiver):
            receiver = f"({receiver})"
    elif _CTX_MARK in callee:
        return None
    else:
        receiver = callee
    if sorted(used) != list(range(len(captured))) or "" in slots:
        return None
    while slots and slots[-1] == "_":
        slots.pop()
    getattr(ir_function, "_inlined_closures", set()).add(expr.fun.findex.value)
    return f"{receiver}.bind({', '.join(slots)})"


def _inline_block_closure(
    expr: "IRBoundClosure",
    obj_str: str,
    extra_arg_count: int,
    code: Bytecode,
    ir_function: Optional[IRFunction],
) -> Optional[str]:
    """A closure over `this` whose body takes several statements, as the block lambda it came
    from: `n -> { ... }`. The helper's first parameter is the bound `this`."""
    obj_name = strip(obj_str)
    if ir_function is None or not (obj_name == "this" or re.fullmatch(r"[A-Za-z_]\w*", obj_name)):
        return None
    if obj_name == "this" and getattr(ir_function, "_force_static", False):
        return None
    helpers = getattr(ir_function, "_helper_irs", None)
    helper = helpers.get(expr.fun.findex.value) if helpers else None
    if helper is None:
        return None
    signature = helper.func.type.resolve(code).definition
    if not isinstance(signature, Fun) or len(signature.args) != extra_arg_count + 1:
        return None
    names = [local.name for local in helper.locals[: len(signature.args)]]
    if not names or any(
        isinstance(s, IRAssign) and isinstance(s.target, IRLocal) and s.target.name == names[0]
        for s in _all_statements(helper.block)
    ):
        return None
    text = _generate_function_pseudo(helper)
    lines = text.splitlines()
    open_at = next(
        (i for i, line in enumerate(lines) if line.rstrip().endswith("{") and "function " in line), None
    )
    if open_at is None or not lines[-1].strip() == "}":
        return None
    header = _function_header(lines[open_at])
    if header is None:
        return None
    parts = [part.strip() for part in _split_params(header.group(1))]
    declared = [part.split(":")[0].strip() for part in parts]
    if len(declared) != extra_arg_count + 1:
        return None
    returns = header.group(2)
    base = len(lines[open_at]) - len(lines[open_at].lstrip()) + 4
    body = [line[base:] if line.startswith(" " * base) else line.lstrip() for line in lines[open_at + 1 : -1]]
    if obj_name != "this" and strip(declared[0]) != obj_name:
        return None  # a closure over a local sees the very same variable
    pattern = re.compile(rf"(?<![\w.]){re.escape(strip(declared[0]))}(?!\w)")
    inner = disasm.outside_literals("\n".join(body), lambda chunk: _plain_sub(pattern, "this", chunk))
    if obj_name != "this":
        inner = "\n".join(body)
    getattr(ir_function, "_inlined_closures", set()).add(expr.fun.findex.value)
    # A function expression, typed like the declaration: an arrow takes its return type from its
    # first `return` and cannot be annotated.
    params = ", ".join(name if "{" in part else part for name, part in zip(declared[1:], parts[1:]))
    ret = f": {returns.strip()}" if returns and strip(returns.strip()) not in ("", "Void") else ""
    indented = "\n".join(("    " + line) if line else line for line in inner.splitlines())
    return f"function({params}){ret} {{\n{indented}\n}}"


def _enum_match_prefix(expr: IRBoolExpr, code: Bytecode, ir_function: Optional[IRFunction]) -> Optional[str]:
    """`e.match(Ctor(_, 0, Inner))` for `enumIndex(e) == K && e.param1 == 0 && enumIndex(e.param2) == J`.

    A pattern compiles to the constructor test followed by the payload comparisons and the
    nested constructor tests, in order. Only a leading run of such tests becomes the pattern;
    whatever follows stays a plain conjunction."""
    parts = conjuncts(expr)
    parsed = parse_enum_match(parts, code)
    if parsed is None or parsed[2] == 1:
        return None
    value, pattern, used = parsed
    rendered = (
        f"{_expression_to_haxe(value, code, ir_function)}.match({_enum_pattern_to_haxe(pattern, code, True)})"
    )
    for part in parts[used:]:
        rendered += f" && {_expr_to_haxe_with_precedence(part, code, ir_function, '&&')}"
    return rendered


def _forwarded_bind(
    expr: "IRBoundClosure", obj_str: str, code: Bytecode, ir_function: Optional[IRFunction]
) -> Optional[str]:
    """`Class.function.bind(..)` (or `Class.new.bind(..)`) when the helper a bound closure runs only
    forwards its parameters to that function: the bound value in one slot, the closure's own
    arguments (as `_`, in order) in the others."""
    helpers = getattr(ir_function, "_helper_irs", None)
    helper = helpers.get(expr.fun.findex.value) if helpers else None
    if helper is None:
        return None
    signature = helper.func.type.resolve(code).definition
    if not isinstance(signature, Fun):
        return None
    params = [local.name for local in helper.locals[: len(signature.args)]]
    statements = [s for s in helper.block.statements if not (isinstance(s, IRReturn) and s.value is None)]
    if len(statements) != 1:
        return None
    if isinstance(statements[0], IRReturn) and statements[0].value is not None:
        call = statements[0].value
    elif isinstance(statements[0], IRCall):
        call = statements[0]  # a void helper: the forwarded call is the whole body
    else:
        return None
    if isinstance(call, IRNew) and not call.constructor_args:
        return None
    args = (
        call.constructor_args if isinstance(call, IRNew) else call.args if isinstance(call, IRCall) else None
    )
    if args is None or not params or any(not isinstance(a, IRLocal) for a in args):
        return None
    names = [a.name for a in args if isinstance(a, IRLocal)]
    bound, unbound = params[0], params[1:]
    if names.count(bound) != 1 or [n for n in names if n != bound] != unbound:
        return None  # the bound value is used once, and the closure's own arguments keep their order
    slots = [obj_str if n == bound else "_" for n in names]
    while len(slots) > 1 and slots[-1] == "_":
        slots.pop()
    method = _instance_method(call, code)
    if names[0] == bound and method is not None:
        # The receiver is the bound value and the closure's arguments follow it in order. The compiler
        # keeps `obj.method.bind()` as an instance closure on the helper; a plain `obj.method` value is
        # built around a capture context instead.
        receiver = f"({obj_str})" if _is_lambda_text(obj_str) else obj_str
        rendered = f"{receiver}.{code.partial_func_name(method)}.bind()"
    else:
        callee = _forwarded_callee(call, code, ir_function)
        if callee is None:
            return None
        rendered = f"{callee}.bind({', '.join(slots)})"
    getattr(ir_function, "_inlined_closures", set()).add(expr.fun.findex.value)
    return rendered


def _forwarded_callee(call: IRExpression, code: Bytecode, ir_function: Optional[IRFunction]) -> Optional[str]:
    if isinstance(call, IRNew):
        return f"{disasm.type_to_haxe(disasm.type_name(code, call.get_type()))}.new"
    if (
        isinstance(call, IRCall)
        and isinstance(call.target, IRConst)
        and isinstance(call.target.value, Function)
        and call.call_type == IRCall.CallType.FUNC
    ):
        func = call.target.value
        abstract = abstracts.abstract_of_function(code, func)
        if abstract is not None and func.findex.value == abstract.constructor:
            return f"{_abstract_ref(abstract, code, ir_function)}.new"
        if abstract is not None and func.findex.value not in abstract.instance:
            return f"{_abstract_ref(abstract, code, ir_function)}.{code.partial_func_name(func)}"
        if abstract is None and _is_static_function(func, code):
            return _expression_to_haxe(call.target, code, ir_function)
    return None


def _generate_function_pseudo(ir_func: IRFunction) -> str:
    """Generates the Haxe pseudocode for a single function, without the class wrapper."""
    return _generate_function_pseudo_mapped(ir_func)[0]


def _propagate_nested_array_types(
    root: IRStatement, local_types: Dict[str, str], literal_arrays: Dict[str, str]
) -> None:
    """A local read out of an array of arrays (`t = rows[i]`, then `u = t`) is the inner array:
    where only its erased `Array<Dynamic>` was recovered it takes the element type of the outer."""
    links: List[Tuple[str, str, bool]] = []  # (target, source, element of source)
    pending: List[IRStatement] = [root]
    seen: Set[int] = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        pending.extend(node.get_children())
        if isinstance(node, IRAssign) and isinstance(node.target, IRLocal):
            source = _strip_casts(node.expr) if isinstance(node.expr, IRExpression) else None
            backing = _strip_casts(source.array) if isinstance(source, IRArrayAccess) else None
            if isinstance(backing, IRField) and backing.field_name == "array":
                backing = _strip_casts(backing.target)
            if isinstance(backing, IRLocal):
                links.append((node.target.name, backing.name, True))
            elif isinstance(source, IRLocal):
                links.append((node.target.name, source.name, False))
    held: Dict[str, str] = {}
    for _ in range(len(links) + 1):
        changed = False
        for target, source, element in links:
            of_source = held.get(source) or literal_arrays.get(source) or local_types.get(source, "")
            inner = (
                re.fullmatch(r"Array<(Array<.+>)>", of_source)
                if element
                else re.fullmatch(r"(Array<.+>)", of_source)
            )
            if (
                inner is not None
                and inner.group(1) != "Array<Dynamic>"
                and held.get(target) != inner.group(1)
            ):
                held[target] = inner.group(1)
                changed = True
        if not changed:
            break
    for target, annotation in held.items():
        if local_types.get(target) == "Array<Dynamic>":
            local_types[target] = annotation
    # The other way round: an inner array typed by its own uses says what the erased outer one holds.
    for target, source, element in links:
        inner_type = local_types.get(target, "")
        if (
            element
            and local_types.get(source) == "Array<Array<Dynamic>>"
            and inner_type.startswith("Array<")
            and inner_type != "Array<Dynamic>"
        ):
            local_types[source] = f"Array<{inner_type}>"


def _rename_locals_shadowing_parameters(ir_func: IRFunction) -> None:
    """A loop variable that carries a parameter's debug name (`for (p in ...)` beside the parameter `p`)
    is its own variable; declared at the top of the function it would hide the parameter for the
    whole body, so it gets a name of its own."""
    signature = ir_func.func.type.resolve(ir_func.code).definition
    if not isinstance(signature, Fun):
        return
    count = len(signature.args)
    params = {
        local.name
        for local in ir_func.all_locals
        if local.reg_idx is not None and local.reg_idx < count and local.name != "this"
    }
    loop_registers: Dict[str, Set[int]] = {}
    seen: Set[int] = set()
    pending: List[IRStatement] = [ir_func.block]
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        pending.extend(node.get_children())
        if isinstance(node, (IRForEachLoop, IRIntRangeLoop)):
            elem = node.elem
            if elem.reg_idx is not None and elem.reg_idx >= count and elem.name in params:
                loop_registers.setdefault(elem.name, set()).add(elem.reg_idx)
    if not loop_registers:
        return
    taken = {local.name for local in ir_func.all_locals}
    for name, registers in loop_registers.items():
        for reg in sorted(registers):
            number = 2
            while f"{name}{number}" in taken:
                number += 1
            new_name = f"{name}{number}"
            taken.add(new_name)
            for local in ir_func.all_locals:
                if local.reg_idx == reg and local.name == name:
                    local.name = new_name
            for node in _walk_locals(ir_func.block):
                if node.reg_idx == reg and node.name == name:
                    node.name = new_name


def _walk_locals(root: IRStatement) -> Iterator[IRLocal]:
    """Every IRLocal object in the tree, including a loop's element and a catch's binding."""
    seen: Set[int] = set()
    pending: List[IRStatement] = [root]
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        pending.extend(node.get_children())
        for value in vars(node).values():
            if isinstance(value, IRLocal):
                yield value
            elif isinstance(value, list):
                yield from (v for v in value if isinstance(v, IRLocal))


def _generate_function_pseudo_mapped(ir_func: IRFunction) -> Tuple[str, Dict[int, int]]:
    """Like _generate_function_pseudo, but also returns an opcode→line map (body-relative)."""
    code: Bytecode = ir_func.code
    func_core: Function = ir_func.func

    output_lines: List[str] = []
    base_indent = 0

    if isinstance(func_core, Native):
        native_name = func_core.name.resolve(code) if func_core.name else f"native{func_core.findex.value}"
        return f"// native stub: {native_name}", {}

    raw_name = code.partial_func_name(func_core)
    func_name_str = raw_name if raw_name and raw_name != "<none>" else f"f{func_core.findex.value}"
    func_name_str = getattr(ir_func, "_anon_name", func_name_str)
    is_constructor = func_name_str == "__constructor__"
    setattr(ir_func, "_is_constructor", is_constructor)
    if is_constructor:
        func_name_str = "new"
    static_kw = ""

    containing = getattr(ir_func, "_containing_class", None)
    if containing is None:
        containing = _containing_class_for(ir_func, code)
        if containing is not None:
            ir_func._containing_class = containing
    is_instance = containing is not None and ir_func in containing.methods
    if is_constructor:
        is_instance = True

    # Some bytecode has functions with no proto/field registration at all (no
    # debug name, not listed in any class's vtable) — e.g. the implicit
    # default-field-initializer body HL synthesizes for a class. There's no
    # name or class membership to look up, but if its first argument is `this`
    # (an Obj/Virtual instance type), render it as an unnamed instance method
    # of that class instead of bailing out into a contentless stub. Only do
    # this when the name itself was unresolvable too — a real static method
    # (e.g. String.__add__(a, b)) can legitimately take an Obj-typed first
    # parameter without being an instance method of that class.
    if containing is None and not is_instance and (not raw_name or raw_name == "<none>"):
        core_fun_type = func_core.type.resolve(code).definition
        if isinstance(core_fun_type, Fun) and core_fun_type.args:
            first_arg_type = core_fun_type.args[0].resolve(code)
            if isinstance(first_arg_type.definition, Obj):
                is_instance = True

    if getattr(ir_func, "_force_static", False):
        is_instance = False

    # An abstract's methods take `this` as their leading argument, and its
    # constructor is `_new`, every argument of which is a parameter.
    abstract = abstracts.abstract_of_function(code, func_core)
    abstract_constructor = False
    if abstract is not None and not getattr(ir_func, "_force_static", False):
        if func_core.findex.value == abstract.constructor:
            abstract_constructor = True
            func_name_str = "new"
            signature = func_core.type.resolve(code).definition
            if isinstance(signature, Fun):
                _abstract_constructor_body(ir_func, signature)
        elif func_core.findex.value in abstract.instance:
            is_instance = True
            for local in ir_func.all_locals:
                if local.reg_idx == 0:
                    local.name = "this"

    # A better way might be to just call disasm.is_static
    if not is_instance and not abstract_constructor:
        static_kw = "static "
        holder = _method_registry(code).get(func_core.findex.value)
        if (
            holder is not None
            and holder[0].is_static
            and _is_static_dynamic_method(code, holder[0], func_core, holder[1])
        ):
            static_kw = "static dynamic "

    override_kw = ""
    if is_instance and not is_constructor and containing is not None and abstract is None:
        if _method_overrides(func_name_str, containing, code):
            override_kw = "override "
        if _is_dynamic_method(code, containing.dynamic, func_core):
            override_kw += "dynamic "

    params_str_list = []
    return_type_str = "Void"
    variables: Dict[int, int] = {}
    returned_variable: Optional[int] = None
    variable_offset = 0
    class_param_generic = None
    class_param_bound = ""
    class_var_name = ""

    core_fun_type_def = func_core.type.resolve(code).definition
    if isinstance(core_fun_type_def, Fun):
        start_arg = 1 if is_instance or is_constructor else 0
        erased, narrowed = (
            _erased_parameters(code, containing.dynamic, func_name_str)
            if is_instance and not is_constructor and containing is not None
            else (set(), {})
        )
        variables, returned_variable = _own_type_variables(
            code, func_core, containing, func_name_str, is_instance
        )
        # A `Class<T>` parameter whose callers pass `Class<X>` and cast the result
        # to `X` is a type variable the erased `hl.Class` signature can't show
        # (`recovery.typeargs.class_param_generics`).
        class_param_generic = (
            typeargs.class_param_generics(code, func_core)
            if isinstance(core_fun_type_def, Fun) and not is_constructor
            else None
        )
        # Slots the method's first declaring class types with one of its type parameters.
        class_obj = (
            containing.dynamic if is_instance and not is_constructor and containing is not None else None
        )
        class_args = {
            i: text
            for i in range(len(core_fun_type_def.args) - start_arg)
            if (text := _method_slot_text(code, class_obj, func_name_str, i)) is not None
        }
        class_ret = _method_slot_text(code, class_obj, func_name_str)
        variables = {k: v for k, v in variables.items() if k - start_arg not in class_args}
        if class_ret is not None:
            returned_variable = None
        # The method's own type parameters are named past its class's.
        variable_offset = (
            len(class_generics(code).params(containing.dynamic)) if containing is not None else 0
        )
        if class_param_generic is not None:
            # A free Dynamic result cast to the class argument is this same
            # variable, not a second, independent return-only type parameter.
            if class_param_generic.returns_var and returned_variable not in variables.values():
                returned_variable = None
            used = set(variables.values())
            if returned_variable is not None:
                used.add(returned_variable)
            class_var_name = _type_variable_name(variable_offset + max(used, default=-1) + 1)
        for i, arg_type_idx in enumerate(core_fun_type_def.args[start_arg:]):
            arg_core_type = arg_type_idx.resolve(code)
            interface_erased = False
            arg_haxe_type_name = (
                narrowed[i]
                if i in narrowed
                else "Dynamic"
                if i in erased
                else disasm._haxe_annotation(code, arg_core_type)
            )
            if (
                class_param_generic is not None
                and start_arg + i == class_param_generic.param
                and class_var_name
            ):
                arg_haxe_type_name = f"Class<{class_var_name}>"
            elif i in class_args:
                arg_haxe_type_name = class_args[i]
            elif start_arg + i in variables:
                variable = _type_variable_name(variables[start_arg + i] + variable_offset)
                arg_haxe_type_name = (
                    variable if arg_core_type.kind.value == Type.Kind.DYN.value else f"Array<{variable}>"
                )
            elif i not in erased and i not in narrowed:
                if not (
                    is_instance
                    and containing is not None
                    and containing.dynamic is not None
                    and _declared_by_interface(code, containing.dynamic, func_name_str)
                ):
                    arg_haxe_type_name = typeargs.refine_map(
                        arg_haxe_type_name,
                        typeargs.value_type(code, ("r", func_core.findex.value, start_arg + i)),
                    )
                else:
                    interface_erased = True
                arg_haxe_type_name = interfaces.refine(
                    arg_haxe_type_name, code, ("r", func_core.findex.value, start_arg + i)
                )
                if (
                    arg_haxe_type_name == "Dynamic"
                    and disasm.type_name(code, arg_core_type) == "hl.BaseType"
                    and typeargs.is_enum_parameter(code, func_core.findex.value, start_arg + i)
                ):
                    arg_haxe_type_name = "Enum<Dynamic>"

            param_name = f"arg{i}"
            local_idx = start_arg + i
            if local_idx < len(ir_func.locals):
                # Use the reg's entry-point local, not a later split (e.g. param reused for super()).
                param_local = next(
                    (lc for lc in ir_func.all_locals if lc.reg_idx == local_idx), ir_func.locals[local_idx]
                )
                candidate = param_local.name
                if candidate and candidate != "this":
                    param_name = candidate
                elif candidate == "this" and getattr(ir_func, "_force_static", False):
                    # Lifted closure: rewrite all "this" locals for this reg to the new param name.
                    for loc in ir_func.all_locals:
                        if loc.reg_idx == local_idx and loc.name == "this":
                            loc.name = param_name
                # If the param's IRLocal has a recovered array element type,
                # render Array<T> instead of the erased Array<Dynamic>.
                chained = (
                    is_instance
                    and containing is not None
                    and (
                        _in_override_chain(code, containing.dynamic, func_name_str)
                        or (
                            containing.dynamic is not None
                            and _declared_by_interface(code, containing.dynamic, func_name_str)
                        )
                    )
                )
                if (
                    arg_haxe_type_name == "Array<Dynamic>"
                    and ir_func.locals[local_idx].array_elem_type is not None
                    and not chained
                ):
                    elem_type = ir_func.locals[local_idx].array_elem_type
                    assert elem_type is not None  # narrowed by the guard above
                    elem_haxe = disasm.boxed_element_annotation(code, elem_type)
                    arg_haxe_type_name = f"Array<{elem_haxe}>"
                if arg_haxe_type_name == "Array<Dynamic>":
                    # Declared erased (it may be the base's declaration); an array passed on to a typed
                    # parameter is cast.
                    erased_params = getattr(ir_func, "_erased_params", None)
                    if erased_params is None:
                        erased_params = set()
                        setattr(ir_func, "_erased_params", erased_params)
                    erased_params.add(param_name)
            elif func_core.has_debug and func_core.assigns:
                # Fallback to raw debug assigns if locals aren't available.
                arg_assigns = [a for a in func_core.assigns if a[1].value <= 0]
                if i < len(arg_assigns):
                    param_name = arg_assigns[i][0].resolve(code)

            if id(core_fun_type_def) in disasm._trace_signature_types(code)[1] and local_idx == 1:
                param_name = "?" + param_name
            elif (
                i + start_arg == len(core_fun_type_def.args) - 1
                and not param_name.startswith("?")
                and disasm._is_pos_infos(code, arg_core_type.definition)
            ):
                # The compiler fills a `haxe.PosInfos` parameter in at each call, so it is optional.
                param_name = "?" + param_name
            if interface_erased and (arg_haxe_type_name or "").startswith("haxe.ds."):
                erased_maps = getattr(ir_func, "_erased_map_params", None)
                if erased_maps is None:
                    erased_maps = set()
                    setattr(ir_func, "_erased_map_params", erased_maps)
                erased_maps.add(param_name)
            if re.fullmatch(r"Array<T\d*>", arg_haxe_type_name or ""):
                generic_arrays = getattr(ir_func, "_generic_array_params", None)
                if generic_arrays is None:
                    generic_arrays = set()
                    setattr(ir_func, "_generic_array_params", generic_arrays)
                generic_arrays.add(param_name)
            param_type_decl = f": {arg_haxe_type_name}" if arg_haxe_type_name else ""
            default = ir_func.default_args.get(local_idx)
            if default is not None:
                value, const = default
                value_type = disasm._haxe_annotation(code, value.get_type())
                param_type_decl = f": {value_type} = {_expression_to_haxe(const, code, ir_func)}"
            elif (
                is_instance
                and containing is not None
                and not arg_haxe_type_name.startswith("hl.Ref")
                and (chain_default := _chain_default(code, containing.dynamic, func_name_str, local_idx))
                is not None
            ):
                param_type_decl = f": {arg_haxe_type_name} = {chain_default}"
            elif (inherited := overriding_default_arg_regs(code, func_core).get(local_idx)) is not None:
                impl, load = inherited
                value_type = disasm._haxe_annotation(code, impl.regs[load.df["dst"].value].resolve(code))
                default_value = _expression_to_haxe(default_arg_value(code, load), code, ir_func)
                param_type_decl = f": {value_type} = {default_value}"
            params_str_list.append(f"{param_name}{param_type_decl}")

        ret_core_type = core_fun_type_def.ret.resolve(code)
        return_type_str = interfaces.refine(
            typeargs.refine_map(
                _return_annotation(code, func_core, ret_core_type),
                typeargs.value_type(code, ("ret", func_core.findex.value)),
            ),
            code,
            ("ret", func_core.findex.value),
        )
        if class_ret is not None:
            return_type_str = class_ret
        elif returned_variable is not None:
            return_type_str = _type_variable_name(returned_variable + variable_offset)
            # No parameter has the variable's type: what is returned is converted to it.
            setattr(ir_func, "_free_return", returned_variable not in variables.values())
        elif class_param_generic is not None and class_param_generic.returns_var and class_var_name:
            # The erased return type is the variable's bound.
            class_param_bound = "" if return_type_str == "Dynamic" else return_type_str
            return_type_str = class_var_name
            setattr(ir_func, "_free_return", True)

    # Constructors do not declare a return type in Haxe.
    if is_constructor or abstract_constructor:
        return_type_str = ""

    params_joined_str = ", ".join(_param_def(p, ir_func) for p in params_str_list)
    ret_decl = f": {return_type_str}" if return_type_str else ""
    constraints = typeargs.constraints(code, func_core) if variables else {}
    class_param_decl = ""
    if class_param_generic is not None and class_var_name:
        bound = f":{class_param_bound}" if class_param_bound else ""
        class_param_decl = f"{class_var_name}{bound}"
    type_params = (
        "<"
        + ", ".join(
            [
                *(
                    _type_variable_name(n + variable_offset) + _constraint_text(code, constraints.get(n))
                    for n in sorted(
                        {*variables.values(), *([] if returned_variable is None else [returned_variable])}
                    )
                ),
                *([class_param_decl] if class_param_decl else []),
            ]
        )
        + ">"
        if isinstance(core_fun_type_def, Fun)
        and (variables or returned_variable is not None or class_param_decl)
        else ""
    )
    access_kw = "public "
    # A `dynamic` function is rebound at run time, so Haxe refuses to also inline it.
    is_dynamic = "dynamic" in static_kw or "dynamic" in override_kw
    inline_kw = (
        "inline " if containing is not None and not is_dynamic and is_inline_template(code, func_core) else ""
    )
    member_meta = (
        _rtti_member_meta(code, getattr(containing, "dynamic", None), func_name_str, "static" in static_kw)
        if containing is not None
        else ""
    )
    func_header = f"{member_meta}{access_kw}{static_kw}{override_kw}{inline_kw}function {mark(func_name_str, SymbolRef.function(func_core.findex.value), True)}{type_params}({params_joined_str}){ret_decl} {{"
    output_lines.append(func_header)

    initial_declared_vars = {p.split(":")[0].strip().lstrip("?") for p in params_str_list}
    # For instance methods and constructors, register 0 is `this` — skip it.
    if (is_instance or is_constructor) and ir_func.locals:
        initial_declared_vars.add(ir_func.locals[0].name)
    if abstract_constructor:
        initial_declared_vars.add("this")

    # Classify locals: those with an unconditional first assignment can be declared
    # inline at that assignment site (`var x = expr;`); those without must be
    # pre-declared at the top of the function to avoid Haxe block-scoping errors
    # (the variable would otherwise be undefined at the point of first *use*).
    _separate_unrelated_same_names(ir_func.block)
    _rename_locals_shadowing_parameters(ir_func)
    local_types = _collect_locals(ir_func.block)
    # A name the function gives several types is declared Dynamic.
    setattr(ir_func, "_declared_dynamic", {name for name, kind in local_types.items() if kind == "Dynamic"})
    unused_static_aliases = _unused_static_aliases(ir_func.block, code)
    for name in unused_static_aliases:
        local_types.pop(name, None)
    _tag_map_allocations(ir_func.block, code, func_core.findex.value, ir_func.all_locals)
    literal_arrays = _literal_array_types(ir_func.block, code)
    literal_elements = _literal_element_types(ir_func.block, code)
    local_interfaces: Dict[str, Set[Optional[str]]] = {}
    map_values: Dict[str, Optional[str]] = {}
    defs_of_web: Dict[int, List[int]] = {}
    for index, web in getattr(ir_func, "_web_of_def", {}).items():
        defs_of_web.setdefault(web, []).append(index)
    # Variables the source named that share a register (the unnamed temporaries around them say nothing).
    names_by_reg: Dict[int, Set[str]] = {}
    for local in ir_func.all_locals:
        if local.reg_idx is not None and not re.fullmatch(r"var\d+", local.name):
            names_by_reg.setdefault(local.reg_idx, set()).add(local.name)
    webs_by_reg: Dict[Optional[int], Set[Optional[int]]] = {}
    for local in ir_func.all_locals:
        webs_by_reg.setdefault(local.reg_idx, set()).add(local.web)
    stored_values = _map_values_stored(
        ir_func.block,
        code,
        {
            local.name: found
            for local in ir_func.all_locals
            if local.reg_idx is not None
            and len(names_by_reg.get(local.reg_idx, ())) <= 1
            and (found := typeargs.value_type(code, ("r", func_core.findex.value, local.reg_idx))) is not None
        },
    )
    for local in ir_func.all_locals:
        if local.name in local_types and local.reg_idx is not None:
            node = ("r", func_core.findex.value, local.reg_idx)
            # What the register's values were stored as speaks for every variable that shares it,
            # so for no one: a Bool map and a String map in one register are not both Bool maps.
            held_value = (
                (typeargs.value_type(code, node) or stored_values.get(local.name))
                if len(names_by_reg.get(local.reg_idx, ())) <= 1
                else stored_values.get(local.name)
            )
            specific = stored_values.get(local.name)
            if held_value is not None and specific is not None:
                held_value = _more_specific_value(held_value, specific)
            local_types[local.name] = typeargs.refine_map(local_types[local.name], held_value)
            map_values.setdefault(local.name, held_value)
            proposed = typeargs.element_type(code, func_core, local.reg_idx)
            # Several variables can share one register and so its recovered element type; what a
            # literal assigned to this one holds is evidence of its own.
            held = literal_elements.get(local.name)
            if (
                proposed is not None
                and len(names_by_reg.get(local.reg_idx, ())) <= 1
                # A compiler temporary reused for unrelated values is one name over several
                # webs: what the register held elsewhere says nothing of this one.
                and not (re.fullmatch(r"var\d+", local.name) and len(webs_by_reg.get(local.reg_idx, ())) > 1)
                and not (held and held - {"?"} and held != {proposed})
            ):
                local_types[local.name] = typeargs.refine_array(local_types[local.name], proposed)
            if local.name in literal_arrays:
                local_types[local.name] = typeargs.refine_array(
                    local_types[local.name], literal_arrays[local.name][len("Array<") : -1]
                )
            regs = func_core.regs
            if local.reg_idx >= len(regs) or regs[local.reg_idx].resolve(code) is not local.get_type():
                local_interfaces.setdefault(local.name, set()).add(None)
                continue
            defs = defs_of_web.get(local.web, []) if local.web is not None else None
            interface = interfaces.local(code, func_core.findex.value, local.reg_idx, defs)
            local_interfaces.setdefault(local.name, set()).add(
                interface.name if interface is not None else None
            )
    for name, found in local_interfaces.items():
        # A name several registers share is declared once: only as what they all are.
        only = next(iter(found))
        if len(found) == 1 and only is not None:
            local_types[name] = typeargs.refine_map(disasm.type_to_haxe(only), map_values.get(name))
    _propagate_nested_array_types(ir_func.block, local_types, literal_arrays)
    setattr(ir_func, "_local_types", local_types)
    receiver_types = _virtual_receiver_static_types(ir_func, code)
    for name, haxe_type in receiver_types.items():
        if name in local_types:
            local_types[name] = haxe_type
    for name in getattr(ir_func, "_unboxed_captures", ()):
        boxed = re.fullmatch(r"Array<(.+)>", local_types.get(name, ""))
        if boxed is not None:
            local_types[name] = boxed.group(1)
    catch_locals = _collect_catch_local_names(ir_func.block)
    foreach_elem_names = _collect_foreach_elem_names(ir_func.block)
    # Haxe numbers captures by declaration order. A receiver first
    # mentioned inside a lambda may follow its other captured local.
    # Reserve a name before local declarations, then emit it only if used.
    alias = "_capturedThis"
    if (
        not is_instance
        or is_constructor
        or abstract_constructor
        or alias in initial_declared_vars
        or alias in local_types
        or any(local.name == alias for local in ir_func.all_locals)
    ):
        alias = None
    setattr(ir_func, "_receiver_alias", alias)
    setattr(ir_func, "_receiver_used", None)
    declaration_start = len(output_lines)
    inline_declarations: Dict[IRStatement, Tuple[str, str]] = {}  # stmt → (name, type_str)
    sunk_declarations: Dict[IRStatement, List[Tuple[str, str, Optional[str]]]] = {}
    with _memoized_local_reads():
        _plan_declarations(
            ir_func,
            local_types,
            initial_declared_vars,
            catch_locals,
            foreach_elem_names,
            inline_declarations,
            output_lines,
            sunk_declarations,
        )
    op_to_line: Dict[int, int] = {}
    setattr(ir_func, "_read_write_counts", None)
    setattr(ir_func, "_dead_pure_temps", None)
    body_lines = _generate_statements(
        ir_func.block.statements,
        code,
        ir_func,
        base_indent + 1,
        initial_declared_vars,
        inline_declarations=inline_declarations,
        op_to_line=op_to_line,
        base_offset=len(output_lines),
        sunk_declarations=sunk_declarations,
        unused_static_aliases=unused_static_aliases,
    )
    # Suppress trailing bare `return;` for Void functions and constructors — it's implicit.
    is_void_return = return_type_str in ("Void", "void") or is_constructor or abstract_constructor
    if is_void_return and body_lines and body_lines[-1].strip() == "return;":
        body_lines = body_lines[:-1]
    receiver = getattr(ir_func, "_receiver_used", None)
    setattr(ir_func, "_receiver_alias", None)
    setattr(ir_func, "_receiver_used", None)
    if receiver:
        output_lines.insert(
            declaration_start, "    " * (base_indent + 1) + f"var {alias}: {receiver} = this;"
        )
        op_to_line = {op: line + 1 for op, line in op_to_line.items()}
    output_lines.extend(body_lines)

    output_lines.append("}")

    return disasm.source_paths(_name_temporaries("\n".join(output_lines), ir_func, code)), op_to_line


_HAXE_KEYWORDS = disasm.HAXE_KEYWORDS
_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")


def _temporary_name_hint(expr: IRExpression, code: Bytecode) -> Optional[str]:
    """A source-like name for a compiler temporary holding `expr`: the field it reads, the getter or
    function it calls, the class it builds."""
    while isinstance(expr, IRCast):
        expr = expr.expr
    name: Optional[str] = None
    if isinstance(expr, IRField):
        name = expr.field_name
    elif isinstance(expr, IRCall):
        target = expr.target
        if isinstance(target, IRConst) and isinstance(target.value, Function):
            name = code.partial_func_name(target.value)
        elif isinstance(target, IRField):
            name = target.field_name
    elif isinstance(expr, IRBoundClosure):
        name = code.local_func_name(expr.fun)
    elif isinstance(expr, IRConst) and isinstance(expr.value, Function):
        name = code.local_func_name(expr.value)
    elif isinstance(expr, IRNew):
        name = disasm.type_name(code, expr.get_type()).rpartition(".")[2].lstrip("$")
        name = name[:1].lower() + name[1:] if name else None
    if not name or name.startswith("_") or name in ("<none>", "new", "toString"):
        return None
    if name.startswith("get_") or name.startswith("set_"):
        name = name[4:]
    elif len(name) > 3 and name.startswith("get") and name[3].isupper():
        name = name[3].lower() + name[4:]
    if not re.fullmatch(r"[a-z]\w*", name) or name in _HAXE_KEYWORDS:
        return None
    return name


def _qualified_hint(expr: IRExpression, hint: str, code: Bytecode) -> Optional[str]:
    """`hint` prefixed by what it is read off (`itemKind` for `item.kind`, `dataItem` for `Data.item`)."""
    while isinstance(expr, IRCast):
        expr = expr.expr
    receiver: Optional[IRExpression] = None
    if isinstance(expr, IRField):
        receiver = expr.target
    elif isinstance(expr, IRCall) and isinstance(expr.target, IRField):
        receiver = expr.target.target
    owner: Optional[str] = None
    if (
        isinstance(receiver, IRLocal)
        and receiver.name != "this"
        and not re.fullmatch(r"var\d+", receiver.name)
    ):
        owner = receiver.name
    elif isinstance(receiver, IRField) and re.fullmatch(r"[a-z]\w*", receiver.field_name):
        owner = receiver.field_name
    elif isinstance(receiver, IRConst) and isinstance(receiver.value, Type):
        simple = disasm.type_name(code, receiver.value).rpartition(".")[2].lstrip("$")
        owner = simple[:1].lower() + simple[1:] if simple else None
    if owner is None or owner.startswith("_"):
        return None
    candidate = owner + hint[:1].upper() + hint[1:]
    return candidate if re.fullmatch(r"[a-z]\w*", candidate) and candidate not in _HAXE_KEYWORDS else None


def _name_temporaries(text: str, ir_func: IRFunction, code: Bytecode) -> str:
    """Rename the function's compiler temporaries (`var17`) after what they hold, where that is
    clear: a temporary written once, from a field read, a call or a construction. A name is only
    taken when nothing in the function already uses it."""
    written: Dict[str, List[IRExpression]] = {}
    pending: List[IRStatement] = [ir_func.block]
    seen: Set[int] = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if (
            isinstance(node, IRAssign)
            and isinstance(node.target, IRLocal)
            and re.fullmatch(r"var\d+", node.target.name)
        ):
            written.setdefault(node.target.name, []).append(node.expr)
        pending.extend(node.get_children())
    if not written:
        return text
    taken = set(_IDENTIFIER.findall(text)) | _HAXE_KEYWORDS
    taken |= getattr(code, "_package_roots", None) or set()
    renames: Dict[str, str] = {}
    for old in sorted(written, key=lambda n: int(n[3:])):
        values = written[old]
        if len(values) != 1 or old not in taken:
            continue
        hint = _temporary_name_hint(values[0], code)
        if hint is None:
            continue
        name, number = hint, 1
        qualified = _qualified_hint(values[0], hint, code)
        if name in taken and qualified is not None:
            name = qualified
        while name in taken:
            number += 1
            name = f"{qualified or hint}{number}"
        taken.add(name)
        renames[old] = name
    if not renames:
        return text
    return re.sub(r"\bvar\d+\b", lambda m: renames.get(m.group(0), m.group(0)), text)


def _render_string_concat(expr: IRCall, code: Bytecode, ir_function: Optional[IRFunction]) -> Optional[str]:
    """Render a String.__add__ chain as Haxe.

    Dense chains (with several interpolated values) become single-quote string
    interpolation; otherwise a flat `a + b + c` without redundant parentheses.
    """
    operands = _flatten_string_concat(expr, code)
    if operands is None or len(operands) < 2:
        return None

    # Classify each operand as a string literal or a value to interpolate.
    # `+` and interpolation both stringify their operands, so the explicit
    # conversion HL inserted is noise — as long as one operand still makes
    # the expression a string concatenation rather than arithmetic.
    anchored = any(isinstance(operand, IRConst) and isinstance(operand.value, str) for operand in operands)
    # A non-conversion operand also types the chain as a string concatenation.
    typed_concat = anchored or any(not isinstance(operand, IRStringConvert) for operand in operands)
    parts: List[Tuple[str, Any]] = []  # (kind, payload); kind in {"lit", "val"}
    interp_count = 0
    # A leading int constant must stay a literal: `1 + 2 + ""` is arithmetic in Haxe. Once a
    # string literal precedes it, a bare int is stringified by the chain itself.
    started = False
    for index, operand in enumerate(operands):
        if isinstance(operand, IRConst) and isinstance(operand.value, str):
            parts.append(("lit", operand.value))
            started = True
            continue
        if typed_concat and isinstance(operand, IRStringConvert):
            operand = operand.value
        if (
            anchored
            and not started
            and isinstance(operand, IRConst)
            and not isinstance(operand.value, str)
            # A float prints differently in source (`0.0`) and as text (`0`).
            and operand.get_type().kind.value not in (Type.Kind.F32.value, Type.Kind.F64.value)
        ):
            text = _expression_to_haxe(operand, code, ir_function)
            following = operands[index + 1] if index + 1 < len(operands) else None
            if isinstance(following, IRConst) and isinstance(following.value, str):
                # `3 + ""` stringifies the int itself; quoting it would fold into a literal.
                parts.append(("val", (operand, text)))
                interp_count += 1
                continue
            parts.append(("lit", text))
            started = True
            continue
        simple = _expression_to_haxe(operand, code, ir_function)
        if isinstance(operand, (IRArithmetic, IRBoolExpr)):
            simple = f"({simple})"
        parts.append(("val", (operand, simple)))
        interp_count += 1

    # Use interpolation only for dense chains (multiple interpolated values) that start with
    # literal text. Haxe lowers `'${a} ...'` to `"" + a + ...`, so a leading value would add
    # an empty-string concat the original chain never had.
    starts_with_literal = parts[0][0] == "lit"
    # A string literal with an escape inside `${...}` is not lexed the way it is outside one.
    # (Nor is a brace inside a string of the code there.)
    braced_escape = any(
        "\\" in strip(payload[1]) or re.search(r"[\"'][^\"']*[{}]", strip(payload[1]))
        for kind, payload in parts
        if kind == "val"
    )
    if interp_count >= 2 and starts_with_literal and not braced_escape:
        return _render_interpolated(parts)

    # Otherwise: flat `a + b + c`, no redundant wrapping parentheses.
    rendered = []
    for kind, payload in parts:
        if kind == "lit":
            rendered.append('"' + disasm._escape_str(payload, '"') + '"')
        else:
            rendered.append(payload[1])
    return " + ".join(rendered)


def _enum_pattern_to_haxe(pattern: IREnumPattern, code: Bytecode, qualified: bool = False) -> str:
    enum = cast(Enum, pattern.enum_type.resolve(code).definition)
    construct = enum.constructs[pattern.constructor_index]
    name = disasm.enum_construct_name(code, enum, pattern.constructor_index)
    if enum.name.value == 0:
        name = f"{disasm._enum_name(code, enum)}.{name}"
    elif qualified:
        name = f"{destaticify(disasm._enum_name(code, enum))}.{name}"
    params = []
    for index in range(len(construct.params)):
        slot = pattern.slots.get(index)
        if isinstance(slot, IRConst):
            literal = _expression_to_haxe(slot, code, None)
            if (
                slot.const_type == IRConst.ConstType.FLOAT
                and construct.params[index].resolve(code).kind.value == Type.Kind.DYN.value
                and re.fullmatch(r"-?\d{1,9}\.0", strip(literal))
            ):
                literal = strip(literal)[
                    :-2
                ]  # a Dynamic payload compared with a whole number: the Int literal
            params.append(literal)
            continue
        params.append(
            _enum_pattern_to_haxe(slot, code, qualified)
            if isinstance(slot, IREnumPattern)
            else slot.name
            if isinstance(slot, IRLocal)
            else "_"
        )
    return f"{name}({', '.join(params)})" if params else name


def _local_names(ir_function: Optional[IRFunction]) -> Set[str]:
    """Every local name in `ir_function`: what a name chosen for a pattern variable must not shadow."""
    return {local.name for local in ir_function.all_locals} if ir_function is not None else set()


def _case_value_to_haxe(
    case_value: IRConst,
    enum_type: Optional["Enum"],
    code: Bytecode,
    ir_function: IRFunction,
    param_names: Optional[List[str]] = None,
) -> str:
    if enum_type and isinstance(case_value, IRConst) and isinstance(case_value.value, str):
        case_str = case_value.value
        for construct_index, construct in enumerate(enum_type.constructs):
            if construct.name.resolve(code) == case_value.value:
                params = (
                    param_names
                    if param_names
                    else disasm.enum_param_names(code, enum_type, construct_index, _local_names(ir_function))
                )
                # DAE may have dropped assignments for trailing params that go
                # unused, so the captured prefix can be shorter than the
                # constructor's arity. Haxe requires every constructor arg to
                # be matched, so pad the rest with `_` wildcards.
                if len(params) < len(construct.params):
                    params = params + ["_"] * (len(construct.params) - len(params))
                if params:
                    case_str = f"{case_str}({', '.join(params)})"
                break
        return case_str
    if enum_type and isinstance(case_value, IRConst) and case_value.const_type == IRConst.ConstType.INT:
        idx = int(case_value.value.value if hasattr(case_value.value, "value") else case_value.value)
        if idx < len(enum_type.constructs):
            construct = enum_type.constructs[idx]
            name = disasm.enum_construct_name(code, enum_type, idx)
            params = (
                param_names
                if param_names
                else disasm.enum_param_names(code, enum_type, idx, _local_names(ir_function))
            )
            if len(params) < len(construct.params):
                params = params + ["_"] * (len(construct.params) - len(params))
            if params:
                return f"{name}({', '.join(params)})"
            return name
        return _expression_to_haxe(case_value, code, ir_function)
    return _expression_to_haxe(case_value, code, ir_function)


def _rewrite_constructor_call(
    call: IRCall, code: Bytecode, ir_function: Optional[IRFunction]
) -> Optional[str]:
    """Rewrite a call to a static __constructor__ into Haxe syntax.

    - `__constructor__(new X())` -> `new X()`
    - `__constructor__(this)` inside a constructor -> `super()` or ``
    """
    if not call.args:
        return None
    arg = call.args[0]

    if not (isinstance(call.target, IRConst) and isinstance(call.target.value, Function)):
        return None
    func = call.target.value
    parts = _func_name_parts(func, code)
    if not parts:
        return None
    ctor_class_name = parts[0].lstrip("$")

    if isinstance(arg, IRNew):
        # The constructor wrapper is being applied to a freshly allocated
        # object; the Haxe `new` expression already includes the constructor.
        return _expression_to_haxe(arg, code, ir_function)

    if isinstance(arg, IRLocal) and ir_function is not None:
        # The receiver is a local defined by New earlier in the same block
        # (not inlined, e.g. because it's used again later). The New's own
        # rendering already reads as `new X(...)`, so this call is a
        # redundant second invocation of the constructor; drop it.
        defining = _find_defining_assignment(arg.name, ir_function.block)
        if isinstance(defining, IRAssign) and isinstance(defining.expr, IRNew):
            new_type_name = destaticify(disasm.type_name(code, defining.expr.get_type()))
            if new_type_name == ctor_class_name:
                return ""

    if (
        isinstance(arg, IRLocal)
        and arg.name in ("this", "var0")
        and ir_function is not None
        and getattr(ir_function, "_is_constructor", False)
    ):
        # Inside a constructor the first local is the implicit `this`.
        # Calling the superclass constructor becomes `super(...)`.
        containing = getattr(ir_function, "_containing_class", None)
        if containing:
            primary_obj = containing.dynamic if containing.dynamic else containing.static
            if primary_obj and primary_obj.super and primary_obj.super.value > 0:
                super_type = primary_obj.super.resolve(code)
                if isinstance(super_type.definition, Obj):
                    super_name = destaticify(super_type.definition.name.resolve(code))
                    if ctor_class_name == super_name:
                        rest_args = ", ".join(
                            _cast_erased_array(
                                a, _expression_to_haxe(a, code, ir_function), ir_function, code
                            )
                            for a in call.args[1:]
                        )
                        return f"super({rest_args})"
        return ""

    return None


def _widen_virtual_method_receiver(
    expr: IRCall, code: Bytecode, ir_function: Optional[IRFunction]
) -> Optional[str]:
    """`(recv : Declaring).method` when a CallMethod's receiver local is typed as a
    proper subclass of the class whose method-table slot was called.

    Haxe devirtualises `sub.method()` into a direct `Call` when `sub`'s static
    type does not override `method`; the original bytecode's `CallMethod`
    dispatched through the declaring class. Returns the callee text
    (`(recv : Declaring).method`), or None when no widening is needed or the
    shape is unrecognized.
    """
    if expr.call_type != IRCall.CallType.METHOD:
        return None
    target = expr.target
    if not (isinstance(target, IRField) and target.call_method_fun is not None):
        return None
    receiver = target.target
    if not (isinstance(receiver, IRLocal) and receiver.name != "this"):
        return None
    recv_def = receiver.get_type().definition
    if not isinstance(recv_def, Obj):
        return None
    fun = target.call_method_fun
    full = code.full_func_name(fun)
    if not full or "." not in full:
        return None
    decl_name, _method = full.rsplit(".", 1)
    decl_name = destaticify(decl_name)
    # The declaring Obj: the class half of the qualified name, resolved back to
    # a type so the ancestry check compares objects, not strings.
    owner = code.get_proto_owner(fun.findex.value)
    if owner is None:
        return None
    recv_obj = recv_def.dynamic if recv_def.is_static else recv_def
    decl_obj = owner.dynamic if owner.is_static else owner
    if recv_obj is None or decl_obj is None or recv_obj is decl_obj:
        return None
    if not _is_ancestor(code, decl_obj, recv_obj):
        return None
    recv_text = _expression_to_haxe(receiver, code, ir_function)
    if _needs_receiver_parens(recv_text):
        recv_text = f"({recv_text})"
    # A private std member keeps its `@:privateAccess` wrapper.
    access = f"({recv_text} : {decl_name}).{target.field_name}"
    return _std_private_access(access, decl_obj, target.field_name, code, ir_function)


def _try_instance_method_call(
    func: "Function",
    first_arg: IRExpression,
    code: Bytecode,
    ir_function: Optional[IRFunction] = None,
) -> Optional[str]:
    """If func is an instance method and first_arg is the `this` argument,
    return Haxe syntax `expr.methodName` for the call target.

    HL compiles `super.foo()` as a direct (non-virtual) call straight to the
    parent class's own implementation of `foo`, passing `this` as the first
    argument — the same shape as any other "call an instance method, passing
    its receiver as arg 0" pattern. The only way to tell it apart from a
    plain `this.foo()` is that the callee's declaring class differs from
    (and is an ancestor of) the *caller's* containing class: rendering it as
    `this.foo()` would dispatch virtually back to the override and (for a
    same-named override calling its parent, e.g. an overridden `toString`)
    recurse infinitely instead of reaching the parent's implementation.
    """
    parts = _func_name_parts(func, code)
    if not parts:
        return None
    class_name, method_name = parts
    # Static wrapper names like $PatchMe.main have a '$' prefix on the class.
    raw_owner = (code.full_func_name(func) or "").rsplit(".", 1)[0].rsplit(".", 1)[-1]
    if raw_owner.startswith("$") and not _is_std_function(func, code):
        # A user static that happens to take its own class first is not a method.
        return None
    class_name = class_name.lstrip("$")

    # Instance methods have the receiver as their first typed argument.
    fun_type = func.type.resolve(code).definition
    if not isinstance(fun_type, Fun) or not fun_type.args:
        return None
    first_arg_type = fun_type.args[0].resolve(code)
    first_arg_type_name = destaticify(disasm.type_name(code, first_arg_type))
    if first_arg_type_name != class_name:
        return None

    if (
        isinstance(first_arg, IRLocal)
        and first_arg.name == "this"
        and ir_function is not None
        and _is_super_call(class_name, ir_function, code)
    ):
        return f"super.{method_name}"

    arg_expr_str = _expression_to_haxe(first_arg, code, ir_function)
    if (
        isinstance(first_arg, IRCast)
        and first_arg.expr.get_type().kind.value == Type.Kind.DYN.value
        and isinstance(first_arg.get_type().definition, Obj)
    ):
        # A dynamic value (`Any`) has no fields to call; name the class it is used as.
        annotation = disasm._haxe_annotation(code, first_arg.get_type())
        arg_expr_str = f"({arg_expr_str} : {typeargs.refine_map(annotation, first_arg.map_value)})"
    elif _needs_receiver_parens(arg_expr_str):
        arg_expr_str = f"({arg_expr_str})"
    return f"{arg_expr_str}.{method_name}"


def _render_abstract_call(
    expr: IRCall,
    func: "Function",
    abstract: abstracts.Abstract,
    code: Bytecode,
    ir_function: Optional[IRFunction],
) -> str:
    """`_render_abstract_call_raw`, typed as the class the call is erased to: a std
    abstract's member that returns a class returns the abstract, which doesn't unify with
    its underlying class (`UInt8Array` into the `ArrayBufferViewImpl` a local holds)."""
    rendered = _render_abstract_call_raw(expr, func, abstract, code, ir_function)
    signature = func.type.resolve(code).definition
    if abstract.std and isinstance(signature, Fun) and func.findex.value != abstract.constructor:
        ret = signature.ret.resolve(code)
        if isinstance(ret.definition, Obj):
            return f"(cast ({rendered}) : {disasm._haxe_annotation(code, ret)})"
    return rendered


def _render_abstract_call_raw(
    expr: IRCall,
    func: "Function",
    abstract: abstracts.Abstract,
    code: Bytecode,
    ir_function: Optional[IRFunction],
) -> str:
    """A call to a member of an abstract, as source writes it: `new Name(..)`,
    `Name.member(..)`, or on a value `(value : Name).member(..)` / `.property`."""
    findex = func.findex.value
    args = [_expression_to_haxe(arg, code, ir_function) for arg in expr.args]
    method = code.partial_func_name(func)
    ref = _abstract_ref(abstract, code, ir_function)
    if findex == abstract.constructor:
        return f"new {ref}({', '.join(args)})"
    if findex not in abstract.instance or not expr.args:
        return f"{ref}.{method}({', '.join(args)})"
    accessor = abstract.accessor(findex)
    member = accessor[0].name if accessor is not None else method
    receiver = _abstract_receiver(expr.args[0], args[0], member, abstract, code, ir_function)
    if accessor is None:
        if abstract.module == "haxe.Int64" and method == "toString" and len(args) == 1:
            # The abstract's own `toString` is private; `toStr` is its public spelling.
            return f"haxe.Int64.toStr({args[0]})"
        return f"{receiver}{method}({', '.join(args[1:])})"
    if accessor[1]:
        return f"{receiver}{member} = {args[1]}"
    return f"{receiver}{member}"


def _abstract_receiver(
    value: IRExpression,
    rendered: str,
    member: str,
    abstract: abstracts.Abstract,
    code: Bytecode,
    ir_function: Optional[IRFunction],
) -> str:
    """What goes before `member` to reach it on `value`, dot included. The value has
    the underlying type, so it's checked as the abstract (`(v : Name).`), a cast that
    compiles to nothing; inside the abstract's own methods, `this` needs no prefix
    unless a local shadows the member."""
    if (
        isinstance(value, IRLocal)
        and value.name == "this"
        and ir_function is not None
        and isinstance(ir_function.func, Function)
        and abstracts.abstract_of_function(code, ir_function.func) is abstract
        and not any(local.name == member for local in ir_function.all_locals)
    ):
        return ""
    if (
        isinstance(value, IRCall)
        and isinstance(value.target, IRConst)
        and isinstance(value.target.value, Function)
        and value.target.value.findex.value == abstract.constructor
    ):
        return f"{rendered}."
    public = _PRIVATE_STD_ABSTRACT_PROPERTIES.get(abstract.path)
    if public is not None:
        owner, prop = public
        return f"new {owner}({rendered}).{prop}."
    type_args = abstract.type_args
    if type_args == "<Dynamic>":
        # A one-parameter std abstract over an array (`Rest<T>`) takes its element type
        # from the array: `Rest<Dynamic>` would read a typed array as an `Array<Dynamic>`.
        element = value
        while isinstance(element, IRCast):
            element = element.expr
        match = re.fullmatch(r"Array<(.+)>", disasm._haxe_annotation(code, element.get_type()))
        if match:
            type_args = f"<{match.group(1)}>"
            rendered = _expression_to_haxe(element, code, ir_function)
    if abstract.std and abstract.module.startswith("haxe.xml."):
        # `Xml` converts to `Access` only through its constructor: a check would not compile.
        return f"(cast {rendered} : {_abstract_ref(abstract, code, ir_function)}{type_args})."
    return f"({rendered} : {_abstract_ref(abstract, code, ir_function)}{type_args})."


def _needs_receiver_parens(text: str) -> bool:
    """Whether `text` has an operator outside brackets and strings, so `text.member` would bind to
    its last operand (`"a" + "b".indexOf(..)`)."""
    text = strip(text)  # a decision only: span markers are neither operators nor operands
    if re.match(r"\s*(?:[-!~]|cast\b|new\b)", text):
        return True
    # A bracket inside a string is no bracket: take the strings out before counting.
    text = re.sub(r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'", '""', text)
    depth = 0
    plain = []
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif depth == 0:
            plain.append(ch)
    outside = "".join(plain)
    return bool(re.search(r"\s(?:[-+*/%<>=!&|^?:]+|->|is)\s", outside))


def _wrap_receiver(text: str) -> str:
    """Parenthesise a rendered receiver unless it's a plain name or member chain."""
    return text if re.fullmatch(r"[\w.]+", strip(text)) else f"({text})"
