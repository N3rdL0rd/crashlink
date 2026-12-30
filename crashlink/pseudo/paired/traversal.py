"""Opt-in paired recovery of an inlined two-path grid traversal.

The decompiler substituted constants into a nullable bound and a mode flag.
Haxe folds away the bounded walk. Reuse an intact expansion from a *verified*
method in the same checkout. This is a source proposal, never proof of a match.
"""

import itertools
import re
import textwrap
from dataclasses import dataclass


def guards(image):
    """Locate a characteristic grid walk in the method and its lifted closures."""
    ops = image["ops"]
    for i, line in enumerate(ops):
        if not line.startswith("JNull. ") or not i or not ops[i - 1].startswith("ToInt. "):
            continue
        suffix = line.rsplit(" ", 1)[-1]
        if not suffix.isdecimal():
            continue
        span = int(suffix)
        if span not in (963, 964, 975, 976) or i + span >= len(ops):
            continue
        region = ops[i + 1 : i + span + 1]
        if sum(op.startswith("GetMem") for op in region) == 20:
            yield span
    for child in image.get("children", {}).values():
        yield from guards(child)


@dataclass(frozen=True)
class Pattern:
    body: str
    flag: str
    target: str
    result: str
    locals: frozenset


def learn(method):
    """Extract the complete expansion and its local declarations from a trusted positive."""
    start = re.search(
        r"^( +)var (\w+): *Bool = false;\n"
        r"\1var (\w+): *Null<Int> = null;\n"
        r"\1var (\w+): *Entity = this;\n"
        r"\1var (\w+): *Bool;\n"
        r"\1if \(Std\.is\((\w+), en\.inter\.Door\) \|\| Std\.is\(\6, en\.active\.EtheralDoorSocle\)\) \{",
        method,
        re.MULTILINE,
    )
    if not start:
        return None
    pad, flag, limit, owner, cond, target = start.groups()
    branch = method.find("\n" + pad + "if (" + cond + ") {", start.end())
    if branch < 0:
        return None
    end = method.find("\n" + pad + "}\n", branch)
    if end < 0:
        return None
    body = textwrap.dedent(method[start.start() : end + len(pad) + 2])
    out = re.search(r"^    (\w+) = super\.sightCheckCase\(", body, re.MULTILINE)
    if (
        not out
        or body.count(".sightCheckCase(") != 2
        or "if (" + limit + " != null)" not in body
        or "cast(" + limit + ", Int)" not in body
        or owner + "." not in body
        or ".isPositionEmptyWithoutOneWay" not in body
        or body.count("{") != body.count("}")
        or any(x in body for x in ('"', "'", "//", "/*"))
    ):
        return None
    result = out[1]
    names = set(re.findall(r"\b\w+\b", body))
    pre = []
    for name, typ in re.findall(r"\bvar (\w+): ([\w.]+);", method[: start.start()]):
        if name != result and name in names:
            typ = {"LevelMap": "level.LevelMap", "SpotFlags": "level.LevelTypes.SpotFlags"}.get(typ, typ)
            pre.append(f"var {name}: {typ};")
    body = "\n".join([*pre, body])
    locals_ = frozenset(re.findall(r"\bvar (\w+)\b", body) + re.findall(r"for \((\w+) in ", body))
    if locals_.intersection((result, target)) or not {flag, limit, owner} <= locals_:
        return None
    return Pattern(body, flag, target, result, locals_)


_HEAD = re.compile(r"^( +)if \(!([^&]+) && !Std\.is\((\w+), en\.active\.EtheralDoorSocle\)\) \{$")


def _sites(lines):
    for pos, line in enumerate(lines[:-1]):
        head = _HEAD.fullmatch(line)
        if not head:
            continue
        pad, test, target = head.groups()
        first = pos
        door = "Std.is(" + target + ", en.inter.Door)"
        if test != door:
            if not test.isidentifier():
                continue
            assignment = test + " = " + door + ";"
            decl = "var " + test + ": Bool = " + door + ";"
            first = next(
                (i for i in range(pos - 1, max(-1, pos - 7), -1) if lines[i].strip() in (assignment, decl)),
                None,
            )
            if first is None or not all(
                re.fullmatch(r"var \w+: Bool;", line_text.strip()) for line_text in lines[first + 1 : pos]
            ):
                continue
        cond = re.fullmatch(r"(\w+) = false;", lines[pos + 1].strip())
        if not cond:
            continue
        try:
            j = lines.index(pad + "if (" + cond[1] + ") {", pos + 2, pos + 49)
            k = lines.index(pad + "}", j + 1, j + 650)
        except ValueError:
            continue
        branch = "\n".join(lines[j : k + 1])
        full = "\n".join(lines[first : k + 1])
        actor = re.search(r"(\w+)\.isPositionEmptyWithoutOneWay\b", branch)
        results = re.findall(r"^ +(\w+) = false;", branch, re.MULTILINE)
        if (
            not actor
            or not results
            or branch.count("if (null != null)") != 1
            or branch.count(".sightCheckCase(") != 2
            or "cast(null, Int)" not in branch
            or target + ".cx" not in branch
            or target + ".cy" not in branch
            or full.count("{") != full.count("}")
            or re.search(r'//|/\*|["\']|\b(?:throw|return|trace)\b', full)
        ):
            continue
        # A callback used as a step predicate can be a split assignment or
        # an initialized function value. Refuse unrelated calls and writes.
        allowed = {"hasColl", "int", "cast", "floor", "is", "sightCheckCase"}
        allowed.update(re.findall(r"\b(\w+)(?:: [^;=\n]*)? = [^;\n]*\.isPositionEmptyWithoutOneWay\b", full))
        if set(re.findall(r"\b(\w+)\(", full)) - allowed:
            continue
        if re.search(r"\.\w+ = [^=]|\bnew |\bdelete ", full):
            continue
        receiver = actor[1]
        result = results[-1]
        if re.search(r"\b" + receiver + r" = ", full) or re.search(r"\bvar " + target + r"\b", full):
            continue
        if not any(result + " = " in ln for ln in lines[j + 1 : j + 30]):
            continue
        yield first, k, pad, target, receiver, result, full, branch


def restore(source, original, rebuilt, pattern):
    """Return the proposed body and a list of the spans to protect in later passes."""
    if (
        not pattern
        or not original
        or not rebuilt
        or not rebuilt.get("ops")
        or "if (null != null)" not in source
        or ".sightCheckCase(" not in source
    ):
        return source, []
    lines = source.splitlines()
    sites = list(_sites(lines))
    seen = list(guards(original))
    if not sites or len(seen) != len(sites) or any(guards(rebuilt)):
        return source, []
    if any(b[0] <= a[1] for a, b in itertools.pairwise(sites)):
        return source, []
    if sorted(x < 970 for x in seen) != sorted("if (false)" not in s[-1] for s in sites):
        return source, []
    blocks = []
    for idx, (first, k, pad, target, receiver, result, full, branch) in reversed(list(enumerate(sites))):
        prefix = f"tr{idx}_"
        if prefix in source:
            return source, []
        names = {x: prefix + x for x in pattern.locals}
        names.update(
            {
                pattern.target: target,
                pattern.result: result,
                "this": receiver,
                "super": "super" if "super.sightCheckCase(" in branch else receiver,
            }
        )
        body = pattern.body
        if "if (false)" not in branch:
            body = re.sub(r"^var " + pattern.flag + r": *Bool = false;", "", body, flags=re.MULTILINE)
            names[pattern.flag] = "true"
        block = textwrap.indent(re.sub(r"\b\w+\b", lambda m, names=names: names.get(m[0], m[0]), body), pad)
        head = pad + "var " + result + ": Bool;\n" if re.search(r"\bvar " + result + ": Bool;", full) else ""
        lines[first : k + 1] = (head + block).splitlines()
        blocks.append((pad, block))
    return "\n".join(lines), blocks[::-1]


def _outside(source, blocks, original, rebuilt, index, module):
    """Prevent the general passes from rewriting the freshly recovered walk."""
    from ..retry import anonymous
    from . import shared, value_reads
    from .traversal_inputs import height_target, scoped_numbers

    markers = []
    for i, (pad, block) in enumerate(blocks):
        marker = pad + f"var trHold{i}: Bool = true;"
        if marker in source or source.count(block) != 1:
            return None
        source = source.replace(block, marker)
        markers.append((marker, block))
    if anonymous.eligible(original, rebuilt):
        source, _ = anonymous.propose(source, original, rebuilt, index, module)
        source = scoped_numbers(source)
    elif "this.aTarget.hei" in source:
        for rule in (shared, value_reads):
            source = rule.recover(source, original["ops"], rebuilt["ops"], "")
        source = height_target(source)
    else:
        return None
    for marker, block in markers:
        if source.count(marker) != 1:
            return None
        source = source.replace(marker, block)
    return source


def candidates(source, original, rebuilt, pattern, index, module="", conversion=None):
    """Yield independent (recipe, Haxe source) proposals. Never stack alternatives."""
    from . import helper_loops, paired, traversal_filters
    from . import traversal_inputs as inputs
    from . import traversal_values as values

    body, blocks = restore(source, original, rebuilt, pattern)
    if not blocks:
        return
    yield "walk", body
    local = inputs.local(body, original["ops"])
    local = values.contact(local, original["ops"])
    local = values.highlight(local, original["ops"])
    converted = values.restore_conversion(local, conversion)
    if converted != local:
        local = values.bump_direction(converted)
    if local != body:
        yield "inputs", local
    filters = traversal_filters.recover(body, original)
    if filters != body:
        yield "filters", filters
    scores = traversal_filters.scoring(body, original)
    if scores != body:
        yield "scoring", scores
    if "dynOn" in source or "this.aTarget.hei" in source:
        outer = _outside(body, blocks, original, rebuilt, index, module)
        if outer and outer != body:
            yield "surrounding", outer
    if (".setAffectS(" in source and ".get_curSkillInf()" in source) or ".lockControlsS(" in source:
        stock, _ = paired.propose(source, original["ops"], rebuilt["ops"], "", index, module)
        extra = inputs.skill_property(stock)
        if ".lockControlsS(" in stock:
            element = helper_loops.element_type(original["ops"], original["regs"])
            extra = inputs.remove_filter(extra, element)
        if extra != stock:
            yield "paired-inputs", extra
