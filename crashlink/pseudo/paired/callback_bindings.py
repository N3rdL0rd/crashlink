"""Candidate repairs for callback boundaries lost to adapters and capture boxes.

These rules target the generated Haxe dialect used by the paired passes.
They only propose source. Recompile and check the entire enclosing function.
"""

import re
import textwrap

from . import helper_loops, skills
from .locations import _method_end


def lift(src, module):
    """Restore enum projections in zero-argument wrappers using the local helper."""

    def replace(m):
        bind = f"({m[1]}).bind({m[2]})"
        found = skills._BIND.fullmatch(bind)
        if not found:
            return m[0]
        body = skills._lift(found, module)
        return body.replace("\n", "\n    ") if body != bind else m[0]

    return re.sub(r"\(\) -> (__anon_\d+)\((__ClosureCtx_\d+\.Ctx\(\w+(?:, \w+)+\))\)", replace, src)


def decision(src, old, new):
    """An optional Bool already makes Haxe generate the adapter at the call."""
    if (
        len(old) != 1
        or len(new) != 2
        or not old[0]["type"].endswith("F64,F64,Ref(Bool))->F64")
        or not new[0]["type"].endswith("F64,F64,Null(Bool))->F64")
        or old[0]["type"] != new[1]["type"]
    ):
        return src
    m = re.search(
        r"var (\w+): \(\(Float, Float, Null<Bool>\) -> Float\) = ([\w.]+);\s+"
        r"var (\w+): \(\(Float, Float, \?Null<Bool>\) -> Float\) = \(\1 == null \? null : "
        r"\(a0, a1, \?a2\) -> \1\(a0, a1, a2\)\);\s+return (\w+)\.getScoredRandom\(\3\);\s*}$",
        src,
    )
    if not m:
        return src
    return src[: m.start()] + f"return {m[4]}.getScoredRandom({m[2]});\n" + "}"


def helper_adapter(src, original, old, new):
    candidate = decision(src, old, new)
    if candidate == src:
        return src
    element = helper_loops.element_type(original["ops"], original["regs"])
    if not element:
        return src
    return helper_loops.fold(candidate, element.rsplit(".", 1)[-1])


def bound_calls(src, old, new):
    """Recover partially applied calls with one Float and an optional Int.

    The original child must directly call capture zero with capture one and
    literals. Never guess arguments from another occurrence of the same call.
    """
    pat = re.compile(r"\(\) -> (__anon_\d+)\(__ClosureCtx_\d+\.Ctx\((this\.\w+), (\w+)\)\)")
    matches = list(pat.finditer(src))
    if not matches or len(matches) > len(old) or len(old) != len(new) or "rtSmooth" in src:
        return src
    replacements = []
    for m, a, b in zip(matches, old, new):
        seq = a["ops"]
        names = [op.split(".")[0] for op in seq]
        if names not in (
            ["EnumField", "NullCheck", "EnumField", "Float", "Int", "Ref", "CallClosure", "Ret"],
            ["EnumField", "NullCheck", "EnumField", "Float", "Null", "CallClosure", "Ret"],
        ):
            return src
        if not any("." + m[1] + ". " in op for op in b["ops"]):
            return src
        # Enforce data flow, literal positions and the order of the two captures.
        f = re.fullmatch(
            r"EnumField\. (r\d+)\. r0\. 0\. 0\nNullCheck\. \1\nEnumField\. r(\d+)\. r0\. 0\. 1\n"
            r"Float\. r(\d+)\. (-?\d+\.\d+)\n(?:Int\. (r\d+)\. (\d+)\nRef\. r(\d+)\. \5|Null\. r(\d+))\n"
            r"CallClosure\. (r\d+)\. \1\. \[(\d+), (\d+), (\d+)\]\nRet\. \9",
            "\n".join(seq),
        )
        if not f or (f[2], f[3], f[7] or f[8]) != (f[10], f[11], f[12]):
            return src
        color = ", " + f[6] if f[6] else ""
        replacements.append(f"{m[2]}.bind({m[3]}, {f[4]}{color})")
    it = iter(replacements)
    out = pat.sub(lambda m: next(it), src)
    # Recover the surrounding sprite's default frame and nullable smooth flag.
    out = re.sub(
        r"(var ownerSpr: [^\n]+ = this\.owner\.spr;)", r"var rtSmooth: Null<Bool> = null;\n    \1", out
    )
    if "var rtSmooth:" in out:
        out = re.sub(r"(new HSprite\(\w+, propsHitFx)\);", r"\1, 0);", out)
        out = re.sub(
            r"if \(null != null\) \{\s+(\w+)\.smooth = null;",
            r"if (rtSmooth != null) {\n        \1.smooth = rtSmooth;",
            out,
        )
    return out


def scalar(src, original):
    """Reconstruct a mutable Float that Haxe boxes once for a captured update."""
    if "std.alloc_bytes" not in " ".join(original["ops"][:4]) or "rtSmooth" in src:
        return src
    decl = re.search(r"var (\w+): Array<Float> = \[([^\[\];\n]+)\];", src)
    if not decl:
        return src
    name = decl[1]
    update = re.compile(
        r"var (\w+): Array<Float> = "
        + name
        + r";\s+var (\w+): Float = \1\[0\];\s+var (\w+): Float = "
        + name
        + r"\[0\];\s+var (\w+): [\w.]+ = this;\s+\1\[0\] = \2 \+ \(1\.0 - \3\) \* ([0-9.]+) \* \4\.tmod;"
    )
    found = update.search(src)
    if not found or any(
        len(re.findall(r"\b" + v + r"\b", src)) != n for v, n in zip(found.groups()[:4], (3, 2, 2, 2))
    ):
        return src
    out = update.sub(name + r" += (1.0 - " + name + r") * \5 * this.tmod;", src)
    if re.search(r"\b" + name + r"\b(?!\[0\])", src[decl.end() : found.start()] + src[found.end() :]):
        return src
    out = out.replace(decl[0], f"var {name}: Float = {decl[2]};").replace(name + "[0]", name)
    out = re.sub(
        r"var (\w+): HSprite = new",
        r"var rtSmooth: Null<Bool> = null;\n    var \1: HSprite = new",
        out,
        count=1,
    )
    if "var rtSmooth:" in out:
        out = re.sub(
            r"if \(null != null\) \{\s+(\w+)\.smooth = null;",
            r"if (rtSmooth != null) {\n        \1.smooth = rtSmooth;",
            out,
            count=1,
        )
    return re.sub(
        r"var (\w+): Float = (Math\.random\(\) \* [0-9.]+);\s+var (\w+): Float = (\w+ \* \([0-9.]+ \+ )\1\)",
        r"var \3: Float = \4\2)",
        out,
    )


def bitmap(src, old, module):
    """Restore a lifted defaulted argument, its forwarder and a random bound."""
    if len(old) != 3 or any("rt" + name in src for name in ("Name", "Index", "Speed", "Frame")):
        return src
    if any(
        [op.split(".")[0] for op in old[j]["ops"][:4]] != ["JNotNull", "Int", "JAlways", "Unref"]
        or not old[j]["ops"][1].endswith(". 4294967295")
        for j in (0, 2)
    ):
        return src
    m = re.search(
        r"var (\w+): \(\(String, Int, Float, \?Null<Int>\) -> h2d\.Bitmap\) = "
        r"\(function\(__a0: String, __a1: Int, __a2: Float, \?__a3: Int\): h2d\.Bitmap \{ return "
        r"(__anon_\d+)\(((?:\w+, ){4}this), __a0, __a1, __a2, __a3\); \}\);",
        src,
    )
    if not m:
        return src
    hit = list(re.finditer(r"function " + m[2] + r"\(([^()\n]+)\): h2d\.Bitmap \{\n", module))
    if len(hit) != 1:
        return src
    h = hit[0]
    pairs = h[1].split(", ")
    if len(pairs) != 9 or any(not skills._FORMAL.fullmatch(x) for x in pairs):
        return src
    end = _method_end(module, h.end() - 1, len(module))
    if end is None:
        return src
    body = textwrap.dedent(module[h.end() : end]).strip()
    values = m[3].split(", ") + ["rtName", "rtIndex", "rtSpeed", "rtFrame"]
    names = dict(zip([p.split(":")[0] for p in pairs], values))
    if len(names) != 9 or any(re.search(r"\bvar " + name + r"\b", body) for name in values):
        return src
    tokens = r"(?<!\.)\b(?:" + "|".join(names) + r")\b"
    if any(re.search(tokens, v) for v in skills._QUOTED.findall(body)):
        return src
    body = re.sub(tokens, lambda a: names[a[0]], body)
    out = src.replace(
        m[0],
        "var "
        + m[1]
        + " = function(rtName: String, rtIndex: Int, rtSpeed: Float, rtFrame: Int = -1): h2d.Bitmap {\n"
        + textwrap.indent(body, "        ")
        + "\n    };",
    )
    wrap = re.compile(
        r"var (\w+): \(\(Int, Float, \?Null<Int>\) -> h2d\.Bitmap\) = "
        r"(function\(index: Int, speedX: Float, frame: Int = -1\): h2d\.Bitmap \{)\s+var (\w+): Int = frame;\s+"
        r"var \w+: hl\.Ref<Int> = new hl\.Ref\(\3\);\s+return ("
        + m[1]
        + r'\("[^"]+", index, speedX, )\3\);\s+};'
    )
    w = wrap.search(out)
    if not w:
        return src
    out = wrap.sub(r"var \1 = \2\n        return \4frame);\n    };", out)
    random = re.compile(
        r"var (\w+): Rand = ([\w.]+);\s+var (\w+): Float = \(\1.seed \* 16807\.0\) % 2147483647\.0;\s+"
        r"\1\.seed = \3;\s+var (\w+): Int = Std\.int\(\3\);\s+\4 = \4 & 1073741823;\s+\4 = \4 % (\d+);\s+"
        r"var \w+: hl\.Ref<Int> = new hl\.Ref\(\4\);\s+(var \w+: h2d\.Bitmap = "
        + w[1]
        + r"\(\d+, [0-9.]+, )\4\);"
    )
    return random.sub(r"\6\2.random(\5));", out)
