"""Recover frame checks, sprite access and scoped graphics loops in generated Haxe."""

import re
import textwrap


def fog(src):
    s = (
        src.replace("Fog: Int", "Fog: UInt")
        .replace("(-16777216 | fogColorBlend)", "var99")
        .replace("(cast 255)", "(255 : UInt)")
    )
    f = re.search("    var fogColorBlend:.*", s)
    if f is None:
        raise ValueError("Missing fog color declaration")
    exprs = re.findall(r"Std.int\((.*?) \* 255\.0\)", f[0])
    t = f[0]
    pending = ""
    end = ""
    for i, v in enumerate(exprs):
        pending += f"    var rtMix{i} = {v};\n"
        end += f"    var rtScale{i} = rtMix{i} * 255.0;\n"
        t = t.replace(v + " * 255.0", f"rtScale{i}")
    return s.replace(f[0], pending + end + t)


def glass(s):
    s = re.sub(
        r"^( +)var \w+: hl.Bytes = new hl.Bytes\(24\);\n(?:\1[^\n]*\n){5}\1var scrollX: Array<Float> = cast hl.types.ArrayBase.allocF64\((\w+), 3\);",
        r"\1var scrollX: Array<Float> = [0.45, 0.52, 0.59];",
        s,
        flags=re.MULTILINE,
    )
    s = re.sub(
        r"^( +)var var\d+: Float;\n\1var\d+ = vpX;\n(?:\1[^\n]+\n){3,8}?\1e.setPosition\(var\d+, this.horizonY \+ y\[f\]\);",
        r"\1e.setPosition(vpX + vpW * x[f], this.horizonY + y[f]);",
        s,
        flags=re.MULTILINE,
    )
    s = re.sub(
        r"^( +)var boats2: Array<.*\n(?:\1[^\n]+\n)+?\1boats2.push\(var\d+\);",
        r"""\1var boats2 = this.boats;
\1var rngA = this.rng;
\1var rtA = (rngA.seed * 16807.0) % 2147483647.0;
\1rngA.seed = rtA;
\1var rtS = ((Std.int(rtA) & 1073741823) : Int) % 10007 / 10007.0 * 15.0;
\1var rngB = this.rng;
\1var rtB = (rngB.seed * 16807.0) % 2147483647.0;
\1rngB.seed = rtB;
\1boats2.push({e: e, s: rtS, r: 0.004 + ((Std.int(rtB) & 1073741823) : Int) % 10007 / 10007.0 * 0.002});""",
        s,
        flags=re.MULTILINE,
    )
    return s


def groupindex(s):
    def sub(m):
        pad, pre, rest = m.groups()
        return (
            pad
            + "var rtFrame: Int = 0;\n"
            + pad
            + "if ("
            + pre
            + "rtFrame < 0 || "
            + rest.replace(".frames.length <= 0", ".frames.length <= rtFrame")
        )

    return re.sub(r"^( +)if \((.*)0 < 0 \|\| (.*\.frames\.length <= 0.*)", sub, s, flags=re.MULTILINE)


def sprite(s):
    s = re.sub(
        r"^( +)(\w+) = frame;\n(?:\1[^\n]*\n){3,6}?\1(\w+) = (.+) \+ \(@:privateAccess String.__alloc__\(\w+, \2\)\);",
        r"\1\3 = \4 + frame;",
        s,
        flags=re.MULTILINE,
    )
    s = re.sub(
        r"^( +)(?:var tile2: h2d.Tile;\n\1)?tile2 = (\w+).tile;\n(?:\1[^\n]+\n){0,2}?\1\w+ = cast (\w+).pages;\n(?:\1[^\n]+\n){1,4}?\1tile2.setTexture\(\w+.innerTex\);",
        r"\1\2.tile.setTexture(\3.pages[0].innerTex);",
        s,
        flags=re.MULTILINE,
    )
    s = re.sub(
        r"^( +)var stack2: .*\n\1stack2 = cast (\w+).stack;\n(?:\1[^\n]*\n){3}\1stack2\[\w+\].speed = 0.25;",
        r"\1\2.stack[\2.stack.length - 1].speed = 0.25;",
        s,
        flags=re.MULTILINE,
    )
    return s


def cloud(s):
    def change(m):
        return (
            m[1]
            + "for (i in 0...({\n"
            + textwrap.indent(m[1] + m[2].rstrip(), "    ")
            + "\n"
            + m[1]
            + "    "
            + m[3]
            + ";\n"
            + m[1]
            + "})) {"
        )

    return re.sub(
        r"^( +)(var rtFrame: Int = 0;\n(?:\1[^\n]*\n){3})\1var framesLength: Int = (.*);\n\1for \(i in 0\.\.\.framesLength\) \{",
        change,
        s,
        flags=re.MULTILINE,
    )


def bound(s, start, end):
    pos = s.index(start)
    a = s.rfind("\n", 0, pos) + 1
    b = s.index(end, pos) + len(end)
    pad = s[a:pos]
    return s[:a] + pad + "{\n" + textwrap.indent(s[a:b], "    ") + "\n" + pad + "}" + s[b:]


def block_grid(s):
    m = re.search(
        r"^( +)var \w+ = zone.ymin;\n\1for \(\w+ in 0\.\.\.tHeight\) \{\n[\s\S]*?\n\1\}", s, re.MULTILINE
    )
    if not m:
        return s
    return s[: m.start()] + m[1] + "{\n" + textwrap.indent(m[0], "    ") + "\n" + m[1] + "}" + s[m.end() :]


def boats(src):
    """Restore literal scroll factors and end the local array lifetimes at the loop."""
    t = groupindex(glass(src))
    if "hSprite.smooth = null;" in t:
        t = t.replace(
            "    if (var235 == null)", "    var rtSmooth: Null<Bool> = null;\n    if (var235 == null)"
        )
        t = t.replace(
            "if (null != null) {\n        hSprite.smooth = null;",
            "if (rtSmooth != null) {\n        hSprite.smooth = rtSmooth;",
        )
    t = cloud(t)
    move = "    var e: ParallaxElement;\n" in t and "hSprite.smooth = null;" not in src
    if move:
        t = t.replace("    var e: ParallaxElement;\n", "")
    tail = re.search(r"boats2.push\([^\n]+\);\n    }", t)
    if not tail:
        return None
    t = bound(t, "var x: Array<Float>", tail[0])
    if move:
        t = t.replace(
            "    {\n        var x: Array<Float>",
            "    var e: ParallaxElement;\n    {\n        var x: Array<Float>",
        )
    return t


def alcoves(s):
    """Move the skipped-zone increment before continue. Keep row counters in their own scope."""
    t = groupindex(s).replace("zone.xmax >= posX + tWidth", "posX + tWidth <= zone.xmax")
    m = re.search(
        r"^        if \(!hasZoneDecoFlag2 && !(.*?)\) \{\n([\s\S]+)\n        \} else \{\n            (\w+) = posX \+ tWidth;\n            posX = \3;\n        \}",
        t,
        re.MULTILINE,
    )
    if not m:
        return None
    t = (
        t[: m.start()]
        + "        if (hasZoneDecoFlag2 || "
        + m[1]
        + ") {\n            posX += tWidth;\n            continue;\n        }\n"
        + textwrap.indent(textwrap.dedent(m[2]), "        ")
        + t[m.end() :]
    )
    t = re.sub(r"\w+ = posX \* 24;\s+groupBackWallProps2.add\(\w+,", r"groupBackWallProps2.add(posX * 24,", t)
    t = re.sub(r"(\w+) = zone.ymin;", r"var \1 = zone.ymin;", t)
    t = sprite(t)
    t = re.sub(r"^( +)(\w+) = (\w+) \+ frame;", r"\1var \2 = \3 + frame;", t, flags=re.MULTILINE)
    if 'tile = this.level.slib.getTile("alcove"' in t:
        t = (
            t.replace(
                'tile = this.level.slib.getTile("alcove"', 'var rtTile = this.level.slib.getTile("alcove"'
            )
            .replace("24, floorY, tile);", "24, floorY, rtTile);")
            .replace("px + tile.width", "px + rtTile.width")
        )
    else:
        t = t.replace(
            "        tile = this.level.slib.getTile(", "        var tile = this.level.slib.getTile("
        )
    t = re.sub(
        r"^ +var\d+ = 0;\n( +)var fx: HSpriteBE;\n\1fx = new HSpriteBE\((.*?), var\d+\);",
        r"\1var fx = new HSpriteBE(\2, 0);",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"^( +)if \((var\d+) == null\) \{\n\1    \2 = 0\.0;",
        lambda m: (
            m[1]
            + "var rtSmooth: Null<Bool> = null;\n"
            + m[1]
            + "var rtParent: h2d.Object<Dynamic> = null;\n"
            + m[0]
        ),
        t,
        count=1,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"if \(null != null\) \{\s+null.addChild\(glow\);",
        r"if (rtParent != null) {\n                rtParent.addChild(glow);",
        t,
    )
    t = re.sub(
        r"if \(null != null\) \{\s+glow.smooth = null;",
        r"if (rtSmooth != null) {\n                glow.smooth = rtSmooth;",
        t,
    )
    return block_grid(t).replace("var var45: Int;", "").replace("var var47: Int;", "")


def statues(s):
    t = sprite(s)
    t = re.sub(
        r"groups2 = levelSlib.groups;[\s\S]*?var13 = rng3.seed;",
        r'var17 = (levelSlib.groups.get("alcovestatue") : LibGroup).frames.length;',
        t,
    )
    t = re.sub(
        r"^ +var\d+ = frame;\n +var\d+ = new hl.Ref\(\w+\);\n +\w+ = Native.*\n( +)(\w+) = (.*?) \+ \(@:privateAccess String.*;",
        r"\1\2 = \3 + frame;",
        t,
        flags=re.MULTILINE,
    )
    t = (
        t.replace("    var var17: Int;\n", "")
        .replace("    var var18: Int;\n", "")
        .replace("var18 = 0;\n            if", "var var18 = 0;\n            if")
        .replace("var17 = (levelSlib", "var var17 = (levelSlib")
        .replace("var17 = 0;", "var var17 = 0;")
    )
    t = re.sub(
        r" +var18 = 0;\n +fireFx = new HSpriteBE\((.*?), var18\);",
        r"            fireFx = new HSpriteBE(\1, 0);",
        t,
    )
    t = t.replace("var18 > 0", "var18 < 0").replace(".frames.length <= 0", ".frames.length <= var18")
    return t.replace(
        "var17 < (levelSlib3.groups.get(fireFxSprName) : LibGroup).frames.length",
        "(levelSlib3.groups.get(fireFxSprName) : LibGroup).frames.length > var17",
    )
