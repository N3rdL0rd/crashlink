"""Source proposals for typed grid predicates and inlined emitter closures."""

import re
import textwrap


def grid(src, old, new):
    """The array representation is part of the anonymous predicate's type."""
    if (
        len(old) != 1
        or len(new) != 1
        or not old[0]["type"].endswith(",I32,I32,obj:hl.types.ArrayObj)->Bool")
        or new[0]["type"] != old[0]["type"].replace("ArrayObj", "ArrayDyn")
        or "holeGrid: Array<Dynamic>" not in src
        or src.count("Array<Dynamic>") != 4
        or "rtX" in src
        or "rtY" in src
    ):
        return src
    write = re.compile(
        r"(\w+) = (x \+ y \* this\.lmap\.wid);\s+if \((x >= [^\n]+)\) \{\s+"
        r"(\w+) = (\w+\.decoGrid\[x \+ y \* \w+\.wid\]);\s+\} else \{\s+\4 = 0;\s+\}\s+"
        r"(\w+)\[\1\] = \4 & (\d+) == 0;"
    )
    m = write.search(src)
    if not m:
        return src
    out = write.sub(r"\6[\2] = (\3 ? \5 : 0) & \7 == 0;", src)
    for temp in (m[1], m[4]):
        if len(re.findall(r"\b" + temp + r"\b", out)) != 1:
            return src
        out = re.sub(r"(?m)^ +var " + temp + r": Int;\n", "", out)
    out = out.replace("Array<Dynamic>", "Array<Bool>")
    for name, bound in re.findall(
        r"(?m)^ +(?:var )?(\w+)(?:: Int)? = (this\.lmap\.(?:wid|hei));\n +for \(\w+ in 0\.\.\.\1\)", out
    ):
        out = re.sub("(?m)^ +(?:var )?" + name + r"(?:: Int)?(?: = this\.lmap\.\w+)?;\n", "", out).replace(
            "..." + name + ")", "..." + bound + ")"
        )
    out = out.replace("var lmap2: LevelMap;", "").replace("lmap2 = this.lmap;", "var lmap2 = this.lmap;")
    out = re.sub(
        r"if \(!([\w.]+\(cx, cy\)) && !([\w.]+\(cx, cy\))\) \{",
        r"if (\1 || \2) continue;\n            {",
        out,
    )
    xy = re.search(r"addTransform\((cx \* \d+), (cy \* \d+),", out)
    if not xy or out.count("if (t == null) {") != 1:
        return src
    out = out.replace(
        "if (t == null) {",
        f"var rtX = {xy[1]};\n            var rtY = {xy[2]};\n            if (t == null) " + "{",
    ).replace(xy[0], "addTransform(rtX, rtY,")
    for name in ("sample", "t", "a", "groupBackWallProps2", "objectFromTile"):
        decl = re.search(r"(?m)^    var " + name + r": ([\w.]+);\n", out)
        if decl and "    " + name + " = " in out:
            out = out.replace(decl[0], "", 1).replace(
                "    " + name + " = ", "    var " + name + ": " + decl[1] + " = ", 1
            )
    return out


_INIT = re.compile(
    r"(?m)^( +)((?:var )?(\w+)(?:: Emitter)? = new Emitter\([^\n]+;\n)"
    + "".join(
        r"\s*if \(null != null\) \{\s+\3\." + k + r" = cast\(null, Float\);\s+\}\n"
        for k in ("x", "y", "tickS")
    )
    + r"\s*\3\.padding = (\d+);"
)


def _init(m):
    pad, ctor, e, padding = m.groups()
    fields = ("x", "y", "tickS")
    variables = [("rt" + k + e, k) for k in fields]
    prefix = "".join(f"{pad}var {v}: Null<Float> = null;\n" for v, k in variables)
    sets = "".join(f"{pad}if ({v} != null) {e}.{k} = {v};\n" for v, k in variables)
    return prefix + pad + ctor + sets + pad + e + ".padding = " + padding + ";"


# Validate both comparisons on each axis. The original tests reject an
# out-of-bounds point directly. Negating >= changes NaN handling.
_VIEW = re.compile(
    r"(?m)^( +)(\w+)\.activeCond = \(\) -> \{\s+"
    r"var (\w+): Float;\s+var (\w+): Float;\s+var (\w+): Viewport = (\w+)\.viewport;\s+"
    r"var (\w+): Float = \2\.x;\s+var (\w+): Float = \2\.y;\s+var (\w+): Int = \2\.padding;\s+"
    r"if \(!\(\5\.x \+ \(\5\.wid >> 1\) \+ \9 < \7\)\) \{\s+"
    r"var (\w+): Float = \5\.x - \(\5\.wid >> 1\) - \9;\s+var (\w+): Float = \2\.wid;\s+"
    r"if \(\7 \+ \11 >= \10\) \{\s+if \(!\(\5\.y \+ \(\5\.hei >> 1\) \+ \9 < \8\)\) \{\s+"
    r"\3 = \5\.y - \(\5\.hei >> 1\) - \9;\s+\4 = \2\.hei;\s+if \(\8 \+ \4 >= \3\) \{\s+"
    r"return true;\s+}\s+}\s+return false;\s+}\s+}\s+return false;\s+};"
)


def _view(m):
    pad, e, _, _, v, fx, x, y, p = m.groups()[:9]
    return textwrap.indent(
        f"""{e}.activeCond = () -> {{
    var {v} = {fx}.viewport;
    var {x} = {e}.x;
    var {y} = {e}.y;
    var {p} = {e}.padding;
    if ({v}.x + ({v}.wid >> 1) + {p} < {x}) return false;
    if ({v}.x - ({v}.wid >> 1) - {p} > {x} + {e}.wid) return false;
    if ({v}.y + ({v}.hei >> 1) + {p} < {y}) return false;
    if ({v}.y - ({v}.hei >> 1) - {p} > {y} + {e}.hei) return false;
    return true;
}};""",
        pad,
    )


_SIZE = re.compile(
    r"(?m)^( +)((\w+)\.x = [^;\n]+;\s+\3\.y = [^;\n]+;)\s+"
    r"if \(null != null\) \{\s+\3\.wid = cast\(null, Float\);\s+}\s+"
    r"if \(null != null\) \{\s+\3\.hei = cast\(null, Float\);\s+}\s+"
    r"if \(null == null && null != null\) \{\s+\3\.hei = cast\(null, Float\);\s+}"
)


def _sizes(m):
    pad, xy, e = m.groups()
    return (
        pad
        + f"var rtWidth: Null<Float> = null;\n{pad}var rtHeight: Null<Float> = null;\n{pad}{xy}\n"
        + textwrap.indent(
            f"""if (rtWidth != null) {e}.wid = rtWidth;
if (rtHeight != null) {e}.hei = rtHeight;
if (rtHeight == null && rtWidth != null) {e}.hei = rtWidth;""",
            pad,
        )
    )


_CAP = re.compile(
    r"var __cap0: \(\(Float, Float, Int\) -> Void\) = ([\w.]+);\s+var __cap1: Float = (\w+)\.x;\s+"
    r"var __cap2: Float = \2\.y;\s+(?:var __cap3: Int = ([\w.]+);\s+)?"
    r"\2\.onUpdate = \(function\(\): Void \{ __anon_\d+\(__cap0, __cap1, __cap2(, __cap3)?\); \}\);"
)
_CLOSURE = re.compile(
    r"(\w+)\.onUpdate = \(\) -> __anon_\d+\(__ClosureCtx_\d+\.Ctx\(([\w.]+), (\w+ \* \d+), (\w+ \* \d+), (\w+), (\w+)\)\);"
)


def _bound(src, child):
    ops = child["ops"]
    if not any(op.startswith("CallClosure.") for op in ops):
        return src
    m = _CAP.search(src)
    if m and bool(m[3]) == bool(m[4]):
        color = re.fullmatch(r"Int\. r\d+\. (\d+)", ops[4]) if len(ops) == 7 else None
        arg = m[3] or (color[1] if color else None)
        if arg:
            src = src.replace(m[0], f"{m[2]}.onUpdate = {m[1]}.bind({m[2]}.x, {m[2]}.y, {arg});")
            # Keep the two tiny nested loops from being unrolled.
            it = iter(("rtH", "rtW"))

            def bounds(match):
                name = next(it)
                return f"{match[1]}var {name} = {match[3]};\n{match[1]}{match[2]}{name})"

            src = re.sub(r"(?m)^( +)(for \(\w+ in 0\.\.\.)([12])\)", bounds, src, count=2)
    m = _CLOSURE.search(src)
    factor = re.fullmatch(r"Float\. r\d+\. (\d+\.\d+)", ops[4]) if len(ops) == 9 else None
    if m and factor:
        src = src.replace(
            m[0], f"{m[1]}.onUpdate = {m[2]}.bind({m[3]}, {m[4]}, {factor[1]}, {m[5]}, {m[6]});"
        )
    return _SIZE.sub(_sizes, src)


def _series(src, emitters):
    """Later captures must be declared after earlier closures are created."""
    for e in emitters[1:]:
        if src.count("var " + e + ": Emitter;") != 1:
            return src
        src = src.replace("    var " + e + ": Emitter;\n", "").replace(
            "    " + e + " = new Emitter", "    var " + e + " = new Emitter"
        )
    src = re.sub(r"(?m)^ +emitters\d+ = cast (\w+)\.emitters;\n(?= +\1.emitters.push\()", "", src)
    src = re.sub(
        r"(?m)^( +)(\w+) = (Math\.ceil\(.+?\));\s+tileHeight = tile\.height;\s+tile\.setSize\(\2, tile\.height\);",
        r"\1tile.setSize(\3, tile.height);",
        src,
    )
    src = re.sub(
        r"(\w+) = (\(\w+\.depth : Int\) \* \d+);\s+tileHeight2 = tile\.height;\s+(\w+\.scaleY = )\1 /",
        r"var rtHeight: Float = \2;\n        \3rtHeight /",
        src,
    )
    for name in re.findall(r"var (\w+): Null<Float>;", src):
        if (
            re.search(r"\.w(?:id) = cast\(" + name + r", Float\)|\.hei = cast\(" + name + r", Float\)", src)
            and src.count("    " + name + " = ") == 1
        ):
            src = src.replace("    var " + name + ": Null<Float>;\n", "").replace(
                "    " + name + " = ", "    var " + name + ": Null<Float> = "
            )
    return re.sub(
        r"(\w+): Float = (\w+\.[xy] \+ \w+\.\w+);\s+var ([xy]): Float = (\w+) \+ Math.random\(\) \* \(\1 - 1.0( \+ 100.0)? - \4\);",
        r"\1: Float = \2 - 1.0\5;\n        var \3: Float = \4 + Math.random() * (\1 - \4);",
        src,
    )


def emitters(src, old):
    if ".activeCond = () ->" not in src or re.search(r"\brt(?:H|W|Width|Height|[xy]\w*|tickS\w*)\b", src):
        return src
    names = [m[3] for m in _INIT.finditer(src)]
    if not names or len(old) != 2 * len(names) or names != [m[2] for m in _VIEW.finditer(src)]:
        return src
    for child in old[::2]:
        if [op.partition(".")[0] for op in child["ops"] if op.startswith("J")] != ["JSLt", "JNotLt"] * 2:
            return src
    out = _VIEW.sub(_view, _INIT.sub(_init, src))
    return _bound(out, old[1]) if len(names) == 1 else _series(out, names)


def emitter_loop(src, original, old):
    """Recover a forwarded predicate and the induction variable in a tile loop."""
    if len(old) != 2 or ".activeCond = " not in src or "addPixelTile(" not in src:
        return src
    indexed = re.search(r"(?m)^( +)(\w+) = \(\) -> \{\n([^;]+;[\s\S]+?)^};\s+(\w+)\.activeCond = \2;", src)
    if not indexed or not re.fullmatch(r"\s*var \w+: Float;", indexed[3].split(";")[0] + ";"):
        return src
    if len(re.findall(r"\b" + indexed[2] + r"\b", src)) != 3:
        return src
    folded = src.replace(indexed[0], indexed[1] + indexed[4] + ".activeCond = () -> {\n" + indexed[3] + "};")
    out = emitters(folded, old)
    if folded == out:
        return src
    # Require an original add followed by an explicit write back to the same
    # source register. A one-off y offset has different semantics.
    step = re.search(
        r"(?m)^ +(\w+) = (\w+) \+ (\d+);\n(?= +\w+ = [^\n]+;\n +super\.addPixelTile\([\w.]+, \w+, \w+, \1,)",
        out,
    )
    if not step or not re.search(
        r"Incr\. r\d+\nInt\. (r\d+)\. " + step[3] + r"\nAdd\. (r\d+)\. (r\d+)\. \1\nMov\. \3\. \2\n",
        "\n".join(original["ops"]),
    ):
        return src
    py, y, amount = step.groups()
    out = out.replace(f"{py} = {y} + {amount};", f"{y} += {amount};")
    out = out.replace(", " + py + ",", ", " + y + ",")
    out = re.sub(
        r"(?m)^( +)(\w+) = (rect\.wid \* \d+);\s+(\w+) = (\w+ \+ 1);\s+dx = \2 / \4;\s+"
        r"\4 = rect\.hei;\s+\4 \*= ([0-9.]+);\s+\4 \*= ([0-9.]+);\s+(\w+) = \5;\s+dy = \4 / \8;",
        r"\1var dx = (\3 : Float) / (\5);\n\1var dy = rect.hei * \6 * \7 / (\5);",
        out,
    )
    out = re.sub(
        r"(\w+) = (\w+)\.seed;\s+\1 = \2\.seed \* ([0-9.]+);\s+\1 %= ([0-9.]+);",
        r"var \1 = (\2.seed * \3) % \4;",
        out,
    )
    out = re.sub(
        r"rectX = rect.x;\s+(\w+) = rect.wid;\s+\1 \*= ([0-9.]+);\s+(\w+) = \(rectX \+ \1\) \* ([0-9.]+);",
        r"var \3 = (rect.x + rect.wid * \2) * \4;",
        out,
    )
    out = re.sub(
        r"\b" + y + r" = rect\.y;\s+" + y + r" = rect\.y \* " + amount + r";",
        f"var {y} = rect.y * {amount};",
        out,
    )
    out = re.sub(r"(\w+) = " + y + r";\s+(super\.addPixelTile\([\w.]+, \w+, \w+, )\1,", r"\2" + y + ",", out)
    # Keep the RNG and accumulator temporaries local to one rectangle.
    return re.sub(
        r"(?m)^( +)((?:rng\d+|n|px|i1|rectHei) = |\w+ = (?=rect\.wid - 1;|\(rng\d+\.seed \* |\(\[\] : Array<Int>\);))",
        r"\1var \2",
        out,
    )
