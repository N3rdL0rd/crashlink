"""Additional candidates for value conversions and inlined calls around grid walks."""

import re
import textwrap
from dataclasses import dataclass


@dataclass(frozen=True)
class Conversion:
    body: str
    argument: str
    result: str


def learn_conversion(method):
    """Learn the complete dynamic-value switch from another passing source method."""
    start = re.search(
        r"^( +)var \w+: libs\.Rand = null;\n\1var \w+: Bool = false;\n"
        r"\1var (\w+): Float;\n\1if \((\w+) == null\) \{\n\1    \2 = 0\.0;\n\1\} else \{",
        method,
        re.MULTILINE,
    )
    if not start:
        return None
    pad, result, arg = start.groups()
    end = method.find("\n" + pad + "}\n", start.end())
    if end < 0:
        return None
    body = textwrap.dedent(method[start.start() : end + len(pad) + 2])
    if (
        not all(
            v in body
            for v in (
                "case TClass(Array):",
                "case TClass(String):",
                "Cdb.NO_RANDOM",
                "Type.typeof(" + arg + ")",
                ".substr(1, 999)",
            )
        )
        or body.count("Math.random()") != 2
        or body.count(".seed") != 4
        or body.count("{") != body.count("}")
    ):
        return None
    return Conversion(body.replace(f"var {result}: Float;\n", ""), arg, result)


def restore_conversion(source, pattern):
    if not pattern or "Cdb.NO_RANDOM" not in source or "trR0_" in source:
        return source
    starts = re.finditer(
        r"^( *)if \((\w+) == null\) \{\n\1    (\w+) = 0\.0;\n\1\} else \{", source, re.MULTILINE
    )
    for i, m in reversed(list(enumerate(starts))):
        pad, arg, result = m.groups()
        stop = source.find("\n" + pad + "}", m.end())
        if stop < 0:
            continue
        end = stop + len(pad) + 2
        old = source[m.start() : end]
        prefix = f"trR{i}_"
        if (
            not re.search(r"\bvar " + arg + r": Dynamic\b", source[: m.start()])
            or prefix in source
            or old.count("null.seed") not in (4, 6)
            or old.count("Math.random()") != 2
            or old.count("{") != old.count("}")
            or not all(
                tok in old
                for tok in (
                    "Type.typeof(" + arg + ")",
                    "TInt, TFloat",
                    "case TBool:",
                    "hl.types.ArrayBase",
                    "!false && !Cdb.NO_RANDOM",
                    "if (false)",
                    ".substr(1, 999)",
                    "Std.parseInt(",
                    "2147483647.0",
                    "10007.0",
                )
            )
            or re.search(r"\b(?:return|throw|trace)\b|//|/\*", old)
        ):
            continue
        names = {n: prefix + n for n in re.findall(r"var (\w+):", pattern.body)}
        names.update({pattern.argument: arg, pattern.result: result})
        new = re.sub(r"\b\w+\b", lambda m, names=names: names.get(m[0], m[0]), pattern.body)
        # A substring result can reuse a live String local from a surrounding loop.
        temp = re.search(r"^ +(\w+) = \w+\.substr\(1, 999\);$", old, re.MULTILINE)
        if temp:
            if not re.search(r"\bvar " + temp[1] + r": String;", source[: m.start()]):
                continue
            new = re.sub(
                r'^( +)(\w+ = cast\(Std\.parseInt\("0x" \+ )(\(.*?\.substr\(1, 999\))(\), Int\);)$',
                rf"\1{temp[1]} = \3;\n\1\2{temp[1]}\4",
                new,
                flags=re.MULTILINE,
            )
        source = source[: m.start()] + textwrap.indent(new, pad) + source[end:]
    return source


def bump_direction(source):
    """Keep the three incoming values at a single expression join."""
    start = re.compile(
        r"^( +)var (\w+): Int;\n\1if \((\w+) == null\) \{\n\1    \2 = (\w+)\.dir;\n\1\} else \{\n",
        re.MULTILINE,
    )
    for m in reversed(list(start.finditer(source))):
        pad, direction, target, owner = m.groups()
        end = source.find("\n" + pad + "}\n" + pad + target + ".bump(" + direction + " *", m.end())
        if end < 0:
            continue
        middle = source[m.end() : end]
        if (
            len(middle.splitlines()) != 15
            or not re.search(
                rf"{direction} = \(\(\w+ \+ {target}\.xr\) \* 24\.0 < \w+ \* 24\.0 \? -1 : 1\);$", middle
            )
            or not all(w + "." + f in middle for w in (target, owner) for f in ("cx", "xr"))
            or any(x in middle for x in ("++", "--", "{", "return", "//", "/*"))
        ):
            continue
        expr = f"({owner}.cx + {owner}.xr) * 24.0 > ({target}.cx + {target}.xr) * 24.0"
        text = f"{pad}var {direction}: Int = ({target} == null ? {owner}.dir : ({expr} ? -1 : 1));"
        source = source[: m.start()] + text + source[end + len(pad) + 2 :]
    return source


def contact(source, ops):
    """Fold an expanded tool.Cooldown setter with a constant duration key."""
    if not any("tool._Cooldown.$CdInst.__constructor__." in op for op in ops):
        return source
    start = re.search(
        r"^( +)var (\w+): tool\.Cooldown;\n\1\2 = this\.cd;\n"
        r"\1var (\w+): Float;\n\1\3 = ([^;\n]+) \* this\.cd\.baseFps \* 1000\.0;\n"
        r"\1\3 = Math\.ffloor\(\3\);\n\1\3 /= 1000\.0;\n"
        r"\1var (\w+): tool\.Cooldown\.CdInst;\n\1\5 = \2\.fastCheck\.get\((\d+)\);",
        source,
        re.MULTILINE,
    )
    if not start:
        return source
    pad, cd, frames, seconds, inst, key = start.groups()
    end = source.find("\n" + pad + "this.contactAttack(", start.end())
    if end < 0:
        return source
    block = source[start.start() : end]
    if (
        len(block.splitlines()) != 26
        or block.count("{") != block.count("}")
        or not all(
            x in block
            for x in (
                "|| !false)",
                cd + ".cdList.remove(" + inst + ");",
                f"new tool.Cooldown.CdInst({key}, {frames})",
                cd + ".fastCheck.set(" + key + ",",
                cd + ".cdList.push(",
            )
        )
    ):
        return source
    source = source[: start.start()] + pad + f"this.cd._setS({key}, {seconds}, false);" + source[end:]
    source = re.sub(
        r"!(\w+)\.cd\._hasSetS\((\d+), ([\d.]+), false\)",
        r"!\1.cd._hasSetF(\2, \3 * \1.cd.baseFps, false)",
        source,
    )
    return re.sub(
        r"^( +)var (\w+): Float = this\.bdx;\n\1var (\w+): Int = (\([^;\n]+\));\n\1if \(\2 \* \3 >",
        r"\1if (this.bdx * \4 >",
        source,
        flags=re.MULTILINE,
    )


def highlight(source, ops):
    """Preserve the callback arm in a libs.Cooldown setter and its by-ref operands."""
    if not any("libs.Cooldown._getCdObject." in op for op in ops) or "trCb" in source:
        return source
    start = re.search(
        r"^( +)var (\w+): Cooldown;\n\1\2 = (\w+\.ME)\.cd;\n"
        r"\1var (\w+): \w+;\n\1\4 = \3;\n\1var \w+: Cooldown;\n\1\w+ = \4\.cd;\n"
        r"\1var (\w+): Float;\n\1\5 = ([\d.]+) \* \4\.cd\.baseFps;\n"
        r"\1var (\w+): haxe\.ds\.IntMap<Dynamic>;\n\1\7 = \2\.fastCheck;\n"
        r"\1(\w+) = (\d+);\n\1var (\w+): Bool;\n\1\10 = \7\.exists\(\8\);\n"
        r"\1var (\w+): Bool;\n\1if \(\10\) \{",
        source,
        re.MULTILINE,
    )
    if not start:
        return source
    pad, cd, hud, _, frames, seconds, _, slot, key, _, flag = start.groups()
    end = re.compile(rf"^{pad}(\w+) = !{flag};$", re.MULTILINE).search(source, start.end())
    if not end:
        return source
    block = source[start.start() : end.end()]
    if (
        block.count("{") != block.count("}")
        or len(block.splitlines()) != 82
        or block.count("._getCdObject(") != 2
        or "if (null != null)" not in block
        or "cannot bind onComplete(" not in block
        or block.count(slot + " = " + key + ";") != 7
        or "|| !false)" not in block
    ):
        return source
    text = f"""var {cd} = {hud}.cd;
var {frames} = {seconds} * {hud}.cd.baseFps;
var {flag}: Bool;
if ({cd}.fastCheck.exists({key})) {{
    {flag} = true;
}} else {{
    var trCb: Void -> Void = null;
    {cd}._setCd({key}, {frames}, false, trCb);
    {flag} = false;
}}
{end[1]} = !{flag};"""
    result = source[: start.start()] + textwrap.indent(text, pad) + source[end.end() :]
    result, c = re.subn(
        r"^( +)var (\w+): HeartCounter;\n\1\2 = (\w+\.ME\.heartCounter);\n"
        r"\1" + slot + r" = (\d+);\n\1\2\.highlight\(" + slot + r", ([\d.]+)\);",
        r"\1\3.highlight(\4, \5);",
        result,
        flags=re.MULTILINE,
    )
    if c != 1:
        return source
    result, c = re.subn(
        r"^( +)var (\w+): haxe\.ds\.IntMap<Dynamic> = this\._level\.entitiesByClass;\n"
        r"\1var "
        + slot
        + r": Int = (\d+);\n\1var (\w+): Dynamic = (pr\.Level\.inlineL\d+)\(\2, "
        + slot
        + r"\);\n"
        r"\1for \((\w+) in \(cast \4 : Array<([\w.]+)>\)\) \{",
        r"\1for (\6 in (cast \5(this._level.entitiesByClass, \3) : Array<\7>)) {",
        result,
        flags=re.MULTILINE,
    )
    if c != 1 or len(re.findall(r"\b" + slot + r" =", result)) != 1:
        return source
    return re.sub(r"^( +)" + slot + r" = (\w+\.cx);", rf"\1var {slot}: Int = \2;", result, flags=re.MULTILINE)
