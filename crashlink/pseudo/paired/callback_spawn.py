"""Recognize a typed shuffle and tween creation inside a counted spawn loop."""

import re
import textwrap

# A whole inlined cooldown write, including update, deletion and insertion.
_WRITE = re.compile(
    r"(\w+) = (\w+)\.cd;\s+\w+ = \2\.cd;\s+(\w+) = Math\.ffloor\(([0-9.]+) \* \2\.cd\.baseFps \* 1000\.0\);\s+"
    r"(\w+) = \3 / 1000\.0;\s+\w+ = \1\.fastCheck;\s+(\w+) = \1\.fastCheck\.get\((-?\d+)\);\s+(\w+) = \6;\s+"
    r"if \(\8 == null \|\| !\(\5 < \8\.frames\) \|\| !false\) \{\s+if \(\5 <= 0\.0 && \8 != null\) \{\s+"
    r"if \(\8 != null\) \{\s+\1\.cdList\.remove\(\8\);\s+\8\.frames = 0\.0;\s+\1\.fastCheck\.remove\(\8\.k\);\s+}\s+"
    r"} else \{\s+if \(\8 != null\) \{\s+\8\.frames = \5;\s+} else \{\s+"
    r"(\w+) = new tool\.Cooldown\.CdInst\(\7, \5\);\s+\1\.fastCheck\.set\(\7, \9\);\s+\1\.cdList\.push\(\9\);\s+}\s+}\s+}"
)
_LOOKUP = re.compile(
    r"(\w+) = (Data\.\w+);\s+\w+ = \1\.byId;\s+(\w+) = \1\.byId\.get\((this\.\w+)\);\s+"
    r"(?:(\w+) = \3;\s+)?\w+ = (\w+)\.props;"
)

_TWEEN = re.compile(
    r"(\w+) = (\w+)\.tw;\s+(\w+) = \(\) -> \2\.(\w+);\s+if \(\3 == null\) \{\s+(\w+) = null;\s+} else \{\s+"
    r"\5 = \(\) -> cast\(\3\(\), Float\);\s+}\s+(\w+) = \((\w+)\) -> \2\.set_\4\(cast\(\7, Float\)\);\s+"
    r"(\w+) = \6;\s+(\w+) = (cast\([^\n]+, Float\) \* 1000\.0);\s+"
    r"\w+ = Tweenie\.inlineL\d+\(\1, \5, \8, null, ([0-9.]+), \9\);"
)


def spawn(src, original, module):
    if "ArrayStd.shuffle(" not in src or "Tweenie.inlineL" not in src or "rtShuffled" in src:
        return src
    ops = original["ops"]
    if not any(
        "ArrayStd.shuffle." in op and ops[j + 1].startswith("SafeCast.") for j, op in enumerate(ops[:-1])
    ):
        return src
    shuffle = re.search(
        r"\(cast \((ArrayStd\.shuffle\(\(cast this\.(\w+) : Array<Dynamic>\), null\))\)\);", src
    )
    if not shuffle:
        return src
    decl = re.search(r"var " + shuffle[2] + r": (Array<[\w.]+>);", module)
    if not decl:
        return src
    out = src.replace(shuffle[0], f"var rtShuffled: {decl[1]} = cast {shuffle[1]};")
    out, n = _WRITE.subn(r"\2.cd._setF(\7, \4 * \2.cd.baseFps, false);", out)
    if not n:
        return src
    for m in reversed(list(_LOOKUP.finditer(out))):
        name = m[5] or m[3]
        if name != m[6]:
            return src
        assign = f"{m[2]}.byId.get({m[4]})"
        tail = out[m.end() :]
        if m[5] and name + ".props.delay" in tail.lstrip().partition("\\n")[0]:
            ty = re.search(r"var " + name + r": (\{ [^\n]+ });", src)
            if not ty:
                return src
            tail = tail.replace(name + ".props.delay", f"(cast {assign} : {ty[1]}).props.delay", 1)
            out = out[: m.start()] + tail.lstrip()
        else:
            out = out[: m.start()] + name + " = " + assign + ";" + tail
    out, n = _TWEEN.subn(
        r"\2.tw.create_(function(): Dynamic { return \2.\4; }, function(v: Dynamic): Void { \2.set_\4(cast(v, Float)); }, null, \11, null, \10);",
        out,
    )
    if n != 1:
        return src
    out = re.sub(
        r"(\w+) = (\w+);(\s+\w+ = Data\.\w+\.byId\.get\(this\.\w+\);\s+if \(cast\(\w+\.props\.max, Float\) < )\1\)",
        r"var rtCount: Float = \2;\3rtCount)",
        out,
    )
    guard = re.search(r"(?m)^( +)if \((\w+) != null && \2\.life > 0\) \{\n([\s\S]+?)^\1}\n(?=    }\n}$)", out)
    if not guard:
        return src
    inner = textwrap.indent(textwrap.dedent(guard[3]), guard[1])
    inner = re.sub(
        r"(?m)^( +)(\w+ = (?:0|\w+\.props\.count|en\.Mob\.create\([^\n]+\));)$", r"\1var \2", inner
    )
    inner = re.sub(r"(?m)^ +\w+ = (\w+)\.spr;\n(?= +\(cast \1\.spr\.addShader\()", "", inner)
    return (
        out[: guard.start()]
        + guard[1]
        + f"if ({guard[2]} == null || {guard[2]}.life <= 0) continue;\n"
        + inner
        + out[guard.end() :]
    )
