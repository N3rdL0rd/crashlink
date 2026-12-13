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


def layout(code: Bytecode) -> Layout:
    """Place every non-std type of `code` in its module."""
    modules: Dict[str, Module] = {}
    paths: Dict[str, str] = {}
    imports: List[str] = []
    enum_names = set()
    for typ in code.types:
        if isinstance(typ.definition, Enum) and typ.definition.name.value:
            enum_names.add(typ.definition.name.resolve(code))

    def place(package: str, module: str, declaration: Declaration) -> None:
        dotted = f"{package}.{module}" if package else module
        modules.setdefault(dotted, Module(package, module)).declarations.append(declaration)

    seen_abstracts = set()
    for typ in code.types:
        definition = typ.definition
        if isinstance(definition, Enum):
            # Unnamed enums are closure capture contexts, declared by their class.
            if not definition.name.value:
                continue
            name = definition.name.resolve(code)
            if _is_std(code, name, []):
                continue
            package, private_module, short = _split(name)
            place(
                package,
                private_module or short,
                Declaration("enum", short, private_module is not None, definition),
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
            line = _source_file(code, _functions(code, abstract.obj), abstract.name)[1]
            place(package, module, Declaration("abstract", abstract.name, False, abstract.obj, line))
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
        package, private_module, short = _split(name)
        kind = "interface" if interface is not None else "class"
        source, line = _source_file(code, functions, short)
        if private_module is not None:
            place(package, private_module, Declaration(kind, short, True, definition, line))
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
        place(package, module, Declaration(kind, short, False, definition, line))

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
        return pseudo._stub_class(code, definition, target)
    try:
        return pseudo._class_body(IRClass(code, definition), module=target)[0]
    except Exception as e:
        # Keep the project whole: the type with its signatures, and why it isn't decompiled.
        return f"// decompilation failed: {type(e).__name__}: {e}\n" + pseudo._stub_class(
            code, definition, target
        )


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
    """The module's main type first, the rest in source order."""
    return lambda d: (d.name != module.name, d.line == 0, d.line)


def export(
    code: Bytecode,
    stubs: bool = False,
    progress: Optional[Callable[[int, int], None]] = None,
    haxe_version: Tuple[int, int] = (4, 3),
    jobs: int = 1,
) -> Dict[str, str]:
    """The project's files, by path relative to its root: `build.hxml` and `src/...`.

    `haxe_version` is the compiler the project has to build with: older ones lack `??` (4.3) and
    `Std.isOfType` (4.2), which are then written the way those versions take. `jobs` renders that
    many modules at once in forked processes (the image is shared, not copied); the output is the
    same at any `jobs`."""
    from .pseudo import render

    plan = layout(code)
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


def _render_one(
    index: int,
) -> Tuple[
    int, List[str], Dict[int, Native], Dict[int, Tuple[str, int]], Set[int], Dict[Tuple[str, str], Any]
]:
    """Render one module's declarations, with the externs they call."""
    from . import pseudo

    code: Bytecode = _POOL["code"]
    module = _POOL["modules"][index]
    externs = pseudo.ProjectExterns()
    texts = [_render(code, declaration, _POOL["stubs"], externs) for declaration in module.declarations]
    # Recursive structures are collected across the whole image: a worker reports the ones it
    # rendered through, by type index, and the parent publishes them before assembling.
    types = _POOL["types"]
    recursive = {types[key] for key in code._recursive_used if key in types}
    # The element type of a class's array field is learned wherever the field is used, which may be
    # another class's method: the parent pools it and renders a second time from the whole of it.
    return index, texts, externs.natives, externs.functions, recursive, dict(code._global_field_elem_types)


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

        _POOL.update(
            code=code,
            modules=modules,
            stubs=stubs,
            types={id(t.definition): i for i, t in enumerate(code.types)},
        )
        # Biggest first: the last module to finish then starts as early as possible.
        order = sorted(
            range(len(modules)),
            key=lambda i: -sum(len(d.name) for d in modules[i].declarations),
        )
        # Two passes at most: the element type of a class's array field is learned wherever the
        # field is used, which can be another class's method. The second pass starts from all of
        # the first one's evidence, so no worker's text depends on what it rendered before.
        units = 2 * len(modules)

        def report(pass_index: int, done: int) -> None:
            if progress is not None:
                progress(min(units, pass_index * len(modules) + done), units)

        discoveries: Dict[Tuple[str, str], Any] = {}
        for pass_index in range(1 if stubs else 2):
            externs.natives.clear()
            externs.functions.clear()
            found: Dict[Tuple[str, str], Any] = {}
            with multiprocessing.get_context("fork").Pool(jobs) as pool:
                for done, (index, rendered, natives, functions, recursive, evidence) in enumerate(
                    pool.imap_unordered(_render_one, order, chunksize=1)
                ):
                    for position, declaration in enumerate(modules[index].declarations):
                        texts[id(declaration)] = rendered[position]
                    externs.natives.update(natives)
                    externs.functions.update(functions)
                    found.update(evidence)
                    for type_index in recursive:
                        code._recursive_used[id(code.types[type_index].definition)] = code.types[type_index]
                    report(pass_index, done + 1)
            if found == discoveries:
                # The first pass saw all the evidence there is: its text already used it.
                report(1, 2 * len(modules))
                break
            discoveries = found
            code._global_field_elem_types = dict(found)
        return texts, externs
    for done, module in enumerate(modules):
        for declaration in module.declarations:
            texts[id(declaration)] = _render(code, declaration, stubs, externs)
        if progress is not None:
            progress(done + 1, len(modules))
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
