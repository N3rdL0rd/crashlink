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
from typing import TYPE_CHECKING, Callable, Dict, List, Optional, Set, Tuple

from ..core import (
    Abstract,
    Bytecode,
    Enum,
    Fun,
    Function,
    Native,
    Null,
    Obj,
    Packed,
    Ref,
    Type,
    Virtual,
)

if TYPE_CHECKING:
    pass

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
            fields = sorted((f.name.resolve(code), f.type.value) for f in defn.fields)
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
        name = code.full_func_name(target)
        owner, dot, meth = name.rpartition(".")
        if owner:
            name = self.canonical_type(owner) + dot + meth
        # `__anon_N` is what decompiled output calls a lifted closure; the original has no name for it,
        # so a closure is always identified by what it does.
        if name != "<none>" and not name.rsplit(".", 1)[-1].startswith("__anon_"):
            return ("fn", name)
        return ("anon", self._function_digest(target))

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
            while stack:
                sub = stack.pop()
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
        proto = self.code.proto_by_pindex(defn, field)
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
        if not isinstance(defn, Obj):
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
        if isinstance(defn, Obj):
            proto = self.code.proto_by_pindex(defn, field)
            if proto is not None:
                return proto.name.resolve(self.code)
        elif isinstance(defn, Virtual) and field < len(defn.fields):
            return defn.fields[field].name.resolve(self.code)
        self.unstable = True
        return f"field{field}"

    def field(self, obj_type: Type, field: int) -> str:
        defn = obj_type.definition
        if isinstance(defn, (Obj, Virtual)):
            try:
                return defn.resolve_fields(self.code)[field].name.resolve(self.code)
            except (IndexError, ValueError):
                pass
        self.unstable = True
        return f"field{field}"

    # -- globals ------------------------------------------------------------------------------

    def global_(self, gindex: int) -> Tuple[str, ...]:
        """A global: a string constant by its text, a constant object by its contents, a class or
        enum holder by its type (each type has one)."""
        code = self.code
        desc = self.type_index(code.global_types[gindex].value)
        initial = code.initialized_globals.get(gindex)
        defn = code.global_types[gindex].resolve(code).definition
        if initial is not None:
            if isinstance(defn, Obj) and defn.name.resolve(code) == "String":
                try:
                    return ("str", code.const_str(gindex))
                except (ValueError, TypeError):
                    pass
            try:
                items = sorted((str(k), _plain(v)) for k, v in initial.items())
                return ("const", desc, repr(items))
            except _Unplain:
                pass
        elif isinstance(defn, (Obj, Enum)):
            return ("global", desc)
        self.unstable = True
        return ("global?", desc, str(gindex))


class _Unplain(Exception):
    pass


def _plain(value: object) -> object:
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return value
    inner = getattr(value, "value", None)
    if isinstance(inner, (bool, int, float, str, bytes)):
        return inner
    raise _Unplain


def reg_kind(namer: Namer, func: Function, reg: int) -> int:
    return namer.kind_of(func.regs[reg].value)


def is_int_like(kind: int) -> bool:
    return kind in INT_KINDS


def optional_name(code: Bytecode, func: Function) -> Optional[str]:
    name = code.full_func_name(func)
    return None if name == "<none>" else name
