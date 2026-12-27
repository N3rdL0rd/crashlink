"""Propose Haxe edits using an existing source tree and paired disassemblies.

Only writes to a new directory. A proposal must pass independent recompilation
and signature comparison against the reference image before acceptance.
"""

import collections
import json
import re
import shutil
import textwrap
import zlib

from ..paired import paired as rules
from ..paired.locations import index
from . import (
    callbacks,
    castshape,
    layout,
    motion,
    motion2,
    order,
    parent_type,
    particle,
    particle2,
    records,
    tween,
)


def _lookup(folder, name):
    if not re.fullmatch(r"[\w$]+(?:\.[\w$]+)+", name):
        raise ValueError("Bad function name " + name)
    return json.loads(zlib.decompress((folder / name).read_bytes()))


def prepare(
    base,
    destination,
    targets,
    reference,
    rebuilt,
    original_fields,
    rebuilt_fields,
    original_shapes,
    rebuilt_shapes,
    include=None,
    exclude=(),
    primary=(),
    tweens=(),
):
    """Generate a fresh candidate tree and a method/rule manifest. No scoring here."""
    root = base / "src/game"
    if not root.is_dir() or destination.exists() or destination.resolve().is_relative_to(base.resolve()):
        raise ValueError("Expected a Haxe project and a new sibling directory")
    selected = set(targets) if include is None else set(include)
    if not selected <= targets.keys() or not set(primary) <= selected:
        raise ValueError("Invalid inclusion or first-stage method list")
    paths = index(root, targets)
    if targets.keys() != paths.keys():
        raise ValueError(("Unlocated methods", targets.keys() - paths.keys()))
    signatures = rules.construction.index(root)
    edits = collections.defaultdict(list)
    proposed = {}
    override_edits = {}
    for name in sorted(targets):
        rel, a, b = paths[name]
        if name in exclude or name not in selected:
            continue
        module = (root / rel).read_text()
        src = textwrap.dedent(module[a:b])
        left = _lookup(reference, name)
        right = _lookup(rebuilt, name)
        if [len(left), len(right)] != targets[name][:2]:
            raise ValueError("Counts changed for " + name)
        source = tween.recover(src, left, right) if name in tweens else src
        text, applied = rules.propose(source, left, right, "", signatures, module)
        if source != src:
            applied = ["tween", *applied]
        stages = (callbacks, motion, particle, order)
        if name not in primary:
            stages += (castshape, motion2, particle2)
        for rule in stages:
            new = rule.recover(text, left, right, module)
            if new != text:
                applied = [*applied, rule.__name__.split(".")[-1]]
                text = new
        if name.endswith(".__constructor__") and order.overrides(module, left, right) != module:
            override_edits[rel] = (left, right)
            applied = [*applied, "overrides"]
        if src != text or "overrides" in applied:
            edits[rel].append((a, b, name, textwrap.indent(text, "    ")))
            proposed[name] = applied
    shutil.copytree(base, destination, ignore=shutil.ignore_patterns("bin", ".git"))
    (destination / "bin").mkdir()
    game = destination / "src/game"
    shared = []
    for rel in sorted(edits):
        path = game / rel
        if not path.is_file():
            continue
        src = path.read_text()
        limit = len(src)
        for a, b, name, text in sorted(edits[rel], reverse=True):
            if b > limit:
                raise ValueError("Overlapping changes in " + rel)
            src = src[:a] + text + src[b:]
            limit = a
        if rel in override_edits:
            src = order.overrides(src, *override_edits[rel])
        path.write_text(src)
    lookup = {}
    for rel, changes in edits.items():
        src = (game / rel).read_text()
        for a, b, name, text in changes:
            start = src.find(text)
            if start >= 0:
                i = src.count("\n", 0, start) + 1
                lookup.setdefault("src/game/" + rel, []).append([i, i + text.count("\n"), name])
    shared = layout.apply(game, original_fields, rebuilt_fields)
    shared += layout.interfaces(game, original_shapes, rebuilt_shapes)
    shared += list(records.apply(game, records.schemas(original_shapes, rebuilt_shapes)))
    shared += parent_type.apply(game)
    shared += castshape.apply(game, destination / "src/vendor")
    return {"rules": proposed, "shared": shared, "lookup": lookup}
