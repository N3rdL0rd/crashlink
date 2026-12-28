"""Reconstruct shared collision fallbacks and the evaluation order of entity probes."""

import re
import textwrap
from collections import Counter

from .skills import _QUOTED


# A failed height test enters the slope probe. Equality with zero jumps *past*
# that probe to the shared true write, rather than materializing a Boolean first.
_GROUND = (
    r"CallN\. (r\d+)\. [\w.]+\.getGroundYr\. \[[^\n]+\]\nJNotGte\. r\d+\. \1\. "
    r"\d+\n(?:GetThis|Field)\. (r\d+)\. [^\n]+\nFloat\. (r\d+)\. 0\.0\n"
)
_GROUND_TRUE = re.compile(_GROUND + r"JEq\. \2\. \3\. \d+\n(?:[^\n]+\n){3}Call1\. r\d+\. std\.math_abs\. ")
_GROUND_SPLIT = re.compile(_GROUND + r"JNotEq\. \2\. \3\. 2\nBool\. r\d+\. True\nJAlways\. ")
_MAP = re.compile(r"if \((\w+)\._level == null\) \{ (\w+) = null; } else \{ \2 = \1\._level\.map; }")
_LOCAL = re.compile(r"^ +var (\w+): (?:LevelMap|Int|Float);\n", re.M)
_LEVEL = re.compile(
    r"^( +)if \((\w+)\._level != null\) \{\n(?:\1    [^\n]*\n)+\1} else \{\n\1    \w+ = false;\n\1}$",
    re.M,
)


def _ground_block(block, obj):
    """Recognize the complete inlined probe, including both copies of a split fallback."""
    level = f"({obj}._level == null ? null : {obj}._level.map)"
    body = " ".join(row.strip() for row in _LOCAL.sub("", block).splitlines())
    body = re.sub(r"\bvar (\w+): (?:LevelMap|Int|Float) = ", r"\1 = ", body)
    body = _MAP.sub(r"\2 = (\1._level == null ? null : \1._level.map);", body)
    maps = re.findall(r"(\w+) = " + re.escape(level) + ";", body)
    coords = re.findall(r"(\w+) = " + obj + r"\.cx; (\w+) = " + obj + r"\.cy(?: \+ 1)?;", body)
    result = re.search(r"(\w+) = true;", body)
    if not result or len(maps) not in (3, 5) or len(coords) < 2:
        return None
    out = result[1]
    test, ground, slope = maps[0], maps[1], maps[-1]
    (x, y), (sx, sy) = coords[:2]
    names = {test, ground, x, y, slope, sx, sy}
    if len(names) != 7 or out in names or obj in names:
        return None
    head = (
        f"if ({obj}._level != null) {{ {test} = {level}; if ({test} != null) {{ "
        f"{ground} = {level}; {x} = {obj}.cx; {y} = {obj}.cy + 1; "
    )
    tail = f" }} else {{ {out} = false; }} }} else {{ {out} = false; }}"
    probe = f"getGroundYr({obj}.cx, {obj}.cy, {obj}.xr, {obj}.yr)"
    collision = f"{ground}.hasColl({x}, {y})"
    bounds = f"{x} >= 0 && {x} < {ground}.wid && {y} >= 0 && {y} < {ground}.hei"
    bit = f"{ground}.collisions[{x} + {y} * {ground}.wid] & 1 != 0"
    expanded = f"{x} < 0 || {x} >= {ground}.wid || {y} < 0 || {y} >= {ground}.hei || {bit}"
    fallback = f"""if (!{obj}.ignoreSlopes && Math.abs({obj}.dy) < 0.1) {{
    var {slope}: LevelMap = {level};
    var {sx}: Int = {obj}.cx;
    var {sy}: Int = {obj}.cy;
    {out} = {sx} >= 0 && {sx} < {slope}.wid && {sy} >= 0 && {sy} < {slope}.hei && {slope}.collisions[{sx} + {sy} * {slope}.wid] & 512 != 0;
}} else {{
    {out} = false;
}}"""
    flat = re.sub(r"var (\w+): (?:LevelMap|Int) = ", r"\1 = ", " ".join(fallback.split()))
    if len(maps) == 5:
        # The decompiler may duplicate the entire slope path after hasColl.
        height = re.search(r"(\w+) = " + obj + r"\.yr;", body)
        floor = re.search(r"(\w+) = " + maps[2] + r"\.getGroundYr\(", body)
        if not height or not floor:
            return None
        names.update((height[1], floor[1], maps[2]))
        if len(names) != 10 or out in names or obj in names:
            return None
        check = expanded if expanded in body else collision
        expected = (
            f"if ({check}) {{ {height[1]} = {obj}.yr; {maps[2]} = {level}; {floor[1]} = {maps[2]}.{probe}; "
            f"if ({height[1]} >= {floor[1]} && {obj}.dy == 0.0) {{ {out} = true; }} else {{ {flat} }} }} else {{ {flat} }}"
        )
    else:
        check = f"({bounds} ? {bit} : true)" if bounds in body else f"({collision})"
        expected = (
            f"if ({check} && {obj}.yr >= {level}.{probe} && {obj}.dy == 0.0) "
            f"{{ {out} = true; }} else {{ {flat} }}"
        )
    if body != head + expected + tail or not set(_LOCAL.findall(block)) <= names:
        return None
    if check in (expanded, f"({bounds} ? {bit} : true)"):
        collision = f"({bounds} ? {bit} : true)"
    return (
        names,
        f"""if ({obj}._level != null && {level} != null) {{
    var {ground}: LevelMap = {level};
    var {x}: Int = {obj}.cx;
    var {y}: Int = {obj}.cy + 1;
    if (!({collision} && {obj}.yr >= {level}.{probe} && {obj}.dy == 0.0)) {{
{textwrap.indent(fallback, "        ")}
    }} else {{
        {out} = true;
    }}
}} else {{
    {out} = false;
}}""",
    )


def _ground(src):
    for match in reversed(list(_LEVEL.finditer(src))):
        pad, obj = match.groups()
        parsed = _ground_block(match[0], obj)
        if not parsed:
            continue
        names, text = parsed
        # A hoisted register can have a second, live use outside the probe.
        before, after = src[: match.start()], src[match.end() :]
        if names.intersection(re.findall(r"\w+", _LOCAL.sub("", before) + after)):
            continue
        before = _LOCAL.sub(lambda m: "" if m[1] in names else m[0], before)
        src = before + textwrap.indent(text, pad) + after
    return src


_SIGHT = re.compile(
    r"(?<![\w.])(\w+)\.sightCheckCase\((\w+)\.cx - 1, \2\.cy, false, null\) \|\| "
    r"\1\.sightCheckCase\(\2\.cx \+ 1, \2\.cy, false, null\)"
)
_CALL = (
    r"(?:(?:CallMethod\. r\d+\. \d+|CallN\. r\d+\. Entity\.sightCheckCase)\. \[\d+, "
    r"|CallThis\. r\d+\. \d+\. \[)\d+, \d+, "
)
_OMITTED = re.compile(r"Null\. r(\d+)\nNull\. r(\d+)\n" + _CALL + r"\1, \2\]")
_EXPLICIT = re.compile(r"Bool\. (r\d+)\. False\nRef\. r(\d+)\. \1\nNull\. r(\d+)\n" + _CALL + r"\2, \3\]")


def _sight(src, a, b):
    sites = _SIGHT.findall(src)
    if not sites or len(_OMITTED.findall(a)) - len(_OMITTED.findall(b)) != 2 * len(sites):
        return src
    calls = [m[0] for m in _EXPLICIT.finditer(b)]
    if len(calls) != 2 * len(sites) or _EXPLICIT.search(a):
        return src
    # A concrete receiver devirtualizes sightCheckCase. Only widen the call
    # when the pair also shows a change from virtual to static dispatch.
    direct = sum("CallN." in call for call in calls)
    if direct not in (0, len(calls)):
        return src
    if any("CallThis." in call for call in calls) != all(owner == "this" for owner, _ in sites):
        return src
    widen = direct and ".sightCheckCase. " not in a
    if widen and any(owner in ("this", "super") for owner, _ in sites):
        return src

    def restore(m):
        owner, target = m.groups()
        if widen:
            owner = f"(cast {owner} : Entity)"
        return " || ".join(
            f"{owner}.sightCheckCase({target}.cx {op} 1, {target}.cy, (null : Null<Int>))" for op in "-+"
        )

    return _SIGHT.sub(restore, src)


_DIRECTION = re.compile(r"\((\w+)\.cx \+ \1\.xr\) \* 24\.0 < \((\w+)\.cx \+ \2\.xr\) \* 24\.0(?= \? -1 : 1)")
_ORDER = re.compile(
    r"Float\. (r\d+)\. 24\.0\nMul\. (r\d+)\. r\d+\. \1\n(?:NullCheck\. r\d+\n)?"
    r"(?:Field|GetThis)\. [^\n]+\nToSFloat\. [^\n]+\n(?:Field|GetThis)\. [^\n]+\nAdd\. [^\n]+\n"
    r"Float\. (r\d+)\. 24\.0\nMul\. (r\d+)\. r\d+\. \3\nJNotLt\. (r\d+)\. (r\d+)\. 2\n"
    r"Int\. (r\d+)\. (?:4294967295|-1)\nJAlways\. 1\nInt\. \7\. 1\b"
)


def _arguments(src):
    # The receiver is checked before the heading calculation. Keep the target
    # read ahead of the call, but put the pure conditional back in the argument.
    head = (
        r"^( +)var (\w+): Int = (\((\w+) == null \? this\.dir : "
        r"\(\(this\.cx \+ this\.xr\) \* 24\.0 > \(\4\.cx \+ \4\.xr\) \* 24\.0 \? -1 : 1\)\));\n"
    )
    call = head + r"\1(\w+\.(?:prepare|hJump)\(-?)\2\b([^\n;]*\);)"
    move = (
        head + r"\1var (\w+): Int = \(\2( == -1 \? \w+\.left [^;\n]+);\n"
        r"\1var (\w+): Platform(?:;\n\1\7)? = super\.get_pf\(\);\n\1(\w+)\.goto\(\5, \7\.walkY\);"
    )

    counts = Counter(re.findall(r"(?<!\.)\b\w+", src))

    def inline_call(m):
        if counts[m[2]] != 2:
            return m[0]
        # The skill argument is Dynamic. Type the whole direction before
        # boxing it, not each of the three individual branches.
        arg = f"({m[3]} : Int)" if m[5].endswith(".prepare(") else m[3]
        return m[1] + m[5] + arg + m[6]

    def inline_move(m):
        local_uses = len(re.findall(r"(?<!\.)\b" + m[7] + r"\b", m[0]))
        if counts[m[2]] != 2 or counts[m[5]] != 2 or counts[m[7]] != local_uses:
            return m[0]
        return f"{m[1]}{m[8]}.goto(({m[3]}{m[6]}, super.get_pf().walkY);"

    return re.sub(move, inline_move, re.sub(call, inline_call, src, flags=re.M), flags=re.M)


def _direction(src, a, b):
    # Haxe lowers x > y to JNotLt(y, x), but evaluates x before y.
    count = len(_DIRECTION.findall(src))
    if not count:
        return src
    left, right = list(_ORDER.finditer(a)), list(_ORDER.finditer(b))
    if len(left) != count or len(right) != count:
        return src
    if any((m[2], m[4]) != (m[6], m[5]) for m in left) or any((m[2], m[4]) != (m[5], m[6]) for m in right):
        return src
    src = _DIRECTION.sub(r"(\2.cx + \2.xr) * 24.0 > (\1.cx + \1.xr) * 24.0", src)
    src = re.sub(
        r"^( +)var (\w+): Int;\n\1if \((\w+) == null\) \{\n\1    \2 = this.dir;\n\1} else \{\n"
        r"\1    \2 = (\(\(this\.cx \+ this\.xr\) \* 24\.0 > \(\3\.cx \+ \3\.xr\) \* 24\.0 \? -1 : 1\));\n\1}",
        r"\1var \2: Int = (\3 == null ? this.dir : \4);",
        src,
        flags=re.M,
    )
    return _arguments(src) if re.search(r"NullCheck\. r\d+\nJNotNull\. r\d+\. 2\nGetThis\.", a) else src


def _traversal(src, a, b, pseudo):
    """Restore the flag, limit and receiver for an inlined two-axis sight trace."""
    if ".isPositionEmptyWithoutOneWay" not in src or "if (null != null)" not in src:
        return src
    method = ". Entity.isPositionEmptyWithoutOneWay. "
    missing = a.count(method) - b.count(method)
    floors = a.count(". std.math_floor. ") - b.count(". std.math_floor. ")
    if missing != src.count("if (null != null)") or floors != 2 * missing:
        return src
    # Reuse the same guarded reconstruction as the round-trip pass. Without
    # metadata only the explicit Entity callback establishes a receiver type.
    from .. import roundtrip

    changed = roundtrip.refine(src, pseudo, ())
    if "if (null != null)" in changed or ".isPositionEmptyWithoutOneWay" not in changed:
        return src
    return changed


_STEP = re.compile(r"^( +)var (\w+): Int(?:;\n\1\2)? = (\w+) - (\w+);\n\1\3 = \2;\n\1if \(\2 < 0\) \{", re.M)


def _step_locals(src):
    # Each branch of the grid walk updates the error accumulator before
    # testing its sign. A second, live copy needlessly extends its lifetime.
    counts = Counter(re.findall(r"(?<!\.)\b\w+", src))

    def fold(m):
        if m[2] in (m[3], m[4]) or counts[m[2]] != len(re.findall(r"\b" + m[2] + r"\b", m[0])):
            return m[0]
        return f"{m[1]}{m[3]} -= {m[4]};\n{m[1]}if ({m[3]} < 0) {{"

    return _STEP.sub(fold, src)


_TRIVIA = re.compile(_QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/")


def recover(src, orig, rebuilt, pseudo):
    if not rebuilt or not orig or orig == rebuilt:
        return src
    markers = (".ignoreSlopes", ".sightCheckCase(", ".xr) * 24.0 <")
    if not any(k in src for k in markers):
        return src
    if any(k in m[0] for m in _TRIVIA.finditer(src) for k in markers):
        return src
    a, b = "\n".join(orig), "\n".join(rebuilt)
    if ".ignoreSlopes" in src and _GROUND_TRUE.search(a) and _GROUND_SPLIT.search(b):
        src = _ground(src)
    if ".sightCheckCase(" in src:
        trace = _traversal(src, a, b, pseudo)
        if trace != src:
            trace = _step_locals(trace)
        src = _sight(trace, a, b)
    before = src
    src = _direction(src, a, b)
    if src != before and pseudo and " * this.hei" in src and "roundtripScale" not in src:
        from .. import roundtrip

        src = roundtrip.repeated_scale(src, pseudo)
    return src
