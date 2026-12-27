"""Opt-in paired recovery for closures hidden by a normalized parent listing.

Use a fresh source copy for each proposal. The acceptance test after a rebuild
is an equal supported strict parent signature, including the lifted callees.
"""

from __future__ import annotations

import re
from collections import defaultdict

from ...equivalence import Signer, Namer
from ...core import Function
from . import effects, loopclosures, hammer, nested, cineclosures, gfxclosures, rows, skillclosures


def capture(image, names, instructions):
    """Snapshot named functions and their anonymous children from one image.

    The instructions callback accepts (image, function) and returns normalized
    assembly in the same format used by paired.propose. Offsets are strings
    so a JSON round-trip preserves keys. Indexes are local diagnostics only.
    """
    names = list(names)
    wanted = set(names)
    if not wanted or len(wanted) != len(names):
        raise ValueError("Empty request or duplicate names")
    result = {}
    signer = Signer(image, strict=True)
    namer = Namer(image, signer._anon_digest)
    cache = {}

    def visit(fn, ancestors):
        index = fn.findex.value
        if index in ancestors:
            raise ValueError("Recursion in lifted anonymous functions")
        if index in cache:
            return cache[index]
        children = {}
        for offset, op in enumerate(fn.ops):
            if op.op not in ("StaticClosure", "InstanceClosure"):
                continue
            target = op.df["fun"].resolve(image)
            if isinstance(target, Function):
                name = image.full_func_name(target)
                if name == "<none>" or name.rsplit(".", 1)[-1].startswith("__anon_"):
                    children[str(offset)] = visit(target, ancestors | {index})
        sig = signer.signature(fn)
        cache[index] = dict(
            id=index,
            digest=sig.digest,
            reason=sig.reason,
            regs=[namer.type_index(r.value) for r in fn.regs],
            type=namer.type_index(fn.type.value),
            ops=instructions(image, fn),
            children=children,
        )
        return cache[index]

    for fn in image.functions:
        name = image.full_func_name(fn)
        if name in wanted:
            if name in result:
                raise ValueError("Ambiguous function " + name)
            result[name] = visit(fn, set())
    if result.keys() != wanted:
        raise ValueError("Missing functions: " + ", ".join(sorted(wanted - result.keys())))
    return result


def eligible(a, b):
    """Require an aligned parent and complete, unequal signature evidence."""
    left, right = a["children"], b["children"]
    return bool(
        a["digest"]
        and b["digest"]
        and a["digest"] != b["digest"]
        and a["ops"] == b["ops"]
        and left.keys() == right.keys()
        and all(left[k]["digest"] and right[k]["digest"] for k in left)
        and any(left[k]["digest"] != right[k]["digest"] for k in left)
    )


def _ordered(node):
    # A JSON consumer can reorder keys lexically. Call ordinals must follow
    # bytecode offsets even for sites such as 2 and 10.
    children = node["children"]
    return {**node, "children": {k: _ordered(children[k]) for k in sorted(children, key=int)}}


def propose(source, original, trial, signatures):
    """Use the source matching trial and paired.construction.index for that tree."""
    rules = []
    if eligible(original, trial):
        original, trial = _ordered(original), _ordered(trial)
        for rule in (cineclosures, gfxclosures, skillclosures, nested, hammer, effects, loopclosures):
            candidate = (
                rule.recover(source, original, trial)
                if rule in (gfxclosures, hammer, effects, loopclosures)
                else rule.recover(source, original, trial, signatures)
            )
            if candidate != source:
                source = candidate
                rules.append(rule.__name__.split(".")[-1])
    return source, rules


def _flat_record(typ):
    if not re.fullmatch(r"virt\{(?:\w+:[\w.:]+,)*\w+:[\w.:]+\}", typ):
        return {}
    return dict(field.split(":", 1) for field in typ[5:-1].split(","))


def erased_fields(pairs):
    """Find simple virtual records where exactly one object array was erased."""
    candidates = defaultdict(set)
    seen = defaultdict(set)
    for ref, trial in pairs:
        if not eligible(ref, trial) or len(ref["regs"]) != len(trial["regs"]):
            continue
        for a, b in zip(ref["regs"], trial["regs"]):
            x, y = _flat_record(a), _flat_record(b)
            key = tuple(sorted(x))
            if len(x) < 3 or x.keys() != y.keys():
                continue
            seen[key].add((a, b))
            changes = [k for k in x if x[k] != y[k]]
            if len(changes) == 1:
                field = changes[0]
                if x[field] == "obj:hl.types.ArrayObj" and y[field] == "obj:hl.types.ArrayDyn":
                    candidates[key].add(field)
    return {k: next(iter(v)) for k, v in candidates.items() if len(v) == 1 and len(seen[k]) == 1}


def infer_arrays(modules, fields):
    """Confirm simple record-literal assignments with an independent typed read.

    Require the complete field set and unique local array declarations. Discard
    conflicting witnesses. Only String is known to use object-array storage
    independently of project typedefs or abstracts in this recognizer.
    """
    stores = defaultdict(set)
    reads = defaultdict(set)
    for text in modules:
        for key, field in fields.items():
            if "var " + field + ": Array<Dynamic>;" not in text:
                continue
            for method in re.split(r"^    (?:\w+ +)*function +", text, flags=re.M)[1:]:
                local = defaultdict(list)
                for var, typ in re.findall(r"\bvar (\w+): Array<([\w.]+)>[ ;]", method):
                    local[var].append(typ)
                for literal in re.findall(r" = \{ ([^{}\n]+) \};", method):
                    items = re.fullmatch(r"\w+: \w+(?:, \w+: \w+)*", literal)
                    if not items:
                        continue
                    parts = dict(pair.split(": ") for pair in literal.split(", "))
                    if tuple(sorted(parts)) == key and len(local[parts[field]]) == 1:
                        stores[key].add(local[parts[field]][0])
                for dest in re.findall(r"^ +(\w+) = cast \w+\." + re.escape(field) + r";$", method, re.M):
                    if len(local[dest]) == 1:
                        reads[key].add(local[dest][0])
    return {k: (f, "String") for k, f in fields.items() if stores[k] == reads[k] == {"String"}}


def declarations(module, arrays, callees):
    """Apply independently corroborated type proposals to one Haxe module."""
    module = skillclosures.declarations(module, callees)
    if arrays and "Array<Dynamic>" in module:
        return "".join(rows.update(line, arrays) for line in module.splitlines(True))
    return module


def array_metadata(image):
    """Collect the field and constructor types needed by the array proposals."""
    from ...core import Obj

    signer = Signer(image, strict=True)
    namer = Namer(image, signer._anon_digest)
    objects = {}
    constructors = {}
    for typ in image.types:
        obj = typ.definition
        if isinstance(obj, Obj):
            objects[obj.name.resolve(image)] = [
                [f.name.resolve(image), namer.type_index(f.type.value)] for f in obj.fields
            ]
    for fn in image.functions:
        name = image.full_func_name(fn)
        if name.endswith(".__constructor__"):
            constructors[name] = [namer.type_index(fn.type.value)]
    return objects, constructors


def accepted(reference, compiled):
    """Return only parents with a strict match, including each aligned closure.

    Never treat two unavailable digests as equal. Require identical top-level
    listings, which is the scope of this pass. Deeper adapters may change.
    """
    if reference.keys() != compiled.keys():
        raise ValueError("Incomplete or unexpected verification cohort")

    def passes(x, y):
        if not x["digest"] or x["digest"] != y["digest"] or x["ops"] != y["ops"]:
            return False
        left, right = x["children"], y["children"]
        return left.keys() == right.keys() and all(
            left[k]["digest"] and left[k]["digest"] == right[k]["digest"] for k in left
        )

    return {n for n, node in reference.items() if passes(node, compiled[n])}


def prepare(
    base,
    trial,
    destination,
    reference,
    compiled,
    original_types,
    trial_types,
    *,
    selected=None,
    dynamic=False,
):
    """Generate an isolated project, never overwriting either input.

    base is the last accepted Haxe tree. trial is a scratch tree with aligned
    opcodes but divergent child signatures. reference and compiled come from
    capture on the original and trial images respectively. The two type
    arguments are the corresponding results of array_metadata. Only use
    trusted inputs. No compiler, macro or other command is invoked.
    """
    import textwrap
    from pathlib import Path
    from ..paired import construction, locations

    base, trial, destination = map(Path, (base, trial, destination))
    if destination.exists() or any(
        destination.resolve().is_relative_to(root.resolve()) for root in (base, trial)
    ):
        raise ValueError("Provide an unused destination outside both inputs")
    if reference.keys() != compiled.keys():
        raise ValueError("Reference and trial names differ")
    targets = set(reference if selected is None else selected)
    if (
        not targets
        or not targets <= reference.keys()
        or not all(eligible(reference[k], compiled[k]) for k in targets)
    ):
        raise ValueError("Expected aligned parents with differing anonymous children")
    source = base / "src/game"
    scratch = trial / "src/game"
    signature_index = construction.index(scratch)
    old = locations.index(source, targets)
    proposals = locations.index(scratch, targets)
    if set(old) != targets or set(proposals) != targets:
        raise ValueError("Missing Haxe methods")
    changes = defaultdict(list)
    report = {}
    for key in sorted(targets):
        path, start, end = old[key]
        other, lo, hi = proposals[key]
        body = textwrap.dedent((scratch / other).read_text(encoding="utf-8")[lo:hi])
        text, rules = propose(body, reference[key], compiled[key], signature_index)
        changes[path].append((start, end, textwrap.indent(text, "    ")))
        report[key] = rules
    modules = {p.relative_to(source).as_posix(): p.read_text(encoding="utf-8") for p in source.rglob("*.hx")}
    for path, edits in changes.items():
        key = Path(path).as_posix()
        text = modules[key]
        limit = len(text)
        for start, end, body in sorted(edits, reverse=True):
            if not 0 <= start < end <= limit:
                raise ValueError("Invalid or overlapping method ranges")
            text = text[:start] + body + text[end:]
            limit = start
        modules[key] = text
    pairs = [(reference[n], compiled[n]) for n in sorted(targets)]
    arrays = infer_arrays(modules.values(), erased_fields(pairs))
    callees = {k for x, y in pairs for k in skillclosures.optional_sites(x, y)}
    edited = {}
    for name, text in modules.items():
        candidate = declarations(text, arrays, callees)
        if candidate != text:
            edited[name] = candidate
    modules.update(edited)
    ref_fields, ref_methods = original_types
    built_fields, built_methods = trial_types
    related = gfxclosures.companions(
        modules, ref_fields, built_fields, ref_methods, built_methods, dynamic=dynamic
    )
    modules.update(related)
    locations.copy_project(base, destination)
    files = {Path(p).as_posix() for p in changes} | set(edited) | set(related)
    for path in sorted(files):
        (destination / "src/game" / path).write_text(modules[path], encoding="utf-8")
    return {"methods": report, "shared": sorted(edited.keys() | related.keys())}
