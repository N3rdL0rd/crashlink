"""
Export of a whole image as a Haxe project.

Every type the image declares outside the Haxe std is written to the module source would
have declared it in, under `src/`:

- A class, interface or enum named `pkg.Name` is the main type of `pkg/Name.hx`, unless
  debug info places its code in another file of the package, `pkg/Module.hx`: then it's
  declared there, and every reference to it goes through the module (`pkg.Module.Name`),
  since the bytecode names it `pkg.Name` either way. A top-level type in another module is
  imported for every module by `src/import.hx` instead.
- A private type is named `pkg._Module.Name`: it's declared `private` in `pkg/Module.hx`.
  A type that names one (as a superclass, field or signature) is declared in its module
  too, since Haxe reads a private type only from there. It keeps its bytecode name, with
  `@:native` when its package changes.
- An abstract is declared in the module its `_Impl_` class names.

Natives and std functions the code calls through externs are declared once, in
`Native.hx` and `StdFuncs.hx` at the root. `build.hxml` compiles the project to HashLink
with the image's `main`. Function bodies are decompiled, or stubbed (`stubs=True`): a
stubbed project has every type and signature of the image and compiles regardless of how
well bodies decompile.
"""

import collections
import os
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterable, List, Optional, Set, Tuple, Union

from .recovery import abstracts, typeinit
from . import disasm
from .core import Bytecode, Enum, Function, Native, Obj, is_static_name
from .stdlib.types import STD_TYPES

if TYPE_CHECKING:
    from . import pseudo

#: A type's own name, or a module's: what Haxe accepts as one.
_IDENTIFIER = re.compile(r"[A-Za-z_]\w*\Z")


@dataclass
class Declaration:
    """One type declared in a module."""

    kind: str  # "class", "interface", "enum" or "abstract"
    name: str
    private: bool
    #: The class (either half), interface (its static half), enum, or abstract (its
    #: `_Impl_` class) the declaration renders.
    definition: Union[Obj, Enum]
    #: First source line of the type's code, to keep the module's order; 0 when unknown.
    line: int = 0
    #: The type's index in the image's type list: the order declarations were laid out in,
    #: kept so ties (unknown lines, types moved between modules) sort the same however the
    #: declaration lists were built.
    index: int = 0


@dataclass
class Module:
    package: str
    name: str
    declarations: List[Declaration] = field(default_factory=list)

    @property
    def path(self) -> str:
        """`pkg/Module.hx`, relative to the source root."""
        parts = self.package.split(".") if self.package else []
        return "/".join([*parts, f"{self.name}.hx"])

    @property
    def dotted(self) -> str:
        return f"{self.package}.{self.name}" if self.package else self.name


@dataclass
class Layout:
    """Where each type of an image is declared."""

    #: Modules by dotted path.
    modules: Dict[str, Module]
    #: Public types of a package declared in another type's module: bytecode name ->
    #: source path. References are rewritten to it.
    paths: Dict[str, str]
    #: Top-level public types declared in another type's module, as source paths: a bare
    #: name can't be rewritten safely, so `import.hx` imports them everywhere.
    imports: List[str]
    #: The class whose `main` the image starts with, as source names it.
    main: Optional[str]
    #: Compiler defines the image was built with, where its code shows them (`-D name`).
    defines: List[str] = field(default_factory=list)
    #: Haxe libraries the build links (`-lib name`), providing the packages
    #: `exclude_packages` left out.
    libs: List[str] = field(default_factory=list)


def _bytecode_name(name: str) -> str:
    """A class's name without the static half's `$`."""
    path, _, last = name.rpartition(".")
    last = last.lstrip("$")
    return f"{path}.{last}" if path else last


def _split(name: str) -> Tuple[str, Optional[str], str]:
    """(package, module of a private type or None, type name) of a bytecode name."""
    parts = name.split(".")
    if len(parts) >= 2 and parts[-2].startswith("_"):
        return ".".join(parts[:-2]), parts[-2][1:], parts[-1]
    return ".".join(parts[:-1]), None, parts[-1]


def _halves(obj: Obj) -> List[Obj]:
    halves = [obj]
    for attr in ("static", "dynamic"):
        try:
            other = getattr(obj, attr)
        except (ValueError, AttributeError):
            continue
        if isinstance(other, Obj) and other is not obj:
            halves.append(other)
    return halves


def _functions(code: Bytecode, obj: Obj) -> List[Function]:
    found = []
    for half in _halves(obj):
        for member in list(half.protos) + list(half.bindings):
            try:
                func = member.findex.resolve(code)
            except Exception:
                continue
            if isinstance(func, Function):
                found.append(func)
    return found


def _function_file(code: Bytecode, func: Function) -> Optional[Tuple[str, int]]:
    """The file most of a function's code is on, and its first line there. Inlined code
    carries its own file, so the majority decides; line 0 is no position at all (the
    `throw null` an `abstract function` compiles to)."""
    if not func.has_debug or not func.debuginfo or not func.debuginfo.value:
        return None
    files = code.debugfiles.value if code.debugfiles is not None else []
    positioned = [ref for ref in func.debuginfo.value if ref.line > 0 and 0 <= ref.value < len(files)]
    if not positioned:
        return None
    fid = collections.Counter(ref.value for ref in positioned).most_common(1)[0][0]
    return str(files[fid]), min(ref.line for ref in positioned if ref.value == fid)


def _stem(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".hx")


def _source_file(code: Bytecode, functions: List[Function], name: str = "") -> Tuple[Optional[str], int]:
    """The file a type's functions are in, and the first line there: the file named after
    the type if any function is in it, else the one most are in. Macro-built members carry
    the macro's file, and can outnumber the type's own."""
    votes: collections.Counter = collections.Counter()
    first: Dict[str, int] = {}
    for func in functions:
        found = _function_file(code, func)
        if found is None:
            continue
        path, line = found
        votes[path] += 1
        first[path] = min(first.get(path, line), line)
    if not votes:
        return None, 0
    own = [path for path in votes if _stem(path) == name]
    path = max(own, key=votes.__getitem__) if own else votes.most_common(1)[0][0]
    return path, first[path]


def _reference_path(code: Bytecode, package: str, short: str, functions: List[Function]) -> Optional[str]:
    """The name a type's source declares it under when its bytecode name dropped the
    module (`pkg.Type` for a secondary `pkg.Module.Type`): the file its functions
    are in names the module. `None` when no file says, or the name is unchanged."""
    source, _ = _source_file(code, functions, short)
    if source is None:
        return None
    stem = _stem(source)
    if stem == short or not _IDENTIFIER.match(stem):
        return None
    return f"{package}.{stem}.{short}" if package else f"{stem}.{short}"


def _is_std(code: Bytecode, name: str, functions: List[Function]) -> bool:
    if name in STD_TYPES:
        return True
    # A newer or patched std than the table's: its code is in a std directory.
    files = [found[0] for found in (_function_file(code, func) for func in functions) if found is not None]
    return bool(files) and all("/std/" in path.replace("\\", "/") for path in files)


def _main_class(code: Bytecode) -> Optional[str]:
    """Bytecode name of the class whose static `main` the entry point calls last."""
    try:
        entry = code.fn(code.entrypoint.value)
    except Exception:
        return None
    if not isinstance(entry, Function):
        return None
    main = None
    for op in entry.ops:
        if not str(op.op).startswith("Call") or "fun" not in op.df:
            continue
        callee = op.df["fun"].resolve(code)
        if isinstance(callee, Function) and code.partial_func_name(callee) == "main":
            owner = code.full_func_name(callee).rpartition(".")[0]
            if is_static_name(owner):
                main = _bytecode_name(owner)
    return main


def layout(code: Bytecode, exclude_packages: Iterable[str] = ()) -> Layout:
    """Place every non-std type of `code` in its module.

    `exclude_packages` names package paths the project does not declare: types a
    `-lib` the build links already provides (a library's `steam`, `hscript`, `cdb`).
    A package entry excludes it and everything under it (`steam` excludes
    `steam.ugc`); references to its types still render as their plain names, which
    the library resolves."""
    excluded = tuple(exclude_packages)

    def skipped(package: str) -> bool:
        return any(package == name or package.startswith(name + ".") for name in excluded)

    modules: Dict[str, Module] = {}
    paths: Dict[str, str] = {}
    imports: List[str] = []
    enum_names = set()
    for typ in code.types:
        if isinstance(typ.definition, Enum) and typ.definition.name.value:
            enum_names.add(typ.definition.name.resolve(code))

    def place(package: str, module: str, declaration: Declaration, position: int) -> None:
        dotted = f"{package}.{module}" if package else module
        declaration.index = position
        modules.setdefault(dotted, Module(package, module)).declarations.append(declaration)

    seen_abstracts = set()
    for position, typ in enumerate(code.types):
        definition = typ.definition
        if isinstance(definition, Enum):
            # Unnamed enums are closure capture contexts, declared by their class.
            if not definition.name.value:
                continue
            name = definition.name.resolve(code)
            if _is_std(code, name, []):
                continue
            package, private_module, short = _split(name)
            if skipped(package):
                continue
            place(
                package,
                private_module or short,
                Declaration("enum", short, private_module is not None, definition),
                position,
            )
            continue
        if not isinstance(definition, Obj):
            continue
        raw = definition.name.resolve(code)
        abstract = abstracts.abstract_of(code, definition)
        if abstract is not None:
            if abstract.std or id(abstract) in seen_abstracts:
                continue
            seen_abstracts.add(id(abstract))
            package, _, module = abstract.module.rpartition(".")
            if skipped(package):
                continue
            line = _source_file(code, _functions(code, abstract.obj), abstract.name)[1]
            # An abstract's `_Impl_` class is always named `pkg._Module.Name_Impl_`,
            # private or not (Haxe gives every abstract's impl the module prefix), so
            # the path can't tell a `private abstract` from a public one. Declaring it
            # public reproduces the same bytecode name either way, and lets other
            # modules name it (`Data.Item`), which a private one forbids.
            place(
                package, module, Declaration("abstract", abstract.name, False, abstract.obj, line), position
            )
            continue
        if raw.endswith(abstracts.IMPL_SUFFIX) and not (
            _split(_bytecode_name(raw))[1] is not None
            and (functions := _functions(code, definition))
            and not _is_std(code, _bytecode_name(raw), functions)
        ):
            continue  # an std abstract, or one with no members left
        name = _bytecode_name(raw)
        interface = typeinit.interface_of(code, definition)
        if is_static_name(raw) and interface is None:
            continue  # the class's other half, or an enum's class object
        if not is_static_name(raw) and name in enum_names:
            continue
        functions = _functions(code, definition)
        if _is_std(code, name, functions):
            continue
        # An interface's registration name carries its module (`pkg._Module.Name` when
        # private) even where its static half's name does not.
        listed = interface.name if interface is not None else name
        package, private_module, short = _split(listed)
        if skipped(package):
            # A `-lib` provides the type, but its bytecode name can drop the module
            # (`steam.ugc.Result` for `steam.ugc.Query.Result`): keep the source path
            # so references still resolve.
            if private_module is None:
                reference = _reference_path(code, package, short, functions)
                if reference is not None:
                    paths[name] = reference
            continue
        kind = "interface" if interface is not None else "class"
        source, line = _source_file(code, functions, short)
        if private_module is not None:
            place(package, private_module, Declaration(kind, short, True, definition, line), position)
            continue
        module = short
        if source is not None:
            stem = _stem(source)
            if stem != short and _IDENTIFIER.match(stem):
                module = stem
                if package:
                    paths[name] = f"{package}.{stem}.{short}"
                else:
                    imports.append(f"{stem}.{short}")
        place(package, module, Declaration(kind, short, False, definition, line), position)

    for module in modules.values():
        module.declarations.sort(key=_declaration_order(module))
    main = _main_class(code)
    if main is not None:
        main = paths.get(main, main)
        package, private_module, short = _split(main)
        if private_module is not None:
            main = f"{package}.{private_module}.{short}" if package else f"{private_module}.{short}"
        elif not package:
            main = next((path for path in imports if path.endswith(f".{short}")), main)
    return Layout(modules, paths, sorted(imports), main, _defines(code))


_DOTTED_NAME = re.compile(r"(?<![\w.])[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")


class _PathIndex:
    """Dotted paths looked up whole, rather than searched for as one alternative among thousands:
    `longest(token)` is the longest prefix of a dotted name (cut at a name boundary) that is one."""

    def __init__(self, paths: Iterable[str]) -> None:
        self.paths = set(paths)
        self._heads = {path.split(".", 1)[0] for path in self.paths}

    def longest(self, token: str) -> Optional[str]:
        if token.split(".", 1)[0] not in self._heads:
            return None
        parts = token.split(".")
        for length in range(len(parts), 0, -1):
            path = ".".join(parts[:length])
            if path in self.paths:
                return path
        return None


def _rewriter(paths: Dict[str, str]) -> Callable[[str], str]:
    """Rewrite references to types declared in another type's module: the image's own
    (`paths`), private ones and the std's (`disasm.source_paths`)."""
    if not paths:
        return disasm.source_paths

    index = _PathIndex(paths)

    def rewrite_chunk(chunk: str) -> str:
        def replace(match: "re.Match[str]") -> str:
            token = match.group(0)
            path = index.longest(token)
            return token if path is None else paths[path] + token[len(path) :]

        return _DOTTED_NAME.sub(replace, chunk)

    return lambda text: disasm.source_paths(disasm.outside_literals(text, rewrite_chunk))


_MEMBER = re.compile(r"\b(?:static\s+)?(?:inline\s+)?(var|function)\s+([A-Za-z_]\w*)")


def _brace_depths(lines: List[str]) -> Optional[List[int]]:
    """Brace depth after each line, string literals and comments aside; None when the
    braces never balance, so the text is not the shape `_order_static_members` expects."""
    depths: List[int] = []
    depth = 0
    block_comment = False
    for line in lines:
        i = 0
        while i != len(line):
            if block_comment:
                stop = line.find("*/", i)
                if stop == -1:
                    i = len(line)
                else:
                    block_comment = False
                    i = stop + 2
                continue
            pair = line[i : i + 2]
            if pair == "/*":
                block_comment = True
                i += 2
                continue
            if pair == "//":
                break
            ch = line[i]
            if ch == '"' or ch == "'":
                i += 1
                while i != len(line):
                    if line[i] == "\\":
                        i = min(i + 2, len(line))
                        continue
                    i += 1
                    if line[i - 1] == ch:
                        break
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            i += 1
        depths.append(depth)
        if depth != abs(depth):
            return None
    if depth != 0 or block_comment:
        return None
    return depths


def _dynamic_function_order(code: Bytecode, definition: Obj) -> List[str]:
    """The class's `dynamic function` members in the order its constructor initialises
    them: `GetThis f; ...; InstanceClosure Cls.f; SetThis f` binds each function-typed
    field to its default method in declaration order, and the bytecode keeps that
    order even where the renderer emits the members in binding order instead."""
    ctor: Optional[Function] = None
    for half in _halves(definition):
        for member in list(half.protos) + list(half.bindings):
            try:
                func = member.findex.resolve(code)
            except Exception:
                continue
            # A class has one `__constructor__`; it lives on the static half's
            # name (`pk.$Dyn.__constructor__`) yet initialises the dynamic fields.
            if isinstance(func, Function) and code.partial_func_name(func) == "__constructor__":
                ctor = func
                break
        if ctor is not None:
            break
    ops = getattr(ctor, "ops", None)
    if ctor is None or not ops:
        return []
    try:
        this = ctor.regs[0].resolve(code).definition
        fields = this.resolve_fields(code) if isinstance(this, Obj) else []
    except Exception:
        fields = []

    # The register each op last wrote, so a SetThis can tell whether its value is
    # the InstanceClosure right before it (the field's default method).
    written: Dict[int, int] = {}
    order: List[str] = []
    for index, op in enumerate(ops):
        df = op.df
        name = str(op.op)
        if name == "SetThis":
            src = df.get("src")
            def_index = written.get(src.value) if src is not None else None
            if def_index is not None and str(ops[def_index].op) == "InstanceClosure":
                field_index = df.get("field")
                if field_index is not None and 0 <= field_index.value < len(fields):
                    field_name = fields[field_index.value].name.resolve(code)
                    if field_name not in order:
                        order.append(field_name)
        dst = df.get("dst")
        if dst is not None:
            written[dst.value] = index
    return order


_DYNAMIC_FUNCTION = re.compile(r"\b(?:public|private)\s+(?:override\s+)?dynamic\s+function\s+([A-Za-z_]\w*)")


def _dynamic_function_name(block: List[str]) -> Optional[str]:
    for line in block:
        if not line.strip() or line.lstrip().startswith("//"):
            continue
        found = _DYNAMIC_FUNCTION.search(line)
        if found is not None:
            return found.group(1)
        if not line.lstrip().startswith("@:"):
            break
    return None


def _order_dynamic_members(text: str, name: str, order: List[str]) -> str:
    """Permute a class's `dynamic function` declarations into the constructor's
    initialisation order (`order`), keeping every other member in place. The slots
    are the positions the dynamic functions already occupy; a function the order
    doesn't name (no default binding found) keeps its relative position at the end
    of the permuted run."""
    if len(order) < 2:
        return text
    rank = {member: position for position, member in enumerate(order)}
    lines = text.split("\n")
    depths = _brace_depths(lines)
    if depths is None:
        return text
    header = next(
        (
            i
            for i, line in enumerate(lines)
            if depths[i] == 1
            and re.search(rf"\bclass\s+{re.escape(name)}\b", line)
            and line.rstrip().endswith("{")
        ),
        None,
    )
    if header is None:
        return text
    close = len(lines) - 1
    while close > header and not lines[close].strip():
        close -= 1
    if lines[close].strip() != "}" or depths[close] != 0:
        return text
    blocks: List[Tuple[List[str], List[str], int]] = []
    sep: List[str] = []
    cur: Optional[List[str]] = None
    cur_sep: List[str] = []
    for i in range(header + 1, close):
        line = lines[i]
        if cur is None:
            if not line.strip():
                sep.append(line)
                continue
            cur = [line]
            cur_sep = sep
            sep = []
        else:
            cur.append(line)
        if depths[i] == 1 and (line.rstrip().endswith(";") or line.rstrip().endswith("}")):
            member = _dynamic_function_name(cur)
            blocks.append((cur_sep, cur, rank.get(member, -1) if member is not None else -1))
            cur = None
    if cur is not None:
        member = _dynamic_function_name(cur)
        blocks.append((cur_sep, cur, rank.get(member, -1) if member is not None else -1))
    trailing = sep
    dyn = [block for block in blocks if block[2] != -1]
    if len(dyn) < 2:
        return text
    slots = [i for i, block in enumerate(blocks) if block[2] != -1]
    ordered = sorted(dyn, key=lambda block: block[2])
    if [blocks[i][1] for i in slots] == [block[1] for block in ordered]:
        return text
    for slot, block in zip(slots, ordered):
        blocks[slot] = (blocks[slot][0], block[1], blocks[slot][2])
    out = lines[: header + 1]
    for position, (block_sep, block_lines, _) in enumerate(blocks):
        if position != 0:
            out.extend(block_sep)
        out.extend(block_lines)
    out.extend(trailing)
    out.extend(lines[close:])
    return "\n".join(out)


def _static_slots(code: Bytecode, definition: Obj) -> List[str]:
    """The static half's field names in slot order: static variables and static functions
    share that one list, interleaved as they were declared."""
    for half in _halves(definition):
        try:
            name = half.name.resolve(code)
        except Exception:
            continue
        if is_static_name(name):
            try:
                return [member.name.resolve(code) for member in half.fields]
            except Exception:
                return []
    return []


def _member_name(block: List[str]) -> Optional[str]:
    for line in block:
        found = _MEMBER.search(line)
        if found is not None:
            return found.group(2)
    return None


def _order_static_members(text: str, name: str, slots: List[str]) -> str:
    """Declare a class's static variables and static functions interleaved, in the static
    half's slot order (`slots`). The renderer groups them apart (variables first, then
    functions, the functions in binding order), and the compiler numbers static slots in
    declaration order, so grouping shifts every slot after the first static function.
    Instance fields and prototypes keep their own orders either way, so only the static
    members move, together, to where the first of them was. Anything whose shape is not
    the renderer's (unbalanced braces, no class header for `name`) is left as it is."""
    if not slots:
        return text
    rank = {slot: position for position, slot in enumerate(slots)}
    lines = text.split("\n")
    depths = _brace_depths(lines)
    if depths is None:
        return text
    header = next(
        (
            i
            for i, line in enumerate(lines)
            if depths[i] == 1
            and re.search(rf"\bclass\s+{re.escape(name)}\b", line)
            and line.rstrip().endswith("{")
        ),
        None,
    )
    if header is None:
        return text
    close = len(lines) - 1
    while close > header and not lines[close].strip():
        close -= 1
    if lines[close].strip() != "}" or depths[close] != 0:
        return text
    # Blocks of (blank lines before it, its lines, its static slot rank, or -1).
    blocks: List[Tuple[List[str], List[str], int]] = []
    sep: List[str] = []
    cur: Optional[List[str]] = None
    cur_sep: List[str] = []
    for i in range(header + 1, close):
        line = lines[i]
        if cur is None:
            if not line.strip():
                sep.append(line)
                continue
            cur = [line]
            cur_sep = sep
            sep = []
        else:
            cur.append(line)
        if depths[i] == 1 and (line.rstrip().endswith(";") or line.rstrip().endswith("}")):
            member = _member_name(cur)
            blocks.append((cur_sep, cur, rank.get(member, -1) if member is not None else -1))
            cur = None
    if cur is not None:
        member = _member_name(cur)
        blocks.append((cur_sep, cur, rank.get(member, -1) if member is not None else -1))
    trailing = sep
    placed = [i for i, block in enumerate(blocks) if block[2] != -1]
    if len(placed) == 0 or len(placed) == 1:
        return text
    ranks = [block[2] for block in blocks if block[2] != -1]
    contiguous = placed == list(range(placed[0], placed[0] + len(placed)))
    if ranks == sorted(ranks) and contiguous:
        return text
    statics = sorted((block for block in blocks if block[2] != -1), key=lambda block: block[2])
    others = [block for block in blocks if block[2] == -1]
    at = sum(1 for block in blocks[: placed[0]] if block[2] == -1)
    ordered = others[:at] + statics + others[at:]
    out = lines[: header + 1]
    for position, (block_sep, block_lines, _) in enumerate(ordered):
        if position != 0:
            out.extend(block_sep)
        out.extend(block_lines)
    out.extend(trailing)
    out.extend(lines[close:])
    return "\n".join(out)


def _render(code: Bytecode, declaration: Declaration, stubs: bool, externs: "pseudo.ProjectExterns") -> str:
    from . import pseudo
    from .decomp import IRClass

    definition = declaration.definition
    if isinstance(definition, Enum):
        return pseudo._enum_pseudo(
            definition, code, name=declaration.name, private="private " if declaration.private else ""
        )
    target = pseudo.ModuleDeclaration(declaration.name, declaration.private, externs)
    if stubs:
        text = pseudo._stub_class(code, definition, target)
    else:
        try:
            text = pseudo._class_body(IRClass(code, definition), module=target)[0]
        except Exception as e:
            # Keep the project whole: the type with its signatures, and why it isn't decompiled.
            message = " ".join(str(e).splitlines())
            text = f"// decompilation failed: {type(e).__name__}: {message}\n" + pseudo._stub_class(
                code, definition, target
            )
    if declaration.kind == "class":
        text = _order_static_members(text, declaration.name, _static_slots(code, definition))
        if text.count("dynamic function ") >= 2:
            text = _order_dynamic_members(text, declaration.name, _dynamic_function_order(code, definition))
    return text


def _defines(code: Bytecode) -> List[str]:
    """The std's conditional members the image's own code uses: the define that builds them."""
    found: List[str] = []
    if "alignBuffer" in code.strings.value:
        found.append("hl_check_align")
    return found


def build_file(layout_: Layout) -> str:
    """`build.hxml`: every module of `src`, compiled to HashLink. The image holds every type
    the build kept, so all are compiled (and typed), not only the ones `main` reaches."""
    lines = ["-cp src"]
    if layout_.main is not None:
        lines.append(f"-main {layout_.main}")
    lines.append('--macro include("", true, null, ["src"])')
    lines.extend(f"-lib {lib}" for lib in layout_.libs)
    lines.extend(f"-D {define}" for define in layout_.defines)
    lines.append("-hl out.hl")
    return "\n".join(lines) + "\n"


def _qualify_shadowed_std(modules: List[Module], files: Dict[str, str]) -> None:
    """In a package declaring a type named like a top-level one (the std's `Array`, the
    project's own), an unqualified name means the package's: write the top-level one
    `std.Array`. The renderer always qualifies a packaged type, so every bare occurrence
    there is the top-level type's."""
    # A top-level type of the project is shadowed the same way as a std one: `std.` names it.
    top_level = {
        module.name
        for module in modules
        if not module.package and any(d.name == module.name for d in module.declarations)
    }
    shadowing: Dict[str, set] = collections.defaultdict(set)
    for module in modules:
        if module.package:
            for declaration in module.declarations:
                if declaration.name in STD_TYPES or declaration.name in top_level:
                    shadowing[module.package].add(declaration.name)
    for module in modules:
        # A type is looked up in the package and then in each package above it.
        parts = module.package.split(".") if module.package else []
        names = set().union(*(shadowing.get(".".join(parts[: n + 1]), set()) for n in range(len(parts))))
        if not names:
            continue
        pattern = re.compile(
            r"(?<![\w.])(?<!class )(?<!interface )(?<!enum )(?<!abstract )("
            + "|".join(re.escape(name) for name in sorted(names))
            + r")(?!\w)"
        )
        file = f"src/{module.path}"

        def qualify(chunk: str) -> str:
            def replace(match: "re.Match[str]") -> str:
                # An enum constructor of that name, declared where a line begins with it.
                before = chunk[: match.start()]
                following = chunk[match.end() :].lstrip(" ")[:1]
                if not before[before.rfind("\n") + 1 :].strip() and following and following in "(;":
                    return match.group(0)
                # `Name(...)` outside `new Name(...)` builds or matches an enum constructor.
                if following == "(" and not before.rstrip().endswith("new"):
                    return match.group(0)
                return f"std.{match.group(1)}"

            return pattern.sub(replace, chunk)

        files[file] = disasm.outside_literals(files[file], qualify)


def _alias_shadowed_packages(modules: List[Module], files: Dict[str, str]) -> None:
    """A variable or field named like a package (`level`, beside the package `level`) hides it
    where the file writes a path through it (`level.LoreEvent`): Haxe reads the path as a member
    of the variable. The types such paths name are imported under an alias, which nothing hides."""
    roots = {module.package.split(".")[0] for module in modules if module.package}
    module_types = {module.dotted: {d.name for d in module.declarations} for module in modules}
    private_types = {f"{m.dotted}.{d.name}" for m in modules for d in m.declarations if d.private}
    module_files = {f"src/{module.path}": module.dotted for module in modules}
    # A name a class or function declares anywhere may reach a file through inheritance or a closure.
    declaring = re.compile(r"\b(?:var|final|function)\s+([a-z_]\w*)")
    named_by_code = {name for text in files.values() for name in declaring.findall(text)}
    for file, text in files.items():
        if not file.endswith(".hx"):
            continue
        own = module_files.get(file)
        hidden = [root for root in roots & named_by_code if f"{root}." in text]
        if not hidden:
            continue
        pattern = re.compile(
            r"(?<![\w.])((?:"
            + "|".join(map(re.escape, hidden))
            + r")(?:\.[a-z_]\w*)*\.[A-Z]\w*)(\.[A-Z]\w*)?"
        )
        aliases: Dict[str, str] = {}

        def alias(chunk: str) -> str:
            def replace(match: "re.Match[str]") -> str:
                path, after = match.group(1), match.group(2) or ""
                declared = module_types.get(path)
                home, name = path, path.rsplit(".", 1)[-1]
                if declared is not None and (name not in declared or (after and after[1:] in declared)):
                    # `pkg.Module.Type`: the type is the next name, the path up to it names the module.
                    if not after or after[1:] not in declared:
                        return match.group(0)
                    home, name = path, after[1:]
                    path, after = path + after, ""
                if home == own and declared is not None and name in declared:
                    return name + after  # its own module's type needs no path at all
                if path in private_types:
                    return match.group(0)  # only its own module can name it
                return aliases.setdefault(path, "Pkg_" + path.replace(".", "_")) + after

            return pattern.sub(replace, chunk)

        body = disasm.outside_literals(text, alias)
        if not aliases:
            continue
        imports = "".join(f"import {path} as {name};\n" for path, name in sorted(aliases.items()))
        head, sep, rest = body.partition("\n\n") if body.startswith("package ") else ("", "", body)
        files[file] = f"{head}{sep}{imports}\n{rest}" if head else f"{imports}\n{rest}"


def _publish_named_privates(modules: List[Module], files: Dict[str, str]) -> None:
    """Declare public a private type that another module's code names. Source only ever
    infers such a type there (an `inline` function returning it, unannotated), and
    rendered signatures and inlined code write it out, which Haxe rejects. Kept private
    when a public type of its package has the same name: both would be `pkg.Name`."""
    public_names = {
        f"{module.package}.{d.name}" if module.package else d.name
        for module in modules
        for d in module.declarations
        if not d.private
    }
    owners: Dict[str, Tuple[Module, Declaration]] = {}
    clashing: Set[str] = set()
    for module in modules:
        if not module.package:
            continue  # a top-level private type is named bare: no reliable reference to find
        for declaration in module.declarations:
            if declaration.private:
                owners[f"{module.dotted}.{declaration.name}"] = (module, declaration)
                if f"{module.package}.{declaration.name}" in public_names:
                    clashing.add(f"{module.dotted}.{declaration.name}")
    if not owners:
        return
    index = _PathIndex(owners)
    named = set()
    for module in modules:

        def scan(chunk: str, module: Module = module) -> str:
            for match in _DOTTED_NAME.finditer(chunk):
                path = index.longest(match.group(0))
                if path is not None and owners[path][0] is not module:
                    named.add(path)
            return chunk

        disasm.outside_literals(files[f"src/{module.path}"], scan)
    taken = set(public_names)
    renames: Dict[str, str] = {}
    for path in sorted(named):
        module, declaration = owners[path]
        file = f"src/{module.path}"
        if path in clashing:
            # A public type of the package has the name: this one is published under another.
            fresh = f"{declaration.name}_{module.name}"
            while f"{module.package}.{fresh}" in taken:
                fresh += "_"
            taken.add(f"{module.package}.{fresh}")
            renames[path] = f"{module.dotted}.{fresh}"
            bare = re.compile(rf"(?<![\w.]){re.escape(declaration.name)}(?!\w)")
            files[file] = disasm.outside_literals(files[file], lambda chunk: bare.sub(fresh, chunk))
            declaration.name = fresh
        declaration.private = False
        files[file] = re.sub(
            rf"^private ((?:class|interface|enum|abstract) {re.escape(declaration.name)}\b)",
            r"\1",
            files[file],
            count=1,
            flags=re.M,
        )
    if renames:
        rename_index = _PathIndex(renames)

        def renamed(chunk: str) -> str:
            def replace(match: "re.Match[str]") -> str:
                token = match.group(0)
                path = rename_index.longest(token)
                return token if path is None else renames[path] + token[len(path) :]

            return _DOTTED_NAME.sub(replace, chunk)

        for file, text in files.items():
            if file.endswith(".hx"):
                files[file] = disasm.outside_literals(text, renamed)


def _name_privates_locally(modules: List[Module], files: Dict[str, str]) -> None:
    """Inside its own module, a private type is named bare. `pkg.Mod.T` finds a private
    `T` as a type, but in an expression (`Std.isOfType(x, pkg.Mod.T)`) Haxe reads
    `pkg.Mod` as the module's main class and `T` as one of its fields, and finds none.
    Other modules only name a type that `_publish_named_privates` has made public."""
    for module in modules:
        names = [d.name for d in module.declarations if d.private]
        if not names or not module.package:
            continue
        pattern = re.compile(
            r"(?<![\w.])" + re.escape(module.dotted) + r"\.(" + "|".join(map(re.escape, names)) + r")(?!\w)"
        )
        file = f"src/{module.path}"
        files[file] = disasm.outside_literals(files[file], lambda chunk: pattern.sub(r"\1", chunk))


def _name_shadowing_constructors(modules: List[Module], files: Dict[str, str], code: Bytecode) -> None:
    """Inside its own module, a constructor named like its enum (`enum A { A; }`) shadows the
    type: `A.A` reads `A` as the constructor and finds no field, while a bare `A` is the
    constructor. Other modules name it through the type."""
    for module in modules:
        names = []
        for declaration in module.declarations:
            definition = declaration.definition
            if isinstance(definition, Enum) and any(
                disasm.enum_construct_name(code, definition, i) == declaration.name
                for i in range(len(definition.constructs))
            ):
                names.append(declaration.name)
        if not names:
            continue
        prefix = rf"(?:{re.escape(module.dotted)}\.)?" if module.package else ""
        pattern = re.compile(r"(?<![\w.])" + prefix + r"(" + "|".join(map(re.escape, names)) + r")\.\1(?!\w)")
        file = f"src/{module.path}"
        files[file] = disasm.outside_literals(files[file], lambda chunk: pattern.sub(r"\1", chunk))


def _move_private_users(plan: Layout, texts: Dict[int, str], code: Bytecode) -> None:
    """Move a type that names a private type of another module into that module. Haxe
    reads a private type only from its own module, so the type can't stay where it is
    (`_publish_named_privates` would make the private one public, which renames it). The
    moved type keeps its bytecode name: `@:native` when its path differs from it, and
    references to it are rewritten to its new path. Types that are a module's main type,
    private, or name private types of two modules are left where they are."""
    owners: Dict[str, Module] = {}
    for module in plan.modules.values():
        if module.package:
            for declaration in module.declarations:
                if declaration.private:
                    owners[f"{module.dotted}.{declaration.name}"] = module
    if not owners:
        return
    index = _PathIndex(owners)
    # The private types a declaration names, found once: moving a type rewrites the paths that
    # refer to it, never the private types a text names.
    scanned: Dict[int, Set[str]] = {}
    moved = True
    while moved:
        moved = False
        for module in list(plan.modules.values()):
            for declaration in list(module.declarations):
                if declaration.private or declaration.kind not in ("class", "interface"):
                    continue
                text = texts[id(declaration)]
                cached = scanned.get(id(declaration))
                if cached is not None:
                    named = cached
                else:
                    named = set()

                    def collect(chunk: str, named: Set[str] = named) -> str:
                        for match in _DOTTED_NAME.finditer(chunk):
                            path = index.longest(match.group(0))
                            if path is not None:
                                named.add(path)
                        return chunk

                    disasm.outside_literals(text, collect)
                    scanned[id(declaration)] = named
                # Naming private types of two modules (its own among them) leaves it where it is: in
                # either module it would name the other's.
                targets = {owners[path].dotted: owners[path] for path in named}
                if len(targets) != 1:
                    continue
                target = next(iter(targets.values()))
                if target is module or any(d.name == declaration.name for d in target.declarations):
                    continue  # (a module cannot hold two types of one name)
                _move_declaration(plan, module, target, declaration, texts, code)
                moved = True
    for module in list(plan.modules.values()):
        if not module.declarations:
            del plan.modules[module.dotted]


def _move_declaration(
    plan: Layout,
    module: Module,
    target: Module,
    declaration: Declaration,
    texts: Dict[int, str],
    code: Bytecode,
) -> None:
    module.declarations.remove(declaration)
    target.declarations.append(declaration)
    target.declarations.sort(key=_declaration_order(target))
    old_path = f"{module.dotted}.{declaration.name}"
    new_path = f"{target.dotted}.{declaration.name}"
    bytecode = _bytecode_name(declaration.definition.name.resolve(code))
    expected = f"{target.package}.{declaration.name}" if target.package else declaration.name
    if bytecode != expected:
        # Ahead of the type itself, not of the closure context enums it is rendered after.
        header = re.search(
            rf"^(?:(?:private|final|extern)\s+)*(?:class|interface|abstract|enum)\s+{re.escape(declaration.name)}\b",
            texts[id(declaration)],
            re.M,
        )
        at = header.start() if header is not None else 0
        text = texts[id(declaration)]
        texts[id(declaration)] = f'{text[:at]}@:native("{bytecode}")\n{text[at:]}'
    if "." in bytecode:
        plan.paths[bytecode] = new_path
    else:
        plan.imports.append(new_path)
    if old_path in plan.imports:
        plan.imports.remove(old_path)
    plan.imports.sort()
    if plan.main in (bytecode, old_path):
        plan.main = new_path


def _declaration_order(module: Module):
    """The module's main type first, the rest in source order; types with no source line
    (enums and interfaces, which have no code to place them by) keep the image's type
    order, so the text is the same however the declaration lists were assembled."""
    return lambda d: (d.name != module.name, d.line == 0, d.line, d.index)


def export(
    code: Bytecode,
    stubs: bool = False,
    progress: Optional[Callable[[int, int], None]] = None,
    haxe_version: Tuple[int, int] = (4, 3),
    jobs: int = 1,
    exclude_packages: Iterable[str] = (),
    libs: Iterable[str] = (),
) -> Dict[str, str]:
    """The project's files, by path relative to its root: `build.hxml` and `src/...`.

    `haxe_version` is the compiler the project has to build with: older ones lack `??` (4.3) and
    `Std.isOfType` (4.2), which are then written the way those versions take. `jobs` renders that
    many modules at once in forked processes (the image is shared, not copied); the output is the
    same at any `jobs`."""
    from .pseudo import render

    plan = layout(code, exclude_packages)
    plan.libs = sorted(set(libs))
    modules = sorted(plan.modules.values(), key=lambda m: m.dotted)
    previous = render.HAXE_VERSION
    render.HAXE_VERSION = haxe_version
    try:
        texts, externs = _render_modules(code, modules, stubs, progress, jobs)
    finally:
        render.HAXE_VERSION = previous
    return _assemble(code, plan, texts, externs)


_POOL: Dict[str, Any] = {}
"""What the forked workers read: the image, the modules, and the render settings."""


def _render_one(index: int) -> Tuple[int, List[str], Dict[int, Native], Dict[int, Tuple[str, int]], Set[int]]:
    """Render one module's declarations, with the externs they call."""
    from . import pseudo

    code: Bytecode = _POOL["code"]
    module = _POOL["modules"][index]
    # Whatever this worker rendered before must not change this module's text: every module starts
    # from the evidence the image arrived with (see `_render_modules`).
    base: Dict[Tuple[str, str], Any] = _POOL["base"]
    code._global_field_elem_types.clear()
    code._global_field_elem_types.update(base)
    externs = pseudo.ProjectExterns()
    texts = [_render(code, declaration, _POOL["stubs"], externs) for declaration in module.declarations]
    # Recursive structures are collected across the whole image: a worker reports the ones it
    # rendered through, by type index, and the parent publishes them before assembling.
    types = _POOL["types"]
    recursive = {types[key] for key in code._recursive_used if key in types}
    return index, texts, externs.natives, externs.functions, recursive


def _prepare_render_workers(code: Bytecode) -> None:
    """Build image-wide indexes once so forked renderers inherit them."""
    from .decomp.inline_calls import inline_index
    from .pseudo.naming import _basic_type_globals
    from .recovery import interfaces

    inline_index(code)
    interfaces._result(code)
    _basic_type_globals(code)


def _render_modules(
    code: Bytecode,
    modules: List[Any],
    stubs: bool,
    progress: Optional[Callable[[int, int], None]],
    jobs: int,
) -> Tuple[Dict[int, str], "pseudo.ProjectExterns"]:
    """Render every module's declarations, in `jobs` processes when the platform can fork."""
    from . import pseudo

    externs = pseudo.ProjectExterns()
    texts: Dict[int, str] = {}
    if jobs > 1 and hasattr(os, "fork"):
        import multiprocessing

        base: Dict[Tuple[str, str], Any] = dict(code._global_field_elem_types)
        if not stubs and any(isinstance(d.definition, Obj) for m in modules for d in m.declarations):
            _prepare_render_workers(code)
        _POOL.update(
            code=code,
            modules=modules,
            stubs=stubs,
            base=base,
            types={id(t.definition): i for i, t in enumerate(code.types)},
        )
        # Biggest first: the last module to finish then starts as early as possible.
        order = sorted(
            range(len(modules)),
            key=lambda i: -sum(len(d.name) for d in modules[i].declarations),
        )
        with multiprocessing.get_context("fork").Pool(jobs) as pool:
            for done, (index, rendered, natives, functions, recursive) in enumerate(
                pool.imap_unordered(_render_one, order, chunksize=1)
            ):
                for position, declaration in enumerate(modules[index].declarations):
                    texts[id(declaration)] = rendered[position]
                externs.natives.update(natives)
                externs.functions.update(functions)
                for type_index in recursive:
                    code._recursive_used[id(code.types[type_index].definition)] = code.types[type_index]
                if progress is not None:
                    progress(done + 1, len(modules))
        # Workers finish in no particular order: index the merged externs the same way
        # however they were collected, so the project text cannot depend on job order.
        externs.natives = dict(sorted(externs.natives.items()))
        externs.functions = dict(sorted(externs.functions.items()))
        return texts, externs
    base = dict(code._global_field_elem_types)
    for done, module in enumerate(modules):
        code._global_field_elem_types.clear()
        code._global_field_elem_types.update(base)
        for declaration in module.declarations:
            texts[id(declaration)] = _render(code, declaration, stubs, externs)
        if progress is not None:
            progress(done + 1, len(modules))
    externs.natives = dict(sorted(externs.natives.items()))
    externs.functions = dict(sorted(externs.functions.items()))
    return texts, externs


_CONTEXT_ENUM = re.compile(r"^enum (__ClosureCtx_\d+) \{\n(?:[^\n]*\n)*?\}\n\n?", re.M)


def _assemble(
    code: Bytecode, plan: Layout, texts: Dict[int, str], externs: "pseudo.ProjectExterns"
) -> Dict[str, str]:
    """The files of a project whose declarations are rendered: the types moved to where Haxe
    can name them, the references rewritten, the build file."""
    _move_private_users(plan, texts, code)
    rewrite = _rewriter(plan.paths)
    files: Dict[str, str] = {}
    modules = sorted(plan.modules.values(), key=lambda m: m.dotted)
    for module in modules:
        # Classes of one module can share a closure context enum, which each renders ahead of itself.
        declared: Set[str] = set()

        def once(match: "re.Match[str]", declared: Set[str] = declared) -> str:
            if match.group(1) in declared:
                return ""
            declared.add(match.group(1))
            # Private to the module: another module of the package renders the same enum.
            return "private " + match.group(0)

        chunks = [_CONTEXT_ENUM.sub(once, texts[id(declaration)]) for declaration in module.declarations]
        header = f"package {module.package};\n\n" if module.package else ""
        files[f"src/{module.path}"] = rewrite(header + "\n\n".join(chunks) + "\n")
    _qualify_shadowed_std(modules, files)
    _publish_named_privates(modules, files)
    _name_privates_locally(modules, files)
    _name_shadowing_constructors(modules, files, code)
    _alias_shadowed_packages(modules, files)
    for name, text in externs.declarations(code).items():
        if f"src/{name}.hx" in files:
            raise ValueError(f"the image declares a type {name!r}, which the project's externs need")
        files[f"src/{name}.hx"] = rewrite(text + "\n")
    structs = disasm.recursive_typedefs(code)
    if structs:
        files[f"src/{disasm.RECURSIVE_STRUCTS_MODULE}.hx"] = rewrite(structs + "\n")
    # hxbit's marker interface is erased from the image: without the library, a class that names it
    # needs one to name.
    if "src/hxbit/Serializable.hx" not in files and any(
        re.search(r"\bhxbit\.Serializable\b", text) for path, text in files.items() if path.endswith(".hx")
    ):
        files["src/hxbit/Serializable.hx"] = "package hxbit;\n\ninterface Serializable {}\n"
    if plan.imports:
        files["src/import.hx"] = "".join(f"import {path};\n" for path in plan.imports)
    files["build.hxml"] = build_file(plan)
    return files


def write(folder: str, files: Dict[str, str]) -> None:
    """Write `files` (from `export`) under `folder`."""
    for rel, text in files.items():
        path = os.path.join(folder, rel)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
