"""Lifetime repairs for scratch locals, captured scalars and lifted attack callbacks."""

import re
import textwrap

from .callback_predicates import cooldown
from .skills import _QUOTED


def _delta(m):
    pad, tmp, expr, dest = m.groups()
    name = tmp + "Local"
    return f"{pad}var {name} = {expr};\n{pad}{dest} = ({name} < 0.0 ? -{name} : {name});"


def kick(src):
    """Keep the computed velocity local to the conditional bump.

    In the linearized source one Float can be read as a center coordinate,
    a coefficient and the final velocity. Reuse across a later Ref call
    changes the memory graph even with the same instruction mnemonics.
    """
    if (
        ".bump(" not in src
        or "._setS(" not in src
        or "rtCenter" in src
        or "tool.OnionSkin.fromEntity(" not in src
    ):
        return src
    last = src.find("._setS(")
    if last >= 0:
        last = src.find(";", last) + 1
    if last <= 0:
        return src
    out = cooldown(src[:last]) + src[last:]
    out = re.sub(
        r"var (\w+): Float = (this\.cx \+ this\.xr);(\s+\w+ = \(\(\w+\.cx \+ \w+\.xr\) \* 24\.0 < \1) \* 24.0",
        r"var \1: Float = (\2) * 24.0;\3",
        out,
    )
    out = re.sub(r"(?m)^( +)(\w+) = (\w+ - \w+);\s+(\w+) = \(\2 < 0\.0 \? -\2 : \2\);", _delta, out)
    found = re.search(
        r"(?m)^ +\w+\.dynOnExecute = \(\w+\) -> \{\n(?=[^{}]*var \w+: Entity = this\.aTarget;)", out
    )
    if not found:
        return src
    a = found.end()
    b = out.find("\n};", a)
    if b < 0:
        return src
    body = out[a:b]
    m = re.search(
        r"(?m)^( +)(var (\w+): Entity = this\.aTarget;)\s+(\w+) = (cast\([\w.]+\.bump, Float\));\s+"
        r"if \(\3 == null\) \{\s+(\w+) = this\.dir;\s+} else \{\s+var (\w+): Float = (\(this\.cx \+ this\.xr\) \* 24\.0);\s+"
        r"\6 = \((\(\3\.cx \+ \3\.xr\) \* 24\.0) < \7 \? -1 : 1\);\s+}\s+\4 \*= -\6;",
        body,
    )
    if not m:
        return src
    pad, decl, target, v, power, _, center, x, y = m.groups()
    center_decl = f"var {center}: Float = ("
    tail = body[m.end() :]
    if tail.count("tool.OnionSkin.fromEntity(") != 1 or center_decl not in body:
        return src
    k = tail.index("tool.OnionSkin.fromEntity(")
    block = (
        decl
        + "\n"
        + pad
        + f"var {v} = {power} * -({target} == null ? this.dir : ({y} < {x} ? -1 : 1));"
        + tail[:k].rstrip()
    )
    names = re.search(r"(\w+) = \(" + v + r" > 0\.0 \? 1 : -1\);\s+(\w+) = 0\.5 \+", block)
    floats = re.search(r"(\w+) = 0\.0;\s+} else \{\s+(\w+) = this\.cx \+ this.xr;", block)
    delta = re.search(r"var (\w+)Local = \w+ - \w+;", block)
    if not names or not floats or not delta:
        return src
    prefix = body[: m.start()]
    for name in (v, *names.groups(), *floats.groups(), delta[1]):
        prefix = re.sub(r"(?m)^ +var " + name + r": (?:Int|Float);\n", "", prefix)
    prefix = re.sub(
        r"(\w+) = this\.cx;\s+\1 \+= this\.xr;\s+\1 \*= 24\.0;(\s+\w+ = [^\n]+? < )\1 \?",
        r"var rtCenter = (this.cx + this.xr) * 24.0;\2rtCenter ?",
        prefix,
    )
    for name in (*names.groups(), floats[2]):
        block = block.replace("    " + name + " = ", "    var " + name + " = ", 1)
    block = block.replace(
        "var " + names[2] + " = ", f"var {floats[1]}: Float;\n            var " + names[2] + " = "
    )
    return (
        out[:a]
        + prefix
        + pad
        + "{\n"
        + textwrap.indent(pad + block, "    ")
        + "\n"
        + pad
        + "}\n"
        + pad
        + tail[k:]
        + out[b:]
    )


def simple_context(src, module):
    """Handle a two-slot helper whose formal shadows the first capture."""
    pat = re.compile(r"function\(\): Void \{ (__anon_\d+)\((__ClosureCtx_\d+)\.Ctx\((\w+), this\)\); \}")

    def sub(m):
        fn, ctx, arg = m.groups()
        defs = list(
            re.finditer(
                r"(?ms)^    public static function "
                + fn
                + r"\("
                + arg
                + r": "
                + ctx
                + r"\): Void \{\n(.*?)^    }$",
                module,
            )
        )
        if len(defs) != 1:
            return m[0]
        body = defs[0][1]
        if re.search(r"\b(?:var|function|this)\b", body):
            return m[0]
        if any("$" in token for token in _QUOTED.findall(body)):
            return m[0]
        pat = r"\(switch \(" + arg + r"\) \{ case " + ctx + r"\.Ctx\((_, __param|__param, _)\): __param; }\)"
        if not re.search(pat, body) or re.search(r"\b" + arg + r"\b", re.sub(pat, "", _QUOTED.sub("", body))):
            return m[0]
        body = re.sub(pat, lambda item: "this" if item[1] == "_, __param" else arg, body)
        return "function(): Void {\n" + body + "    }"

    return pat.sub(sub, src)


def angle(src, module):
    """Recover the running scalar and avoid shadowing the captured skill."""
    if not re.search(r"var \w+: Array<Float> = \[Math\.random\(\) \* [0-9.]+\];", src):
        return src
    m = re.search(
        r"var (\w+): Array<Float> = (\w+);\s+var (\w+): Float;\s+\3 = \1\[0\];\s+\1\[0\] = \3 \+ ([^;\n]+);",
        src,
    )
    if not m or "rtAttack" in src:
        return src
    decl = re.search(r"var " + m[2] + r": Array<Float> = \[(Math\.random\(\) \* [0-9.]+)\];", src)
    if not decl:
        return src
    out = simple_context(src, module)
    if out == src:
        return src
    out = (
        out.replace(m[0], m[2] + " += " + m[4] + ";")
        .replace(decl[0], f"var {m[2]}: Float = {decl[1]};")
        .replace(m[2] + "[0]", m[2])
    )
    create = re.compile(
        r"(\w+) = (\w+)\.power;\s+(\w+) = this\.brutalityTier;\s+(\w+) = this;\s+\w+ = \4\.survivalTier;\s+"
        r"(\w+) = \3 \+ \4\.survivalTier;\s+(\w+) = this;\s+\w+ = \6\.tacticTier;\s+(\w+) = \(\5 \+ \6\.tacticTier\) / ([0-9.]+);\s+"
        r"(\w+) = Std.int\(\7\);\s+(\w+) = ([\w.]+\.createFromMob)\(this, \1, \9\);"
    )
    hit = create.search(out)
    if not hit:
        return src
    new = f"var rtPower = {hit[2]}.power;\n        var rtTier = Std.int((this.brutalityTier + this.survivalTier + this.tacticTier) / {hit[8]});\n        var rtAttack = {hit[11]}(this, rtPower, rtTier);"
    out = out.replace(hit[0], new)
    speed = re.compile(
        r"(\w+) = " + hit[2] + r";\s+\w+ = \1\.props;\s+(\w+) = \1\.props\.speed;\s+(\w+ = [^;]+;)\s+"
        r"(\w+ = new [\w.]+\(this, )" + hit[10] + r", (\w+), cast\(\2, Float\)"
    )
    if not speed.search(out):
        return src
    out = speed.sub(
        "var rtSpeed = "
        + hit[2]
        + r".props.speed;\n        var \3\n        var \4rtAttack, \5, cast(rtSpeed, Float)",
        out,
    )
    return re.sub(r"(?m)^( +)(\w+ = " + m[2] + r" \+ )", r"\1var \2", out)


def distance(src, module):
    """Recover the mutable distance shared by charge and execute callbacks."""
    from .callback_bindings import lift
    from .site_walks import _forward

    decl = re.search(r"var (\w+): Array<Float> = \[(0\.0)\];", src)
    if not decl or ".dynOnChargeStart =" not in src:
        return src
    name = decl[1]
    out = lift(
        re.sub(
            r"function\(\): Void \{ (__anon_\d+\(__ClosureCtx_\d+\.Ctx\(" + name + r", this\)\)); }",
            r"() -> \1",
            src,
        ),
        module,
    )
    if out == src:
        return src
    out = _forward(out, module)
    # Before the linearized version exits through the shared interrupt path,
    # both the platform and the room must have been checked.
    head = re.search(
        r"if \(this\.get_pf\(\) != null\) \{\s+var (\w+): Room;\s+if \(this\._level == null\) \{\s+"
        r"\1 = null;\s+} else \{\s+var (\w+): LevelMap = (\(this\._level == null \? null : this\._level\.map\));\s+"
        r"\1 = \2(\.getRoomAt\(this\.cx, this\.cy\));\s+}\s+if \(\1 != null\) \{\s+"
        r"var (\w+): Array<Float>;\s+\5 = " + name + r";\s+\5\[0\] = (0\.0);",
        out,
    )
    if not head:
        return src
    end = re.search(
        r"(\.playChargeSfx\(null, null\);\s+return;)\s+}\s+}\s+(this\.\w+\.interrupt\(\);)\s+};",
        out[head.end() :],
    )
    if not end:
        return src
    mid = out[head.end() : head.end() + end.start()] + end[1]
    mid, n = re.subn(
        r"var (\w+): Room;\s+\1 = null;\s+while \(true\) \{\s+var (\w+): Float;\s+\2 = "
        + name
        + r"\[0\];\s+var (\w+): Float;\s+\3 = (cast\([\w.]+, Float\));\s+if \(!\(\2 < \3\)\) \{\s+break;\s+}",
        "while (" + name + r" < \4) {",
        mid,
    )
    if n != 1:
        return src
    mid, n = re.subn(
        r"if \((\w+) != null\) \{\s+(var \w+: Int;\s+\w+ = \1\.id;[\s\S]+?if \(\w+ != \w+\.id\) \{\s+break;\s+})\s+"
        r"var (\w+): Array<Float>;\s+\3 = "
        + name
        + r";\s+var (\w+): Float;\s+\4 = \3\[0\];\s+\3\[0\] = \4 \+ (1\.0);\s+} else \{\s+break;\s+}",
        r"if (\1 == null) break;\n                \2\n                " + name + r" += \5;",
        mid,
    )
    if n != 1:
        return src
    mid, n = re.subn(
        r"var (\w+): Array<Float>;\s+\1 = " + name + r";\s+\1\[0\] = (\w+);", name + r" = \2;", mid
    )
    if n != 1:
        return src
    guard = (
        f"if (this.get_pf() == null || (this._level == null ? null : {head[3]}{head[4]}) == null) "
        + "{\n        "
        + end[2]
        + "\n        return;\n    }"
    )
    out = (
        out[: head.start()]
        + guard
        + "\n    "
        + name
        + " = "
        + head[6]
        + ";"
        + mid
        + "\n};"
        + out[head.end() + end.end() :]
    )
    out = out.replace(decl[0], f"var {name} = {decl[2]};")
    out = re.sub(r"(?<!\.)\b" + name + r"\[0\]", name, out)
    x = re.search(r"var (\w+): Float = this\.cx \+ this\.xr;\s+var \w+: Float = \(this\.cy", out)
    if x and out.count("(" + x[1] + " * 24.0,") == 1:
        out = out.replace(x[0], x[0].replace("this.cx + this.xr;", "(this.cx + this.xr) * 24.0;")).replace(
            "(" + x[1] + " * 24.0,", "(" + x[1] + ","
        )
    return re.sub(
        r"(\w+) = (\w+)\.lMap;\s+(\w+) = (\2\.left[^;]*);\s+(\w+) = \2\.walkY;\s+(\w+) = \1\.hasColl\(\3, \5\);",
        r"\6 = \2.lMap.hasColl(\4, \2.walkY);",
        out,
    )


def ground_cases(src, old):
    """Expose an existing ground fold inside a callback and isolate case locals.

    With hoisted registers, identical switch tails can get distinct locals.
    Narrow the two direction temporaries to their respective switch arms.
    """
    from .shared import _ground

    if (
        ".holdWhile(" not in src
        or "switch (" not in src
        or "rtX" in src
        or not any(".getGroundYr." in op for child in old for op in child["ops"])
    ):
        return src
    out = _ground(src)
    if src == out:
        return src
    pattern = re.compile(
        r"(?m)^( +)(var (\w+): [\w.]+ = [\w.]+;\s+if \(\3 == null\) \{\s+"
        r"(\w+) = this\.dir;\s+} else \{\n)( +)(\4 = \(\(\3\.cx \+ \3\.xr\) \* 24\.0 < )"
        r"(\(this\.cx \+ this\.xr\) \* 24\.0)( \? -1 : 1\);)"
    )
    for m in reversed(list(pattern.finditer(out))):
        decl = f"var {m[4]}: Int;"
        if out.count(decl) != 1 or decl not in out[: m.start()]:
            return src
        out = out.replace(
            m[0],
            m[1]
            + decl
            + "\n"
            + m[1]
            + m[2]
            + m[5]
            + "var rtX = "
            + m[7]
            + ";\n"
            + m[5]
            + m[6]
            + "rtX"
            + m[8],
        )
        out = out.replace("    " + decl + "\n", "", 1)
    seq = re.search(
        r"(\w+) = this\.cx;\s+\1 \+= this\.xr;\s+\1 \*= ([0-9.]+);\s+\1 -= ([0-9.]+);\s+"
        r"([\w.]+\()\1,",
        out,
    )
    if not seq:
        return src
    out = out.replace(seq[0], f"{seq[4]}(this.cx + this.xr) * {seq[2]} - {seq[3]},")
    name = seq[1]
    if len(re.findall(r"\b" + name + r" = ", out)) != 1:
        return src
    return out.replace("    var " + name + ": Float;\n", "", 1).replace(
        "    " + name + " = ", "    var " + name + " = ", 1
    )
