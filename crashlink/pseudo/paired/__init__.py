"""Propose Haxe edits using an existing source tree and paired disassemblies.

Only writes to a new directory. A proposal must pass independent recompilation
and signature comparison against the reference image before acceptance.
"""

import collections
import json
import re
import textwrap
import zlib

from . import paired as rules
from .local import propose_local as propose_local
from .locations import copy_project, index, lookup


def _lookup(folder, name):
    if not re.fullmatch(r"[\w$]+(?:\.[\w$]+)+", name):
        raise ValueError("Bad function name " + name)
    return json.loads(zlib.decompress((folder / name).read_bytes()))


def _layouts(root, original, rebuilt, exclude):
    changed = []
    for key in sorted(original.keys() & rebuilt.keys()):
        wanted, current = original[key], rebuilt[key]
        if wanted == current or sorted(wanted) != sorted(current) or key in exclude:
            continue
        if key == "$Data":
            path = root / "Module.hx"
            if not path.is_file():
                continue
            before = path.read_text(encoding="utf-8")
            after = rules.static_layout(before, wanted, current)
        elif "$" not in key and all(x.isidentifier() for x in key.split(".")):
            path = root / (key.replace(".", "/") + ".hx")
            if not path.is_file():
                continue
            before = path.read_text(encoding="utf-8")
            after = rules.dynamic_layout(before, key.split(".")[-1], wanted, current)
        else:
            continue
        if after != before:
            changed.append(key)
            path.write_text(after, encoding="utf-8")
    return changed


def prepare(
    base,
    destination,
    targets,
    reference,
    rebuilt,
    original_fields,
    rebuilt_fields,
    passed,
    include=None,
    exclude=(),
    *,
    pseudo=None,
):
    """Generate a fresh candidate tree and a method/rule manifest. No scoring here."""
    root = base / "src/game"
    if not root.is_dir() or destination.exists() or destination.resolve().is_relative_to(base.resolve()):
        raise ValueError("Expected a Haxe project and a new sibling directory")
    selected = set(targets) if include is None else set(include)
    if not selected <= targets.keys():
        raise ValueError("Invalid inclusion list")
    selected.difference_update(exclude, passed)
    paths = index(root, selected)
    if selected != paths.keys():
        raise ValueError(("Unlocated methods", selected - paths.keys()))
    signatures = rules.construction.index(root)
    edits = collections.defaultdict(list)
    native = collections.defaultdict(set)
    proposed = {}
    for name in sorted(selected):
        rel, a, b = paths[name]
        if targets[name][1] is None:
            cls = name.rsplit(".", 1)[0].replace("$", "")
            if cls not in exclude:
                native[rel].add(cls)
            continue
        module = (root / rel).read_text(encoding="utf-8")
        src = textwrap.dedent(module[a:b])
        left = _lookup(reference, name)
        right = _lookup(rebuilt, name)
        if [len(left), len(right)] != targets[name][:2]:
            raise ValueError("Counts changed for " + name)
        rendered = pseudo.get(name, "") if pseudo else ""
        text, applied = rules.propose(src, left, right, rendered, signatures, module)
        if src != text:
            edits[rel].append((a, b, name, textwrap.indent(text, "    ")))
            proposed[name] = applied
    copy_project(base, destination)
    game = destination / "src/game"
    shared = []
    for rel in sorted(edits.keys() | native.keys() | {"Entity.hx"}):
        path = game / rel
        if not path.is_file():
            continue
        src = before = path.read_text(encoding="utf-8")
        limit = len(src)
        for a, b, name, text in sorted(edits.get(rel, ()), reverse=True):
            if b > limit:
                raise ValueError("Overlapping changes in " + rel)
            src = src[:a] + text + src[b:]
            limit = a
        for cls in sorted(native[rel]):
            temp = rules.qualify(src, cls)
            if temp != src:
                shared.append(cls)
            src = temp
        if rel == "Entity.hx" and "nested" not in exclude:
            temp = rules.nested_arrays(src)
            if temp != src:
                shared.append("nested")
            src = temp
        if src != before:
            path.write_text(src, encoding="utf-8")
    loader = destination / "src/vendor/hxd/res/Loader.hx"
    if loader.is_file() and "loader" not in exclude:
        src = loader.read_text(encoding="utf-8")
        temp = rules.generic_loader(src)
        if src != temp:
            loader.write_text(temp, encoding="utf-8")
            shared.append("loader")
    shared.extend(_layouts(game, original_fields, rebuilt_fields, exclude))
    return {"rules": proposed, "shared": shared, "lookup": lookup(game, edits)}
