"""Image-independent names for the things an opcode refers to.

Two bytecode images number their types, functions, globals and fields differently even when they
come from the same program. A signature can only be compared across images if every reference is
replaced by something that does not depend on the numbering: a name, or, where a thing has no
name, a description of what it is. Whenever no stable description exists the name carries the raw
index and is marked `unstable`; such a signature is only ever equal to one from an image that
numbers things the same way, which keeps the comparison sound.
"""

from __future__ import annotations

import re
import struct
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set, Tuple

from ..core import (
    Abstract,
    Bytecode,
    Bytes,
    Enum,
    F32,
    F64,
    Fun,
    Function,
    I32,
    I64,
    Native,
    Null,
    Obj,
    Opcode,
    Packed,
    Ref,
    Reg,
    Type,
    U8,
    U16,
    Virtual,
)

# Kinds whose values are integers of some width, as opposed to floats, objects or dynamic values.
INT_KINDS = frozenset({1, 2, 3, 4, 7})  # U8 U16 I32 I64 Bool
FLOAT_KINDS = frozenset({5, 6})  # F32 F64
VOID_KIND = 0

_CLOSURE_CTX = re.compile(r"__ClosureCtx_\d+\Z")


def is_closure_ctx_name(name: str) -> bool:
    """Whether a dotted name ends in the capture-context enum name the renderer
    gives an anonymous closure's context (`__ClosureCtx_` plus its type index)."""
    return _CLOSURE_CTX.match(name.rsplit(".", 1)[-1].lstrip("$")) is not None


def _destatic(name: str) -> str:
    head, dot, last = name.rpartition(".")
    return f"{head}{dot}{last.lstrip(chr(36))}" if dot else last.lstrip(chr(36))


def _public_spelling(name: str) -> str:
    parts = name.split(".")
    if len(parts) >= 2 and parts[-2].startswith("_") and len(parts[-2]) > 1:
        del parts[-2]
        return ".".join(parts)
    return name


def _slot_name(name: str, owner: str, occurrence: int) -> str:
    return f"{owner}::{name}#{occurrence}"


def _disambiguate(slots: Dict[int, Tuple[str, str, int]]) -> Dict[int, str]:
    counts = Counter(name for name, _, _ in slots.values())
    return {
        slot: _slot_name(name, owner, occurrence) if counts[name] > 1 else name
        for slot, (name, owner, occurrence) in slots.items()
    }


@dataclass
class _ImageNames:
    fields: Dict[int, Dict[int, str]] = field(default_factory=dict)
    methods: Dict[int, Dict[int, str]] = field(default_factory=dict)
    globals: Optional[Dict[int, Tuple[str, ...]]] = None


class Namer:
    """Stable names for the references of one bytecode image."""

    def __init__(self, code: Bytecode, function_digest: Callable[[Function], str]):
        self.code = code
        self._function_digest = function_digest
        self._types: Dict[int, str] = {}
        self._active: Dict[int, int] = {}
        self._recursive_roots: Dict[int, str] = {}
        self._labels: Dict[int, int] = {}
        self._backrefs = 0
        self._children: Optional[Dict[int, List[Obj]]] = None
        self.unstable = False
        """Set when a name had to fall back to a raw index."""
        # The set of type names is a property of the image, not of the function being
        # named, and a `signature()` call builds a fresh Namer per function: cache it on
        # the image (as `_signers` does) so scoring an image does not re-resolve every
        # type name once per function.
        cached = code.__dict__.get("_type_names")
        if cached is None:
            names: Set[str] = set()
            private: Dict[str, str] = {}
            for typ in code.types:
                defn = typ.definition
                if isinstance(defn, (Obj, Enum, Abstract)):
                    try:
                        raw = defn.name.resolve(code)
                    except Exception:
                        continue
                    name = _destatic(raw)
                    names.add(name)
                    # Two modules may each define a private type of this name.
                    # Neither may claim the public spelling in that case.
                    public = _public_spelling(name)
                    if public != name and private.setdefault(public, name) != name:
                        names.add(public)
            code.__dict__["_type_names"] = names
            cached = names
        self._type_names: Set[str] = cached

    def canonical_type(self, name: str) -> str:
        """A type name with a private module segment dropped, when that is provably
        the same type: `pkg._Mod.Name` is the private `Name` of module `Mod`, the
        same declaration spelled `pkg.Name` when it is public in its own module.
        The segment is dropped only when the stripped name denotes no other type
        in this image, so a private and a public type of one short name in one
        image are never merged."""
        stripped = _public_spelling(name)
        if stripped != name and _destatic(stripped) not in self._type_names:
            return stripped
        return name

    # -- types --------------------------------------------------------------------------------

    def type_index(self, index: int) -> str:
        """Name a type structurally, using distances to its enclosing types.

        A cycle can be entered at different points. A name computed inside a
        cycle can refer to its caller, and even a complete recursive name may
        unfold differently under an active ancestor. Only acyclic names may
        be reused at arbitrary depths. Within a root, label completed recursive
        subgraphs so repeated edges do not expand the same cycle exponentially.
        """
        cached = self._types.get(index)
        if cached is not None:
            return cached
        depth = len(self._active)
        if not depth and index in self._recursive_roots:
            return self._recursive_roots[index]
        if index in self._active:
            self._backrefs += 1
            # Zero means self, one means the parent, etc. Image-local type
            # table positions have no meaning across compilations.
            return f"rec^{depth - 1 - self._active[index]}"
        if index in self._labels:
            self._backrefs += 1
            return f"#{self._labels[index]}"
        before = self._backrefs
        self._active[index] = depth
        try:
            text = self.type(self.code.types[index])
            if before == self._backrefs:
                self._types[index] = text
            elif not depth:
                self._recursive_roots[index] = text
            else:
                label = len(self._labels)
                self._labels[index] = label
                text = f"#{label}={text}"
            return text
        finally:
            del self._active[index]
            if not depth:
                self._labels.clear()

    def type(self, typ: Type) -> str:
        code = self.code
        defn = typ.definition
        kind = typ.kind.value
        if isinstance(defn, Obj):
            return f"obj:{self.canonical_type(defn.name.resolve(code))}"
        if isinstance(defn, Enum):
            # An anonymous capture context has no name in the original (its name
            # index reads whatever string sits first in the table), and the
            # renderer's spelling carries its type index, which differs between
            # images. One token for all of them; their constructs are compared
            # by the fields they carry, under the one construct name.
            if defn.name.value == 0 or is_closure_ctx_name(defn.name.resolve(code)):
                return "enum:__ClosureCtx"
            return f"enum:{self.canonical_type(defn.name.resolve(code))}"
        if isinstance(defn, Abstract):
            return f"abs:{self.canonical_type(defn.name.resolve(code))}"
        if isinstance(defn, Fun):
            args = ",".join(self.type_index(a.value) for a in defn.args)
            return f"fun({args})->{self.type_index(defn.ret.value)}"
        if isinstance(defn, (Ref, Null)):
            return f"{type(defn).__name__}({self.type_index(defn.type.value)})"
        if isinstance(defn, Packed):
            return f"Packed({self.type_index(defn.inner.value)})"
        if isinstance(defn, Virtual):
            # Traverse in name order, not table order, before assigning labels.
            # Same-named fields retain their relative slot order.
            fields = sorted(((f.name.resolve(code), f.type.value) for f in defn.fields), key=lambda f: f[0])
            return "virt{" + ",".join(f"{name}:{self.type_index(i)}" for name, i in fields) + "}"
        return Type.TYPEDEFS[kind].__name__

    def kind_of(self, index: int) -> int:
        return self.code.types[index].kind.value

    # -- functions ----------------------------------------------------------------------------

    def function(self, findex: int) -> Tuple[str, ...]:
        """A callee: its name if it has one, else the signature of its body (a lifted closure)."""
        code = self.code
        target = code.get_findex_map().get(findex)
        if target is None:
            self.unstable = True
            return ("fn?", str(findex))
        if isinstance(target, Native):
            return ("native", code.full_func_name(target))
        proto = code.get_proto_map().get(findex)
        if proto is not None:
            owners = code._proto_owner_map
        else:
            if findex not in code.get_field_map():
                return ("anon", self._function_digest(target))
            owners = code._field_owner_map
        obj = owners.get(findex) if owners is not None else None
        if obj is None:
            return ("anon", self._function_digest(target))
        fields = obj.resolve_fields(code) if obj.bindings else []
        binding = None
        if proto is not None:
            meth = proto.name.resolve(code)
        else:
            # Use flattened slot order for aliases so the name does not depend
            # on serialized binding order, which not every reader preserves.
            binding = max((b for b in obj.bindings if b.findex.value == findex), key=lambda b: b.field.value)
            meth = fields[binding.field.value].name.resolve(code)
        if meth.rsplit(".", 1)[-1].startswith("__anon_"):
            return ("anon", self._function_digest(target))
        owner = self.canonical_type(obj.name.resolve(code))
        protos = [p for p in obj.protos if p.name.resolve(code) == meth]
        bindings = [b for b in obj.bindings if fields[b.field.value].name.resolve(code) == meth]
        if len(protos) + len(bindings) > 1:
            if proto is not None:
                occurrence = next(i for i, p in enumerate(protos) if p is proto)
                return ("fn", _slot_name(meth, owner + ":proto", occurrence))
            if binding is not None:
                occurrence = sum(b.field.value < binding.field.value for b in bindings)
                return ("fn", _slot_name(meth, owner + ":binding", occurrence))
        return ("fn", f"{owner}.{meth}")

    def _image_names(self) -> _ImageNames:
        index = self.code.__dict__.get("_equiv_names")
        if index is None:
            index = self.code.__dict__.setdefault("_equiv_names", _ImageNames())
        return index

    def _ancestors(self, defn: Obj) -> List[Obj]:
        out: List[Obj] = []
        seen = set()
        current = defn
        while id(current) not in seen:
            out.append(current)
            seen.add(id(current))
            if current.super.value < 0:
                return out
            parent = current.super.resolve(self.code).definition
            if not isinstance(parent, Obj):
                break
            current = parent
        raise ValueError("Invalid class hierarchy")

    def _field_names(self, defn: Obj | Virtual) -> Dict[int, str]:
        cache = self._image_names().fields
        cached = cache.get(id(defn))
        if cached is not None:
            return cached
        owners = (
            [
                (self.canonical_type(obj.name.resolve(self.code)), obj.fields)
                for obj in reversed(self._ancestors(defn))
            ]
            if isinstance(defn, Obj)
            else [("virtual", defn.fields)]
        )
        slots: Dict[int, Tuple[str, str, int]] = {}
        for owner, fields in owners:
            local: Counter[str] = Counter()
            for member in fields:
                name = member.name.resolve(self.code)
                slots[len(slots)] = (name, owner, local[name])
                local[name] += 1
        out = _disambiguate(slots)
        cache[id(defn)] = out
        return out

    def _method_names(self, defn: Obj) -> Dict[int, str]:
        cache = self._image_names().methods
        cached = cache.get(id(defn))
        if cached is not None:
            return cached
        slots: Dict[int, Tuple[str, str, int]] = {}
        for obj in self._ancestors(defn):
            owner = self.canonical_type(obj.name.resolve(self.code))
            local: Counter[str] = Counter()
            for proto in obj.protos:
                slot = proto.pindex.value
                if slot < 0:
                    continue
                name = proto.name.resolve(self.code)
                slots.setdefault(slot, (name, owner, local[name]))
                local[name] += 1
        out = _disambiguate(slots)
        cache[id(defn)] = out
        return out

    def _subclasses(self, defn: Obj) -> List[Obj]:
        """Every class below `defn` in the image."""
        code = self.code
        if self._children is None:
            index_of = {id(t.definition): i for i, t in enumerate(code.types)}
            self._children = {}
            for t in code.types:
                if isinstance(t.definition, Obj) and t.definition.super.value >= 0:
                    self._children.setdefault(t.definition.super.value, []).append(t.definition)
            self._index_of = index_of
        # The subclass sets are a property of the image: `devirtualise` asks for the same
        # receiver types over and over (once per call site, in every function signed), so
        # memoise each walk on the image itself.
        memo = code.__dict__.setdefault("_subclass_memo", {})
        key = id(defn)
        out = memo.get(key)
        if out is None:
            out = []
            stack = list(self._children.get(self._index_of.get(key, -1), []))
            seen = {key}
            while stack:
                sub = stack.pop()
                if id(sub) in seen:
                    continue
                seen.add(id(sub))
                out.append(sub)
                stack.extend(self._children.get(self._index_of.get(id(sub), -1), []))
            memo[key] = out
        return out

    def devirtualise(self, obj_type: Type, field: int) -> Optional[Tuple[str, ...]]:
        """The function a method call on `obj_type` runs, if no class below it overrides the method.
        A virtual call then does the same as a direct call (the image is all there is)."""
        defn = obj_type.definition
        if not isinstance(defn, Obj):
            return None
        proto = self.code.proto_by_pindex(defn, field) if field >= 0 else None
        if proto is None:
            return None
        for sub in self._subclasses(defn):
            for other in sub.protos:
                if other.pindex.value == field and other.findex.value != proto.findex.value:
                    return None
        return self.function(proto.findex.value)

    def method_impls(self, obj_type: Type, field: int) -> List[int]:
        """Every findex a method call on `obj_type` could run: the proto resolved on
        `obj_type` itself and on every class below it. Empty for non-object receivers."""
        defn = obj_type.definition
        if not isinstance(defn, Obj) or field < 0:
            return []
        out: List[int] = []
        seen = set()
        stack = [defn] + self._subclasses(defn)
        while stack:
            sub = stack.pop()
            proto = self.code.proto_by_pindex(sub, field)
            if proto is not None and proto.findex.value not in seen:
                seen.add(proto.findex.value)
                out.append(proto.findex.value)
        return out

    def method(self, obj_type: Type, field: int) -> str:
        """The name a CallMethod/CallThis `field` operand addresses on a receiver of `obj_type`."""
        defn = obj_type.definition
        try:
            if isinstance(defn, Obj):
                return self._method_names(defn)[field]
            if isinstance(defn, Virtual):
                return self._field_names(defn)[field]
        except (KeyError, IndexError, ValueError):
            pass
        self.unstable = True
        return f"field{field}"

    def field(self, obj_type: Type, field: int) -> str:
        defn = obj_type.definition
        if isinstance(defn, (Obj, Virtual)):
            try:
                return self._field_names(defn)[field]
            except (KeyError, IndexError, ValueError):
                pass
        self.unstable = True
        return f"field{field}"

    # -- globals ------------------------------------------------------------------------------

    def _startup(self) -> Tuple[Optional[Function], List[Opcode]]:
        """The entry point and its leading opcodes, which always run once and in order.

        Haxe 4.3 follows type registration with an early return, so later branches do
        not matter unless one jumps back into the leading opcodes.
        """
        entry = self.code.get_findex_map().get(self.code.entrypoint.value)
        if not isinstance(entry, Function):
            return None, []
        ops = entry.ops
        end = next(
            (i for i, op in enumerate(ops) if op.op is None or "offset" in op.df or op.op == "Switch"),
            len(ops),
        )
        if any("offset" in op.df and i + 1 + op.df["offset"].value < end for i, op in enumerate(ops)):
            return None, []
        return entry, ops[:end]

    def _class_globals(self) -> Dict[int, Tuple[str, ...]]:
        """Identify class objects no type points at by the startup call that registers them.

        An interface has no holder type for its class object, and neither has a core type
        such as Float. Startup still names both, through `Type.initClass` and `Type.register`.
        """
        # `lift` imports this module.
        from .lift import uses_defs

        entry, ops = self._startup()
        if entry is None:
            return {}
        code = self.code
        regs = entry.regs
        aliased = {op.df["src"].value for op in entry.ops if op.op == "Ref"}
        names: Dict[int, str] = {}
        known: Dict[int, Tuple[str, ...]] = {}
        stored: Dict[int, List[int]] = {}
        out: Dict[int, Tuple[str, ...]] = {}

        def callee(op: Opcode) -> str:
            findex = op.df["fun"].value
            if findex not in names:
                names[findex] = code.full_func_name(op.df["fun"].resolve(code))
            return names[findex]

        def constant(reg: Reg, kind: str) -> Optional[str]:
            value = known.get(reg.value)
            return value[1] if value is not None and value[0] == kind else None

        for op in ops:
            value: Optional[Tuple[str, ...]] = None
            if op.op == "Type":
                value = ("type", self.type_index(op.df["ty"].value))
            elif op.op == "String":
                value = ("bytes", op.df["ptr"].resolve(code))
            elif op.op == "New":
                value = ("new", self.type_index(regs[op.df["dst"].value].value))
            elif op.op in ("Mov", "SafeCast"):
                source = known.get(op.df["src"].value)
                value = source if source is not None and source[0] == "class" else None
            elif op.op == "Call3" and callee(op) == "$Type.initClass":
                static = constant(op.df["arg0"], "type")
                instance = constant(op.df["arg1"], "type")
                name = constant(op.df["arg2"], "bytes")
                if static is not None and instance is not None and name is not None:
                    value = ("class", static, instance, name)
            elif op.op == "SetField":
                obj = op.df["obj"].value
                fresh = known.get(obj)
                owner = regs[obj].resolve(code).definition
                if fresh is not None and fresh[0] == "new" and isinstance(owner, Obj):
                    if self._field_names(owner).get(op.df["field"].value) == "__type__":
                        described = constant(op.df["src"], "type")
                        known[obj] = (*fresh[:2], described) if described is not None else ("",)
            elif op.op == "SetGlobal":
                reg, gindex = op.df["src"].value, op.df["global"].value
                held = known.get(reg)
                if held is not None and held[0] == "class":
                    out[gindex] = held
                elif held is not None and held[0] == "new":
                    stored.setdefault(reg, []).append(gindex)
            elif op.op == "Call2" and callee(op) == "$Type.register":
                name = constant(op.df["arg0"], "bytes")
                reg = op.df["arg1"].value
                held = known.get(reg)
                if name is not None and held is not None and held[0] == "new" and len(held) == 3:
                    for gindex in stored.get(reg, ()):
                        out[gindex] = ("coretype", *held[1:], name)
            for reg in uses_defs(op)[1]:
                known.pop(reg, None)
                stored.pop(reg, None)
                if value is not None and reg not in aliased:
                    known[reg] = value
        return out

    def _enum_globals(self) -> Dict[int, Tuple[str, ...]]:
        """Identify singleton constants by their __evalues__ loads, never by global order."""
        code = self.code
        entry, ops = self._startup()
        if entry is None:
            return {}
        out = {}
        for i, op in enumerate(ops):
            if op.op != "Call2" or i < 2 or i + 1 >= len(ops):
                continue
            a, b, load = ops[i - 2], ops[i - 1], ops[i + 1]
            if a.op != "Type" or b.op != "Type" or load.op != "Field":
                continue
            ty = b.df["ty"].value
            enum = code.types[ty].definition
            if not isinstance(enum, Enum):
                continue
            if (
                a.df["dst"].value == b.df["dst"].value
                or a.df["dst"].value != op.df["arg0"].value
                or b.df["dst"].value != op.df["arg1"].value
                or load.df["obj"].value != op.df["dst"].value
                or code.full_func_name(op.df["fun"].resolve(code)) != "$Type.initEnum"
            ):
                continue
            owner = entry.regs[load.df["obj"].value].resolve(code).definition
            if (
                not isinstance(owner, Obj)
                or self._field_names(owner).get(load.df["field"].value) != "__evalues__"
            ):
                continue
            desc = self.type_index(ty)
            if desc == "enum:__ClosureCtx":
                continue
            array = load.df["dst"].value
            for j in range(i + 2, len(ops) - 3, 4):
                index, read, cast, store = ops[j : j + 4]
                if (index.op, read.op, cast.op, store.op) != ("Int", "GetArray", "SafeCast", "SetGlobal"):
                    break
                g = store.df["global"].value
                if (
                    read.df["array"].value != array
                    or index.df["dst"].value == array
                    or index.df["dst"].value != read.df["index"].value
                    or read.df["dst"].value != cast.df["src"].value
                    or cast.df["dst"].value != store.df["src"].value
                    or entry.regs[cast.df["dst"].value].value != ty
                    or code.global_types[g].value != ty
                ):
                    break
                tag = index.df["ptr"].resolve(code).value
                if not 0 <= tag < len(enum.constructs):
                    break
                ctor = enum.constructs[tag]
                if not ctor.params:
                    out[g] = ("enum", desc, str(tag), ctor.name.resolve(code))
                if array in (read.df["dst"].value, cast.df["dst"].value):
                    break
        return out

    def _global_names(self) -> Dict[int, Tuple[str, ...]]:
        code = self.code
        holders: Dict[int, List[str]] = {}
        for i, typ in enumerate(code.types):
            defn = typ.definition
            if isinstance(defn, (Obj, Enum)) and 0 < defn._global.value <= len(code.global_types):
                owner = self.type_index(i)
                if owner != "enum:__ClosureCtx":
                    holders.setdefault(defn._global.value - 1, []).append(owner)

        constants = {const._global.value: const for const in code.constants}
        definitions = Counter(const._global.value for const in code.constants)
        startup = {**self._enum_globals(), **self._class_globals()}
        writes = Counter(
            op.df["global"].value for fn in code.functions for op in fn.ops if op.op == "SetGlobal"
        )
        candidates: Dict[int, Tuple[str, ...]] = {}
        for gindex, ref in enumerate(code.global_types):
            owners = sorted(holders.get(gindex, ()))
            const = constants.get(gindex)
            if const is None:
                if owners and gindex not in code.initialized_globals:
                    candidates[gindex] = ("global", self.type_index(ref.value), *owners)
                elif not owners and writes[gindex] == 1 and gindex in startup:
                    candidates[gindex] = startup[gindex]
                continue
            if definitions[gindex] != 1:
                continue
            obj = ref.resolve(code).definition
            if not isinstance(obj, Obj):
                continue
            try:
                slots = self._field_names(obj)
                fields = obj.resolve_fields(code)
                if len(fields) != len(const.fields):
                    continue
                items = []
                for i, (definition, raw) in enumerate(zip(fields, const.fields)):
                    typ = definition.type.resolve(code).definition
                    if raw.value < 0:
                        break
                    if isinstance(typ, (I32, U8, U16, I64)):
                        value: object = code.ints[raw.value].value
                    elif isinstance(typ, (F32, F64)):
                        value = struct.pack(">d", code.floats[raw.value].value).hex()
                    elif isinstance(typ, Bytes):
                        value = code.strings.value[raw.value]
                    else:
                        break
                    items.append((slots[i], type(typ).__name__, value))
                else:
                    if (
                        obj.name.resolve(code) == "String"
                        and len(items) == 2
                        and items[0][:2] == ("bytes", "Bytes")
                        and items[1][:2] == ("length", "I32")
                        and isinstance(text := items[0][2], str)
                        and items[1][2]
                        == (
                            len(text)
                            if text.isascii()
                            else len(text.encode("utf-16-le", errors="surrogatepass")) // 2
                        )
                    ):
                        candidates[gindex] = ("str", text)
                    else:
                        candidates[gindex] = (
                            "const",
                            self.type_index(ref.value),
                            repr(sorted(items)),
                            *owners,
                        )
            except (IndexError, ValueError):
                continue

        # Identical initial values are not an identity for distinct global cells.
        counts = Counter(candidates.values())
        # String tokens bypass the memory chain, so the cell must be immutable.
        return {
            index: token
            for index, token in candidates.items()
            if counts[token] == 1 and not (token[0] == "str" and writes[index])
        }

    def global_(self, gindex: int) -> Tuple[str, ...]:
        """Name a global by its unique holder or a supported constant initializer."""
        index = self._image_names()
        if index.globals is None:
            index.globals = self._global_names()
        name = index.globals.get(gindex)
        if name is not None:
            return name
        self.unstable = True
        types = self.code.global_types
        desc = self.type_index(types[gindex].value) if 0 <= gindex < len(types) else "?"
        return ("global?", desc, str(gindex))


def reg_kind(namer: Namer, func: Function, reg: int) -> int:
    return namer.kind_of(func.regs[reg].value)


def is_int_like(kind: int) -> bool:
    return kind in INT_KINDS


def optional_name(code: Bytecode, func: Function) -> Optional[str]:
    name = code.full_func_name(func)
    return None if name == "<none>" else name
