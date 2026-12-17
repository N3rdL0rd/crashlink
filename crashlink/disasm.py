"""
Human-readable disassembly of opcodes and utilities to work at a relatively low level with HashLink bytecode.
"""

from __future__ import annotations

import re
import weakref
from collections import OrderedDict
from typing import Any, Callable, Iterable, Iterator, List, Optional, Dict, Tuple

try:
    from tqdm import tqdm

    USE_TQDM = True
except ImportError:
    USE_TQDM = False


from .core import (
    Abstract,
    Bytecode,
    DynObj,
    Fun,
    Function,
    Native,
    Null,
    Obj,
    Opcode,
    Packed,
    Ref,
    Reg,
    Type,
    Virtual,
    Void,
    fileRef,
    tIndex,
    Enum,
    destaticify,
    is_static_name,
)
from .opcodes import opcodes
from .recovery import typeinit
from .recovery.metadata import is_serializable_virtual
from .stdlib.types import STD_TYPES, STD_WRAPPED


# Kinds of Haxe's basic value types, which can't hold null.
_BASIC_KINDS = frozenset(
    kind.value
    for kind in (
        Type.Kind.VOID,
        Type.Kind.U8,
        Type.Kind.U16,
        Type.Kind.I32,
        Type.Kind.I64,
        Type.Kind.F32,
        Type.Kind.F64,
        Type.Kind.BOOL,
    )
)


def _enum_name(code: Bytecode, definition: Enum) -> str:
    if definition.name.value != 0:
        return definition.name.resolve(code)
    # Anonymous capture contexts have no global (the stored value is zero),
    # so only their type-table identity distinguishes different environments.
    # (type_index_of is cached: this runs for every enum-typed expression rendered.)
    index = code.type_index_of(definition)
    if index is not None:
        return f"__ClosureCtx_{index}"
    raise ValueError("Anonymous enum definition is not in the bytecode type table")


def enum_construct_name(code: Bytecode, definition: Enum, index: int) -> str:
    """A constructor's name. The one constructor of an anonymous capture
    context has none, so it gets one that Haxe accepts."""
    construct = definition.constructs[index]
    # Its name index is 0, which reads as the table's first string (not necessarily empty,
    # and `String` would shadow the type inside the module).
    if definition.name.value == 0 and construct.name.value == 0:
        return "Ctx"
    return construct.name.resolve(code) or "Ctx"


HAXE_KEYWORDS = frozenset(
    "abstract break case cast catch class continue default do dynamic else enum extends extern false final for "
    "function if implements import in inline interface macro new null operator overload override package "
    "private public return static super switch this throw true try typedef untyped using var while".split()
)


def enum_param_names(code: Bytecode, definition: Enum, index: int, avoid: Iterable[str] = ()) -> List[str]:
    """Names for a constructor's parameters when a pattern has to bind them itself: the names the
    bytecode records (version 7+), or `argN` for a parameter with no usable name. A recorded name
    that isn't a plain identifier, is a keyword, repeats, or is in `avoid` (a local the case body
    could also mean) falls back to `argN`."""
    construct = definition.constructs[index]
    taken = set(avoid)
    names: List[str] = []
    for i in range(len(construct.params)):
        name = construct.param_name(code, i)
        if name is None or not re.fullmatch(r"[A-Za-z_]\w*", name) or name in HAXE_KEYWORDS or name in taken:
            name = f"arg{i}"
        taken.add(name)
        names.append(name)
    return names


def type_name(code: Bytecode, typ: Type) -> str:
    """
    Generates a human-readable name for a type.
    """
    typedef = type(typ.definition)
    defn = typ.definition

    if isinstance(defn, Obj):  # a `@:struct` class is an Obj too
        return defn.name.resolve(code)
    elif typedef == Virtual and isinstance(defn, Virtual):
        fields = []
        for field in defn.fields:
            fields.append(field.name.resolve(code))
        return f"Virtual[{', '.join(fields)}]"
    elif typedef == Enum and isinstance(defn, Enum):
        return _enum_name(code, defn)
    return typedef.__name__


def type_summary(code: Bytecode, index: int) -> str:
    """One-line description of type t@index, e.g. 'fun(Foo) -> Bar' or 'class my.pack.Foo'."""
    defn = code.types[index].definition

    if isinstance(defn, Obj):
        return f"class {defn.name.resolve(code)}"
    if isinstance(defn, Enum):
        return f"enum {defn.name.resolve(code)}"
    if isinstance(defn, Virtual):
        return "virtual"
    if isinstance(defn, Fun):
        args = ", ".join(type_name(code, a.resolve(code)) for a in defn.args)
        ret = type_name(code, defn.ret.resolve(code))
        return f"fun({args}) -> {ret}"
    if isinstance(defn, Abstract):
        return f"abstract {defn.name.resolve(code)}"
    if isinstance(defn, Ref):
        return f"ref -> {type_name(code, defn.type.resolve(code))}"
    if isinstance(defn, Null):
        return f"null of {type_name(code, defn.type.resolve(code))}"
    if isinstance(defn, Packed):
        return f"packed of {type_name(code, defn.inner.resolve(code))}"
    return type_name(code, code.types[index])


def type_users(code: Bytecode, index: int) -> List[str]:
    """Everything whose declared type is Fun t@index: functions/natives with this
    signature, fields typed as this Fun, globals typed as this Fun, and any opcode-level
    references (closures, calls) picked up by the xref index."""
    out: List[str] = []

    for func in code.functions:
        if func.type.value == index:
            out.append(f"  function {func_header(code, func)}")
    for native in code.natives:
        if native.type.value == index:
            out.append(f"  native {native.lib.resolve(code)}.{native.name.resolve(code)}")

    for ti, typ in enumerate(code.types):
        defn = typ.definition
        if isinstance(defn, (Obj, Virtual)):
            for field in defn.fields:
                if field.type.value == index:
                    owner = getattr(defn, "name", None)
                    owner_name = owner.resolve(code) if owner is not None else f"t@{ti}"
                    out.append(f"  field {owner_name}.{field.name.resolve(code)}")

    for gi, gtype in enumerate(code.global_types):
        if gtype.value == index:
            out.append(f"  global g@{gi}")

    xi = code.xref_index()
    for ref in xi.type_refs(index):
        if ref.source_kind.value == "function":
            label = func_header(code, code.get_findex_map()[ref.source_index])
        else:
            label = f"{ref.source_kind.value}@{ref.source_index}"
        out.append(f"  {ref.ref_kind.value} in {label}")

    return out


def describe_type(code: Bytecode, index: int) -> str:
    """Render a human-readable layout for type t@index: fields, methods, enum
    constructs, vtable slots, or (for Fun types) everything that uses it."""
    typ = code.types[index]
    defn = typ.definition
    lines = [f"t@{index}  {type_summary(code, index)}  ({defn.__class__.__name__})"]

    if isinstance(defn, Obj):
        if defn.super is not None and defn.super.value >= 0:
            try:
                lines.append(f"extends {type_name(code, defn.super.resolve(code))}")
            except Exception:
                lines.append(f"extends t@{defn.super.value}")
        lines.append("")
        lines.append("Fields:")
        if defn.fields:
            for field in defn.fields:
                try:
                    ft = type_name(code, field.type.resolve(code))
                except Exception:
                    ft = f"t@{field.type.value}"
                lines.append(f"  {field.name.resolve(code)}: {ft}")
        else:
            lines.append("  (none)")
        lines.append("")
        lines.append("Protos (instance methods):")
        if defn.protos:
            for proto in defn.protos:
                header = func_header(code, proto.findex.resolve(code))
                lines.append(f"  {header.replace(' static ', ' ')}")
        else:
            lines.append("  (none)")
        lines.append("")
        lines.append("Bindings (static methods):")
        if defn.bindings:
            for binding in defn.bindings:
                lines.append(f"  {func_header(code, binding.findex.resolve(code))}")
        else:
            lines.append("  (none)")

    elif isinstance(defn, Enum):
        # Stored as the global index plus one; 0 means none.
        lines.append(f"global: g@{defn._global.value - 1}" if defn._global.value > 0 else "global: none")
        lines.append("")
        lines.append(f"Constructs ({defn.nconstructs.value}):")
        if defn.constructs:
            for i, construct in enumerate(defn.constructs):
                if construct.params:
                    params = ", ".join(type_name(code, p.resolve(code)) for p in construct.params)
                    lines.append(f"  {i}: {construct.name.resolve(code)}({params})")
                else:
                    lines.append(f"  {i}: {construct.name.resolve(code)}")
        else:
            lines.append("  (none)")

    elif isinstance(defn, Virtual):
        lines.append("Fields:")
        for field in defn.fields:
            try:
                ft = type_name(code, field.type.resolve(code))
            except Exception:
                ft = f"t@{field.type.value}"
            lines.append(f"  {field.name.resolve(code)}: {ft}")

    elif isinstance(defn, Fun):
        lines.append("")
        lines.append("Used by:")
        users = type_users(code, index)
        lines.extend(users if users else ["  (nothing found)"])

    return "\n".join(lines)


#: Standard-library types declared in another type's module, by bytecode name. Source
#: must name them through that module (`Type.ValueType`, not `ValueType`). Private types
#: are rewritten by `_PRIVATE_TYPE_PATH`, and `StdTypes` is imported everywhere.
_STD_MODULE_PATHS = {
    name: source
    for name, source in STD_TYPES.items()
    if name != source and not re.search(r"(^|\.)_", name) and not source.startswith("StdTypes.")
}
_PRIVATE_TYPE_PATH = re.compile(r"(?<![\w.])((?:[a-z_]\w*\.)*)_([A-Z]\w*)\.([A-Z]\w*)")
_STD_MODULE_TYPE = re.compile(
    r"(?<![\w.])("
    + "|".join(re.escape(name) for name in sorted(_STD_MODULE_PATHS, key=len, reverse=True))
    + r")(?![\w])"
)
_STRING_LITERAL = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'")


def source_paths(text: str) -> str:
    """Rewrite type paths in rendered code to the ones source uses: a private type
    `pkg._Mod.T` (its bytecode name) is `pkg.Mod.T`, and a std type declared in another
    type's module goes through it (`ValueType` is `Type.ValueType`). String literals are
    left alone."""

    def fix(code: str) -> str:
        code = _PRIVATE_TYPE_PATH.sub(r"\1\2.\3", code)
        return _STD_MODULE_TYPE.sub(lambda m: _STD_MODULE_PATHS[m.group(1)], code)

    return outside_literals(text, fix)


def outside_literals(text: str, fix: Callable[[str], str]) -> str:
    """Apply `fix` to the code of `text` between its string literals."""
    out = []
    last = 0
    for literal in _STRING_LITERAL.finditer(text):
        out.append(fix(text[last : literal.start()]))
        out.append(_fix_interpolations(literal.group(0), fix))
        last = literal.end()
    out.append(fix(text[last:]))
    return "".join(out)


def _fix_interpolations(literal: str, fix: Callable[[str], str]) -> str:
    """Apply `fix` to the `${code}` inside a single-quoted literal: that is code, not text."""
    if not literal.startswith("'") or "${" not in literal:
        return literal
    out = []
    i = 0
    while i < len(literal):
        start = literal.find("${", i)
        if start < 0:
            break
        depth, j, quote = 1, start + 2, ""
        while j < len(literal) and depth:
            ch = literal[j]
            if quote:
                if ch == "\\":
                    j += 1
                elif ch == quote:
                    quote = ""
            elif ch in "\"'":
                quote = ch
            else:
                depth += {"{": 1, "}": -1}.get(ch, 0)
            j += 1
        if depth:
            break  # the literal was cut short by a quote inside the code: leave it be
        out.append(literal[i : start + 2])
        out.append(outside_literals(literal[start + 2 : j - 1], fix))
        out.append("}")
        i = j
    out.append(literal[i:])
    return "".join(out)


#: Generic std classes by bytecode name, with how many type parameters source must give.
_STD_GENERIC_PARAMS = {
    "haxe.ds.BalancedTree": 2,
    "haxe.ds.GenericCell": 1,
    "haxe.ds.GenericStack": 1,
    "haxe.ds.List": 1,
    "haxe.ds.Option": 1,
    "haxe.ds.Either": 2,
    "haxe.ds.TreeNode": 2,
    "haxe.IMap": 2,
    "haxe.iterators.ArrayIterator": 1,
    "haxe.iterators.ArrayKeyValueIterator": 1,
    "haxe.iterators.DynamicAccessIterator": 1,
    "haxe.iterators.DynamicAccessKeyValueIterator": 1,
    "haxe.iterators.MapKeyValueIterator": 2,
    "hl.NativeArrayIterator": 1,
    "hl.NativeArrayKeyValueIterator": 1,
    "hl.types.ArrayObjIterator": 1,
    "hl.types.BytesIterator": 1,
    "sys.thread.Deque": 1,
    "sys.thread.Tls": 1,
}


def type_to_haxe(type: str) -> str:
    """
    Maps internal HashLink type names to Haxe type names.
    """
    # Static storage objects are class values, not instances. Dynamic keeps
    # their static fields accessible when the compiler materializes an alias.
    if is_static_name(type):
        return "Dynamic"
    mapping = {
        "I32": "Int",
        "F64": "Float",
        "F32": "Single",
        "U16": "hl.UI16",
        "UI16": "hl.UI16",
        "Bytes": "hl.Bytes",
        "Dyn": "Dynamic",
        "DynObj": "Dynamic",
        "Fun": "Dynamic",
        "TypeType": "hl.Type",
        "hl.Class": "Class<Dynamic>",
        # `Enum<T>` and the runtime types of Int/Float/Bool/Dynamic share this one class.
        "hl.BaseType": "Dynamic",
    }
    if type.startswith("hl.types.ArrayBytes_"):
        suffix = type[len("hl.types.ArrayBytes_") :]
        element_map = {
            "Int": "Int",
            "Float": "Float",
            "Bool": "Bool",
            "hl_F32": "Single",
            "Single": "Single",
            "hl_UI16": "hl.UI16",
        }
        return f"Array<{element_map.get(suffix, 'Dynamic')}>"
    if type in ("hl.types.ArrayObj", "hl.types.ArrayDyn"):
        return "Array<Dynamic>"
    # HL erases Map<K,V>'s value type; these stay generic in Haxe source
    if type in ("haxe.ds.StringMap", "haxe.ds.IntMap"):
        return f"{type}<Dynamic>"
    if type in ("haxe.ds.ObjectMap", "haxe.ds.EnumValueMap"):
        return f"{type}<Dynamic,Dynamic>"
    if type == "Array":
        return "hl.NativeArray<Dynamic>"
    if type in ("Function", "Native"):
        return "Dynamic"
    if type == "Null":
        return "Dynamic"
    if type.startswith("Virtual["):
        return "Dynamic"
    params = _STD_GENERIC_PARAMS.get(type)
    if params:
        # HL erases type parameters; source still has to supply them.
        return f"{type}<{', '.join(['Dynamic'] * params)}>"
    return destaticify(mapping.get(type, type))


_trace_type_cache: Dict[int, Tuple[Any, set[int], set[int]]] = {}


_POS_INFOS_LAYOUT = {
    "fileName": "String",
    "lineNumber": "I32",
    "className": "String",
    "methodName": "String",
    "customParams": "hl.types.ArrayDyn",
}


def _is_pos_infos(code: Bytecode, definition: Any) -> bool:
    """Whether a structure has the exact layout of `haxe.PosInfos`.

    The type is structural (a typedef), so no type of its own survives in the image, and
    `haxe.Log.trace` is absent from any program that never traces. The layout is the
    evidence: five fields of these names and types (laid out by name) are the compiler's own, and
    `haxe.PosInfos` is interchangeable with any structure of that shape except that its
    `customParams` is optional, which a rendered structure cannot say."""
    if not isinstance(definition, Virtual):
        return False
    fields = {f.name.resolve(code): type_name(code, f.type.resolve(code)) for f in definition.fields}
    # A position built without its optional `customParams` has the layout without it.
    return fields == _POS_INFOS_LAYOUT or fields == {
        name: typ for name, typ in _POS_INFOS_LAYOUT.items() if name != "customParams"
    }


def _trace_signature_types(code: Bytecode) -> Tuple[set[int], set[int]]:
    """The structures that are `haxe.PosInfos`, and the `haxe.Log.trace` callback types taking one."""
    cached = _trace_type_cache.get(id(code))
    if cached is not None and cached[0]() is code:
        return cached[1], cached[2]
    positions = {id(typ.definition) for typ in code.types if _is_pos_infos(code, typ.definition)}
    callbacks: set[int] = set()
    for typ in code.types:
        obj = typ.definition
        if not isinstance(obj, Obj) or obj.name.resolve(code) != "haxe.$Log":
            continue
        for field in obj.fields:
            if field.name.resolve(code) != "trace":
                continue
            callback = field.type.resolve(code).definition
            if not isinstance(callback, Fun) or len(callback.args) != 2:
                continue
            if type_name(code, callback.args[0].resolve(code)) != "Dyn":
                continue
            if not isinstance(callback.ret.resolve(code).definition, Void):
                continue
            if id(callback.args[1].resolve(code).definition) in positions:
                callbacks.add(id(callback))
    _trace_type_cache[id(code)] = (weakref.ref(code), positions, callbacks)
    return positions, callbacks


_accessor_cache: Dict[int, Tuple[Any, Dict[int, Dict[str, set[str]]]]] = {}


def structure_accessors(code: Bytecode) -> Dict[int, Dict[str, set[str]]]:
    """The properties of structures, by `id` of a structure's definition: `name -> {"get",
    "set"}` for each field code reaches through `get_name`/`set_name` that the structure
    lays out no member for. A structure over a property (`var x(get, set)`) holds only `x`;
    the compiler reads and writes it by calling the accessor dynamically."""
    cached = _accessor_cache.get(id(code))
    if cached is not None and cached[0]() is code:
        return cached[1]
    found: Dict[int, Dict[str, set[str]]] = {}
    for func in code.functions:
        for op in func.ops:
            if op.op != "DynGet":
                continue
            target = func.regs[op.df["obj"].value].resolve(code).definition
            accessor = op.df["field"].resolve(code)
            if not isinstance(target, Virtual) or not accessor.startswith(("get_", "set_")):
                continue
            names = {f.name.resolve(code) for f in target.fields}
            if accessor not in names and accessor[4:] in names:
                found.setdefault(id(target), {}).setdefault(accessor[4:], set()).add(accessor[:3])
    _accessor_cache[id(code)] = (weakref.ref(code), found)
    return found


def structure_accessor_name(code: Bytecode, target: Type, accessor: str, args: int) -> Optional[str]:
    """The property a call of `accessor` on a structure reads or writes, when the structure
    has the property but no accessor member (see `structure_accessors`)."""
    definition = target.definition
    if not isinstance(definition, Virtual) or not accessor.startswith(("get_", "set_")):
        return None
    if args != (1 if accessor.startswith("set_") else 0):
        return None
    prop = structure_accessors(code).get(id(definition), {}).get(accessor[4:])
    return accessor[4:] if prop is not None and accessor[:3] in prop else None


def structure_property_kinds(code: Bytecode) -> Dict[str, set[str]]:
    """The accessors (`get`, `set`) structures reach each property name through."""
    kinds: Dict[str, set[str]] = {}
    for properties in structure_accessors(code).values():
        for name, accessors in properties.items():
            kinds.setdefault(name, set()).update(accessors)
    return kinds


_omitted_field_cache: Dict[
    int, Tuple[Any, Dict[int, set[str]], Dict[int, set[str]], Dict[int, set[str]]]
] = {}


def _omitted_literal_fields(code: Bytecode) -> Dict[int, set[str]]:
    return _structure_facts(code)[0]


def _stored_function_fields(code: Bytecode) -> Dict[int, set[str]]:
    """The function-typed fields code stores into, by `id` of the structure's definition:
    only a `var` field can be assigned, a method can't be rebound."""
    return _structure_facts(code)[1]


def _read_function_fields(code: Bytecode) -> Dict[int, set[str]]:
    """The function-typed fields code reads as values with `Field`, by `id` of the structure's
    definition: HL calls a structure's method with `CallMethod` and reads it with `DynGet`,
    and only reads a `var` (or `dynamic function`) field's closure out of its slot."""
    return _structure_facts(code)[2]


def _structure_facts(code: Bytecode) -> Tuple[Dict[int, set[str]], Dict[int, set[str]], Dict[int, set[str]]]:
    """The fields each structure's literals leave out, the function-typed ones code stores
    into, and the function-typed ones it reads out of their slot, all by `id` of its definition.

    A literal allocates the structure then stores its fields in turn, so a field that is
    never stored before the register is reused is one the literal omitted: the field is
    optional, which the compiled structure does not record."""
    cached = _omitted_field_cache.get(id(code))
    if cached is not None and cached[0]() is code:
        return cached[1], cached[2], cached[3]
    omitted: Dict[int, set[str]] = {}
    stored_functions: Dict[int, set[str]] = {}
    read_functions: Dict[int, set[str]] = {}

    def finish(typ: Virtual, stored: set[str]) -> None:
        for f in typ.fields:
            name = f.name.resolve(code)
            if name not in stored:
                omitted.setdefault(id(typ), set()).add(name)

    for func in code.functions:
        # A register allocated as a structure, or as a dynamic object a structure
        # is then made of (`{}` typed as a typedef), with the names stored so far.
        live: Dict[int, Tuple[Optional[Virtual], set[str]]] = {}
        for op in func.ops:
            df = op.df
            if op.op == "SetField":
                target = func.regs[df["obj"].value].resolve(code).definition
                if isinstance(target, Virtual):
                    member = target.fields[df["field"].value]
                    if isinstance(member.type.resolve(code).definition, Fun):
                        stored_functions.setdefault(id(target), set()).add(member.name.resolve(code))
                entry = live.get(df["obj"].value)
                if entry is not None and entry[0] is not None:
                    entry[1].add(entry[0].fields[df["field"].value].name.resolve(code))
                continue
            if op.op == "DynSet":
                entry = live.get(df["obj"].value)
                if entry is not None and entry[0] is None:
                    entry[1].add(df["field"].resolve(code))
                continue
            if op.op == "Field":
                source = func.regs[df["obj"].value].resolve(code).definition
                if isinstance(source, Virtual) and df["field"].value < len(source.fields):
                    member = source.fields[df["field"].value]
                    if isinstance(member.type.resolve(code).definition, Fun):
                        read_functions.setdefault(id(source), set()).add(member.name.resolve(code))
            if op.op == "Setref" or "dst" not in df:
                continue
            reg = df["dst"].value
            entry = live.pop(reg, None)
            if entry is not None and entry[0] is not None:
                finish(entry[0], entry[1])
            definition = func.regs[reg].resolve(code).definition
            if op.op == "New":
                if isinstance(definition, Virtual):
                    live[reg] = (definition, set())
                elif isinstance(definition, DynObj):
                    live[reg] = (None, set())
            elif op.op == "ToVirtual" and isinstance(definition, Virtual):
                source = live.get(df["src"].value)
                if source is not None and source[0] is None:
                    finish(definition, source[1])
        for entry in live.values():
            if entry[0] is not None:
                finish(entry[0], entry[1])
    _omitted_field_cache[id(code)] = (weakref.ref(code), omitted, stored_functions, read_functions)
    return omitted, stored_functions, read_functions


def is_arrayobj_alloc(code: Bytecode, func: Function | Native) -> bool:
    """`hl.types.ArrayObj.alloc(native)`: the exact factory that installs a native array as an
    Array's backing storage and sizes it, so the Array's elements are the native array's.

    A source filename or erased return type alone also matches constructors and unrelated
    ArrayObj helpers; neither is evidence of element forwarding."""
    if not isinstance(func, Function):
        return False
    try:
        if not func.resolve_file(code).replace("\\", "/").endswith("hl/types/ArrayObj.hx"):
            return False
        sig = func.resolve_fun(code)
        ret = sig.ret.resolve(code)
        if (
            len(sig.args) != 1
            or sig.args[0].resolve(code).kind.value != Type.Kind.ARRAY.value
            or not isinstance(ret.definition, Obj)
            or ret.definition.name.resolve(code) != "hl.types.ArrayObj"
        ):
            return False
        ops = func.ops
        if [op.op for op in ops] != ["New", "SetField", "ArraySize", "SetField", "Ret"]:
            return False
        obj = ops[0].df["dst"].value
        size = ops[2].df["dst"].value
        fields = ret.definition.resolve_fields(code)
        backing = fields[ops[1].df["field"].value]
        length = fields[ops[3].df["field"].value]
        return (
            obj != 0
            and size not in (0, obj)
            and func.regs[obj].resolve(code) == ret
            and ops[1].df["obj"].value == obj
            and ops[1].df["src"].value == 0
            and backing.name.resolve(code) == "array"
            and backing.type.resolve(code).kind.value == Type.Kind.ARRAY.value
            and ops[2].df["array"].value == 0
            and ops[3].df["obj"].value == obj
            and ops[3].df["src"].value == size
            and length.name.resolve(code) == "length"
            and length.type.resolve(code).kind.value == Type.Kind.I32.value
            and ops[4].df["ret"].value == obj
        )
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return False


def _is_arrayobj(code: Bytecode, typ: Type) -> bool:
    definition = typ.definition
    return isinstance(definition, Obj) and definition.name.resolve(code) == "hl.types.ArrayObj"


# A place an erased array is stored into or passed through whose type says only `ArrayObj`:
# ("field", id(structure), name), ("enum", id(enum), construct, param), ("arg", id(function type), index)
# and ("closure", findex, param) for a parameter of a function created as a closure.
ArraySlot = Tuple[Any, ...]


def erased_array_slots(code: Bytecode) -> Dict[ArraySlot, Type]:
    """The element type of the erased arrays (`ArrayObj`) each structural slot holds: a structure's
    field, an enum constructor's parameter, a function type's argument (and so the parameters of the
    closures made of that type).

    Those types say only `ArrayObj`; the `T` of the `Array<T>` survives in the `alloc_array(T, n)`
    that built each array stored into the slot. Only arrays allocated in straight-line code before
    the store count; arrays of another provenance are silent, and slots whose stores disagree (two
    structures of one layout) stay erased."""
    cached = code._erased_array_slots
    if cached is not None:
        return cached
    found: Dict[ArraySlot, Optional[Type]] = {}
    closures: Dict[int, List[Tuple[int, int]]] = {}  # closure findex -> (id(function type), offset)
    wrappers: Dict[int, bool] = {}
    # Enum parameters built from another slot's array (`Album(this.tracks)`): they take its element type.
    linked: List[Tuple[ArraySlot, ArraySlot]] = []

    def record(key: ArraySlot, elem: Optional[Type]) -> None:
        if elem is not None:
            found[key] = elem if found.get(key, elem) == elem else None

    for func in code.functions:
        ops = func.ops
        targets: set[int] = set()
        for i, op in enumerate(ops):
            df = op.df
            if "offset" in df:
                targets.add(i + 1 + df["offset"].value)
            if op.op == "Switch":
                targets.update(i + 1 + offset.value for offset in df["offsets"].value)
        # Per register, what it holds: a `Type` value, a native array of that element type, or an
        # ArrayObj backed by one.
        types: Dict[int, Type] = {}
        natives: Dict[int, Type] = {}
        arrays: Dict[int, Type] = {}
        loaded: Dict[int, ArraySlot] = {}  # register -> the structure field slot it was read from
        # A `{}` the fields of a structure are set on by name before it is made that structure:
        # the element type of each array set on it so far.
        objects: Dict[int, Dict[str, Optional[Type]]] = {}
        for i, op in enumerate(ops):
            if i in targets:
                types.clear()
                natives.clear()
                arrays.clear()
                loaded.clear()
            df = op.df
            name = op.op
            if name == "SetField":
                target = func.regs[df["obj"].value].resolve(code).definition
                if isinstance(target, Virtual):
                    member = target.fields[df["field"].value]
                    if _is_arrayobj(code, member.type.resolve(code)):
                        record(("field", id(target), member.name.resolve(code)), arrays.get(df["src"].value))
                continue
            if name == "DynSet":
                fields = objects.get(df["obj"].value)
                if fields is not None:
                    fields[df["field"].resolve(code)] = arrays.get(df["src"].value)
                continue
            if name == "MakeEnum":
                enum = func.regs[df["dst"].value].resolve(code).definition
                construct = df["construct"].value
                if isinstance(enum, Enum) and construct < len(enum.constructs):
                    params = enum.constructs[construct].params
                    for index, arg in enumerate(df["args"].value):
                        if index < len(params) and _is_arrayobj(code, params[index].resolve(code)):
                            record(("enum", id(enum), construct, index), arrays.get(arg.value))
                            if arg.value in loaded:
                                linked.append((("enum", id(enum), construct, index), loaded[arg.value]))
            elif name == "CallClosure":
                signature = func.regs[df["fun"].value].resolve(code).definition
                if isinstance(signature, Fun):
                    for index, arg in enumerate(df["args"].value):
                        if index < len(signature.args) and _is_arrayobj(
                            code, signature.args[index].resolve(code)
                        ):
                            record(("arg", id(signature), index), arrays.get(arg.value))
            elif name in ("StaticClosure", "InstanceClosure"):
                signature = func.regs[df["dst"].value].resolve(code).definition
                if isinstance(signature, Fun):
                    closures.setdefault(df["fun"].value, []).append(
                        (id(signature), 1 if name == "InstanceClosure" else 0)
                    )
                if name == "InstanceClosure":
                    # `f.bind(array)`: the bound value is the function's first parameter.
                    record(("closure", df["fun"].value, 0), arrays.get(df["obj"].value))
            elif name == "ToVirtual":
                target = func.regs[df["dst"].value].resolve(code).definition
                fields = objects.get(df["src"].value)
                if isinstance(target, Virtual) and fields:
                    for member in target.fields:
                        field_name = member.name.resolve(code)
                        if field_name in fields and _is_arrayobj(code, member.type.resolve(code)):
                            record(("field", id(target), field_name), fields[field_name])
            dst = df.get("dst")
            if dst is None or name == "Setref":
                continue
            reg = dst.value
            value: Optional[Type] = None
            held = None
            if name == "Type":
                held, value = types, df["ty"].resolve(code)
            elif name == "Mov":
                src = df["src"].value
                for table in (types, natives, arrays):
                    if src in table:
                        held, value = table, table[src]
            elif name in ("Call1", "Call2"):
                callee = df["fun"].resolve(code)
                if (
                    name == "Call2"
                    and isinstance(callee, Native)
                    and callee.name.resolve(code) == "alloc_array"
                    and df["arg0"].value in types
                ):
                    held, value = natives, types[df["arg0"].value]
                elif name == "Call1" and df["arg0"].value in natives:
                    index = df["fun"].value
                    if index not in wrappers:
                        wrappers[index] = is_arrayobj_alloc(code, callee)
                    if wrappers[index]:
                        held, value = arrays, natives[df["arg0"].value]
            for table in (types, natives, arrays):
                table.pop(reg, None)
            loaded.pop(reg, None)
            if name == "Field":
                owner = func.regs[df["obj"].value].resolve(code).definition
                if isinstance(owner, Virtual) and df["field"].value < len(owner.fields):
                    member = owner.fields[df["field"].value]
                    if _is_arrayobj(code, member.type.resolve(code)):
                        loaded[reg] = ("field", id(owner), member.name.resolve(code))
            objects.pop(reg, None)
            if held is not None and value is not None:
                held[reg] = value
            if name == "New" and isinstance(func.regs[reg].resolve(code).definition, DynObj):
                objects[reg] = {}
    for key, source in linked:
        if key not in found and found.get(source) is not None:
            found[key] = found[source]
    # A closure's parameter takes what calls through its function type pass (past a bound receiver).
    passed: Dict[int, List[Tuple[int, Optional[Type]]]] = {}
    for key, elem in found.items():
        if key[0] == "arg":
            passed.setdefault(key[1], []).append((key[2], elem))
    for findex, made in closures.items():
        for signature, offset in made:
            for index, elem in passed.get(signature, []):
                key = ("closure", findex, index + offset)
                found[key] = elem if found.get(key, elem) == elem else None
    result: Dict[ArraySlot, Type] = {}
    for key, elem in found.items():
        # Dynamic (`[1, "a"]`) says nothing a plain `Array<Dynamic>` wouldn't, and an array of
        # erased arrays would need its inner element type too.
        if elem is None or elem.kind.value in (Type.Kind.DYN.value, Type.Kind.VOID.value):
            continue
        if _is_arrayobj(code, elem):
            continue
        result[key] = elem
    code._erased_array_slots = result
    return result


RECURSIVE_STRUCTS_MODULE = "CrashlinkStructs"


def recursive_structures(code: Bytecode) -> Dict[int, str]:
    """The structures that contain themselves, by `id(definition)`, with the typedef each is named by.

    `typedef A = { var f: A }` has no anonymous spelling: the structure can only be written
    through a name, and naming it by its fields would leave one level of it open. Each is
    declared in `CrashlinkStructs` (see `recursive_typedefs`)."""
    cached = code._recursive_structs
    if cached is not None:
        return cached
    nodes: Dict[int, Type] = {id(t.definition): t for t in code.types}
    index: Dict[int, int] = {}

    def children(typ: Type) -> List[int]:
        definition = typ.definition
        found: List[Type] = []
        if isinstance(definition, Virtual):
            found = [f.type.resolve(code) for f in definition.fields]
        elif isinstance(definition, Fun):
            found = [a.resolve(code) for a in definition.args] + [definition.ret.resolve(code)]
        elif isinstance(definition, (Null, Ref)):
            found = [definition.type.resolve(code)]
        return [id(c.definition) for c in found]

    # Tarjan's strongly connected components, iteratively: a structure is recursive when it
    # lies in a component of more than one type, or points at itself.
    low: Dict[int, int] = {}
    order: Dict[int, int] = {}
    on_stack: set[int] = set()
    stack: List[int] = []
    result: Dict[int, str] = {}
    counter = 0
    for root in nodes:
        if root in order:
            continue
        work: List[Tuple[int, Iterator[int]]] = [(root, iter(children(nodes[root])))]
        order[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, kids = work[-1]
            advanced = False
            for kid in kids:
                if kid not in nodes:
                    continue
                if kid not in order:
                    order[kid] = low[kid] = counter
                    counter += 1
                    stack.append(kid)
                    on_stack.add(kid)
                    work.append((kid, iter(children(nodes[kid]))))
                    advanced = True
                    break
                if kid in on_stack:
                    low[node] = min(low[node], order[kid])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == order[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                for member in component:
                    if isinstance(nodes[member].definition, Virtual) and (
                        len(component) > 1 or member in children(nodes[member])
                    ):
                        index[member] = 0
    for position, typ in enumerate(code.types):
        if id(typ.definition) in index:
            result[id(typ.definition)] = f"Rec{position}"
    code._recursive_structs = result
    return result


def _private_type_names(code: Bytecode) -> List[str]:
    """Every spelling of each private type (`pkg._Mod.T` in the bytecode, `pkg.Mod.T` in source)."""
    names: List[str] = []
    for typ in code.types:
        definition = typ.definition
        if isinstance(definition, (Obj, Enum, Abstract)):
            raw = definition.name.resolve(code)
            if raw.rpartition(".")[2].startswith("$") and len(raw.rpartition(".")[2]) > 1:
                # `$I` holds the statics of `I`, and is how an interface (which has no type of its own) shows up.
                raw = raw.rpartition(".")[0] + "." + raw.rpartition(".")[2][1:]
            segments = raw.split(".")
            if any(len(s) > 1 and s[0] == "_" and s[1].isupper() for s in segments):
                names.append(raw)
                names.append(
                    ".".join(s[1:] if len(s) > 1 and s[0] == "_" and s[1].isupper() else s for s in segments)
                )
    return names


def _recursive_names_private(code: Bytecode, key: int) -> bool:
    """Whether the typedef a recursive structure would get has to name a private type: `CrashlinkStructs`
    is a module of its own and cannot see another module's private types, so such a structure stays as
    it was (a structure written out, one level open)."""
    cache = code._recursive_private
    if key in cache:
        return cache[key]
    cache[key] = False  # in progress: a structure that mentions itself does not make itself private
    types = {id(t.definition): t for t in code.types}
    used_before = dict(code._recursive_used)
    try:
        body = _haxe_annotation(code, types[key], body=key)
    finally:
        code._recursive_used.clear()
        code._recursive_used.update(used_before)
    private = _private_type_names(code)
    result = any(re.search(r"(?<![\w.])" + re.escape(name) + r"(?![\w])", body) for name in private)
    cache[key] = result
    return result


def recursive_typedefs(code: Bytecode) -> str:
    """The `CrashlinkStructs` module declaring every recursive structure a rendered type named."""
    names = recursive_structures(code)
    types = {id(t.definition): t for t in code.types}
    done: set[int] = set()
    lines: List[str] = []
    while True:
        pending = [key for key in code._recursive_used if key not in done]
        if not pending:
            break
        for key in sorted(pending, key=lambda k: names[k]):
            done.add(key)
            lines.append(f"typedef {names[key]} = {_haxe_annotation(code, types[key], body=key)};")
    return "\n".join(lines)


def boxed_element_annotation(code: Bytecode, typ: Type) -> str:
    """The element type of an `Array<T>` that is an `ArrayObj`: a basic value stored there is boxed, which
    `Null<T>` says (an `Array<Int>` would be the packed `ArrayBytes_Int` instead)."""
    annotation = _haxe_annotation(code, typ)
    return f"Null<{annotation}>" if annotation in ("Int", "Float", "Bool", "Single") else annotation


def _haxe_annotation(code: Bytecode, typ: Type, *, native: bool = False, body: Optional[int] = None) -> str:
    """Render retained signatures, falling back to the existing erased type map.

    Bound values must supply their destination type, not the receiver-inclusive
    implementation signature. Other Virtual layouts remain erased: shape alone
    does not establish a source-level interface.
    """
    positions, callbacks = _trace_signature_types(code)
    active: set[int] = set()
    slots = erased_array_slots(code)

    def slot(key: ArraySlot, typ: Type) -> str:
        # An erased `Array<T>` with a recovered `T`: `Array<Dynamic>` would be an ArrayDyn.
        elem = slots.get(key) if _is_arrayobj(code, typ) else None
        if elem is None:
            return render(typ)
        rendered = render(elem)
        return (
            f"Array<Null<{rendered}>>"
            if rendered in ("Int", "Float", "Bool", "Single")
            else f"Array<{rendered}>"
        )

    recursive = recursive_structures(code)
    opened: List[Optional[int]] = [body]

    def render(current: Type) -> str:
        definition = current.definition
        key = id(definition)
        if key in recursive and not native and not _recursive_names_private(code, key):
            if key == opened[0]:
                opened[0] = None  # the typedef's own body: only its members refer to it by name
            else:
                code._recursive_used[key] = current
                return f"{RECURSIVE_STRUCTS_MODULE}.{recursive[key]}"
        if key in active:
            return "Dynamic"
        active.add(key)
        try:
            if isinstance(definition, Fun):
                args = [
                    slot(("arg", key, i), arg.resolve(code)) if not native else render(arg.resolve(code))
                    for i, arg in enumerate(definition.args)
                ]
                if not native:
                    # HL passes an optional basic value by reference: `?Int` is `hl.Ref<Int>`.
                    for i, arg in enumerate(definition.args):
                        arg_def = arg.resolve(code).definition
                        if isinstance(arg_def, Ref):
                            args[i] = f"?Null<{render(arg_def.type.resolve(code))}>"
                if key in callbacks:
                    args[1] = "?" + args[1]
                elif args and not native and id(definition.args[-1].resolve(code).definition) in positions:
                    args[-1] = "?" + args[-1]  # a position is filled in at the call
                ret = render(definition.ret.resolve(code))
                params = f"({', '.join(args)})" if args else "Void"
                return f"({params} -> {ret})"
            if isinstance(definition, Packed):  # `@:packed` is on the field, the type is the struct
                return render(definition.inner.resolve(code))
            if isinstance(definition, Ref):
                return f"hl.Ref<{render(definition.type.resolve(code))}>"
            if key in positions:
                return "haxe.PosInfos"
            if isinstance(definition, Null):
                return f"Null<{render(definition.type.resolve(code))}>"
            if isinstance(definition, Virtual) and not native and is_serializable_virtual(code, definition):
                return "hxbit.Serializable"
            if isinstance(definition, Virtual) and not native:
                names = {f.name.resolve(code) for f in definition.fields}
                if any(n[4:] in names for n in names if n.startswith(("get_", "set_"))):
                    # A structure can't declare accessor members (they'd be `var x(default, default)`
                    # beside plain methods): a property is the interface's.
                    interface = typeinit.interface_of_virtual(code, definition)
                    if interface is not None:
                        return type_to_haxe(interface.name)
                accessors = structure_accessors(code).get(key, {})
                # An anonymous structure, fields in the order the compiler laid them out.
                # Function-typed fields are methods (iterators, interfaces): a class's
                # methods don't satisfy a structure's function-typed vars. HL keeps no
                # optionality, but an optional basic field is laid out as Null<T>: a
                # structure with one was declared with optional fields, which literals
                # may leave out, so its nullable fields are marked optional.
                members = []
                if not all(f.name.resolve(code).isidentifier() for f in definition.fields):
                    # `"bar-1"` can be written in a literal but not named in a type.
                    return "Dynamic"
                has_optional = any(
                    isinstance(f.type.resolve(code).definition, Null) for f in definition.fields
                )
                omitted = _omitted_literal_fields(code).get(key, set())
                stored = _stored_function_fields(code).get(key, set())
                read = _read_function_fields(code).get(key, set())
                declared: set[str] = set()
                dynamic = typeinit.dynamic_members(code, definition)

                def field_type(name: str, ftype: Type) -> str:
                    return slot(("field", key, name), ftype)

                for f in definition.fields:
                    name, ftype = f.name.resolve(code), f.type.resolve(code)
                    # An interface redeclaring a field of one it extends lists both: the first,
                    # the interface's own, is the one a structure can have.
                    if name in declared:
                        continue
                    declared.add(name)
                    fdef = ftype.definition
                    if name in accessors and not isinstance(fdef, Fun):
                        setter = "set" if "set" in accessors[name] else "null"
                        members.append(f"var {name}(get, {setter}): {field_type(name, ftype)};")
                    elif name in omitted and ftype.kind.value not in _BASIC_KINDS:
                        members.append(f"@:optional var {name}: {field_type(name, ftype)};")
                    elif (
                        isinstance(fdef, Fun) and name not in stored and (name in dynamic or name not in read)
                    ):
                        params = ", ".join(
                            f"a{i}: {render(a.resolve(code))}" for i, a in enumerate(fdef.args)
                        )
                        kw = "dynamic " if name in dynamic else ""
                        members.append(f"{kw}function {name}({params}): {render(fdef.ret.resolve(code))};")
                    elif isinstance(fdef, Fun) and name not in stored:
                        # Read out of its slot, never stored: a read-only var, which a
                        # class's method still satisfies.
                        optional = "@:optional " if has_optional else ""
                        members.append(f"{optional}var {name}(default, never): {field_type(name, ftype)};")
                    else:
                        nullable = ftype.kind.value not in _BASIC_KINDS
                        optional = "@:optional " if has_optional and nullable else ""
                        members.append(f"{optional}var {name}: {field_type(name, ftype)};")
                return f"{{ {' '.join(members)} }}" if members else "{}"
            if isinstance(definition, Abstract):
                name = definition.name.resolve(code).replace('"', '\\"')
                # The std's own abstract over this native type, which the source holds values as.
                known = {"ui_sentinel": "hl.UI.Sentinel", "uv_loop": "hl.uv.Loop"}
                return known.get(name) or f'hl.Abstract<"{name}">'
            if current.kind.value == Type.Kind.I64.value:
                return "hl.I64"
            if current.kind.value == Type.Kind.U8.value:
                return "hl.UI8"
            name = type_name(code, current)
            # A private std class an std abstract wraps (`haxe.Int64`): a declared type
            # can only be the abstract, which converts from it.
            rendered = STD_WRAPPED.get(name) or type_to_haxe(name)
            return rendered if native else rendered + generic_arguments(code, current, render)
        finally:
            active.remove(key)

    return render(typ)


def generic_arguments(code: Bytecode, typ: Type, render: Optional[Callable[[Type], str]] = None) -> str:
    """The `<...>` a reference to a generic user class is written with (see `recovery.typeargs`), else ''."""
    definition = typ.definition
    if not isinstance(definition, Obj):
        return ""
    from .recovery.typeargs import class_generics

    args = class_generics(code).args.get(id(definition))
    if not args:
        return ""
    rendered = render or (lambda t: _haxe_annotation(code, t))
    return "<" + ", ".join("Dynamic" if arg is None else rendered(arg) for arg in args) + ">"


def func_header(code: Bytecode, func: Function | Native) -> str:
    """
    Generates a human-readable header for a function.
    """
    if isinstance(func, Native):
        return native_header(code, func)
    assert isinstance(func, Function)
    name = code.full_func_name(func)
    if name == "<none>" and (local := func.local_name(code)):
        name = f"<local {local}>"
    fun_type = func.type.resolve(code).definition
    if isinstance(fun_type, Fun):
        fun: Fun = fun_type
        try:
            src = f" (from {func.resolve_file(code)})"
        except ValueError:
            src = ""
        return f"f@{func.findex.value} {'static ' if is_static(code, func) else ''}{name} ({', '.join([type_name(code, arg.resolve(code)) for arg in fun.args])}) -> {type_name(code, fun.ret.resolve(code))}{src}"
    return f"f@{func.findex.value} {name} (no fun found!)"


def func_header_html(code: Bytecode, func: Function | Native) -> str:
    """
    Generates a human-readable header for a function in HTML format.
    """
    if isinstance(func, Native):
        return native_header(code, func)
    assert isinstance(func, Function)
    name = code.partial_func_name(func)
    fun_type = func.type.resolve(code).definition
    if isinstance(fun_type, Fun):
        fun: Fun = fun_type
        return f"f@{func.findex.value} {'static ' if is_static(code, func) else ''}<code>{name} ({', '.join([type_name(code, arg.resolve(code)) for arg in fun.args])})</code> Returns <code>{type_name(code, fun.ret.resolve(code))}</code>"
    return f"f@{func.findex.value} <code>{name}</code> (no fun found!)"


def native_header(code: Bytecode, native: Native) -> str:
    """
    Generates a human-readable header for a native function.
    """
    fun_type = native.type.resolve(code).definition
    if isinstance(fun_type, Fun):
        fun: Fun = fun_type
        return f"f@{native.findex.value} {native.lib.resolve(code)}.{native.name.resolve(code)} [native] ({', '.join([type_name(code, arg.resolve(code)) for arg in fun.args])}) -> {type_name(code, fun.ret.resolve(code))} (from {native.lib.resolve(code)})"
    return f"f@{native.findex.value} {native.lib.resolve(code)}.{native.name.resolve(code)} [native] (no fun found!)"


def is_std(code: Bytecode, func: Function | Native) -> bool:
    """
    Checks if a function is from the standard library. This is a heuristic and is a bit broken still.
    """
    if isinstance(func, Native):
        return True
    try:
        if "std" in func.resolve_file(code):
            return True
    except ValueError:
        pass
    return False


def is_static(code: Bytecode, func: Function) -> bool:
    """
    Checks if a function is static.
    """
    # bindings are static functions, protos are dynamic
    return func.findex.value in code.get_field_map()


def _method_name_for_field(code: Bytecode, obj_type: "Type", field_idx: int) -> str:
    """Resolve the method name addressed by a CallMethod/CallThis `field` operand.

    On an ``Obj`` the operand indexes the virtual method table (by proto
    ``pindex``), not the data fields; on a ``Virtual`` it indexes the
    method-typed data fields directly. Falls back to ``field<n>`` when the
    target cannot be resolved.
    """
    defn = obj_type.definition
    if isinstance(defn, Obj):
        proto = code.proto_by_pindex(defn, field_idx)
        if proto is not None:
            return proto.name.resolve(code)
    elif isinstance(defn, Virtual) and field_idx < len(defn.fields):
        return defn.fields[field_idx].name.resolve(code)
    return f"field{field_idx}"


_X86_RUN_CACHE_MAX = 8
_x86_run_cache: "OrderedDict[int, Dict[int, Tuple[int, str]]]" = OrderedDict()


def _x86_runs_for(ops: List[Opcode]) -> Dict[int, Tuple[int, str]]:
    """
    Groups contiguous raw x86-byte `Asm` ops (mode 0) into instructions, returning a map
    from the op-index starting each instruction to (byte length, decoded mnemonic text).
    Cached per ops list (keyed by id, since a function's ops don't change between prints);
    bounded LRU so stale entries from GC'd functions don't accumulate.
    """
    cache_key = id(ops)
    cached = _x86_run_cache.get(cache_key)
    if cached is not None:
        _x86_run_cache.move_to_end(cache_key)
        return cached

    from .asm import X86AsmError, disassemble_x86

    result: Dict[int, Tuple[int, str]] = {}
    i = 0
    n = len(ops)
    while i < n:
        if ops[i].op == "Asm" and ops[i].df["mode"].value == 0:
            j = i
            data = bytearray()
            while j < n and ops[j].op == "Asm" and ops[j].df["mode"].value == 0:
                data.append(ops[j].df["value"].value)
                j += 1
            try:
                for offset, size, text in disassemble_x86(bytes(data)):
                    result[i + offset] = (size, text)
            except X86AsmError:
                pass
            i = j
        else:
            i += 1

    _x86_run_cache[cache_key] = result
    if len(_x86_run_cache) > _X86_RUN_CACHE_MAX:
        _x86_run_cache.popitem(last=False)
    return result


def _x86_insn_text(ops: List[Opcode], idx: int) -> Optional[str]:
    """Returns the decoded x86 mnemonic for the raw-byte `Asm` op at `idx`, if any."""
    runs = _x86_runs_for(ops)
    if idx in runs:
        size, text = runs[idx]
        return text if size == 1 else f"{text} ({size} bytes)"
    for start, (size, _) in runs.items():
        if start < idx < start + size:
            return "..."
    return None


def pseudo_from_op(
    op: Opcode,
    idx: int,
    regs: List[Reg] | List[tIndex],
    code: Bytecode,
    terse: bool = False,
    func: Optional[Function] = None,
) -> str:
    """
    Generates pseudocode disassembly from an opcode.
    """
    match op.op:
        # Constants
        case "Int" | "Float":
            return f"reg{op.df['dst']} = {op.df['ptr'].resolve(code)}"
        case "Bool":
            return f"reg{op.df['dst']} = {op.df['value'].value}"
        case "String":
            return f'reg{op.df["dst"]} = "{op.df["ptr"].resolve(code)}"'
        case "Bytes":
            return f"reg{op.df['dst']} = bytes@{op.df['ptr'].resolve(code)}"
        case "Null":
            return f"reg{op.df['dst']} = null"

        # Control Flow
        case "Label":
            return "label"
        case "JAlways":
            return f"jump to {idx + (op.df['offset'].value + 1)}"
        case "JEq" | "JSEq":
            return f"if reg{op.df['a']} == reg{op.df['b']}: jump to {idx + (op.df['offset'].value + 1)}"
        case "JNull":
            return f"if reg{op.df['reg']} is null: jump to {idx + (op.df['offset'].value + 1)}"
        case "JFalse":
            return f"if reg{op.df['cond']} is false: jump to {idx + (op.df['offset'].value + 1)}"
        case "JTrue":
            return f"if reg{op.df['cond']} is true: jump to {idx + (op.df['offset'].value + 1)}"
        case "JSGte":
            return f"if reg{op.df['a']} >= reg{op.df['b']}: jump to {idx + (op.df['offset'].value + 1)}"
        case "JSLte":
            return f"if reg{op.df['a']} <= reg{op.df['b']}: jump to {idx + (op.df['offset'].value + 1)}"
        case "JSLt":
            return f"if reg{op.df['a']} < reg{op.df['b']}: jump to {idx + (op.df['offset'].value + 1)}"
        case "JULt":
            return f"if reg{op.df['a']} <u reg{op.df['b']}: jump to {idx + (op.df['offset'].value + 1)}"
        case "JUGte":
            return f"if reg{op.df['a']} >=u reg{op.df['b']}: jump to {idx + (op.df['offset'].value + 1)}"
        # Not the same as >= / <: a NaN operand makes the ordered comparison false,
        # so these jump.
        case "JNotLt":
            return f"if !(reg{op.df['a']} < reg{op.df['b']}): jump to {idx + (op.df['offset'].value + 1)}"
        case "JNotGte":
            return f"if !(reg{op.df['a']} >= reg{op.df['b']}): jump to {idx + (op.df['offset'].value + 1)}"
        case "JNotEq":
            return f"if reg{op.df['a']} != reg{op.df['b']}: jump to {idx + (op.df['offset'].value + 1)}"
        case "JSGt":
            return f"if reg{op.df['a']} > reg{op.df['b']}: jump to {idx + (op.df['offset'].value + 1)}"
        case "JNotNull":
            return f"if reg{op.df['reg']} is not null: jump to {idx + (op.df['offset'].value + 1)}"

        # Arithmetic
        case "Mul":
            return f"reg{op.df['dst']} = reg{op.df['a']} * reg{op.df['b']}"
        case "UDiv":
            return f"reg{op.df['dst']} = reg{op.df['a']} /u reg{op.df['b']}"
        case "SDiv":
            return f"reg{op.df['dst']} = reg{op.df['a']} / reg{op.df['b']}"
        case "UMod":
            return f"reg{op.df['dst']} = reg{op.df['a']} %u reg{op.df['b']}"
        case "SMod":
            return f"reg{op.df['dst']} = reg{op.df['a']} % reg{op.df['b']}"
        case "Incr":
            return f"reg{op.df['dst']}++"
        case "Decr":
            return f"reg{op.df['dst']}--"
        case "Sub":
            return f"reg{op.df['dst']} = reg{op.df['a']} - reg{op.df['b']}"
        case "Add":
            return f"reg{op.df['dst']} = reg{op.df['a']} + reg{op.df['b']}"
        case "Shl":
            return f"reg{op.df['dst']} = reg{op.df['a']} << reg{op.df['b']}"
        case "SShr":
            return f"reg{op.df['dst']} = reg{op.df['a']} >> reg{op.df['b']}"
        case "UShr":
            return f"reg{op.df['dst']} = reg{op.df['a']} >>> reg{op.df['b']}"
        case "And":
            return f"reg{op.df['dst']} = reg{op.df['a']} & reg{op.df['b']}"
        case "Or":
            return f"reg{op.df['dst']} = reg{op.df['a']} | reg{op.df['b']}"
        case "Xor":
            return f"reg{op.df['dst']} = reg{op.df['a']} ^ reg{op.df['b']}"
        case "Neg":
            return f"reg{op.df['dst']} = -reg{op.df['src']}"
        case "Not":
            return f"reg{op.df['dst']} = !reg{op.df['src']}"

        # Memory/Object Operations
        case "GetThis":
            this = None
            for reg in regs:
                # find first Obj reg
                if type(reg.resolve(code).definition) is Obj:
                    this = reg.resolve(code)
                    break
            if this:
                return f"reg{op.df['dst']} = this.{op.df['field'].resolve_obj(code, this.definition).name.resolve(code)}"
            return f"reg{op.df['dst']} = this.f@{op.df['field'].value} (this not found!)"
        case "GetGlobal":
            glob = type_name(code, op.df["global"].resolve(code))
            return f"reg{op.df['dst']} = {glob} (g@{op.df['global']})"
        case "SetGlobal":
            glob = type_name(code, op.df["global"].resolve(code))
            return f"{glob} (g@{op.df['global']}) = reg{op.df['src']}"
        case "Field":
            field = op.df["field"].resolve_obj(code, regs[op.df["obj"].value].resolve(code).definition)
            return f"reg{op.df['dst']} = reg{op.df['obj']}.{field.name.resolve(code)}"
        case "SetField":
            field = op.df["field"].resolve_obj(code, regs[op.df["obj"].value].resolve(code).definition)
            return f"reg{op.df['obj']}.{field.name.resolve(code)} = reg{op.df['src']}"
        case "Mov":
            return f"reg{op.df['dst']} = reg{op.df['src']}"
        case "SetArray":
            return f"reg{op.df['array']}[reg{op.df['index']}] = reg{op.df['src']})"
        case "ArraySize":
            return f"reg{op.df['dst']} = len(reg{op.df['array']})"
        case "New":
            typ = regs[op.df["dst"].value].resolve(code)
            return f"reg{op.df['dst']} = new {type_name(code, typ)}"
        case "DynSet":
            return f"reg{op.df['obj']}.{op.df['field'].resolve(code)} = reg{op.df['src']}"
        case "DynGet":
            return f"reg{op.df['dst']} = reg{op.df['obj']}.{op.df['field'].resolve(code)}"
        case "GetThis":
            if not func:
                return f"reg{op.df['dst']} = this.field{op.df['field']}"
            obj = func.regs[0].resolve(code)
            assert isinstance(obj.definition, Obj), (
                "reg0 should be an Obj of the type of this (is this static?)"
            )
            fields = obj.definition.resolve_fields(code)
            field = fields[op.df["field"].value]
            return f"reg{op.df['dst']} = this.{field.name.resolve(code)}"
        case "SetThis":
            if not func:
                return f"this.field{op.df['field']} = reg{op.df['src']}"
            obj = func.regs[0].resolve(code)
            assert isinstance(obj.definition, Obj), (
                "reg0 should be an Obj of the type of this (is this static?)"
            )
            fields = obj.definition.resolve_fields(code)
            field = fields[op.df["field"].value]
            return f"this.{field.name.resolve(code)} = reg{op.df['src']}"
        case "InstanceClosure":
            return f"reg{op.df['dst']} = f@{op.df['fun']} (as method of reg{op.df['obj']})"
        case "StaticClosure":
            return f"reg{op.df['dst']} = f@{op.df['fun']} (static closure)"
        case "VirtualClosure":
            return f"reg{op.df['dst']} = reg{op.df['obj']}.field{op.df['field']} (virtual closure)"

        # Type Conversions
        case "ToSFloat":
            return f"reg{op.df['dst']} = SFloat(reg{op.df['src']})"
        case "ToUFloat":
            return f"reg{op.df['dst']} = UFloat(reg{op.df['src']})"
        case "ToInt":
            return f"reg{op.df['dst']} = Int(reg{op.df['src']})"
        case "ToDyn":
            return f"reg{op.df['dst']} = Dyn(reg{op.df['src']})"
        case "ToVirtual":
            return f"reg{op.df['dst']} = Virtual(reg{op.df['src']})"
        case "Type":
            return f"reg{op.df['dst']} = type {type_name(code, op.df['ty'].resolve(code))}"
        case "GetType":
            return f"reg{op.df['dst']} = type(reg{op.df['src']})"
        case "GetTID":
            return f"reg{op.df['dst']} = tid(reg{op.df['src']})"
        case "Ref":
            return f"reg{op.df['dst']} = &reg{op.df['src']}"
        case "Unref":
            return f"reg{op.df['dst']} = *reg{op.df['src']}"
        case "Setref":
            return f"*reg{op.df['dst']} = reg{op.df['value']}"
        case "RefData":
            return f"reg{op.df['dst']} = data(reg{op.df['src']})"
        case "RefOffset":
            return f"reg{op.df['dst']} = reg{op.df['reg']} + reg{op.df['offset']}"
        case "GetArray":
            return f"reg{op.df['dst']} = reg{op.df['array']}[reg{op.df['index']}]"
        case "GetMem":
            return f"reg{op.df['dst']} = reg{op.df['bytes']}[reg{op.df['index']}]"
        case "GetI8":
            return f"reg{op.df['dst']} = reg{op.df['bytes']}[reg{op.df['index']}] (i8)"
        case "GetI16":
            return f"reg{op.df['dst']} = reg{op.df['bytes']}[reg{op.df['index']}] (i16)"
        case "SetMem":
            return f"reg{op.df['bytes']}[reg{op.df['index']}] = reg{op.df['src']}"
        case "SetI8":
            return f"reg{op.df['bytes']}[reg{op.df['index']}] = reg{op.df['src']} (i8)"
        case "SetI16":
            return f"reg{op.df['bytes']}[reg{op.df['index']}] = reg{op.df['src']} (i16)"
        case "SafeCast":
            return f"reg{op.df['dst']} = reg{op.df['src']} as {type_name(code, regs[op.df['dst'].value].resolve(code))}"
        case "UnsafeCast":
            return f"reg{op.df['dst']} = reg{op.df['src']} unsafely as {type_name(code, regs[op.df['dst'].value].resolve(code))}"

        # Function Calls
        case "CallClosure":
            args = ", ".join([f"reg{arg}" for arg in op.df["args"].value])
            if type(regs[op.df["dst"].value].resolve(code).definition) is Void:
                return f"reg{op.df['fun']}({args})"
            return f"reg{op.df['dst']} = reg{op.df['fun']}({args})"
        case "Call0":
            return f"reg{op.df['dst']} = f@{op.df['fun']}()"
        case "Call1":
            return f"reg{op.df['dst']} = f@{op.df['fun']}(reg{op.df['arg0']})"
        case "Call2":
            _fun = code.full_func_name(code.fn(op.df["fun"].value))
            return f"reg{op.df['dst']} = f@{op.df['fun']}({', '.join([f'reg{op.df[arg]}' for arg in ['arg0', 'arg1']])})"
        case "Call3":
            return f"reg{op.df['dst']} = f@{op.df['fun']}({', '.join([f'reg{op.df[arg]}' for arg in ['arg0', 'arg1', 'arg2']])})"
        case "Call4":
            return f"reg{op.df['dst']} = f@{op.df['fun']}({', '.join([f'reg{op.df[arg]}' for arg in ['arg0', 'arg1', 'arg2', 'arg3']])})"
        case "CallN":
            return f"reg{op.df['dst']} = f@{op.df['fun']}({', '.join([f'reg{arg}' for arg in op.df['args'].value])})"
        case "CallThis":
            args = ", ".join([f"reg{arg}" for arg in op.df["args"].value])
            if not func:
                return f"reg{op.df['dst']} = this.field{op.df['field']}({args})"
            method = _method_name_for_field(code, func.regs[0].resolve(code), op.df["field"].value)
            return f"reg{op.df['dst']} = this.{method}({args})"
        case "CallMethod":
            method_args = op.df["args"].value
            obj_reg = method_args[0].value if method_args else None
            rest = ", ".join([f"reg{arg}" for arg in method_args[1:]])
            if func is not None and obj_reg is not None:
                method = _method_name_for_field(code, func.regs[obj_reg].resolve(code), op.df["field"].value)
                return f"reg{op.df['dst']} = reg{obj_reg}.{method}({rest})"
            return f"reg{op.df['dst']} = reg{obj_reg}.field{op.df['field']}({rest})"

        # Error Handling
        case "NullCheck":
            return f"if reg{op.df['reg']} is null: error"
        case "Throw":
            return f"throw reg{op.df['exc']}"
        case "Rethrow":
            return f"rethrow reg{op.df['exc']}"
        case "Trap":
            return f"trap to reg{op.df['exc']} (end: {idx + (op.df['offset'].value)})"
        case "EndTrap":
            return f"end trap to reg{op.df['exc']}"
        case "Catch":
            return f"catch to reg{op.df['global']}"

        # Enums
        case "MakeEnum":
            args = ", ".join([f"reg{arg}" for arg in op.df["args"].value])
            return f"reg{op.df['dst']} = construct{op.df['construct']}({args})"
        case "EnumAlloc":
            return f"reg{op.df['dst']} = alloc construct{op.df['construct']}"
        case "EnumIndex":
            return f"reg{op.df['dst']} = index(reg{op.df['value']})"
        case "EnumField":
            return f"reg{op.df['dst']} = reg{op.df['value']}.field{op.df['field']} (construct{op.df['construct']})"
        case "SetEnumField":
            return f"reg{op.df['value']}.field{op.df['field']} = reg{op.df['src']}"

        # Switch
        case "Switch":
            reg = op.df["reg"]
            offsets = op.df["offsets"].value
            offset_mappings = []
            cases = []
            for i, offset in enumerate(offsets):
                if offset.value != 0:
                    case_num = str(i)
                    target = str(idx + (offset.value + 1))
                    offset_mappings.append(f"if {case_num} jump {target}")
                    cases.append(case_num)
            if not terse:
                return f"switch reg{reg} [{', '.join(offset_mappings)}] (end: {idx + (op.df['end'].value)})"
            return f"switch reg{reg} [{', '.join(cases)}] (end: {idx + (op.df['end'].value)})"

        # Return
        case "Ret":
            if type(regs[op.df["ret"].value].resolve(code).definition) is Void:
                return "return"
            return f"return reg{op.df['ret']}"

        # Other
        case "Assert":
            return "assert"
        case "Nop":
            return "nop"
        case "Asm":
            mode = op.df["mode"].value
            if mode == 4:
                return "naked function (raw x86 follows)"
            if mode == 0:
                if func is not None:
                    text = _x86_insn_text(func.ops, idx)
                    if text is not None:
                        return text
                return f"emit x86 byte 0x{op.df['value'].value:02X}"
            if mode == 1:
                return f"scratch cpu reg {op.df['value'].value}"
            if mode == 2:
                return f"cpu reg {op.df['value'].value} = reg{op.df['reg'].value - 1} (read vm reg)"
            if mode == 3:
                return f"reg{op.df['reg'].value - 1} = cpu reg {op.df['value'].value} (write vm reg)"
            return f"asm mode {mode}"

        # Unknown
        case _:
            return f"unknown operation {op.op}"


def fmt_op(
    code: Bytecode,
    regs: List[Reg] | List[tIndex],
    op: Opcode,
    idx: int,
    width: int = 15,
    debug: Optional[List[fileRef]] = None,
    func: Optional[Function] = None,
) -> str:
    """
    Formats an opcode into a table row.
    """
    defn = op.df
    file_info = ""
    if debug:
        file = debug[idx].resolve_pretty(code)  # str: "file:line"
        file_info = f"[{file}] "

    return f"{file_info}{idx:>3}. {op.op:<{width}} {str(defn):<{48}} {pseudo_from_op(op, idx, regs, code, func=func):<{width}}"


def _reg_str(code: Bytecode, regs: List[Reg] | List[tIndex], reg_idx: int) -> str:
    try:
        t = type_name(code, regs[reg_idx].resolve(code))
    except Exception:
        t = "?"
    return f"reg{reg_idx}<{t}>"


def _escape_str(s: str, extra: str = "") -> str:
    """Escapes a string for embedding in a quoted literal or a `//` comment.

    Always escapes backslash and raw control characters - an un-escaped
    newline (common in base64 payloads that came pre-wrapped) would
    otherwise let a `"..."` literal or a `// ...` preview comment leak onto
    a following physical line, where a `/`-heavy remainder like base64 can
    read as a real comment instead of string data. `extra` names further
    literal characters (e.g. the surrounding quote) to backslash-escape.
    """
    out = []
    for ch in s:
        if ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ch in extra:
            out.append("\\" + ch)
        elif ord(ch) < 0x20:
            out.append(f"\\u{{{ord(ch):x}}}")
        else:
            out.append(ch)
    return "".join(out)


def _field_label_compact(
    code: Bytecode,
    func: Optional[Function],
    regs: List[Reg] | List[tIndex],
    op_name: str,
    df: Dict[str, Any],
) -> str:
    """Best-effort human-readable name for a `RefField` operand, by opcode."""
    field_ref = df["field"]
    fidx = field_ref.value
    try:
        if op_name in ("Field", "SetField"):
            owner = regs[df["obj"].value].resolve(code)
            field = field_ref.resolve_obj(code, owner.definition)
            return f'"{field.name.resolve(code)}"'
        if op_name in ("GetThis", "SetThis") and func is not None:
            owner = func.regs[0].resolve(code)
            field = field_ref.resolve_obj(code, owner.definition)
            return f'"{field.name.resolve(code)}"'
        if op_name == "CallThis" and func is not None:
            method = _method_name_for_field(code, func.regs[0].resolve(code), fidx)
            return f'"{method}"'
        if op_name == "CallMethod":
            args = df["args"].value
            if args:
                obj_reg = args[0].value
                method = _method_name_for_field(code, regs[obj_reg].resolve(code), fidx)
                return f'"{method}"'
        if op_name in ("EnumField", "SetEnumField"):
            value_reg = df["value"].value
            enum_def = regs[value_reg].resolve(code).definition
            construct = enum_def.constructs[df["construct"].value]
            ptype = type_name(code, construct.params[fidx].resolve(code))
            return f"field{fidx}<{ptype}>"
    except Exception:
        pass
    return f"field#{fidx}"


def fmt_op_compact(
    code: Bytecode,
    regs: List[Reg] | List[tIndex],
    op: Opcode,
    idx: int,
    debug: Optional[List[fileRef]] = None,
    func: Optional[Function] = None,
) -> str:
    """
    Formats an opcode as a single compact line: mnemonic followed by its
    operands inlined (no separate raw-dict column). Registers are annotated
    with their resolved type (`regN<Type>`), constant-pool refs are resolved
    but keep their index (`15 (int #1)`), and type/function/global refs use
    the `t@`/`f@`/`g@` convention.
    """
    df = op.df
    schema = opcodes.get(op.op or "", {})
    parts: List[str] = []
    for name, ptype in schema.items():
        val = df.get(name)
        if val is None:
            continue
        try:
            if ptype == "Reg":
                parts.append(_reg_str(code, regs, val.value))
            elif ptype == "Regs":
                parts.append("(" + ", ".join(_reg_str(code, regs, r.value) for r in val.value) + ")")
            elif ptype == "RefInt":
                parts.append(f"{val.resolve(code).value} (int #{val.value})")
            elif ptype == "RefFloat":
                parts.append(f"{val.resolve(code).value} (float #{val.value})")
            elif ptype == "RefBytes":
                parts.append(f"bytes #{val.value} (len={len(val.resolve(code))})")
            elif ptype == "RefString":
                escaped = _escape_str(val.resolve(code), '"')
                parts.append(f'"{escaped}" (str #{val.value})')
            elif ptype == "RefFun":
                parts.append(f"f@{val.value}")
            elif ptype == "RefGlobal":
                parts.append(f"g@{val.value}")
            elif ptype == "RefType":
                parts.append(f"t@{val.value}")
            elif ptype == "RefField":
                parts.append(_field_label_compact(code, func, regs, op.op or "", df))
            elif ptype == "RefEnumConstruct":
                parts.append(f"e@{val.value}")
            elif ptype == "JumpOffset":
                parts.append(f"-> {idx + 1 + val.value}")
            elif ptype == "JumpOffsets":
                targets = [f"{i}:->{idx + 1 + o.value}" for i, o in enumerate(val.value) if o.value != 0]
                parts.append("[" + ", ".join(targets) + "]")
            elif ptype == "InlineBool":
                parts.append("true" if val.value else "false")
            elif ptype == "InlineInt":
                parts.append(str(val.value))
            else:
                parts.append(str(val))
        except Exception as e:
            parts.append(f"<{name} err: {e}>")

    file_info = ""
    if debug:
        file_info = f"[{debug[idx].resolve_pretty(code)}] "
    args_str = (" " + " ".join(parts)) if parts else ""

    comment_str = ""
    if func is not None:
        comment = code.annotations.get_comment(func.findex.value, idx)
        if comment:
            comment_str = f"  ; {comment}"

    return f"{file_info}{idx:>3}. {op.op}{args_str}{comment_str}"


def func(code: Bytecode, func: Function | Native) -> str:
    """
    Generates a human-readable printout and disassembly of a function or native.
    """
    if isinstance(func, Native):
        return native_header(code, func)
    res = ""
    res += func_header(code, func) + "\n"
    res += "Reg types:\n"
    for i, reg in enumerate(func.regs):
        res += f"  {i}. {type_name(code, reg.resolve(code))} (t@{reg.value})\n"
    if func.has_debug and func.assigns and func.version and func.version >= 3:
        res += "\nAssigns:\n"
        for assign in func.assigns:
            res += f"Op {assign[1].value - 1}: {assign[0].resolve(code)}\n"
    res += "\nOps:\n"
    for i, op in enumerate(func.ops):
        res += (
            fmt_op(
                code,
                func.regs,
                op,
                i,
                debug=func.debuginfo.value if func.debuginfo else None,
                func=func,
            )
            + "\n"
        )
    res += "\nCalls:\n"
    for i, call in enumerate(func.calls):
        res += f"  {i}. {func_header(code, call.resolve(code))}\n"
    res += "\nXrefs:\n"
    for i, caller in enumerate(func.called_by(code)):
        res += f"  {i}. {func_header(code, caller.resolve(code))}\n"
    return res


def gen_docs_for_obj(code: Bytecode, obj: Obj, static_obj: Optional[Obj] = None) -> str:
    """
    Generates HTML documentation for an Obj (and its static counterpart if provided).
    Static members from static_obj are rendered inline, marked as static.
    """
    name = obj.name.resolve(code)
    res = "<!DOCTYPE html><html lang='en'><head>"
    res += "<meta charset='UTF-8'>"
    res += (
        "<link rel='stylesheet' href='https://cdn.jsdelivr.net/gh/N3rdL0rd/holiday.css/dist/holiday.min.css'>"
    )
    res += f"<title>{name} (crashlink auto API docs)</title></head><body>"
    res += f"<main><h1><code>{name}</code>"
    if obj.super.value > 0:
        superobj = obj.super.resolve(code)
        assert isinstance(superobj.definition, Obj), "super should be an Obj"
        super_name = superobj.definition.name.resolve(code)
        # Link to the dynamic (non-$) counterpart's page
        page_name = destaticify(super_name)
        res += f" <small>(inherits from <a href='{page_name}.html'><code>{super_name}</code></a>)</small>"
    res += "</h1>"

    res += "<h2>Fields</h2><ul>"
    for field in obj.fields:
        res += f"<li><code>{field.name.resolve(code)}</code>: <code>{type_name(code, field.type.resolve(code))}</code></li>"
    if static_obj:
        for field in static_obj.fields:
            res += f"<li><em>static</em> <code>{field.name.resolve(code)}</code>: <code>{type_name(code, field.type.resolve(code))}</code></li>"
    res += "</ul>"

    res += "<h2>Protos</h2><ul>"
    for proto in obj.protos:
        res += f"<li>{func_header_html(code, proto.findex.resolve(code))}</li>"
    if static_obj:
        for proto in static_obj.protos:
            res += f"<li><em>static</em> {func_header_html(code, proto.findex.resolve(code))}</li>"
    res += "</ul>"

    res += "<h2>Bindings</h2><ul>"
    for binding in obj.bindings:
        res += f"<li>{func_header_html(code, binding.findex.resolve(code))}</li>"
    if static_obj:
        for binding in static_obj.bindings:
            res += f"<li><em>static</em> {func_header_html(code, binding.findex.resolve(code))}</li>"
    res += "</ul></main><footer>Generated by crashlink</footer></body></html>"
    return res


def gen_docs(code: Bytecode) -> Dict[str, str]:
    """
    Generates a set of HTML documentation pages for all Objects in the bytecode. Returns Dict[path, html].
    Dynamic/static class pairs are merged into a single page named after the dynamic class.
    Static-only classes (no dynamic counterpart) get their own page.
    """
    res = {}
    kind = Type.TYPEDEFS.index(Obj)

    def _process(defn: Obj) -> None:
        is_static = getattr(defn, "_is_static", None)
        # Static classes with a dynamic counterpart are rendered as part of that page — skip them.
        if is_static is True and getattr(defn, "_dynamic", None) is not None:
            return
        static_obj: Optional[Obj] = getattr(defn, "_static", None) if is_static is False else None
        page_name = destaticify(defn.name.resolve(code))
        res[page_name + ".html"] = gen_docs_for_obj(code, defn, static_obj)

    try:
        if not USE_TQDM:
            for obj in code.types:
                if obj.kind.value == kind:
                    if not isinstance(obj.definition, Obj):
                        raise TypeError(f"Expected Obj, got {obj.definition}")
                    _process(obj.definition)
        else:
            for obj in tqdm(code.types):  # pyright: ignore[reportPossiblyUnboundVariable]
                if obj.kind.value == kind:
                    if not isinstance(obj.definition, Obj):
                        raise TypeError(f"Expected Obj, got {obj.definition}")
                    _process(obj.definition)
    except KeyboardInterrupt:
        print("Aborted.")
    return res


def _class_md_path(name: str) -> str:
    """docs-relative path for a class page. name must already be destaticified."""
    return name.replace(".", "/") + ".md"


def _rel_path(from_path: str, to_path: str) -> str:
    """Compute a relative path from from_path to to_path (both docs-relative, forward slashes)."""
    from_parts = from_path.replace("\\", "/").split("/")[:-1]
    to_parts = to_path.replace("\\", "/").split("/")
    common = 0
    for i in range(min(len(from_parts), len(to_parts))):
        if from_parts[i] == to_parts[i]:
            common += 1
        else:
            break
    ups = len(from_parts) - common
    rel_parts = [".."] * ups + to_parts[common:]
    return "/".join(rel_parts) if rel_parts else to_parts[-1]


def func_header_md(code: Bytecode, func: Function | Native) -> str:
    """Generates a Markdown-safe one-line function signature."""
    if isinstance(func, Native):
        fun_type = func.type.resolve(code).definition
        lib = func.lib.resolve(code)
        name = func.name.resolve(code)
        if isinstance(fun_type, Fun):
            args = ", ".join(type_name(code, a.resolve(code)) for a in fun_type.args)
            ret = type_name(code, fun_type.ret.resolve(code))
            return f"`f@{func.findex.value}` `{lib}.{name}` \\[native\\] `({args}) → {ret}`"
        return f"`f@{func.findex.value}` `{lib}.{name}` \\[native\\]"
    assert isinstance(func, Function)
    fname = code.partial_func_name(func)
    fun_type = func.type.resolve(code).definition
    if isinstance(fun_type, Fun):
        args = ", ".join(type_name(code, a.resolve(code)) for a in fun_type.args)
        ret = type_name(code, fun_type.ret.resolve(code))
        return f"`f@{func.findex.value}` `{fname}({args}) → {ret}`"
    return f"`f@{func.findex.value}` `{fname}`"


def gen_mkdocs_for_obj(code: Bytecode, obj: Obj, static_obj: Optional[Obj] = None) -> str:
    """Generates a Starlight-compatible Markdown page for an Obj pair."""
    name = obj.name.resolve(code)
    page_path = _class_md_path(destaticify(name))
    escaped = name.replace('"', '\\"')
    lines: List[str] = ["---", f'title: "{escaped}"', "---", "", f"# `{name}`", ""]

    if obj.super.value > 0:
        superobj = obj.super.resolve(code)
        if isinstance(superobj.definition, Obj):
            super_name = superobj.definition.name.resolve(code)
            super_page_path = _class_md_path(destaticify(super_name))
            rel = _rel_path(page_path, super_page_path)
            lines += [f"**Inherits from:** [`{super_name}`]({rel})", ""]

    lines += ["## Fields", ""]
    instance_fields = obj.fields
    static_fields = static_obj.fields if static_obj else []
    if instance_fields or static_fields:
        lines += ["| | Name | Type |", "|---|------|------|"]
        for field in instance_fields:
            lines.append(
                f"| | `{field.name.resolve(code)}` | `{type_name(code, field.type.resolve(code))}` |"
            )
        for field in static_fields:
            lines.append(
                f"| *static* | `{field.name.resolve(code)}` | `{type_name(code, field.type.resolve(code))}` |"
            )
    else:
        lines.append("*No fields.*")
    lines.append("")

    lines += ["## Protos", ""]
    instance_protos = obj.protos
    static_protos = static_obj.protos if static_obj else []
    if instance_protos or static_protos:
        for proto in instance_protos:
            lines.append(f"- {func_header_md(code, proto.findex.resolve(code))}")
        for proto in static_protos:
            lines.append(f"- *static* {func_header_md(code, proto.findex.resolve(code))}")
    else:
        lines.append("*No protos.*")
    lines.append("")

    lines += ["## Bindings", ""]
    instance_bindings = obj.bindings
    static_bindings = static_obj.bindings if static_obj else []
    if instance_bindings or static_bindings:
        for binding in instance_bindings:
            lines.append(f"- {func_header_md(code, binding.findex.resolve(code))}")
        for binding in static_bindings:
            lines.append(f"- *static* {func_header_md(code, binding.findex.resolve(code))}")
    else:
        lines.append("*No bindings.*")

    return "\n".join(lines)


def gen_mkdocs(code: Bytecode, site_name: str = "API Reference") -> Dict[str, str]:
    """
    Generates a complete MkDocs + Material project for the bytecode's API.
    Returns Dict[relative_path, content]. Dynamic/static pairs are merged into one page.
    """
    res: Dict[str, str] = {}
    kind = Type.TYPEDEFS.index(Obj)
    num_classes = 0

    def _process(defn: Obj) -> None:
        nonlocal num_classes
        if getattr(defn, "_is_static", None) is True and getattr(defn, "_dynamic", None) is not None:
            return
        static_obj: Optional[Obj] = (
            getattr(defn, "_static", None) if getattr(defn, "_is_static", None) is False else None
        )
        page_name = destaticify(defn.name.resolve(code))
        res["src/content/docs/" + _class_md_path(page_name)] = gen_mkdocs_for_obj(code, defn, static_obj)
        num_classes += 1

    try:
        if not USE_TQDM:
            for obj in code.types:
                if obj.kind.value == kind:
                    if not isinstance(obj.definition, Obj):
                        raise TypeError(f"Expected Obj, got {obj.definition}")
                    _process(obj.definition)
        else:
            for obj in tqdm(code.types):  # pyright: ignore[reportPossiblyUnboundVariable]
                if obj.kind.value == kind:
                    if not isinstance(obj.definition, Obj):
                        raise TypeError(f"Expected Obj, got {obj.definition}")
                    _process(obj.definition)
    except KeyboardInterrupt:
        print("Aborted.")

    res["src/content/docs/index.md"] = (
        f'---\ntitle: "{site_name}"\n---\n\n'
        f"# {site_name}\n\n"
        f"Auto-generated from HashLink bytecode using [crashlink](https://github.com/N3rdL0rd/crashlink).\n\n"
        f"{num_classes} classes documented.\n"
    )

    # Derive sidebar structure from generated pages
    dirs: set[str] = set()
    top_files: List[str] = []
    prefix = "src/content/docs/"
    for path in res:
        if not path.startswith(prefix) or path == prefix + "index.md":
            continue
        rel = path[len(prefix) :]
        if "/" in rel:
            dirs.add(rel.split("/")[0])
        else:
            top_files.append(rel[:-3])  # strip .md

    sidebar_lines = ["        sidebar: ["]
    if top_files:
        sidebar_lines += [
            "          { label: 'Top-level', collapsed: true, items: [",
        ]
        for name in sorted(top_files):
            safe = name.replace("'", "\\'")
            sidebar_lines.append(f"            {{ label: '{safe}', link: '{safe}' }},")
        sidebar_lines.append("          ] },")
    for d in sorted(dirs):
        safe = d.replace("'", "\\'")
        sidebar_lines.append(
            f"          {{ label: '{safe}', autogenerate: {{ directory: '{safe}' }}, collapsed: true }},"
        )
    sidebar_lines.append("        ],")
    sidebar_str = "\n".join(sidebar_lines)

    res["astro.config.mjs"] = (
        "import { defineConfig } from 'astro/config';\n"
        "import starlight from '@astrojs/starlight';\n\n"
        "export default defineConfig({\n"
        "  integrations: [\n"
        "    starlight({\n"
        f"      title: '{site_name}',\n"
        "      pagination: false,\n"
        "      lastUpdated: false,\n"
        f"{sidebar_str}\n"
        "    }),\n"
        "  ],\n"
        "});\n"
    )

    res["package.json"] = (
        "{\n"
        '  "name": "api-reference",\n'
        '  "type": "module",\n'
        '  "scripts": {\n'
        '    "dev": "astro dev",\n'
        '    "build": "astro build",\n'
        '    "preview": "astro preview"\n'
        "  },\n"
        '  "dependencies": {\n'
        '    "@astrojs/starlight": "^0.32.0",\n'
        '    "astro": "^5.0.0"\n'
        "  }\n"
        "}\n"
    )

    res["tsconfig.json"] = '{\n  "extends": "astro/tsconfigs/strict"\n}\n'

    res[".github/workflows/deploy.yml"] = (
        "name: Deploy to GitHub Pages\n\n"
        "on:\n"
        "  push:\n"
        "    branches: [main]\n"
        "  workflow_dispatch:\n\n"
        "permissions:\n"
        "  contents: read\n"
        "  pages: write\n"
        "  id-token: write\n\n"
        "concurrency:\n"
        "  group: pages\n"
        "  cancel-in-progress: false\n\n"
        "jobs:\n"
        "  build:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "      - uses: actions/setup-node@v4\n"
        "        with:\n"
        "          node-version: 20\n"
        "      - run: npm ci\n"
        "      - run: npm run build\n"
        "      - uses: actions/upload-pages-artifact@v3\n"
        "        with:\n"
        "          path: dist/\n\n"
        "  deploy:\n"
        "    needs: build\n"
        "    runs-on: ubuntu-latest\n"
        "    environment:\n"
        "      name: github-pages\n"
        "      url: ${{ steps.deployment.outputs.page_url }}\n"
        "    steps:\n"
        "      - id: deployment\n"
        "        uses: actions/deploy-pages@v4\n"
    )

    res["src/content.config.ts"] = (
        "import { defineCollection } from 'astro:content';\n"
        "import { docsLoader } from '@astrojs/starlight/loaders';\n"
        "import { docsSchema } from '@astrojs/starlight/schema';\n\n"
        "export const collections = {\n"
        "  docs: defineCollection({ loader: docsLoader(), schema: docsSchema() }),\n"
        "};\n"
    )

    return res


from dataclasses import dataclass, field as dc_field


@dataclass
class MethodEntry:
    findex: int
    method_name: str
    first_line: int


@dataclass
class ClassEntry:
    canonical_name: str
    first_line: int
    methods: List[MethodEntry] = dc_field(default_factory=list)


def file_class_map(code: Bytecode) -> Dict[str, List[ClassEntry]]:
    """Return source-file → ordered class list with per-method line info.

    Heuristic: for each function with debug info, take the minimum
    non-zero line number across all its opcodes as its "start line".
    Classes are identified via the pseudo method registry (static + instance
    unified by destaticify).  Within each file, classes are sorted by their
    earliest start line; methods within each class are sorted the same way.
    Functions not registered to any class appear under the synthetic class
    name "(standalone)".

    Returns {} if the bytecode has no debug info.
    """
    from .pseudo import _method_registry
    from .core import destaticify

    if not code.has_debug_info:
        return {}

    reg = _method_registry(code)
    fmap = code.get_findex_map()

    # (file_path, canonical_class) -> list of MethodEntry
    _groups: Dict[Tuple[str, str], List[MethodEntry]] = {}

    for findex, func in fmap.items():
        if isinstance(func, Native):
            continue
        if not func.has_debug or not func.debuginfo or not func.debuginfo.value:
            continue

        # Minimum non-zero line across all ops = best proxy for declaration line
        lines = [ref.line for ref in func.debuginfo.value if ref.line > 0]
        if not lines:
            continue
        first_line = min(lines)

        try:
            file_path = func.resolve_file(code)
        except Exception:
            continue

        if findex in reg:
            obj, method_name, _ = reg[findex]
            canonical = destaticify(obj.name.resolve(code))
        else:
            method_name = full_func_name_str(code, func)
            canonical = "(standalone)"

        key = (file_path, canonical)
        _groups.setdefault(key, []).append(
            MethodEntry(findex=findex, method_name=method_name, first_line=first_line)
        )

    # Sort methods within each class by first_line
    for entries in _groups.values():
        entries.sort(key=lambda e: e.first_line)

    # Group by file, then build ClassEntry list sorted by earliest method line
    file_map: Dict[str, Dict[str, ClassEntry]] = {}
    for (file_path, canonical), entries in _groups.items():
        class_first_line = entries[0].first_line
        if file_path not in file_map:
            file_map[file_path] = {}
        if canonical not in file_map[file_path]:
            file_map[file_path][canonical] = ClassEntry(
                canonical_name=canonical,
                first_line=class_first_line,
                methods=entries,
            )
        else:
            # Merge if the same class appears in the same file (static + instance split)
            existing = file_map[file_path][canonical]
            existing.methods.extend(entries)
            existing.methods.sort(key=lambda e: e.first_line)
            existing.first_line = min(existing.first_line, class_first_line)

    # Sort classes within each file by first_line
    return {
        fp: sorted(classes.values(), key=lambda c: c.first_line) for fp, classes in sorted(file_map.items())
    }


def full_func_name_str(code: Bytecode, func: Function) -> str:
    """Safe full_func_name that never raises."""
    try:
        name = code.full_func_name(func)
        return name if name else f"f@{func.findex.value}"
    except Exception:
        return f"f@{func.findex.value}"


__all__ = [
    "type_name",
    "type_to_haxe",
    "func_header",
    "native_header",
    "is_std",
    "is_static",
    "pseudo_from_op",
    "fmt_op",
    "func",
    "gen_mkdocs",
    "file_class_map",
    "MethodEntry",
    "ClassEntry",
    "full_func_name_str",
]
