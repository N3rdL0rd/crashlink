"""
Recover erased Array<T> element types from usage.

HashLink types every object array as hl.types.ArrayObj / ArrayDyn, so the
bytecode carries no element-type info and decompiled declarations render
Array<Dynamic>. This recovers the element type from how the array is *used*
(element reads, element stores, array-literal allocation), propagates it
through field<->parameter assignments and call sites, and applies it to
local/param/field declarations so the recompiled source produces a typed
array (ArrayObj) instead of ArrayDyn.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, List, Optional, Set, Tuple, cast

if TYPE_CHECKING:
    from ..function import IRClass, IRFunction

from ... import disasm
from ...recovery import typeargs
from ...core import Bytecode, Fun, Function, Obj, Type, Virtual
from ..ir import (
    IRBlock,
    IRStatement,
    IRExpression,
    IRLocal,
    IRAssign,
    IRField,
    IRArrayAccess,
    IRArrayLiteral,
    IRBoundClosure,
    IRForEachLoop,
    IRNativeArrayNew,
    _get_type_in_code,
    IRCall,
    IRConst,
    IRCast,
    IRRef,
    IRRefNew,
    IRReturn,
)

# Type names that represent element-type-erased object arrays.
_ERASED_ARRAY_TYPES = {"hl.types.ArrayObj", "hl.types.ArrayDyn"}


def _array_type_name(typ: Type, code: Bytecode) -> Optional[str]:
    defn = typ.definition
    if isinstance(defn, Obj) and hasattr(defn, "name"):
        return defn.name.resolve(code)
    return None


def _is_erased_array(expr: IRExpression, code: Bytecode) -> bool:
    try:
        name = _array_type_name(expr.get_type(), code)
        # `slice`/`concat` are typed to return the erased base class; a local holding one is still
        # an `Array<T>` of its source's element type.
        return name in _ERASED_ARRAY_TYPES or (name == "hl.types.ArrayBase" and isinstance(expr, IRLocal))
    except Exception:
        return False


def _strip_cast(expr: IRExpression) -> IRExpression:
    while isinstance(expr, IRCast):
        expr = expr.expr
    return expr


def _uniform_element_type(elements: List[IRExpression], code: Bytecode) -> Optional[Type]:
    """Return the shared element type if all elements have the same non-erased
    type, else None (mixed literals are genuinely Array<Dynamic>)."""
    et: Optional[Type] = None
    for elem in elements:
        try:
            t = elem.get_type()
        except Exception:
            return None
        name = _array_type_name(t, code)
        if name in _ERASED_ARRAY_TYPES or t.kind.value in (
            Type.Kind.DYN.value,
            Type.Kind.VOID.value,
            Type.Kind.NULL.value,
        ):
            return None
        if et is None:
            et = t
        elif et != t:
            return None
    return et


def _class_name_of(expr: IRExpression, code: Bytecode) -> Optional[str]:
    """Return the Haxe class name of `expr`'s type, if it's an Obj."""
    try:
        typ = expr.get_type()
        defn = typ.definition
        if isinstance(defn, Obj) and hasattr(defn, "name"):
            return defn.name.resolve(code)
    except Exception:
        pass
    return None


def _called_function(expr: IRExpression) -> Optional[Function]:
    """The function a direct call invokes."""
    if (
        isinstance(expr, IRCall)
        and expr.call_type == IRCall.CallType.FUNC
        and isinstance(expr.target, IRConst)
        and isinstance(expr.target.value, Function)
    ):
        return expr.target.value
    return None


def _returned_elem_type(
    value: IRExpression, code: Bytecode, global_cache: Dict[Tuple[str, str], Type]
) -> Optional[Type]:
    value = _strip_cast(value)
    if isinstance(value, IRArrayLiteral):
        return value.recovered_elem_type or _uniform_element_type(value.elements, code)
    called = _called_function(value)
    if called is not None:
        return function_return_elem_type(code, called)
    return _array_element_type(value, code, global_cache)


def function_return_elem_type(code: Bytecode, func: Function) -> Optional[Type]:
    """The element type of the erased array `func` returns, recovered from its return statements.

    Computed from the function alone (and cached), so a caller in a class decompiled before the callee's
    gets the same answer as the callee's own declaration. `[]` returns say nothing; disagreeing ones leave
    the type erased."""
    cache = code._global_return_elem_types
    findex = func.findex.value
    if findex in cache:
        return cache[findex]
    cache[findex] = None  # a recursive call sees no evidence yet
    try:
        ret = func.resolve_fun(code).ret.resolve(code)
        if _array_type_name(ret, code) not in _ERASED_ARRAY_TYPES or not func.ops:
            return None
        # A closure is lifted to a helper whose locals get no recovery of their own; a typed return
        # would not match what its body declares.
        if code.partial_func_name(func) in (None, "", "<none>"):
            return None
        from ..function import IRFunction

        ir_func = IRFunction(code, func)
        global_cache = code._global_field_elem_types
        _walk_block(ir_func.block, code, set(), global_cache)
        _recover_wrapper_element_types(ir_func.block, code, global_cache)
    except Exception:
        return None
    found: List[Type] = []
    pending: List[IRStatement] = [ir_func.block]
    seen: Set[int] = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, IRReturn) and node.value is not None:
            elem = _returned_elem_type(node.value, code, global_cache)
            if elem is not None and not _is_uninformative(elem, code):
                found.append(elem)
        pending.extend(node.get_children())
    result = found[0] if found and all(t == found[0] for t in found) else None
    cache[findex] = result
    return result


def function_param_elem_types(code: Bytecode, func: Function) -> List[Optional[Type]]:
    """The element type of each erased array parameter of `func` (indexed like its arguments), recovered
    from the arguments its direct callers pass, in any class, or, without any, from what calls through
    the function type of the closures made of it pass.

    Only the callers are lifted, on demand (and cached), so a callee in a class rendered before or without
    its callers gets the same answer as the callers' evidence. Callers that disagree, or pass nothing
    informative (`[]`, a Dynamic array), leave the parameter erased."""
    cache = code._global_param_elem_types
    findex = func.findex.value
    if findex in cache:
        return cache[findex]
    fun = func.resolve_fun(code)
    result: List[Optional[Type]] = [None] * len(fun.args)
    cache[findex] = result  # a recursive call sees no evidence yet
    # Only ArrayObj (Array<T> of a non-basic T) is erased; an ArrayDyn parameter is already Array<Dynamic>.
    erased = [
        i
        for i, arg in enumerate(fun.args)
        if _array_type_name(arg.resolve(code), code) == "hl.types.ArrayObj"
    ]
    if not erased:
        return result
    from ..function import IRFunction

    evidence: Dict[int, List[Type]] = {i: [] for i in erased}
    for caller_index in code.callers_map().get(findex, []):
        caller = caller_index.resolve(code)
        if not isinstance(caller, Function) or not caller.ops:
            continue
        caller_ir = IRFunction(code, caller)
        global_cache = code._global_field_elem_types
        _walk_block(caller_ir.block, code, set(), global_cache)
        _recover_wrapper_element_types(caller_ir.block, code, global_cache)
        for call in _calls_in_block(caller_ir.block):
            if _called_function(call) is not func:
                continue
            for i in erased:
                if i < len(call.args):
                    elem = _returned_elem_type(call.args[i], code, global_cache)
                    if elem is not None and not _is_uninformative(elem, code):
                        evidence[i].append(elem)
    slots = disasm.erased_array_slots(code)
    for i in erased:
        found = evidence[i]
        if found and all(t == found[0] for t in found):
            result[i] = found[0]
        elif not found:
            # A closure's parameter: typed by what calls through its function type pass.
            result[i] = slots.get(("closure", findex, i))
    return result


def _calls_in_block(block: IRBlock) -> List[IRCall]:
    calls: List[IRCall] = []
    for stmt in block.statements:
        calls.extend(_collect_calls(stmt))
        for child in stmt.get_children():
            if isinstance(child, IRBlock):
                calls.extend(_calls_in_block(child))
    return calls


def _walk_block(
    block: IRBlock,
    code: Bytecode,
    visited: Set[int],
    global_cache: Dict[Tuple[str, str], Type],
) -> None:
    if id(block) in visited:
        return
    visited.add(id(block))
    for stmt in block.statements:
        _walk_statement(stmt, code, visited, global_cache)


def _is_uninformative(elem_type: Type, code: Bytecode) -> bool:
    """Dynamic/void element "evidence" says nothing.

    `Array<Dynamic>` is already what an unrecovered array renders as, and HL
    reads erased elements as Dyn all the time (any `arr[i]` feeding a Dynamic
    temp). Recording that would overwrite, or block, the concrete type the
    same array yields at a site where the compiler did type the element —
    leaving one declaration narrowed and another not. An element that is an
    erased array of its own would need its own element type; one that is an
    `Array<Dynamic>` (ArrayDyn) is exactly that.
    """
    if _array_type_name(elem_type, code) == "hl.types.ArrayObj":
        return True
    return elem_type.kind.value in (
        Type.Kind.DYN.value,
        Type.Kind.VOID.value,
        Type.Kind.NULL.value,
    )


def _record_array_source(
    expr: IRExpression,
    elem_type: Optional[Type],
    code: Bytecode,
    global_cache: Dict[Tuple[str, str], Type],
) -> None:
    """Record elem_type for the array that `expr` denotes (an IRLocal or IRField)."""
    if elem_type is None or _is_uninformative(elem_type, code):
        return
    if isinstance(expr, IRLocal):
        if _is_erased_array(expr, code):
            if expr.array_elem_type is None:
                expr.array_elem_type = elem_type
    elif isinstance(expr, IRField):
        try:
            arr_type = expr.get_type()
        except Exception:
            return
        if _array_type_name(arr_type, code) in _ERASED_ARRAY_TYPES:
            # A referenced class rendered later can pick up this field type.
            cls = _class_name_of(expr.target, code)
            # A field holding an ArrayDyn is declared `Array<Dynamic>` (or `Array<T>` of a generic class): what
            # one user does with it says nothing about the others.
            if cls is not None and _array_type_name(arr_type, code) != "hl.types.ArrayDyn":
                key = (cls, expr.field_name)
                previous = global_cache.get(key)
                global_cache[key] = (
                    elem_type if previous is None else _join_class_types(previous, elem_type, code)
                )
            else:
                try:
                    structure = expr.target.get_type().definition
                except Exception:
                    structure = None
                if isinstance(structure, Virtual):
                    _record_virtual_field_elem(code, structure, expr.field_name, elem_type)


def _record_virtual_field_elem(
    code: Bytecode, structure: Virtual, field_name: str, elem_type: Optional[Type]
) -> None:
    """Record the element type a structure's erased array field holds, from how the image uses it.

    `erased_array_slots` only sees the `alloc_array(T, n)` of arrays stored into the field;
    an array that only ever flows in through parameters or reads still has its element type
    in the `ToVirtual`/`SafeCast` the compiler puts on each element read, which is what
    `_record_array_source` was called with. Disagreeing uses leave the field erased."""
    if elem_type is None or _is_uninformative(elem_type, code):
        return
    slots = disasm.erased_array_slots(code)
    key = ("field", id(structure), field_name)
    existing = slots.get(key)
    if existing is None:
        slots[key] = elem_type
    elif code.type_index_of(existing.definition) != code.type_index_of(elem_type.definition):
        slots[key] = _get_type_in_code(code, "Dyn")


def _class_chain(typ: Type, code: Bytecode) -> List[Type]:
    """`typ` and its superclasses, nearest first (empty when it is not a class)."""
    chain: List[Type] = []
    seen: Set[int] = set()
    current: Optional[Type] = typ
    while current is not None and isinstance(current.definition, Obj) and id(current.definition) not in seen:
        seen.add(id(current.definition))
        chain.append(current)
        sup = current.definition.super
        current = sup.resolve(code) if sup.value >= 0 else None
    return chain


def _join_class_types(a: Type, b: Type, code: Bytecode) -> Type:
    """The element type that holds both: the nearer one when it is also a superclass of the other,
    else their nearest common superclass, else the later one (the old behaviour)."""
    if a.definition is b.definition:
        return b
    chain_a, chain_b = _class_chain(a, code), _class_chain(b, code)
    if not chain_a or not chain_b:
        return b
    in_b = {id(t.definition) for t in chain_b}
    for t in chain_a:
        if id(t.definition) in in_b:
            return t
    return b


def _walk_statement(
    stmt: IRStatement,
    code: Bytecode,
    visited: Set[int],
    global_cache: Dict[Tuple[str, str], Type],
) -> None:
    if isinstance(stmt, IRAssign):
        # Element read: `x = arr[i]` — the access's type is the element type.
        if isinstance(stmt.expr, IRArrayAccess):
            access = stmt.expr
            try:
                elem_type = access.get_type()
            except Exception:
                elem_type = None
            _record_array_source(access.array, elem_type, code, global_cache)
        # A call's result carries the element type its callee returns.
        called = _called_function(_strip_cast(stmt.expr))
        if called is not None and isinstance(stmt.target, (IRLocal, IRField)):
            _record_array_source(stmt.target, function_return_elem_type(code, called), code, global_cache)
        # Element write: `arr[i] = v` — v's type is the element type.
        if isinstance(stmt.target, IRArrayAccess):
            access = stmt.target
            val = _strip_cast(stmt.expr)
            try:
                value_type = val.get_type()
            except Exception:
                value_type = None
            _record_array_source(access.array, value_type, code, global_cache)
        # Array literal assigned to a local or field: recover elem type from
        # the allocation site's own type (e.g. `[]`'s alloc_array(Joint, 0))
        # or, failing that, from the literal's elements.
        if isinstance(stmt.target, (IRLocal, IRField)) and isinstance(stmt.expr, IRArrayLiteral):
            if _is_erased_array(stmt.target, code):
                lit = stmt.expr
                if lit.recovered_elem_type is not None:
                    _record_array_source(
                        stmt.target,
                        lit.recovered_elem_type,
                        code,
                        global_cache,
                    )
                elif lit.elements:
                    # Only infer when ALL elements share the same non-erased
                    # type — a mixed literal like [1, "two", 3.0] is
                    # genuinely Array<Dynamic>, not Array<first_element_type>.
                    et = _uniform_element_type(lit.elements, code)
                    if et is not None:
                        _record_array_source(stmt.target, et, code, global_cache)
    elif isinstance(stmt, IRForEachLoop):
        # `for (x in arr)` reads every element into x.
        _record_array_source(_strip_cast(stmt.array), stmt.elem.get_type(), code, global_cache)
    _record_cast_element_reads(stmt, code, global_cache)
    _record_element_pushes(stmt, code, global_cache)
    for child in stmt.get_children():
        if isinstance(child, IRBlock):
            _walk_block(child, code, visited, global_cache)


# Methods whose last argument is an element stored into the receiver array.
_ELEMENT_STORE_METHODS = {f"hl.types.ArrayObj.{method}" for method in ("push", "unshift")}


def _record_element_pushes(
    stmt: IRStatement, code: Bytecode, global_cache: Dict[Tuple[str, str], Type]
) -> None:
    """`arr.push(v)`: v's type is the element type, as for `arr[i] = v`."""
    for call in _collect_calls(stmt):
        function = _called_function(call)
        if (
            function is None
            or len(call.args) != 2
            or code.full_func_name(function) not in _ELEMENT_STORE_METHODS
        ):
            continue
        try:
            value_type = _strip_cast(call.args[1]).get_type()
        except Exception:
            continue
        if value_type.kind.value == Type.Kind.FUN.value:
            continue  # a bound closure's own type is its lifted function's, with the environment
        _record_array_source(_strip_cast(call.args[0]), value_type, code, global_cache)


# Methods whose result is one element of the receiver array.
_ELEMENT_READ_METHODS = {
    f"{cls}.{method}"
    for cls in ("hl.types.ArrayObj", "hl.types.ArrayDyn")
    for method in ("pop", "shift", "first", "last")
}

# Methods that store their last argument into the receiver array: method -> argument count.
_ELEMENT_WRITE_METHODS = {
    f"hl.types.ArrayObj.{method}": count for method, count in (("push", 2), ("unshift", 2), ("insert", 3))
}


def _record_cast_element_reads(
    stmt: IRStatement, code: Bytecode, global_cache: Dict[Tuple[str, str], Type]
) -> None:
    """`(T)arr[i]` and `(T)arr.pop()`: the cast says what type the erased element is used as.

    The read itself is Dynamic, so only the cast reveals the element type.
    An element read whose value is dereferenced in place (`f(arr[i].x)`, once
    the temp it was read into has been inlined) is evidence the same way
    `x = arr[i]` is: the field access only resolves statically on an element
    of the type HL read it as.
    """
    pending: List[IRStatement] = [stmt]
    while pending:
        node = pending.pop()
        if isinstance(node, IRBlock):
            continue
        if isinstance(node, IRCall) and isinstance(node.target, IRArrayAccess):
            # `arr[i](x)`: the called element's own type is the evidence `f = arr[i]; f(x)` is once the
            # temp it was read into is inlined.
            try:
                elem_type: Optional[Type] = node.target.get_type()
            except Exception:
                elem_type = None
            _record_array_source(node.target.array, elem_type, code, global_cache)
        if isinstance(node, IRField) and isinstance(node.target, IRArrayAccess):
            try:
                elem_type = node.target.get_type()
            except Exception:
                elem_type = None
            _record_array_source(node.target.array, elem_type, code, global_cache)
        if isinstance(node, IRCast):
            src = node.expr
            array: Optional[IRExpression] = None
            if isinstance(src, IRArrayAccess):
                array = src.array
            elif (
                isinstance(src, IRCall)
                and src.call_type == IRCall.CallType.FUNC
                and isinstance(src.target, IRConst)
                and isinstance(src.target.value, Function)
                and code.full_func_name(src.target.value) in _ELEMENT_READ_METHODS
                and src.args
            ):
                array = src.args[0]
            if array is not None:
                try:
                    cast_type = node.get_type()
                except Exception:
                    cast_type = None
                if cast_type is not None:
                    _record_array_source(_strip_cast(array), cast_type, code, global_cache)
        pending.extend(node.get_children())


def _array_element_type(
    expr: IRExpression, code: Bytecode, global_cache: Dict[Tuple[str, str], Type]
) -> Optional[Type]:
    expr = _strip_cast(expr)
    if isinstance(expr, IRLocal):
        return expr.array_elem_type
    if isinstance(expr, IRField):
        cls = _class_name_of(expr.target, code)
        if cls is not None:
            return global_cache.get((cls, expr.field_name))
        try:
            structure = expr.target.get_type().definition
        except Exception:
            return None
        if isinstance(structure, Virtual):
            # A structure's array field: typed by the arrays the image stores into it.
            return disasm.erased_array_slots(code).get(("field", id(structure), expr.field_name))
    return None


# Array methods whose result has the receiver's element type.
_ELEMENT_PRESERVING_METHODS = {
    f"{cls}.{method}"
    for cls in ("hl.types.ArrayObj", "hl.types.ArrayDyn")
    for method in ("copy", "slice", "concat", "splice", "filter")
}


def _array_origin(expr: IRExpression, code: Bytecode) -> IRExpression:
    """The array `expr` shares an element type with: itself, or the receiver of
    a `copy()`/`slice()`-style call."""
    expr = _strip_cast(expr)
    while (
        isinstance(expr, IRCall)
        and expr.call_type == IRCall.CallType.FUNC
        and isinstance(expr.target, IRConst)
        and isinstance(expr.target.value, Function)
        and expr.args
        and code.full_func_name(expr.target.value) in _ELEMENT_PRESERVING_METHODS
    ):
        expr = _strip_cast(expr.args[0])
    return expr


def _propagate_array_assignments(
    block: IRBlock,
    code: Bytecode,
    visited: Set[int],
    global_cache: Dict[Tuple[str, str], Type],
) -> None:
    """Array copies constrain both ends, including reads and writes of fields.

    Keep field identities class-qualified: a method can access arrays on
    several unrelated classes, and static owners retain their `$` prefix.
    """
    if id(block) in visited:
        return
    visited.add(id(block))
    for stmt in block.statements:
        if isinstance(stmt, IRAssign):
            tgt, src = _strip_cast(stmt.target), _array_origin(stmt.expr, code)
            if _is_erased_array(tgt, code) and _is_erased_array(src, code):
                src_elem = _array_element_type(src, code, global_cache)
                tgt_elem = _array_element_type(tgt, code, global_cache)
                if src_elem is not None and tgt_elem is None:
                    _record_array_source(tgt, src_elem, code, global_cache)
                elif tgt_elem is not None and src_elem is None:
                    _record_array_source(src, tgt_elem, code, global_cache)
        for child in stmt.get_children():
            if isinstance(child, IRBlock):
                _propagate_array_assignments(child, code, visited, global_cache)


def _is_instance_method(ir_func: "IRFunction") -> bool:
    if not ir_func.locals:
        return False
    return ir_func.locals[0].name == "this"


def _propagate_call_sites(
    block: IRBlock,
    code: Bytecode,
    visited: Set[int],
    name_to_irfunc: Dict[str, "IRFunction"],
    findex_to_irfunc: Dict[int, "IRFunction"],
    global_cache: Dict[Tuple[str, str], Type],
) -> None:
    if id(block) in visited:
        return
    visited.add(id(block))
    for stmt in block.statements:
        _propagate_calls_in_stmt(stmt, code, visited, name_to_irfunc, findex_to_irfunc, global_cache)


def _propagate_calls_in_stmt(
    stmt: IRStatement,
    code: Bytecode,
    visited: Set[int],
    name_to_irfunc: Dict[str, "IRFunction"],
    findex_to_irfunc: Dict[int, "IRFunction"],
    global_cache: Dict[Tuple[str, str], Type],
) -> None:
    for expr in _collect_calls(stmt):
        callee: Optional["IRFunction"] = None
        skip_args = 0
        if expr.call_type == IRCall.CallType.FUNC and isinstance(expr.target, IRConst):
            val = expr.target.value
            if isinstance(val, Function):
                callee = findex_to_irfunc.get(val.findex.value)
                _share_type_variable_elements(expr, val, code, global_cache)
        elif expr.call_type == IRCall.CallType.METHOD and isinstance(expr.target, IRField):
            # The receiver is the field's target, not the first argument.
            callee = name_to_irfunc.get(expr.target.field_name)
        if callee is None:
            continue
        is_instance = _is_instance_method(callee)
        # For FUNC calls to instance methods, args[0] is the receiver too
        # (CallThis/CallMethod lower to FUNC with the receiver as first arg).
        if is_instance and expr.call_type == IRCall.CallType.FUNC:
            skip_args = 1
        start_arg = 1 if is_instance else 0
        for i, arg in enumerate(expr.args[skip_args:], start=start_arg):
            # Forward: arg has elem type → set callee param.
            arg_elem: Optional[Type] = None
            if isinstance(arg, IRLocal) and arg.array_elem_type is not None:
                arg_elem = arg.array_elem_type
            elif isinstance(arg, IRField):
                # Field argument: look up the recovered elem type from the
                # global cache (e.g. `p1.joints` → Permut.joints → Joint).
                cls = _class_name_of(arg.target, code)
                if cls is not None:
                    arg_elem = global_cache.get((cls, arg.field_name))
            if arg_elem is not None and i < len(callee.locals):
                param_local = callee.locals[i]
                if param_local.array_elem_type is None and _is_erased_array(param_local, code):
                    param_local.array_elem_type = arg_elem
            # Reverse: the parameter also constrains local and field arguments.
            if i < len(callee.locals):
                param_local = callee.locals[i]
                if param_local.array_elem_type is not None and _is_erased_array(arg, code):
                    if isinstance(arg, IRLocal) and arg.array_elem_type is None:
                        arg.array_elem_type = param_local.array_elem_type
                    elif isinstance(arg, IRField):
                        cls = _class_name_of(arg.target, code)
                        if cls is not None:
                            global_cache.setdefault((cls, arg.field_name), param_local.array_elem_type)
    for child in stmt.get_children():
        if isinstance(child, IRBlock):
            _propagate_call_sites(child, code, visited, name_to_irfunc, findex_to_irfunc, global_cache)


def _share_type_variable_elements(
    call: IRCall, callee: Function, code: Bytecode, global_cache: Dict[Tuple[str, str], Type]
) -> None:
    """Arrays passed for `Array<T>` parameters of one type variable have the one element type:
    an array whose element type is unknown takes the type of another that has it."""
    groups: Dict[int, List[IRExpression]] = {}
    for position, number in typeargs.type_variables(code, callee).items():
        if position < len(call.args):
            groups.setdefault(number, []).append(_strip_cast(call.args[position]))
    for args in groups.values():
        known: Optional[Type] = None
        for arg in args:
            if isinstance(arg, IRArrayLiteral):
                known = arg.recovered_elem_type or _uniform_element_type(arg.elements, code)
            else:
                known = _array_element_type(arg, code, global_cache)
            if known is not None and not _is_uninformative(known, code):
                break
            known = None
        if known is None:
            continue
        signature = callee.type.resolve(code).definition
        for position, number in typeargs.type_variables(code, callee).items():
            arg = _strip_cast(call.args[position]) if position < len(call.args) else None
            if (
                arg is not None
                and not isinstance(arg, (IRLocal, IRField, IRArrayLiteral, IRConst))
                and _is_erased_array(arg, code)
                and _array_element_type(arg, code, global_cache) is None
                and isinstance(signature, Fun)
            ):
                # An array of unknown element type among typed ones doesn't unify with them.
                cast = IRCast(code, signature.args[position], arg)
                cast.untyped = True
                call.args[position] = cast
        for arg in args:
            if not _is_erased_array(arg, code):
                continue
            if isinstance(arg, IRLocal) and arg.array_elem_type is None:
                arg.array_elem_type = known
            elif isinstance(arg, IRField):
                owner = _class_name_of(arg.target, code)
                if owner is not None:
                    global_cache.setdefault((owner, arg.field_name), known)


def _collect_calls(stmt: IRStatement) -> List[IRCall]:
    """The calls the statement itself evaluates: in its value, condition, scrutinee or returned expression
    (not those of the blocks nested in it, which are statements of their own)."""
    calls: List[IRCall] = []
    if isinstance(stmt, IRExpression):
        _collect_calls_expr(stmt, calls)
    else:
        for child in stmt.get_children():
            if isinstance(child, IRExpression):
                _collect_calls_expr(child, calls)
    return calls


def _collect_calls_expr(expr: IRExpression, calls: List[IRCall]) -> None:
    if isinstance(expr, IRCall):
        calls.append(expr)
    for child in expr.get_children():
        if isinstance(child, IRExpression):
            _collect_calls_expr(child, calls)


def _recover_native_local_types(ir_func: "IRFunction", code: Bytecode) -> None:
    """A register declaration must cover every native-array value assigned to it.

    Allocation metadata belongs to the expression, not a reused register. A
    backing-field read has erased element type; mixing it with a typed alloc
    must not leave the allocation's narrower type on the shared declaration.
    """
    evidence: Dict[int, Optional[Type]] = {}
    targets: Dict[int, IRLocal] = {}
    pending: List[IRStatement] = [ir_func.block]
    visited: Set[int] = set()
    while pending:
        stmt = pending.pop()
        if id(stmt) in visited:
            continue
        visited.add(id(stmt))
        if isinstance(stmt, IRAssign) and isinstance(stmt.target, IRLocal):
            local = stmt.target
            if local.get_type().kind.value == Type.Kind.ARRAY.value:
                key = id(local)
                elem_type = stmt.expr.elem_type if isinstance(stmt.expr, IRNativeArrayNew) else None
                if key not in evidence:
                    evidence[key] = elem_type
                elif evidence[key] != elem_type:
                    evidence[key] = None
                targets[key] = local
        pending.extend(stmt.get_children())
    for key, local in targets.items():
        local.native_elem_type = evidence[key] or _get_type_in_code(code, "Dyn")


def _recover_param_elem_types(ir_func: "IRFunction", code: Bytecode) -> None:
    """Erased array parameters take the element type their callers (in any class) pass."""
    for index, elem in enumerate(function_param_elem_types(code, ir_func.func)):
        if elem is None or index >= len(ir_func.locals):
            continue
        local = ir_func.locals[index]
        if local.array_elem_type is None and _is_erased_array(local, code):
            local.array_elem_type = elem


def recover_closure_param_elem_types(ir_func: "IRFunction") -> None:
    """A lifted closure's erased array parameters, typed by what calls through its function type pass,
    and the locals they are copied into. Fields keep what their own classes recovered."""
    code = ir_func.code
    _recover_param_elem_types(ir_func, code)
    if any(local.array_elem_type is not None for local in ir_func.locals):
        _propagate_array_assignments(ir_func.block, code, set(), dict(code._global_field_elem_types))


def _is_arrayobj_alloc(expr: IRExpression, code: Bytecode) -> bool:
    """A call of the exact factory that installs and sizes its backing array."""
    if not isinstance(expr, IRCall) or expr.call_type != IRCall.CallType.FUNC or len(expr.args) != 1:
        return False
    if not isinstance(expr.target, IRConst) or not isinstance(expr.target.value, Function):
        return False
    return disasm.is_arrayobj_alloc(code, expr.target.value)


def _recover_wrapper_element_types(
    block: IRBlock, code: Bytecode, global_cache: Dict[Tuple[str, str], Type]
) -> None:
    """Forward allocation-site evidence, not a reused backing local's type.

    Definitions are snapshots of the value at each assignment. Control-flow
    boundaries discard them rather than guessing a reaching branch/iteration.
    A public array declaration is narrowed only when every assignment agrees.
    """
    evidence: Dict[IRLocal, Optional[Type]] = {}
    fields: Dict[Tuple[str, str], Optional[Type]] = {}
    # Two allocations that disagree about the element type force Dynamic; an
    # allocation that simply carries no element type (`[]`, a backing-storage
    # read) is silence, and must not outvote what a parameter, field or call
    # site later proves about the same array.
    conflicted: Set[IRLocal] = set()
    conflicted_fields: Set[Tuple[str, str]] = set()
    visited: Set[int] = set()
    candidates: Set[IRLocal] = set()
    field_candidates: Set[Tuple[str, str]] = set()
    referenced: Set[IRLocal] = set()
    pending: List[IRStatement] = [block]
    seen: Set[int] = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, (IRRef, IRRefNew)) and isinstance(node.target, IRLocal):
            referenced.add(node.target)
        pending.extend(node.get_children())

    def walk(current: IRBlock) -> None:
        if id(current) in visited:
            return
        visited.add(id(current))
        definitions: Dict[IRLocal, Type] = {}
        for stmt in current.statements:
            if isinstance(stmt, IRAssign):
                source = stmt.expr
                elem_type = None
                wrapper = _is_arrayobj_alloc(source, code)
                allocation = isinstance(source, IRArrayLiteral) or wrapper
                if isinstance(source, IRCall) and wrapper:
                    arg = source.args[0]
                    if isinstance(arg, IRNativeArrayNew):
                        elem_type = arg.elem_type
                    elif isinstance(arg, IRLocal):
                        elem_type = definitions.get(arg)
                elif isinstance(source, IRArrayLiteral):
                    elem_type = source.recovered_elem_type or _uniform_element_type(source.elements, code)
                if isinstance(stmt.target, IRLocal):
                    local = stmt.target
                    if _is_erased_array(local, code):
                        if allocation:
                            candidates.add(local)
                        if elem_type is not None:
                            if evidence.get(local) not in (None, elem_type):
                                conflicted.add(local)
                            evidence[local] = elem_type
                    # Kill aliases of the VM register as well as this IR name.
                    native_type = None
                    if isinstance(source, IRNativeArrayNew):
                        native_type = source.elem_type
                    elif isinstance(source, IRLocal):
                        native_type = definitions.get(source)
                    for previous in list(definitions):
                        if previous == local or previous.same_register(local):
                            del definitions[previous]
                    if native_type is not None and not any(
                        ref == local or ref.same_register(local) for ref in referenced
                    ):
                        definitions[local] = native_type
                elif isinstance(stmt.target, IRField) and _is_erased_array(stmt.target, code):
                    owner = _class_name_of(stmt.target.target, code)
                    if owner is not None:
                        key = (owner, stmt.target.field_name)
                        if allocation:
                            field_candidates.add(key)
                        if elem_type is not None:
                            if fields.get(key) not in (None, elem_type):
                                conflicted_fields.add(key)
                            fields[key] = elem_type
            children = [child for child in stmt.get_children() if isinstance(child, IRBlock)]
            if children:
                definitions.clear()
                for child in children:
                    walk(child)

    walk(block)
    for local in candidates:
        if local in conflicted:
            local.array_elem_type = _get_type_in_code(code, "Dyn")
        elif evidence.get(local) is not None:
            local.array_elem_type = evidence[local]
    for key in field_candidates:
        if key in conflicted_fields:
            global_cache[key] = _get_type_in_code(code, "Dyn")
            continue
        elem_type = fields.get(key)
        if elem_type is None:
            continue
        previous = global_cache.get(key)
        global_cache[key] = elem_type if previous in (None, elem_type) else _get_type_in_code(code, "Dyn")


def _recover_pushed_element_types(root: IRStatement, code: Bytecode) -> None:
    """`arr.push(v)`: v's type is the element type, when every value stored through the array's
    name has one and the same non-erased type (a push of a subclass or of a Dynamic value would
    leave the element type open)."""
    stored: Dict[str, List[Optional[str]]] = {}
    locals_by_name: Dict[str, List[IRLocal]] = {}
    sample: Dict[str, Type] = {}
    pending: List[IRStatement] = [root]
    seen: Set[int] = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, IRLocal) and _is_erased_array(node, code):
            locals_by_name.setdefault(node.name, []).append(node)
        if (
            isinstance(node, IRCall)
            and node.call_type == IRCall.CallType.FUNC
            and isinstance(node.target, IRConst)
            and isinstance(node.target.value, Function)
            and _ELEMENT_WRITE_METHODS.get(code.full_func_name(node.target.value)) == len(node.args)
            and isinstance(_strip_cast(node.args[0]), IRLocal)
        ):
            array = cast(IRLocal, _strip_cast(node.args[0]))
            written = _strip_cast(node.args[-1])
            kinds = stored.setdefault(array.name, [])
            try:
                # A bound closure's own type still takes the environment it was bound to.
                written_type: Optional[Type] = (
                    None if isinstance(written, IRBoundClosure) else written.get_type()
                )
            except Exception:
                written_type = None
            if written_type is None or _is_uninformative(written_type, code):
                kinds.append(None)
            else:
                kinds.append(disasm._haxe_annotation(code, written_type))
                sample.setdefault(array.name, written_type)
        pending.extend(node.get_children())
    for name, kinds in stored.items():
        if len(set(kinds)) != 1 or kinds[0] is None:
            continue
        for local in locals_by_name.get(name, []):
            if local.array_elem_type is None:
                local.array_elem_type = sample[name]


def _share_same_named_elements(root: IRStatement, code: Bytecode) -> None:
    """One source variable can lift to several locals (a register reused, a split); they share one
    declaration, so an element type any of them recovered holds for the ones without evidence."""
    by_name: Dict[str, List[IRLocal]] = {}
    pending: List[IRStatement] = [root]
    seen: Set[int] = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, IRLocal) and _is_erased_array(node, code):
            by_name.setdefault(node.name, []).append(node)
        pending.extend(node.get_children())
    for group in by_name.values():
        known = {id(local.array_elem_type): local.array_elem_type for local in group if local.array_elem_type}
        if len(known) != 1:
            continue
        elem = next(iter(known.values()))
        for local in group:
            if local.array_elem_type is None:
                local.array_elem_type = elem


def recover_array_element_types(ir_class: "IRClass") -> None:
    """Recover Array<T> element types for fields, params, and locals of an IRClass."""
    code = ir_class.code

    global_cache: Dict[Tuple[str, str], Type] = code._global_field_elem_types

    methods = ir_class.static_methods + ir_class.methods
    for ir_func in methods:
        if not hasattr(ir_func, "block"):
            continue
        visited: Set[int] = set()
        _walk_block(ir_func.block, code, visited, global_cache)
        _recover_wrapper_element_types(ir_func.block, code, global_cache)
        _recover_pushed_element_types(ir_func.block, code)
        _share_same_named_elements(ir_func.block, code)

    name_to_irfunc: Dict[str, "IRFunction"] = {}
    findex_to_irfunc: Dict[int, "IRFunction"] = {}
    for ir_func in methods:
        fname = code.partial_func_name(ir_func.func)
        if fname:
            name_to_irfunc[fname] = ir_func
        findex_to_irfunc[ir_func.func.findex.value] = ir_func

    for ir_func in methods:
        if hasattr(ir_func, "block"):
            _recover_native_local_types(ir_func, code)
            _recover_param_elem_types(ir_func, code)

    # Field copies and calls form chains across methods. Iterate to a fixed
    # point so declaration types do not depend on the method traversal order.
    previous_count = -1
    while True:
        recovered_count = len(global_cache) + sum(
            local.array_elem_type is not None for ir_func in methods for local in ir_func.locals
        )
        if recovered_count == previous_count:
            break
        previous_count = recovered_count
        for ir_func in methods:
            if not hasattr(ir_func, "block"):
                continue
            _propagate_array_assignments(ir_func.block, code, set(), global_cache)
            _propagate_call_sites(ir_func.block, code, set(), name_to_irfunc, findex_to_irfunc, global_cache)

    # Only publish fields belonging to this class; foreign fields stay in the
    # class-qualified cache for their own declarations to consume later.
    owners = {obj.name.resolve(code) for obj in (ir_class.dynamic, ir_class.static) if obj is not None}
    ir_class.field_elem_types = {
        fname: etype for (owner, fname), etype in global_cache.items() if owner in owners
    }
