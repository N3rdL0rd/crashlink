"""Opt-in source recovery for generated local scopes and callback arguments.

These rules target generated Haxe with preserved locals. Always confirm the
rebuilt parent and every closure against the input image before accepting.
"""

import re
import textwrap

from . import branch_recovery as br
from . import callback_bindings as cb
from . import channel_inputs as channel
from . import checked_reads as crd
from . import ground_inputs as ground
from . import helper_bodies as hb
from . import helper_loops
from . import input_calls as ic
from . import traversal_values as tv
from .batch_inline import sink


def amazonabs(t):
    return re.sub(
        r"^( +)var var27 = (\(var(?:348|480) < .*?\));\n\1(.*?)(?:var27) ([<>])",
        r"\1\3\2 \4",
        t,
        flags=re.MULTILINE,
    )


def amazonbump(t):
    t = re.sub(r"^( +)(?:var var72: Bool;|avoidedByBump = (?:true|var72);)\n", "", t, flags=re.MULTILINE)
    t = re.sub(r"\bvar72\b", "avoidedByBump", t)
    return re.sub(
        r"^( +)cd5._setF\(618659840, (.*?) \* this.cd.baseFps, false\);",
        r"\1var rpCD = this.cd;\n\1cd5._setF(618659840, \2 * rpCD.baseFps, false);",
        t,
        flags=re.MULTILINE,
    )


def amazondist(t):
    t = re.sub(r"^( +)var40 = this.cx \+", r"\1var var40 = this.cx +", t, flags=re.MULTILINE)
    t = re.sub(
        r"^( +)var (var(?:290|401|439|512)): Float;\n\1if \((aTarget\d+) == null\) \{\n\1    \2 = 99999.0;\n\1} else \{([\s\S]*?)\n\1    \2 = Math.sqrt\(var27\);\n\1}",
        r"\1var \2 = if (\3 == null) {\n\1    99999.0;\n\1} else {\4\n\1    Math.sqrt(var27);\n\1};",
        t,
        flags=re.MULTILINE,
    )
    return t


def amazonintro(t):
    a = t.index("    if (this.didIntroduce != false &&")
    b = t.index("\n", a)
    guard = t[a:b].replace("    if (", "    if (!(").replace(") {", ")) return;")
    j = t.rindex("\n    } else {")
    t = t[:a] + guard + "\n" + textwrap.indent(textwrap.dedent(t[b + 1 : j]), "    ") + "\n}"
    return (
        t.replace("if (this.cy < this.aTarget.cy)", "if (this.aTarget.cy > this.cy)")
        .replace("var27 = this.aTarget.cy;", "var var27 = (this.aTarget.cy : Float);")
        .replace("var40 = this.cy;", "var var40 = (this.cy : Float);")
        .replace(
            "!this.manager.noChase && this.manager.activeAmazon.length != 1 ? 12.0 : 8.0",
            "this.manager.noChase || this.manager.activeAmazon.length == 1 ? 8.0 : 12.0",
        )
    )


def amazonmove(t):
    t = re.sub(
        r"^( +)var (move\d+): tool.AutoMove = this.move;\n\1var (\w+): Int = this.aTarget.cx;\n\1var (\w+): LevelMap = (.*);\n\1var groundY: Int = \4.getGroundY\(this.aTarget.cx, this.aTarget.cy\);\n\1\2.goto\(\3, groundY\);",
        r"\1this.move.goto(this.aTarget.cx, \5.getGroundY(this.aTarget.cx, this.aTarget.cy));",
        t,
        flags=re.MULTILINE,
    )
    a = t.index("var var321: Int = aTarget2")
    b = t.index("move2.goto(", a)
    v = t[a : t.index("\n", a)].split(" = ")[1].rstrip(";")
    return (
        t[:a]
        + "move2.goto(("
        + v
        + ") == -1 ? pf.left : pf.left + pf.wid - 1, super.get_pf().walkY);"
        + t[t.index(";", b) + 1 :]
    )


def amazonscope(t):
    t = t.replace("    var var27: Float;\n", "").replace("    var var40: Float;\n", "")
    t = re.sub(
        r"^( +)if \((aTarget\d+) == null\) \{\n\1    var27 = 99999.0;",
        r"\1var var27: Float;\n\1if (\2 == null) {\n\1    var27 = 99999.0;",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(r"^( +)(var27 = (?:\(var|aTarget))", r"\1var \2", t, flags=re.MULTILINE)
    return t


def astroblocks(t):
    t = brace(t, "    var var22: Float = p.vwid;", "    var var22 = p.vhei;")
    t = brace(t, "    var var22 = p.vhei;", "    sky.blendMode =")
    return brace(t, "    var sx: Float = 0.03;", "    p = super.createParallax(Const.DP_BACKGROUND, 0.04,")


def astroclose(t):
    return brace(t, "    var scrollY: Float = 0.02;", "    var p1: ParallaxBatch")


def astrocolors(t):
    a = t.index("                var var189:")
    b = t.index("            case 4:", a)
    h = (
        "                var rpFirst:UInt = cast(6405550, UInt);\n                var rpLast:UInt = cast(14155417, UInt);\n"
        + t[a:b].replace("6405550", "rpFirst").replace("14155417", "rpLast")
    )
    h = re.sub(r"var var69: Int = (.*);\n +var69 = var69 << 8;", r"var var69: Int = \1 << 8;", h)
    h = re.sub(r"var69 = (.*);\n +var229 = var223 \| var69;", r"var229 = var223 | \1;", h)
    return t[:a] + h + t[b:]


def astrosky(t):
    t = t.replace("    var22 = p.vhei;", "    var var22 = p.vhei;").replace(
        "    var i: Int = 0;\n    while (i < nstars) {\n        i++;", "    for (i in 0...nstars) {"
    )
    t = re.sub(r"(var (\w+): Float = (\w+).seed;\n +var \w+: Float = \()\3\.seed \*", r"\1\2 *", t)
    t = t.replace("    var var32: Float;\n", "").replace(
        "        var32 = i;\n        var32 /= nlayers - 1;\n        scrollY = -0.30000000000000004 * var32 + 0.4;",
        "        var scrollY = -0.30000000000000004 * (i / (nlayers - 1)) + 0.4;",
    )
    a = t.index("        var yMin2: Float;")
    b = t.index("        l.hfill(var445", a)
    return t[:a] + t[b:].replace(
        "var461 * 0.75 - var465, null, null, var470, rngRandom, var87",
        "(lmapBounds9.yMax - lmapBounds9.yMin) * 0.75 - dy / scrollY, null, null, 0.7, this.rng.random, onSkyCloudAdd",
    )


def astroswitch(t):
    t = (
        t.replace(
            "        var var229: Int;\n        switch (var185)", "        var var229: Int = switch (var185)"
        )
        .replace("                var229 = ", "                ")
        .replace("        }\n        var rtChannelWeight115:", "        };\n        var rtChannelWeight115:")
    )
    return t


def axes(s, rev=True):
    fresh = crd._names(s)

    def hor(m):
        pad, z, v, hero, moves, scale = m.groups()
        n = fresh("rpButton")
        p = fresh("rpButton")
        return f"{pad}var {n} = 11;\n{pad}var {p} = 13;\n{pad}var {z}: Null<Float> = {hero}.leftDeadZone;\n{pad}var {v}: Float = {hero}.axisValue({n}, {p}, {moves}, {z}, {scale});"

    s = re.sub(
        r"^( +)var (\w+): Null<Float> = \w+\.leftDeadZone;\n\1var (\w+): Float = (\w+)\.axisValue\(11, 13, (\w+), \2, (\w+)\);",
        hor,
        s,
        flags=re.MULTILINE,
    )
    p = r"^( +)(\w+)\.getMovementSticks\(true\);\n\1(var \w+: Null<Float> = \2.leftDeadZone;)\n((?:\1var \w+: Float;\n)?)\1if \(!\2\.manualLock [^\n]+\{([\s\S]*?)^\1} else \{\n\1    (\w+) = 0\.0;\n\1}"

    def vert(m):
        pad, o, z, d, blob, v = m.groups()
        match = re.search(r"\b" + v + r" = -1\.0 \* (\w+);", blob)
        if not match or v + " = 1.0 * " + match[1] + ";" not in blob or "stickValue(" in blob:
            return m[0]
        scale = match[1]
        a = fresh("rpButton")
        b = fresh("rpButton")
        c = f"""if ({o}.parent.isHeld({a})) {{
    {v} = -1.0 * {scale};
}} else if ({o}.parent.isHeld({b})) {{
    {v} = 1.0 * {scale};
}} else {{
    {v} = 0.0;
}}"""
        e = f"{v} = 0.0;"
        line_text, _r = ("", "") if rev else ("!", "")
        if not rev:
            c, e = e, c
        return textwrap.indent(
            f"""{o}.getMovementSticks(true);
var {a}: Int = 12;
var {b}: Int = 10;
{z}
{d.strip()}
if ({line_text}{o}.isInputLocked()) {{
{textwrap.indent(e, "    ")}
}} else {{
{textwrap.indent(c, "    ")}
}}""",
            pad,
        )

    return re.sub(p, vert, s, flags=re.MULTILINE)


def batcd(s):
    return s.replace(
        "var var1422: Float = (4.0 + Math.random() * 6.0) * this.cd.baseFps;",
        "var rpBat = this.cd;\n        var var1422: Float = (4.0 + Math.random() * 6.0) * rpBat.baseFps;",
    )


def bgcast(t):
    return re.sub(
        r"^( +)var (var\d+): Float = (var\d+(?: \* 0.9)?);\n\1((?:var \w+: Int = [^\n]+;\n\1)?bgColor\w+\.addVertex\()\2,",
        r"\1\4\3,",
        t,
        flags=re.MULTILINE,
    )


def bgsplit(t):
    return brace(t, "    var var223: String", "    var botGradient4:")


def bgtype(t):
    return re.sub(
        r"(\(Pkg_libs_Process\.CUSTOM_STAGE_\w+ > 0 \? [^\n]*?\.get_(?:width|height)\(\)\))(?=,)",
        r"(\1 : Int)",
        t,
    )


def binds(t):
    return re.sub(
        r"^( +)(\w+) = (__ClosureCtx_\d+\.Ctx\([^)]+\));\n\1(\w+) = \((__anon_\d+)\)\.bind\(\2\);",
        r"\1\4 = function(): Void { \5(\3); };",
        t,
        flags=re.MULTILINE,
    )


def bolt(t):
    p = t.index("    var to:")
    t = (
        t[:p]
        + "    var rpX = fx;\n    var rpY = fy;\n"
        + t[p:].replace("to.x - fx, to.y - fy", "to.x - rpX, to.y - rpY")
    )
    a = t.index("            var var42: Float")
    b = t.index("        } else {", a)
    t = (
        t[:a]
        + """            var var41 = length * (i + 1 + Math.random() * 0.4 * (Std.random(2) * 2 - 1));
            dirX *= var41;
            dirY2 *= var41;
            stop = new h2d.col.Point(rpX + dirX, rpY + dirY2);
            var rpDirX = dirY;
            var rpDirY = var83;
            var var118 = Math.sin(deviation) * 24.0 + Math.random() * 5.0 * (Std.random(2) * 2 - 1);
            rpDirX *= var118;
            rpDirY *= var118;
            stop = new h2d.col.Point(stop.x + rpDirX, stop.y + rpDirY);
            deviation += deviationSign * Math.PI * (0.05 + Math.random() * 0.09999999999999999);
"""
        + t[b:]
    )
    t = re.sub(r"^( +)var (?:var59|previous[XY]\d*|width2|height2): .*;\n", "", t, flags=re.MULTILINE)
    a = t.index("            var var189:")
    b = t.index("            this.trueLightningBolt(", a)
    return (
        t[:a]
        + """            var newSegments = Math.round(segments / 4.0) + Std.random(3) * (Std.random(2) * 2 - 1);
            var rpDiffX = stop.x - previous.x;
            var rpDiffY = stop.y - previous.y;
            var newEnd = new h2d.col.Point(rpDiffX, rpDiffY);
            newEnd.normalize();
            {
                var rpPerp = -newEnd.x;
                newEnd.x = newEnd.y;
                newEnd.y = rpPerp;
            }
            {
                var rpSpread = Math.PI * 0.125;
                var rpAngle = lastChildDir * (Math.random() * rpSpread);
                var rpCos = Math.cos(rpAngle);
                var rpSin = Math.sin(rpAngle);
                var rpRotX = newEnd.x * rpCos - newEnd.y * rpSin;
                var rpRotY = newEnd.x * rpSin + newEnd.y * rpCos;
                newEnd.x = rpRotX;
                newEnd.y = rpRotY;
            }
            var rpLength = lastChildDir * length * newSegments;
            newEnd.x *= rpLength;
            newEnd.y *= rpLength;
            newEnd = new h2d.col.Point(newEnd.x + stop.x, newEnd.y + stop.y);
"""
        + t[b:]
    )


def boltangle(t):
    return brace(t, "        var var176: Float", "        p.set_lifeS(")


def boltdy(t):
    return re.sub(
        r"^( +)var var176: Float = (.*);\n\1(.*)Math.atan2\(var176,",
        r"\1\3Math.atan2(\2,",
        t,
        flags=re.MULTILINE,
    )


def bolttile(t):
    return brace(t, "        var pT: h2d.Tile", "        p.animXr = 0.05;")


def brace(t, left, right):
    a = t.index(left)
    b = t.index(right, a)
    return t[:a] + "    {\n" + textwrap.indent(t[a:b], "    ") + "    }\n" + t[b:]


def cavealias(t):
    return (
        t.replace("var tilesA: Array<h2d.Tile> =", "var rpTiles: Array<h2d.Tile> =")
        .replace("tilesA.push(", "rpTiles.push(")
        .replace(
            "    var p1: ParallaxBatch",
            "    var tilesA: Array<h2d.Tile> = rpTiles;\n    var p1: ParallaxBatch",
        )
    )


def caveopt(t):
    return re.sub(r"(getTileRandom\(rpGroup\d+, )null, null, ", r"\1", t)


def caveowner(t):
    t = t.replace("    var atlas:", "    var rpOwner = this;\n    var atlas:", 1)
    return re.sub(r"^( +)(l\d*\.vfill\(.+?)this.rng", r"\1\2rpOwner.rng", t, flags=re.MULTILINE).replace(
        "l = p1.createLayer(0, 0.4", "var l = p1.createLayer(0, 0.4"
    )


def cavesky(t):
    return t.replace("rpGroup1, this.rng", "rpGroup1, (this : Cavern).rng").replace(
        "rpGroup4, this.rng", "rpGroup4, rpOwner.rng"
    )


def cavetower(t):
    return re.sub(r"(\.alloc\(atlas\.getTileRandom\(.+?)this\.rng", r"\1rpOwner.rng", t)


def ceilframes(t):
    t = (
        t.replace("            var rpParent: h2d.Object<Dynamic> = null;\n", "")
        .replace("            var rpSmooth: Null<Bool> = null;\n", "")
        .replace(
            "            var rpFrame =",
            "            var rpParent: h2d.Object<Dynamic> = null;\n            var rpFrame =",
        )
        .replace(
            "            if (var59 == null)",
            "            var rpSmooth: Null<Bool> = null;\n            if (var59 == null)",
        )
    )
    return re.sub(
        r"            var var38 = (.*);\n            var38 = var58\(var38\);\n            var var59: Null<Int> = var38;",
        r"            var var59: Null<Int> = var58(\1);",
        t,
    )


def ceiling(t):
    t = dhloop(t).replace(
        "            var38 = (assetsGameElements", "            var var38 = (assetsGameElements"
    )
    t = (
        t.replace(
            "            if (0 < 0 || !assetsGameElements",
            "            var rpSmooth: Null<Bool> = null;\n            var rpRandom: Int->Int = null;\n            var rpFrame = 0;\n            if (rpFrame < 0 || !assetsGameElements",
        )
        .replace("frames.length <= 0", "frames.length <= rpFrame")
        .replace("(null == null ? Std.random : null)", "(rpRandom == null ? Std.random : rpRandom)")
    )
    t = t.replace(
        "            if (null != null) {\n                null.addChild(e);",
        "            var rpParent: h2d.Object<Dynamic> = null;\n            if (rpParent != null) {\n                rpParent.addChild(e);",
    ).replace(
        "            if (null != null) {\n                e.smooth = null;",
        "            if (rpSmooth != null) {\n                e.smooth = rpSmooth;",
    )
    return re.sub(
        r"if \(this._level != null\) \{\s+var (map[23]): LevelMap;\s+\1 = this._level.map;\s+}",
        r"var \1: LevelMap = this._level == null ? null : this._level.map;",
        t,
    )


def ceiloop(t):
    return t.replace("    var i: Int = 0;\n    while (i < 5) {\n        i++;", "    for (i in 0...5) {")


def cellbounds(s):
    expr = r"[\w.]+(?: [+-] \d+)?"
    p = rf"(?<![\w.])({expr}) < 0 \|\| \1 >= ([\w.]+)\.wid \|\| ({expr}) < 0 \|\| \3 >= \2\.hei \|\| \2\.collisions\[(.+?)\] & (\d+) (== 1|!= 0)"

    def f(m):
        x, o, y, probe, mask, op = m.groups()
        if probe.replace("(", "").replace(")", "") != x + " + " + y + " * " + o + ".wid":
            return m[0]
        if op == "== 1":
            return o + ".hasCollEq(" + x + ", " + y + ", " + mask + ", 1)"
        return (
            o + ".hasColl(" + x + ", " + y + ")"
            if mask == "1"
            else o + ".hasCollMask(" + x + ", " + y + ", " + mask + ")"
        )

    return re.sub(p, f, s)


def cellshift(s):
    return re.sub(
        r"^( +)var (\w+): Null<Int> = (\w+);\n\1(\w+).minWidth = \2;\n\1(\w+).maxWidthWanted = cast\(\2, Int\);",
        r"\1\4.minWidth = \3;\n\1\5.maxWidthWanted = \3;",
        s,
        flags=re.MULTILINE,
    )


def cloud(t):
    a = t.index("        var34 = i;")
    b = t.index("    }\n    var p2:", a)
    t = (
        t[:a]
        + """        var rpScroll = -0.19999999999999996 * (i / (nlayers - 1)) + 0.6;
        scrollY = -0.1499999999999999 * (i / (nlayers - 1)) + 0.95;
        l = p1.createLayer(i, rpScroll, scrollY);
        var levelSlib = this.level.slib;
        var var112: Array<h2d.Tile> = [];
        for (var50 in (levelSlib.groups.get("bg/cloudBg") : LibGroup).anim) {
            var rpThis = this;
            var112.push(rpThis.level.slib.getTile("bg/cloudBg", var50, 0.0, 1.0, null));
        }
        l.hfill(var112, this.horizonY - var15 * (i + 1), null, null, null, this.rng.random, onSkyCloudAdd);
"""
        + t[b:]
    )
    return t


def cloudloop(t):
    p = r"^( +)var (\w+): Int = 0;\n\1var (\w+): Array<Int> = (.*?\.anim);\n\1while \(\2 < \3\.length\) \{\n\1    var \w+: Int = \3.length;\n\1    var (\w+): Int = .+;\n\1    \2\+\+;"
    return re.sub(p, r"\1for (\5 in \4) {", t, flags=re.MULTILINE)


def clouds(t):
    return re.sub(
        r"^( +)(\w+\.push\()this\.level\.slib.getTile\(",
        r"\1var rpThis = this;\n\1\2rpThis.level.slib.getTile(",
        t,
        flags=re.MULTILINE,
    )


def compact(s):
    return (
        ""
        if not s
        else re.sub(r"^( +)var (\w+): ([\w.<>]+);\n\1\2 = ", r"\1var \2: \3 = ", s, flags=re.MULTILINE)
    )


def conv(s, number):
    return tv.restore_conversion(s, number)


def corner(t):
    for a, b, v, c in [
        ("if (var62 >= 0 && var62 < map3.wid && cy + 1", "} else {", "rpB", "cy + 1"),
        ("if (cx - 1 >= 0 && cx - 1 < map7", "} else {", "rpL", "cx - 1"),
    ]:
        j = t.index(a)
        z = t.index(b, j)
        t = t[:j] + f"var {v} = {c};\n" + (" " * (16 if c == "cy + 1" else 8)) + t[j:z].replace(c, v) + t[z:]
    return t.replace("cx + 1 >= 0 && cx + 1 < map4", "var110 >= 0 && var110 < map4")


def cornersprite(t):
    a = t.index("    var __dcNp:")
    b = t.index("    var var81:", a)
    extra = t[a:b]
    t = t[:a] + t[b:]
    t = t.replace(
        "    if (t == null || 0 < 0",
        "    var rpRnd: Int->Int = null;\n    var rpFrame = 0;\n    if (t == null || rpFrame < 0",
    ).replace(".frames.length <= 0", ".frames.length <= rpFrame")
    t = t.replace("(null == null ? Std.random : null)", "(rpRnd == null ? Std.random : rpRnd)")
    t = t.replace("    var var36: Null<Float>", extra + "    var var36: Null<Float>")
    return t


def cscope(t):
    return brace(t, "    var nlayers: Int", "    var p2: ParallaxGroup")


def dashcool(t):
    return t.replace("    var var16: Float;\n", "").replace(
        "            var16 = Math.ffloor(5.0 * o.cd.baseFps * 1000.0);\n            var16 /= 1000.0;",
        "            var rpTime = 5.0 * o.cd.baseFps;\n            var var16 = Math.ffloor(rpTime * 1000.0) / 1000.0;",
    )


def dashflow(t):
    t = t.replace(
        "                            var406 = false;\n                            canGoThrough = false;",
        "                            var406 = false;\n                            canGoThrough = var406;",
    )
    return t


def dashlocal(t):
    return re.sub(r"^( +)(var12 = (?:\(this.dir|o.cx;|-197))", r"\1var \2", t, flags=re.MULTILINE)


def dashspot(t):
    return (
        t.replace(
            "    var var308: Int = Std.int(this.range + 1.0);\n    for (i1 in 1...var308)",
            "    for (i1 in 1...Std.int(this.range + 1.0))",
        )
        .replace("            var spotK: Int = 3;\n", "")
        .replace("        var var321: Int;", "        var spotK: Int = 3;\n        var var321: Int;")
    )


def dbridge(t, elem=None):
    if not elem:
        match = re.search(r"var item\d+: ([\w.]+);", t)
        if match is None:
            raise ValueError("Missing decision element type")
        elem = match[1]
    return (
        re.sub(
            r"(new tool\.DecisionHelper)\(\(cast (.*) : Array<Dynamic>\)\);",
            lambda m: m[1] + "<" + elem + ">((cast " + m[2] + " : Array<" + elem + ">));",
            t,
        )
        .replace("tool.DecisionHelper<Dynamic>", "tool.DecisionHelper<" + elem + ">")
        .replace("DecisionElement<Dynamic>", "DecisionElement<" + elem + ">")
    )


def dhloop(t):
    return re.sub(
        r"^( +)var (\w+): Int = (\w+).elementsCount;\n\1for \((\w+) in 0\.\.\.\2\)",
        r"\1for (\4 in 0...\3.elementsCount)",
        t,
        flags=re.MULTILINE,
    )


def dodgeinput(t):
    return t.replace("    var var24: Float;", "").replace(
        "            if (heroController.isInputLocked()",
        "            var var24: Float;\n            if (heroController.isInputLocked()",
    )


def dropvars(s):
    return re.sub(r"^( +)var (\w+): ([\w.<>]+) = cast null;", r"\1var \2: \3;", s, flags=re.MULTILINE)


def dry39(s):
    return s.replace("        var var39: Float = 0.0;\n", "").replace(
        "            if (heroController3.isInputLocked()",
        "            var var39: Float;\n            if (heroController3.isInputLocked()",
    )


def effectlist(t):
    return re.sub(
        r"for \(aff in \(cast effectList : Array<.*?>\)\)",
        "for (aff in effectList)",
        t.replace(
            "var paramEffects: Array<Dynamic>;\n            paramEffects = mob.getAllAffects();",
            "var paramEffects = mob.getAllAffects();",
        ),
    )


def effectslog(t):
    log = 'tool.log.LogUtils.logError("Unauthorized higherDamageType " + (higherDamageType == null ? null : Std.string(higherDamageType)), {fileName: "src/pow/DiverseDeck.hx", lineNumber: 247, className: "pow.DiverseDeckCatalyst", methodName: "doActive"});'
    a = t.index("var var209: String =")
    b = t.index("tool.log.LogUtils.logError(var210, var46);", a) + len(
        "tool.log.LogUtils.logError(var210, var46);"
    )
    t = t[:a] + log + t[b:]
    a = t.index("if (higherDamageType == null)", t.index("atk.dmgType = DamageType.Electricity;"))
    b = t.index("tool.log.LogUtils.logError(var217, var218);", a) + len(
        "tool.log.LogUtils.logError(var217, var218);"
    )
    return t[:a] + log + t[b:]


def effectsloop(t):
    a = t.index("                        if (effectList[0].a != 89)")
    b = t.index("                        for (aff in effectList)", a)
    c = t.index("\n                        }", b) + len("\n                        }")
    return (
        t[:a]
        + "                        if ("
        + " || ".join("effectList[0].a == " + str(k) for k in (89, 90, 88, 91))
        + ") {\n"
        + textwrap.indent(t[b:c], "    ")
        + "\n                        }"
        + t[c:]
    )


def elitecd(t):
    a = t.index("        var16 = Math.ffloor")
    b = t.index("        var14 = false;", a)
    return t[:a] + "        cd2._setCd(var66, var67, false, null);\n" + t[b:]


def eliteclr(t):
    t = t.replace("    var var37: Float;\n", "").replace("    var var16: Float;\n", "")
    t = re.sub(
        r"^( +)(var16|var37) = \(cast\(16777215", r"\1var \2: Float = (cast(16777215", t, flags=re.MULTILINE
    )
    t = t.replace(
        "        var37 = ((cast(c, UInt) >>> 16) - var16) * rcRatio462;\n        var var126: Float = var16 + var37;\n        var37 = (var16 + var37 > 0.0 ?",
        "        var var126: Float = var16 + ((cast(c, UInt) >>> 16) - var16) * rcRatio462;\n        var rpR = (var126 > 0.0 ?",
    ).replace("p.r = Std.int(var37)", "p.r = Std.int(rpR)")
    return t


def elitecolors(t):
    return brace(t, "        var rcRatio462:", "        p.onUpdate = this._eliteGradient")


def elitefade(t):
    return re.sub(
        r"        var var116: Float = (.*);\n        p.setFadeS\(var116,", r"        p.setFadeS(\1,", t
    )


def elitepivot(t):
    return brace(t, "        var pT: h2d.Tile", "        p.animXr = 0.5")


def elitergb(t):
    return re.sub(r"        var rpR = (.*);\n        p.r = Std.int\(rpR\)", r"        p.r = Std.int(\1)", t)


def elitergb2(t):
    return brace(t, "        var rcRatio463:", "        p.dx = Math.random() * 2.0")


def elitescales(t):
    return re.sub(
        r"        var pScale([XY]): Float = p.scale\1;\n        p.scale\1 = pScale\1 \* ",
        r"        p.scale\1 *= ",
        t,
    )


def elitevalues(t):
    t = re.sub(
        r"^( +)var var319: Float = (.*);\n\1p.setFadeS\(var319,", r"\1p.setFadeS(\2,", t, flags=re.MULTILINE
    )
    t = re.sub(
        r"^( +)(?:var var699: Float|var37) = (Math.random\(\) .*);\n\1p.frictX = p.frictY = 0.85 \+ (?:var699|var37);",
        r"\1p.frictX = p.frictY = 0.85 + \2;",
        t,
        flags=re.MULTILINE,
    )
    return re.sub(
        r"^( +)var37 = (.*);\n\1var37 \*= (.*);\n\1p.scale([XY]) = pScale\4 \* var37;",
        r"\1p.scale\4 = pScale\4 * ((\2) * (\3));",
        t,
        flags=re.MULTILINE,
    )


def endqueen(t):
    t = t.replace(
        "var var143: Float = this.cx",
        "var rpHalf = 0.020833333333333332;\n            var var143: Float = this.cx",
    ).replace(" - 0.020833333333333332 * ", " - rpHalf * ")
    a = t.index("        var var168: Int")
    b = t.index("        gameHero3.bump(", a)
    expr = (
        t[a:]
        .split(";")[0]
        .split(" = ")[-1]
        .replace(
            "(gameHero.cx + gameHero.xr) * 24.0 < (this.cx + this.xr) * 24.0",
            "(this.cx + this.xr) * 24.0 > (gameHero.cx + gameHero.xr) * 24.0",
        )
    )
    t = t[:a] + t[b:].replace(
        "var168 * (1.0 + var185)", expr + " * (1.0 + Math.random() * 0.19999999999999996)"
    )
    t = re.sub(
        r'                        if \(var225\.id != "BossRune1".*?\n[\s\S]+?                        } else \{',
        "                        if ("
        + " || ".join('var225.id == "BossRune' + str(k) + '"' for k in range(1, 6))
        + ") {",
        t,
    )
    return t


def estats(t):
    for v, n in [("var83", "2"), ("var146", "3")]:
        k = "properties" + ("2" if n == "3" else "")
        t = t.replace(
            "    " + k + ".minWidth = " + v + ";\n    makeText" + n + ".maxWidthWanted = " + v + ";",
            f"    var rpWidth{n}: Null<Int> = {v};\n    {k}.minWidth = rpWidth{n};\n    var rpSize{n}: Float = cast(rpWidth{n}, Int);\n    makeText{n}.maxWidthWanted = rpSize{n};",
        )
    t = t.replace("    var var13: Dynamic = var103;\n", "").replace("Std.string(var13)", "Std.string(var103)")
    for j, name in [(17, "var hSprite: HSprite = new HSprite("), (18, "var fContent2: h2d.Flow =")]:
        sp = " " * (24 if j == 17 else 20)
        sym = sp + "var zzSmooth" + str(j) + ": Null<Bool> = null;\n"
        t = t.replace(sym, "").replace(sp + name, sym + sp + name)
    t = (
        t.replace("                        var zzParent2: h2d.Object<Dynamic> = null;\n", "")
        .replace(
            "                        var hSprite: HSprite =",
            "                        var zzParent2: h2d.Object<Dynamic> = null;\n                        var hSprite: HSprite =",
        )
        .replace('monsters.atlas"), msId);', 'monsters.atlas"), msId, 0);')
    )
    return t


def expanding(t, o, b, module):
    a = grow(binds(t), module).replace(
        "function(__lam0: (Void -> Void)): Void { __anon_", "function(__lam0: Void -> Void): Void { __anon_"
    )
    mod = re.sub(r"(?<=[;{]) ((?:@:optional )?var )count: ", r" \1rpNestedField: ", module)
    return hb.recover(a, o, b, mod).replace("var rpNestedField:", "var count:")


def face159(t):
    return t.replace(
        "({ var rpX = (this.cx + this.xr) * 24.0; (gameHero.cx + gameHero.xr) * 24.0 < rpX ? -1 : 1; })",
        "((this.cx + this.xr) * 24.0 > (gameHero.cx + gameHero.xr) * 24.0 ? -1 : 1)",
    )


def farmfx(s):
    for item, fx, x in [
        ("atkShovel", "Shovel", "(this.cx + this.xr) * 24.0"),
        ("atkPitchFork", "Fork", "(this.cx + this.xr) * 24.0 + 12.0 * this.dir"),
    ]:
        a = s.index("        var fx2:", s.index(item + ".playReleaseSfx("))
        b = s.index("        this._level.fx.attachToEntity", a)
        s = (
            s[:a]
            + f'        var p: HParticle = this._level.fx.playEnmAnim("fxGardenerAtk{fx}", {x}, (this.cy + this.yr) * 24.0, this.dir, 1.0, this.currentSpeed * {item}.getCastSpeed(), true, 0.7);\n'
            + s[b:]
        )
    return s


def fixgrid(s):
    return uppercell(cellbounds(s))


def flagreuse(t):
    return t.replace("        var var49: Bool;\n", "").replace("var49 ", "var327 ")


def flagset(s):
    fresh = crd._names(s)
    for m in reversed(
        list(
            re.finditer(
                r"^( +)(?:var )?(\w+)(?:: Null<Int>)? = \d+;\n\1(?:var )?(\w+)(?:: \{ var gameplayFlags: Int;.*\})? = .*\.flagsProps;",
                s,
                re.MULTILINE,
            )
        )
    ):
        pad, v, q = m.groups()
        a = m.start()
        b = s.find("\n" + pad + "}\n", m.end())
        if b < 0:
            continue
        b += len(pad) + 2
        blob = s[m.end() : b]
        pre = post = ""
        keys = ("gen", "loot", "gameplay", "meta", "visual")
        for k in keys:
            tag = q + "." + k + "Flags & 1 << cast("
            if tag + v + ", Int)" in blob:
                continue
            if tag + "null, Int)" not in blob:
                break
            nv = fresh("rp" + k.title())
            if k == "visual":
                blob = re.sub(
                    r"^( +)(\w+) = null == null \|\| (.*);",
                    rf"\1if ({nv} != null) {{\n\1    \2 = \3;\n\1}} else {{\n\1    \2 = true;\n\1}}",
                    blob,
                    flags=re.MULTILINE,
                )
            else:
                blob = blob.replace("if (null != null)", f"if ({nv} != null)", 1)
            blob = blob.replace(tag + "null, Int)", tag + nv + ", Int)")
            decl = pad + "var " + nv + ": Null<Int> = null;\n"
            if blob.find(tag) < blob.find("cast(" + v + ", Int)"):
                pre += decl
            else:
                post += decl
        else:
            ins = s.index("\n", a) + 1
            s = s[:a] + pre + s[a:ins] + post + s[ins : m.end()] + blob + s[b:]
    return s


def foodmerge(t):
    """Merge only generated branches that still contain identical fallback code."""
    a = t.index("        if (pr.Game.ME != null")
    b = t.index("                var var24:", a)
    c = t.index("            } else {\n                var91", b)
    d = t.index("        } else {\n            var91", c)
    e = t.index("\n        }\n    }\n    return i;", d)
    inner = textwrap.dedent(t[c:d].split("\n", 1)[1].rsplit("\n            }", 1)[0])
    outer = textwrap.dedent(t[d:e].split("\n", 1)[1])
    if not inner or inner != outer:
        return t
    return (
        t[:a]
        + """        if (pr.Game.ME != null && pr.Game.ME.data.cgData != null &&
            (pr.Game.ME != null && pr.Game.ME.data.cgData != null ? pr.Game.ME.data.cgData : null).prctOfInfectedFood >= 0.0) {
"""
        + textwrap.indent(textwrap.dedent(t[b:c]), "            ")
        + t[d:]
    )


def fxitem(t):
    t = t.replace("        var var30: String;\n", "")
    return re.sub(
        r"^( +)switch \(kind([23])\) \{", r"\1var var30: String;\n\1switch (kind\2) {", t, flags=re.MULTILINE
    )


def gamerecv(t):
    return t.replace(
        "var var452: Float = (hero4.spr != null ? hero4.spr.x : (hero4.cx + hero4.xr) * 24.0);\n        listenerPosition.x = var452 / 24.0;",
        "listenerPosition.x = (hero4.spr != null ? hero4.spr.x : (hero4.cx + hero4.xr) * 24.0) / 24.0;",
    )


def gameset(t):
    return (
        t.replace("    i = 0;", "    var i = 0;")
        .replace(
            "    var var376: Float = (var374 < var367 ? var367 : var374);\n            var var386: Float;\n            var386 = 1.3 * var376",
            "    var var386: Float = 1.3 * (var374 < var367 ? var367 : var374)",
        )
        .replace(
            "        var var496: Int = this._pauseAfterFrames - 1;\n        this._pauseAfterFrames = var496;\n        if (var496 == 0)",
            "        if (--this._pauseAfterFrames == 0)",
        )
    )


def grassdirect(t):
    return re.sub(
        r"^        var rawTile4: h2d.Tile;[\s\S]*?eE4.y = rawTileHeight14 \+ e.oy;",
        """        bg14.rawTile.dx = var1345.x;
        bg14.rawTile.dy = var1345.y;
        e.e.y = bg14.rawTile.height + e.oy;""",
        t,
        flags=re.MULTILINE,
    )


def grow(t, module):
    decls = {m[1]: m for m in hb._DECL.finditer(module)}
    pat = r"\((?P<arg>__lam0: \(Void -> Void\))\) -> (?P<name>__anon_\d+)\("

    def f(m):
        d = decls.get(m[2])
        if not d:
            return m[0]
        return "function(" + m[1] + "): " + d[3] + " { " + m[2] + "("

    for m in reversed(list(re.finditer(pat, t))):
        _, end = hb._list(t, m.end())
        if end and t[end + 1 : end + 2] == ";":
            t = t[: m.start()] + f(m) + t[m.end() : end + 1] + "; }" + t[end + 1 :]
    return t


def guide(s):
    for o, n in [("hero5", "-1"), ("hero6", "1")]:
        pad = " " * (8 if o == "hero5" else 12)
        s = (
            s.replace(
                "if (" + o + ".onDirChange != null && " + o + ".dir != " + n + ") {",
                f"var rpDir{o} = {n};\n"
                + pad
                + "if ("
                + o
                + ".onDirChange != null && "
                + o
                + ".dir != rpDir"
                + o
                + ") {",
            )
            .replace(o + ".onDirChange(" + n + ");", o + ".onDirChange(rpDir" + o + ");")
            .replace(o + ".dir = " + n + ";", o + ".dir = rpDir" + o + ";")
        )
    return s


def halfdist(t):
    def f(m):
        return (
            m[1] + "var rpHalf = 0.020833333333333332;\n" + m[0].replace("0.020833333333333332 *", "rpHalf *")
        )

    return re.sub(
        r"^( +)(?:var \w+: Float;\n\1)?(?:var )?\w+(?:: Float)? = [^\n]+\.cx \+ \w+\.xr - \(.+;\n(?:\1var \w+: Float;\n)?\1[^\n]*0\.020833333333333332 \*[^\n]+0\.020833333333333332 \*[^\n]+;",
        f,
        t,
        flags=re.MULTILINE,
    )


def headdelay(t):
    for name in ("part", "baseSpr", "offsetX", "offsetY", "scale", "colorDark", "colorLight", "var36"):
        m = re.search(r"^    var " + name + r": (.*);$", t, re.MULTILINE)
        if not m:
            continue
        t = t.replace(m[0] + "\n", "")
        a = t.index("    var rpProperties")
        t = t[:a] + t[a:].replace(name + " = ", "var " + name + ": " + m[1] + " = ", 1)
    return t


def headprops(t):
    t = (
        t.replace("    var spr: HSprite = cast null;", "    var spr: HSprite;")
        .replace("    var anims: Array<Dynamic>;\n", "")
        .replace("        anims = props.anims;", "        var anims = props.anims;")
    )
    t = t.replace(
        "    for (props in var19.properties) {",
        "    var rpProperties = var19.properties;\n    var rpIndex = 0;\n    while (rpIndex < rpProperties.length) {\n        var props = rpProperties[rpIndex++];",
    )
    for k in (2, 3, 4):
        t = t.replace(
            f"                parent{k} = this.parent;",
            f"                var rpSmooth{k}: Null<Bool> = null;\n                parent{k} = this.parent;",
        )
        t = t.replace("if (null != null) {", f"if (rpSmooth{k} != null) {{", 1).replace(
            ".smooth = null;", f".smooth = rpSmooth{k};", 1
        )
    return t


def herolifetime(t):
    return brace(t, "            var bSpr:", "            var var225:")


def heromass(t):
    t = t.replace("    var var35: Float;\n", "")
    a = t.index("            var var144: Float;")
    b = t.index("            if (var148 == null)", a)
    h = t[a:b].replace("            var var148: Null<Float>;\n", "")
    t = (
        t[:a]
        + "            var var148: Null<Float>;\n            {\n"
        + textwrap.indent(h, "    ")
        + "            }\n"
        + t[b:]
    )
    return t


def heromirror(t):
    return t.replace("cast(null, Bool)", "cast((null : Null<Bool>), Bool)")


def heroorn(s):
    return re.sub(
        r"    if \(hero7.collisionMode != CollisionMode.Ladder && hero7.collisionMode != CollisionMode.WallGrab\) \{\n        var640 = false;\n    } else \{\n([\s\S]*?)    }\n    if \(var640\)",
        r"    if (hero7.collisionMode == CollisionMode.Ladder || hero7.collisionMode == CollisionMode.WallGrab) {\n\1    } else {\n        var640 = false;\n    }\n    if (var640)",
        s,
    )


def heroranges(t):
    t = t.replace("var n = cast(inf.props.count, Int);", "var n: Null<Int> = inf.props.count;").replace(
        "var249 = 0.4 * j / n;", "var249 = 0.4 * j / cast(n, Int);"
    )
    t = t.replace(
        'bSpr.set(null, "magicArrow", 0);',
        'var rpPage: SpriteLib = null;\n            var rpFrame = 0;\n            bSpr.set(rpPage, "magicArrow", rpFrame);',
    )
    t = re.sub(r'var44 = (\(propsPower\d* == .*);\n +(\w+ = cast\(Std.parseInt\("0x" \+ )var44', r"\2\1", t)
    return t.replace("    var dmg: Float;\n", "").replace(
        "            dmg = Const.scaleHeroValueToTier(", "            var dmg = Const.scaleHeroValueToTier("
    )


def herosalvo(t):
    a = t.index("            if (null != null) {", t.index("            bSpr = b.spr;"))
    b = t.index("            var var225:", a)
    t = t[:a] + '            bSpr.set(null, "magicArrow", 0);\n' + t[b:]
    t = t.replace(
        "        var n: Null<Int> = inf.props.count;", "        var n = cast(inf.props.count, Int);"
    ).replace("cast(n, Int)", "n")
    t = re.sub(
        r"^ +var random[23]: Float;\n +random[23] = Math.random\(\);\n +var35 = 0.30000000000000004;\n",
        "",
        t,
        flags=re.MULTILINE,
    )
    t = t.replace("random2 * 0.30000000000000004", "Math.random() * 0.30000000000000004").replace(
        "random3 * 0.30000000000000004", "Math.random() * 0.30000000000000004"
    )
    a = t.index("            if (cast(null, Bool)) {", t.index("            var226 = h;"))
    b = t.index("            b.tail =", a)
    t = (
        t[:a]
        + """            var rpOff = cast(null, Bool) ? Math.random() * 0.5 * (Std.random(2) * 2 - 1) : Math.random() * 0.5;
            b.offsetOrigin(var225, var226 * rpOff * (j % 2 == 0 ? -1 : 1));
"""
        + t[b:]
    )
    a = t.index("            var random4: Float;")
    b = t.index("            b.bulletDelayF", a)
    return (
        t[:a] + "            var var259 = var249 + Math.random() * 0.02 * (Std.random(2) * 2 - 1);\n" + t[b:]
    )


def horizontal(t):
    fresh = crd._names(t)

    def repl(m):
        pad, v, o, n, p, sticks, dz, scale = m.groups()
        total = fresh("rpSum")
        j = fresh("rpStick")
        return textwrap.indent(
            f"""var {v}: Float;
if ({o}.isInputLocked()) {{
    {v} = 0.0;
}} else if ({o}.parent.isHeld({n})) {{
    {v} = -1.0 * {scale};
}} else if ({o}.parent.isHeld({p})) {{
    {v} = 1.0 * {scale};
}} else if ({o}.parent.gc == null) {{
    {v} = 0.0;
}} else {{
    var {total}: Float = 0.0;
    for ({j} in {sticks}) {{
        {total} += {o}.parent.gc.stickValue({j}, {dz});
    }}
    {v} = {total} * {scale};
}}""",
            pad,
        )

    return re.sub(
        r"^(\s*)var (\w+): Float = (\w+)\.axisValue\((\w+), (\w+), (\w+), (\w+), (\w+)\);",
        repl,
        t,
        flags=re.MULTILINE,
    )


def iceglow(t):
    return brace(t, "    var glowColor2: Int", "    var bSpr: HSprite")


def icy(t):
    t = (
        t.replace("var133 < var128.widPx /", "var133 < widPx2 /")
        .replace("b.shootFromWeapon(mainWeapon, cast 0);", "b.shootFromWeapon(mainWeapon, (0:Float));")
        .replace("startX - curPx < 0.0", "var258 < 0.0")
    )
    a = t.index("    var lib2: SpriteLib = bSpr.lib;")
    b = t.index("    var mainWeapon:", a)
    h = (
        t[a : t.index("    if (null != null)", a)]
        .replace("    if (0 < 0", "    var rpFrame = 0;\n    if (rpFrame < 0")
        .replace("frames.length <= 0", "frames.length <= rpFrame")
        .replace(
            "(Std.random == null ? Std.random : Std.random)", "(rpRandom == null ? Std.random : rpRandom)"
        )
    )
    return (
        t[:a]
        + "    var rpGroup: SpriteLib = null;\n    var rpRandom = Std.random;\n"
        + h
        + '    bSpr.set(rpGroup, "iceArrow", var181);\n'
        + t[b:]
    )


def indent_guards(t):
    """Realign the flattened guard blocks including any nested callback."""
    depth = 0
    lines = []
    for raw in t.splitlines():
        code = raw.strip()
        closed = int(code.startswith("}"))
        lines.append("    " * (depth - closed) + code if code else "")
        depth += int(code.endswith("{")) - closed
        if depth < 0:
            return t
    return "\n".join(lines) if depth == 0 else t


def inlinevertex(t):
    p = r"^( +)var (\w+): Int = (.+);\n\1(bgColor\w+\.addVertex\([^\n]*\b)\2\b"
    return re.sub(p, r"\1\4\3", t, flags=re.MULTILINE)


def inlinewall(s):
    return s.replace("var var11: Int = var28(", "var var29: Null<Int> = var28(").replace(
        "        var var29: Null<Int> = var11;\n", ""
    )


def itemcase(t, n="var13"):
    t = t.replace("    var " + n + ": String;\n", "")
    return re.sub(
        r"^( +)switch \(kind(\d+)\) \{",
        r"\1var " + n + r": String;\n\1switch (kind\2) {",
        t,
        flags=re.MULTILINE,
    )


def jumpcd(t):
    return re.sub(
        r"this.hero.cd._setS\((\d+), ([\d.]+), false\)",
        r"this.hero.cd._setF(\1, \2 * this.hero.cd.baseFps, false)",
        t,
    )


def jumpfields(s):
    for a, b in [
        ("var var125:", "    if (this.hero.affects[62]"),
        ("var var147:", "    for (e in"),
        ("var hero6: en.Hero", "if (hero6.onDirChange"),
    ]:
        i = s.index(a)
        j = s.index(b, i)
        s = s[:i] + s[i:j].replace("this.hero", "(this : JumpBeheaded).hero") + s[j:]
    return s


def keystrings(s):
    pat = r'^( +)([^\n]*\.get\()("[^"\n]+")(\)[^\n]+)((?:\n\1[^\n]+){1,5}?\n\1    throw "Castle - GUI[^"]+" \+ )\3;'

    def key(m):
        pad, start, key, tail, check = m.groups()
        var = "ctlKey" + str(m.start())
        return f"{pad}var {var} = {key};\n" + pad + start + var + tail + check + var + ";"

    return re.sub(pat, key, s, flags=re.MULTILINE)


def ladderdown(s):
    return s.replace("this.cx + y * var126.wid", "this.cx + Std.int(y) * var126.wid")


def ladderinit(t):
    return (
        t.replace("outer: 7972425,", "outer: (7972425 : Null<Int>),")
        .replace("var y: Int;\n", "")
        .replace("        y = this.cy;", "        var y = this.cy;")
    )


def ladderkey(t):
    for sp, k, var, ix, level in [
        ("spotK", "1", "var29", "var70", "var21"),
        ("spotK2", "1", "var81", "var26", "var27"),
        ("spotK3", "2", "var136", "var132", "var126"),
    ]:
        a = t.index("            var " + level + ": LevelMap")
        a = t.index("\n", a) + 1
        b = t.index("                if (" + var + " != null", a)
        test = "var28" if var == "var29" else "isLast" if var == "var81" else "var134"
        pos = "(y - 1)" if var == "var81" else "Std.int(y)" if var == "var29" else "y"
        t = (
            t[:a]
            + f"""            var {sp} = {k};
            var rp{ix} = this.cx + {pos} * {level}.wid;
            var {test}: Bool;
            if (rp{ix} >= {level}.fastSpots.length) {{
                {test} = false;
            }} else {{
                var {var}: SpotFlags = {level}.fastSpots[rp{ix}];
"""
            + t[b:]
        )
    return t


def ladderrnd(t):
    for c, n, v, f in [("2", "41", "var92", "var96"), ("", "159", "var155", "var163")]:
        tag = "            var rpParent" + c + ":"
        if tag not in t:
            continue
        t = t.replace(tag, f"            var rpRng{c}: Int -> Int = null;\n" + tag).replace(
            "(null == null ? Std.random : null)", f"(rpRng{c} == null ? Std.random : rpRng{c})", 1
        )
        p = rf"^( +)(\w+) = (\w+\.frames\.length);\n\1\2 = var{n}\(\3\);\n\1var (\w+): Null<Int>;\n\1\4 = \2;"
        t = re.sub(p, rf"\1var \4: Null<Int> = var{n}(\3);", t, flags=re.MULTILINE)
    return t


def legendaries(t):
    t = "".join(t.splitlines(True)[:1]) + "    var rpSelf = this;\n" + "".join(t.splitlines(True)[1:])
    t = (
        t.replace("this.occupiedRooms", "rpSelf.occupiedRooms")
        .replace("rseed3 = this.rseed;", "rseed3 = rpSelf.rseed;")
        .replace("rseed4 = this.rseed;", "rseed4 = rpSelf.rseed;")
    )
    t = dhloop(compact(t))
    a = t.index("                var dh1:")
    b = t.index("                room.loots.push", a)
    u = dbridge(t[:a], "Room") + dbridge(t[a:b], "{ var pf: Platform; var x: Int; }") + dbridge(t[b:], "Room")
    u = u.replace("                    var spotK16: Int = 25;\n", "")
    u = re.sub(r"^( +)var var244: Int", r"\1var spotK16: Int = 25;\n\1var var244: Int", u, flags=re.MULTILINE)
    return u


def legendreads(t):
    t = t.replace(
        "                dh.all[var138].item;", "                var rpRoom = dh.all[var138].item;"
    ).replace(
        "                        dh1.all[var327].item;",
        "                        var rpPoint = dh1.all[var327].item;",
    )
    t = t.replace("    var item: tool.InventItem;\n", "").replace(
        "item = this.createLegendaryItem(", "var item = this.createLegendaryItem("
    )
    t = t.replace("x = new IntIterator(", "var x = new IntIterator(").replace(
        "var x: { function hasNext(): Bool; function next(): Int; };", ""
    )
    t = (
        t.replace(
            "if (var213 <= 1 || pf.occupations",
            "if (var213 <= 1) continue;\n                    if (pf.occupations",
        )
        .replace("bonus = var406 * 0.02;", "var bonus = var406 * 0.02;")
        .replace("chance = 0.01 + bonus;", "var chance = 0.01 + bonus;")
    )
    return t.replace("this.lFlags & 1 << 4", "this.lFlags & (cast(1,Int) << 4)")


def lightarrays(t):
    return re.sub(
        r"^    var (\w+): hl.NativeArray<.+?\n    \1\[0\] = cast (.*);\n    \1\[1\] = cast (.*);\n    (var \w+: Array<.*>) = cast hl.types.ArrayObj.alloc\(\1\);",
        r"    \4 = [\2, \3];",
        t,
        flags=re.MULTILINE,
    )


def lightbounds(t):
    t = re.sub(
        r"^( +)var (t1\w+): Int = (t1\.\w+);\n(.+?)\3", r"\1var \2: Int = \3;\n\4\2", t, flags=re.MULTILINE
    )
    t = t.replace(
        "            t1 = this.level.slib.getTileRandom", "            var t1 = this.level.slib.getTileRandom"
    )
    t = re.sub(
        "    var var494: Int = r.x \\+ r.wid;\\n        for \\(x in r.x...var494\\)",
        "    for (x in r.x...r.x + r.wid)",
        t,
    )
    return t


def lightct(t):
    a = t.index("            if (ct.tileName != null")
    b = t.index("\n        }", a)
    h, j = t[a:b].split("\n", 1)
    h = (
        h.replace("ct.tileName", "rpName")
        .replace("0 >= 0", "rpFrame >= 0")
        .replace("frames.length > 0", "rpFrame < (levelSlib.groups.get(rpName) : LibGroup).frames.length")
        .replace("(levelSlib.groups.get(rpName) : LibGroup).rpFrame", "rpFrame")
    )
    return (
        t[:a]
        + "            var rpName = ct.tileName;\n            var rpFrame = 0;\n"
        + h.replace("if (", "if (!(").replace(") {", ")) continue;")
        + "\n"
        + textwrap.indent(textwrap.dedent(j.rsplit("\n", 1)[0]), "            ")
        + t[b:]
    )


def lightdivide(t):
    t = re.sub(
        r"(?:var var71: Float|var71) = (.*);\n +var71 /= 24.0;\n +(\w+) = Math.(floor|ceil)\(var71\);",
        r"\2 = Math.\3((\1) / 24.0);",
        t,
    )
    return (
        t.replace("            var71 = px;\n", "")
        .replace("this.groupGameplayProps, t1, var71, py", "this.groupGameplayProps, t1, px, py")
        .replace("cx + cy * lmap5.wid;", "cx + cy * wid2;")
        .replace(
            "    var var599: Int = this.lmap.wid - 1;\n    for (x1 in 1...var599)",
            "    for (x1 in 1...(this.lmap.wid - 1))",
        )
    )


def lightfilters(t):
    a = t.index("    var ncolSelector1: Selector")
    t = t[:a] + t[a:].replace("rpSelf.horizonCY", "this.horizonCY")
    t = re.sub(
        r"^( +)var (var20|var175) = rpRects\[rpI\+\+\];",
        r"\1var \2 = rpRects[rpI];\n\1rpI++;",
        t,
        flags=re.MULTILINE,
    )
    t = t.replace(
        "    for (var475 in rects) {",
        "    var rpI = 0;\n    var rpRects = rects;\n    while (rpI < rpRects.length) {\n        var var475 = rpRects[rpI];\n        rpI++;",
    ).replace("if (this.lmap.getRoomAt(var475", "if (rpSelf.lmap.getRoomAt(var475")
    t = t.replace(
        "            var horizonCY2: Int = this.horizonCY;\n            for (y in this.horizonCY - 17...horizonCY2)",
        "            for (y in this.horizonCY - 17...this.horizonCY)",
    )
    t = (
        t.replace(
            "            ys = ([] : Array<Int>);\n            for (var717 in ys) {",
            "            var rpYs = ([] : Array<Int>);\n            var rpI = 0;\n            var rpPositions = ys;\n            while (rpI < rpPositions.length) {\n                var var717 = rpPositions[rpI];\n                rpI++;",
        )
        .replace("var lmap12: LevelMap = this.lmap;", "var lmap12: LevelMap = rpSelf.lmap;")
        .replace("ys.push(var717);", "rpYs.push(var717);")
    )
    return t


def lightrects(t):
    t = (
        t.replace("    var ncolSelector:", "    var rpSelf = this;\n    var ncolSelector:", 1)
        .replace("this.horizonCY", "rpSelf.horizonCY")
        .replace("var175.x < this.lmap", "var175.x < rpSelf.lmap")
        .replace("    rects = this.lmap.parser", "    var rects = this.lmap.parser")
        .replace("    corners = this.lmap.parser", "    var corners = this.lmap.parser")
    )
    t = re.sub(
        r"^    for \((var20|var175) in rects\) \{\n",
        r"    var rpI = 0;\n    var rpRects = rects;\n    while (rpI < rpRects.length) {\n        var \1 = rpRects[rpI++];\n",
        t,
        flags=re.MULTILINE,
    )
    t = (
        t.replace(
            "    var r: Rectangle = null;\n    for (r_it in rects) {\n        r = r_it;",
            "    for (r in rects) {",
        )
        .replace("    var c: Corner = null;", "    var c: Corner;")
        .replace("t1 = t.tile.clone();", "t1 = tTile.clone();")
    )
    return t.replace(
        "() -> __anon_33068(this.setSmogGradientBossFightMode)",
        "this.setSmogGradientBossFightMode.bind(true)",
    ).replace(
        "() -> __anon_33069(this.setSmogGradientBossFightMode)",
        "this.setSmogGradientBossFightMode.bind(false)",
    )


def longflags(t):
    t = re.sub(
        r"^( +)var (\w+): Null<Int>;\n\1\2 = (\d+);\n\1var (\w+): (\{ var gameplayFlags: Int;.*\});\n\1\4 = (.*?\.flagsProps);",
        r"\1var \2: Null<Int> = \3;\n\1var \4: \5 = \6;",
        t,
        flags=re.MULTILINE,
    )
    return flagset(t)


def mobfx(t):
    t = (
        t.replace("    var sb: HSpriteBatch = cast null;\n", "")
        .replace(
            "            var emitterConfSpriteBatch:",
            "            var sb: HSpriteBatch;\n            var emitterConfSpriteBatch:",
        )
        .replace("fx2.emitters.push(particleEmitter);", "emitters2.push(particleEmitter);")
    )
    t = t.replace(
        "        for (emitterConf in emitterConfs) {",
        "        var rpConfs = emitterConfs;\n        var rpI = 0;\n        while (rpI < rpConfs.length) {\n            var emitterConf = rpConfs[rpI++];",
    )
    a = t.index("        if (x2 + wid2")
    b = t.index("\n};", a)
    t = (
        t[:a]
        + """        if (x2 + wid2 < var25) return false;
    } else {
        return false;
    }
    if (viewport2.y + (viewport2.hei >> 1) + padding2 < y2) return false;
    var var44: Float = viewport2.y - (viewport2.hei >> 1) - padding2;
    if (y2 + particleEmitter.hei < var44) return false;
    return true;"""
        + t[b:]
    )
    a = t.index("    if (!(viewport2.x")
    b = t.index("        var var25:", a)
    t = (
        t[:a]
        + "    if (viewport2.x + (viewport2.wid >> 1) + padding2 < x2) return false;\n"
        + t[b:].replace(
            "    } else {\n        return false;\n    }\n    if (viewport2.y", "    if (viewport2.y", 1
        )
    )
    a = t.index("                var var10: Float;")
    b = t.index("                if (trackerName2", a)
    t = t[:a] + t[b:]
    a = t.index("                        var10 = this.spr.x;")
    b = t.index("                        particleEmitter.x = posX;", a)
    t = (
        t[:a]
        + """                        var posX = this.spr.x - this.spr.frameData.realWid * this.spr.pivot.centerFactorX * this.dir + (tracker : tool.AnimationTrack.AnimationTrack).x(this.spr.frame) * this.dir;
                        var posY = this.spr.y - this.spr.frameData.realHei * this.spr.pivot.centerFactorY + (tracker : tool.AnimationTrack.AnimationTrack).y(this.spr.frame);
"""
        + t[b:]
    )
    t = t.replace("var10 = this.spr.y;", "var var10 = this.spr.y;")
    t = re.sub(
        r"^( +)(particleEmitter.x = (?:this.spr.x|posX);)\n(\1particleEmitter.y = .*?;\n)\1if \(null != null\) \{[\s\S]*?^\1    particleEmitter.hei = cast\(null, Float\);\n\1}\n\1if \(null == null && null != null\) \{\n.*?\n\1}",
        r"""\1var rpW: Null<Float> = null;
\1var rpH: Null<Float> = null;
\1\2
\3\1if (rpW != null) particleEmitter.wid = cast(rpW,Float);
\1if (rpH != null) particleEmitter.hei = cast(rpH,Float);
\1if (rpH == null && rpW != null) particleEmitter.hei = cast(rpW,Float);""",
        t,
        flags=re.MULTILINE,
    )
    a = t.index("                    var var85: en.Mob")
    b = t.index("\n                }", a)
    return (
        t[:a]
        + """                    this._level.fx.generateParticleFromConf((emitterConf : Data.Mob_particles).conf, this._level.fx.pool, sb, particleEmitter.x, particleEmitter.y, this.dir, this.spr.alpha);"""
        + t[b:]
    )


def mstats(t):
    return re.sub(
        r"    for \(m in (.+)\) \{",
        r"    var rpMobs = \1;\n    var rpN = 0;\n    while (rpN < rpMobs.length) {\n        var m = rpMobs[rpN++];",
        t,
    )


def numhex(t):
    return re.sub(
        r'^ +var13 = (.*?\.substr\(1, 999\));\n( +\w+ = cast\(Std\.parseInt\("0x" \+ )var13',
        r"\2\1",
        t,
        flags=re.MULTILINE,
    )


def ordertrident(t):
    return (
        t.replace("                var e1Dx: Float = e1.dx;\n", "")
        .replace("                    var e1Dx2: Float = e1.dx;\n", "")
        .replace("e1Dx + e1.bdx", "e1.bdx + e1.dx")
        .replace("e1Dx2 + e1.bdx", "e1.bdx + e1.dx")
    )


def owlcd(t):
    a = t.index("        var cd3: tool.Cooldown = this.cd;")
    b = t.index("            tool.OnionSkin.fromEntity", a)
    return t[:a] + "        if (!this.cd._hasSetS(597688320, 0.06, false)) {\n" + t[b:]


def owldecl(t):
    return (
        t.replace("        var27 = this.dx", "        var var27 = this.dx")
        .replace("        var28 = (var27", "        var var28 = (var27")
        .replace("            var28 = this.dy", "            var var28 = this.dy")
    )


def owlfall(t):
    return t.replace("        var var28 = (var27 < 0.0 ? -var27 : var27);\n", "").replace(
        "if (!(var28 >= 0.1))", "if (!((var27 < 0.0 ? -var27 : var27) >= 0.1))"
    )


def owlfcd(t):
    return t.replace(
        "this.cd._hasSetS(-1910505472, 0.03, false)",
        "this.cd._hasSetF(-1910505472, 0.03 * this.cd.baseFps, false)",
    ).replace(
        "this.cd._hasSetS(597688320, 0.06, false)",
        "this.cd._hasSetF(597688320, 0.06 * this.cd.baseFps, false)",
    )


def owlmerge(t):
    return t.replace(
        "        var var28: Float = Math.sqrt(", "        var var28: Float = (Math.sqrt("
    ).replace(");\n        var28 = (var28 >= 40.0", ") >= 40.0")


def owlscope(t):
    t = owldecl(t)
    for line_text, r in [
        ("var var307: Float", "var spr2: HSprite"),
        ("var spr3: HSprite", "var spr4: HSprite"),
        ("var spr4: HSprite", "if (this.cd != null"),
    ]:
        a = t.index("    " + line_text)
        b = t.index("    " + r, a)
        t = t[:a] + "    {\n" + textwrap.indent(t[a:b], "    ") + "    }\n" + t[b:]
    return t


def owlsp(t):
    return t.replace(
        "var y2: Float = spr4.y;\n    var var343: Float = Math.sin(pr.Game.ME.ftime * 0.041);",
        "var rpY2 = spr4.y + Math.sin(pr.Game.ME.ftime * 0.041) * 2.0;",
    ).replace("spr4.y = y2 + var343 * 2.0;", "spr4.y = rpY2;")


def partfrict(t):
    return re.sub(
        r"    var var103: Float = (.*);\n    p.frictY = var103;\n    p.frictX = var103;",
        r"    p.frictX = p.frictY = \1;",
        t,
    )


def partgx(t):
    return re.sub(r"    var var334: Float = (.*);\n    p.gx = var334;", r"    p.gx = \1;", t)


def particleopt(t):
    return t.replace(
        "sprName, (null : Null<Float>), (null : Null<Float>), null, null", "sprName, (null : Int->Int), null"
    ).replace("offsetY + var177, false, null,", "offsetY + var177, (null : {var __alloc: Int;}),")


def particlepos(t):
    return re.sub(r"^( +)var var309: Float = (.*);\n\1p.dx = var309;", r"\1p.dx = \2;", t, flags=re.MULTILINE)


def particlereuse(t):
    t = re.sub(r"^    var var10[3457]: Float;\n", "", t, flags=re.MULTILINE)
    return re.sub(r"^( +)(var10[3457]) = ", r"\1var \2: Float = ", t, flags=re.MULTILINE)


def partinline(t):
    return re.sub(
        r"^( +)var (var10[3457]): Float = (.*);\n\1p\.(dy|gy|scaleX|scaleY|dr) = \2;",
        r"\1p.\4 = \3;",
        t,
        flags=re.MULTILINE,
    )


def partternary(t):
    return re.sub(
        r"^( +)if \((cast\(\w+, Bool\))\) \{\n +(\w+) = (.*);\n +\3 \*= (.*);\n +\} else \{\n +\3 = \4;\n +\}",
        r"\1\3 = \2 ? (\4) * (\5) : (\4);",
        t,
        flags=re.MULTILINE,
    )


def pivots(t):
    fresh = crd._names(t)

    def f(m):
        v = fresh("rpPivot")
        return f"{m[1]}var {v} = {m[2]}.pivot;\n{m[1]}if (!{v}.isUndefined && {m[3]}{v}.usingFactor)"

    return crd._PIVOT_IF.sub(f, t)


def poison(t):
    p = r"^( +)(propsDuration\d*) = (.+);\n(?:\1var \w+: Float;\n)?\1(\w+) = (Const.scaleHeroValueToTier\(.+\));\n\1\4 \*= atk.dmgMultiplier;\n\1(\w+\.setAffectS\(\d+, )\2, \4, null\);"
    t = re.sub(p, r"\1\6\3, \5 * atk.dmgMultiplier, null);", t, flags=re.MULTILINE)
    p = r"^( +)(\w+) = (Const.scaleHeroValueToTier\(.+\) \* atk.dmgMultiplier);\n\1(propsDuration\d+) = (.+);\n\1(\w+\.setAffectS\(\d+, )\2, \4, null\);"
    return re.sub(p, r"\1\6\3, \5, null);", t, flags=re.MULTILINE)


def ptabs(t):
    return t.replace(
        "var rpAbs: Float = (var73 < 0 ? -var73 : var73);",
        "var rpDelta = var73 < 0 ? -var73 : var73;\n            var rpAbs: Float = rpDelta;",
    )


def ptbefore(t):
    return (
        t.replace("    var propsHeight: Int;\n", "")
        .replace(
            "        propsHeight = Std.int(cast(inf.props.height, Float));\n        for (y in 1...propsHeight)",
            "        for (y in 1...Std.int(cast(inf.props.height, Float)))",
        )
        .replace(
            "            if (!(cast(inf.props.distance, Float) >= (var73 < 0 ? -var73 : var73)))",
            "            var rpAbs: Float = (var73 < 0 ? -var73 : var73);\n            if (!(cast(inf.props.distance, Float) >= rpAbs))",
        )
        .replace("            var spotK: Int = 17;\n", "")
        .replace(
            "        var var22: Int = pt.cx", "        var spotK: Int = 17;\n        var var22: Int = pt.cx"
        )
        .replace("                    var spotK2: Int = 11;\n", "")
        .replace(
            "                var var150: Int =",
            "                var spotK2: Int = 11;\n                var var150: Int =",
        )
        .replace("            dh.all[var355].item;", "            var rpItem = dh.all[var355].item;")
    )


def ptground(s):
    s = re.sub(
        r"^( +)var var4: LevelMap = (.*);\n\1var groundY: Int = var4.getGroundY\(pt.cx, pt.cy\);\n\1for \(underY in pt.cy\.\.\.groundY\)",
        r"\1for (underY in pt.cy...\2.getGroundY(pt.cx, pt.cy))",
        s,
        flags=re.MULTILINE,
    )
    return re.sub(
        r"^( +)var ptCx: Int = pt.cx;\n\1var var5: LevelMap = (.*);\n\1var cPoint: tool.CPoint = new tool.CPoint\(ptCx, var5.getGroundY\(pt.cx, pt.cy\)\);",
        r"\1var cPoint: tool.CPoint = new tool.CPoint(pt.cx, \2.getGroundY(pt.cx, pt.cy));",
        s,
        flags=re.MULTILINE,
    )


def ptline(s):
    return s.replace(
        "var line: Array<Dynamic> = Bresenham.getFatLine",
        "var line: Array<{ var x: Int; var y: Int; }> = cast Bresenham.getFatLine",
    )


def ptrange(s):
    return s.replace("    var var54: Int = cast(inf.props.range, Int) + 1;\n", "").replace(
        "...var54) {", "...(cast(inf.props.range, Int) + 1)) {"
    )


def qextra(t):
    return t.replace(
        "var dyn2: Dynamic = objects3[var3 + 1];",
        "var rpIndex = var3 + 1;\n                        var dyn2: Dynamic = objects3[rpIndex];",
    )


def qreset(t):
    p = r"^( +)if \(!this\.cd\._hasSetF\((\d+), (.*?), false\)\) \{"

    def f(m):
        pad, key, arg = m.groups()
        return textwrap.indent(
            f"""var rpCooldown = this.cd;
var rpTime = {arg};
var rpOn: Bool;
if (rpCooldown.fastCheck.exists({key})) {{
    rpOn = true;
}} else {{
    rpTime = Math.ffloor(rpTime * 1000.0) / 1000.0;
    var rpEntry = rpCooldown.fastCheck.get({key});
    if (!(rpEntry != null && rpTime < rpEntry.frames && false)) {{
        if (rpTime <= 0.0 && rpEntry != null) {{
            if (rpEntry != null) {{
                rpCooldown.cdList.remove(rpEntry);
                rpEntry.frames = 0.0;
                rpCooldown.fastCheck.remove(rpEntry.k);
            }}
        }} else {{
            if (rpEntry != null) {{
                rpEntry.frames = rpTime;
            }} else {{
                var rpNew = new tool.Cooldown.CdInst({key}, rpTime);
                rpCooldown.fastCheck.set({key}, rpNew);
                rpCooldown.cdList.push(rpNew);
            }}
        }}
    }}
    rpOn = false;
}}
if (!rpOn) {{""",
            pad,
        )

    return re.sub(p, f, t, flags=re.MULTILINE)


def queencell(t):
    return re.sub(
        r"                var var2: \(\(\(Void -> Void\)\) -> Void\) = pickBossCellThenDo;\n[\s\S]+?                var2\(var4\);",
        "                pickBossCellThenDo(() -> new EndQueenPreSmash(this));",
        t,
    )


def queenorder(t):
    return t.replace(
        "var pickBossCellThenDo: (((Void -> Void)) -> Void) = function",
        "var pickBossCellThenDo: (((Void -> Void)) -> Void);\n        pickBossCellThenDo = function",
    )


def queueexit(t):
    return re.sub(
        r"^( +)if \(var259 == 5\) \{\n([\s\S]+?)^\1}",
        r"\1if (var259 == 5) {\n\2\1    break;\n\1}",
        t,
        flags=re.MULTILINE,
    )


def quickfall(t):
    return t.replace(
        "        var var480: Float = hero3.dy + hero3.bdy;\n        if (!(var480 < 0.0)) {",
        "        if (!(hero3.dy + hero3.bdy < 0.0)) {",
    )


def qwhile(t):
    p = r"^( +)if \(true\) \{\n(\1    if \((\w+) == 0\) \{[\s\S]+?\n)\1}"

    def f(m):
        if "if (" + m[3] + " == 5)" not in m[2]:
            return m[0]
        return m[1] + "while (true) {\n" + m[2] + m[1] + "    break;\n" + m[1] + "}"

    return re.sub(p, f, t, flags=re.MULTILINE)


def ranges(t, where=0, prep=True):
    fresh = crd._names(t)
    for scope in reversed(list(crd._RANGE.finditer(t))):
        pad, array = scope.groups()
        end = re.search(rf"^{pad}}}$", t[scope.end() :], re.MULTILINE)
        if not end:
            continue
        start = scope.start()
        stop = scope.end() + end.start()
        body = t[start:stop]
        if body.count("null.seed") != 4 or "Math.random()" not in body:
            continue
        rng = fresh("rpRng")
        flag = fresh("rpMode")
        high = fresh("rpHigh")
        body = crd._NULL_ARM.sub(rf"\1if ({rng} == null) {{", body).replace("null.seed", rng + ".seed")
        if prep:
            p = rf"^( +)(\w+ = (\w+) \+ Math\.random\(\) \* \(){array}\[1\]( - \3\);)$"
            body = re.sub(p, rf"\1var {high}: Float = {array}[1];\n\1\2{high}\4", body, flags=re.MULTILINE)
        decl = f"var {rng}: libs.Rand = null;"
        anchor = start
        if crd._MODE in body and "if (false) {" in body:
            body = body.replace(crd._MODE, f"if (!{flag} && !Cdb.NO_RANDOM) {{").replace(
                "if (false) {", f"if ({flag}) {{"
            )
            if where:
                q = list(
                    re.finditer(
                        rf"^( {{1,{max(1, len(pad) - 4)}}})if \(\w+ == null\) \{{$", t[:start], re.MULTILINE
                    )
                )
                for par in reversed(q):
                    if len(par[1]) <= len(pad) - where * 4:
                        anchor = par.start()
                        pad = par[1]
                        break
            decl += f"\n{pad}var {flag}: Bool = false;"
        t = t[:anchor] + pad + decl + "\n" + t[anchor:start] + body + t[stop:]
    return t


def rgbextract(t):
    p = r"^( +)var (\w+): Float = \((\w+ >> 16 & 255)\) / 255.0;\n\1var (\w+): Float = \((\w+ >> 8 & 255)\) / 255.0;\n\1var (\w+): Float = \((\w+ & 255)\) / 255.0;"

    def repl(m):
        return ("\n" + m[1]).join(
            [m[1] + "var rp" + m[2] + " = " + m[3] + ";"]
            + ["var rp" + m[j] + " = " + m[j + 1] + ";" for j in (4, 6)]
            + [f"var {m[j]}: Float = rp{m[j]} / 255.0;" for j in (2, 4, 6)]
        )

    return re.sub(p, repl, t, flags=re.MULTILINE)


def rgrass(s):
    return (
        s.replace("    i = 0;\n    for (e in this.grass)", "    var i = 0;\n    for (e in this.grass)")
        .replace("e.e.scaleX =", "eE2.scaleX =")
        .replace("e.e.rotation =", "eE.rotation =")
        .replace("e.e.x =", "eE3.x =")
    )


def roll(t):
    t = axes(compact(t))
    t = re.sub(
        r"    if \(hero6.collisionMode != CollisionMode.Ladder && hero6.collisionMode != CollisionMode.WallGrab\) \{\n        var248 = false;\n    } else \{\n([\s\S]*?)    }\n    if \(var248\)",
        r"    if (hero6.collisionMode == CollisionMode.Ladder || hero6.collisionMode == CollisionMode.WallGrab) {\n\1    } else {\n        var248 = false;\n    }\n    if (var248)",
        t,
    )
    t = t.replace(
        "        var var114: Float = hero3.dy + hero3.bdy;\n        var24 = 0.0;\n        if (!(var114 < 0.0)) {",
        "        if (!(hero3.dy + hero3.bdy < 0.0)) {",
    )
    for k, v in [("spotK", "var260"), ("spotK2", "var291")]:
        t = t.replace(f"            var {k}: Int = 1;\n", "").replace(
            f"        var {v}: Int =", f"        var {k}: Int = 1;\n        var {v}: Int ="
        )
    return t


def rollcd(t):
    return (
        t.replace("get3 == null || var427 >= get3.frames", "get3 == null || !(var427 < get3.frames)")
        .replace("get6 == null || var497 >= get6.frames", "get6 == null || !(var497 < get6.frames)")
        .replace(
            "hero12.cd._setS(494927872, cast(var416, Float),",
            "hero12.cd._setF(494927872, cast(var416, Float) * hero12.cd.baseFps,",
        )
        .replace(
            "this.cd._setS(1262485504, this.duration * this.getNoDodgeCancelRatio(),",
            "this.cd._setF(1262485504, this.duration * this.getNoDodgeCancelRatio() * this.cd.baseFps,",
        )
    )


def rollspeed(t):
    a = t.index("        var spdComboKills2:")
    b = t.index("        var var784:", a)
    t = (
        t[:a]
        + """        var rpPower = 0.75;
        var var759: Float = 1.0 + propsSpeedComboRoll * (hero14.spdComboKills >= hero14.get_infos().props.speedComboMaxMobs ? 1.0 : (hero14.spdComboKills >= hero14.get_infos().props.speedComboMaxMobs * 0.5 ? 0.5 : 0.0));
        var rpEffect = 0.33;
        var var772: Float = (this.hero.affects[116].length > 0 ? this.hero.getHighestAffectValue(116) : 0.0);
"""
        + t[b:]
    )
    return t.replace("0.75 * (var759 + 0.33 *", "rpPower * (var759 + rpEffect *")


def roofgrid(t):
    t = re.sub(r"^ +var (var31|var27|cx): Int;\n", "", t, flags=re.MULTILINE)
    t = re.sub(
        r"^( +)(var31 = pf.cy \+ 1;|var27 = pf.cy;(?=\n +if \(pfCx2)|cx = pf.cx.*?;)$",
        r"\1var \2",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"^( +)var collisions2:.*?\n[\s\S]+?\1var36 = var28 != 0;",
        r"\1var36 = (lmap5.collisions[pfCx2 + var27 * lmap5.wid] & 1) != 0;",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(r"^ +var27 = pf\.(cy|cx|flags);\n", "", t, flags=re.MULTILINE)
    t = re.sub(r"var27 = pf.cy - 14;\n +this.addArch\(pf.cx, var27,", r"this.addArch(pf.cx, pf.cy - 14,", t)
    t = re.sub(r"var27 = pf.flags & 2048;\n +if \(var27 == 0\)", "if (pf.flags & 2048 == 0)", t)
    t = re.sub(
        r"var27 = pf.cx \+ pf.wid;\n +var27 -= 1;\n +if \(this.isTransparent\(var27,",
        "if (this.isTransparent(pf.cx + pf.wid - 1,",
        t,
    )
    return t


def roofguards(t):
    for x in ["var107", "var88"]:
        m = re.search("^( +)if \\((" + x + r" & 2048 == 0 && .*?)\) \{$", t, re.MULTILINE)
        if m is None:
            raise ValueError("Missing roof guard")
        a = m.start()
        b = t.index("\n" + m[1] + "}", a)
        t = (
            t[:a]
            + m[1]
            + "if (!("
            + m[2]
            + ")) continue;\n"
            + textwrap.indent(textwrap.dedent(t[m.end() + 1 : b]), m[1])
            + t[b + len(m[1]) + 2 :]
        )
    return t


def roofstart(t):
    a = t.index("            var var107:")
    b = t.index("                var lmap3: LevelMap;", a)
    t = (
        t[:a]
        + """            var var107 = (var103 >= 0 && var103 < lmap2.wid && pfCy2 >= 0 && pfCy2 < lmap2.hei ? lmap2.decoGrid[var103 + pfCy2 * lmap2.wid] : 0);
            if (var107 & 2048 == 0 && this.isTransparent(pf.cx + pf.wid, pf.cy, 2, 3, 1)) {
                var valid = true;
                var var27: Int;
                var var31: Int;
                for (cx in pf.cx...pf.cx + pf.wid) {
    """
        + t[b:]
    )
    return t.replace(
        "                    var31 = pf.cy;\n                    var31 = pf.cy + 1;",
        "                    var31 = pf.cy + 1;",
    )


def roofterms(t):
    return re.sub(
        r"^( +)var (var88|var107)(?:: Int)? = (.*);\n\1if \(!\(\2 &", r"\1if (!(\3 &", t, flags=re.MULTILINE
    )


def selblocks(t):
    def f(m):
        p, _key, n = m.groups()
        return (
            f"{p}var {n}: Null<Float>;\n{p}{{\n"
            + textwrap.indent(m[0].replace("var " + n + ": Null<Float> = ", n + " = "), "    ")
            + f"\n{p}}}"
        )

    return re.sub(
        r"^( +)var (ctlKey\d+) = .*;\n\1var (v0\d): Null<Float> = .*;\n\1if \(\3 == null\) \{\n.+\n\1}",
        f,
        t,
        flags=re.MULTILINE,
    )


def selectsize(t):
    t = re.sub(r"^ +var pixelScale\d*: Float = this.get_pixelScale\(\);\n", "", t, flags=re.MULTILINE)
    t = re.sub(
        r"^(\s*)(selection\d+\.set_(?:width|height))\(Std.int\(\((.*?)\) / pixelScale\d*\)\);",
        r"\1var rpSize = Std.int((\3) / this.get_pixelScale());\1\2(rpSize);",
        t,
        flags=re.MULTILINE,
    )
    t = t.replace(
        '        var guiById: haxe.ds.StringMap<Dynamic> = Data.gui.byId;\n        var46 = "ts_speedCursor";\n',
        "",
    ).replace("cast guiById.get(", "cast Data.gui.byId.get(")
    a = t.index("        var var254:")
    b = t.index("        _tween = Tweenie.inlineL357(tw4", a)
    return t[:a] + t[b:].replace(
        "}, var255, null, var243",
        "}, function(_setV: Dynamic): Void { this.riDesc.alpha = cast(_setV, Float); }, null, var243",
    )


def selscope(t):
    return re.sub(
        r"^(        )(nextSel[XY]) = (this.selection.parent.globalToLocal.*;)",
        r"\1var rp\2 = \3\n\1\2 = rp\2;",
        t,
        flags=re.MULTILINE,
    )


def selsizes(t):
    t = re.sub(
        r"var rpSize = Std.int\((.*)\); +(selection\d+.set_\w+)\(rpSize\);",
        r"var rpSize = \1;\n        \2(Std.int(rpSize));",
        t,
    )
    return re.sub(
        r"^(    )(nextSel[XY]) = (this.selection.parent.globalToLocal.*;)",
        r"\1var rp\2 = \3\n\1\2 = rp\2;",
        t,
        flags=re.MULTILINE,
    )


def shiftspot(s):
    for k, v in [("spotK", "var652"), ("spotK2", "var683")]:
        s = s.replace(f"            var {k}: Int = 1;\n", "").replace(
            f"        var {v}: Int =", f"        var {k}: Int = 1;\n        var {v}: Int ="
        )
    return s


def sicklecd(s):
    new = "                sickle.cd._setF(1971322880, 0.1 * sickle.cd.baseFps, false);"
    s = s.replace("sickle.cd._setS(1971322880, 0.1, false);", new.strip())
    s = re.sub(
        r"^                sickleCd2? = sickle\.cd;\n +var\d+ = Math.ffloor\(0.1 \* sickle.cd.baseFps[\s\S]+?^                }$",
        new,
        s,
        flags=re.MULTILINE,
    )
    return s


def sicklelast(s):
    a = s.index("        var angle =")
    b = s.index("        if (this.bossRushModifiers.", a)
    return s[:a] + "        {\n" + textwrap.indent(s[a:b], "    ") + "        }\n" + s[b:]


def sicklesplit(s):
    a = s.index("        var angle: Float")
    b = s.index("        var angle =", a)
    return s[:a] + "        {\n" + textwrap.indent(s[a:b], "    ") + "        }\n" + s[b:]


def sicklevars(s):
    return s.replace("        angle = Math.PI * 3.0 /", "        var angle = Math.PI * 3.0 /").replace(
        "angle -= Math.PI / 8.0;", "angle = angle - Math.PI / 8.0;"
    )


def sizeprop(t):
    p = r"^( +)var (\w+): Null<Int> = (var\d+);\n\1(properties\d*).minWidth = \2;\n\1(makeText\d+).maxWidthWanted = (?:cast\(\2, Int\)|rpSize\d);"
    t = re.sub(r"^ +var rpSize\d: Float = cast\(rpWidth\d, Int\);\n", "", t, flags=re.MULTILINE)
    return re.sub(
        p,
        r"\1var \2 = (\4.minWidth = \3);\n\1var rpFloat\2: Float = cast(\2, Int);\n\1\5.maxWidthWanted = rpFloat\2;",
        t,
        flags=re.MULTILINE,
    )


def spriteopts(t, mode=0):
    fresh = crd._names(t)
    p = r"^( +)((?:var )?(\w+)(?:: HSprite)? = new HSprite\([^\n]+\);\n\1if \(null != null\) \{\n\1    null\.addChild\(\3\);\n\1\}\n(?:\1[^\n]+\n){1,10}?\1if \(null != null\) \{\n\1    \3\.smooth = null;\n\1\})"
    for m in reversed(list(re.finditer(p, t, re.MULTILINE))):
        pad, blob, _v = m.groups()
        parent, smooth = fresh("rpParent"), fresh("rpSmooth")
        pd = pad + f"var {parent}: h2d.Object<Dynamic> = null;\n"
        sd = pad + f"var {smooth}: Null<Bool> = null;\n"
        body = (
            m[0]
            .replace("if (null != null)", f"if ({parent} != null)", 1)
            .replace("null.addChild(", parent + ".addChild(")
            .replace("if (null != null)", f"if ({smooth} != null)")
            .replace(".smooth = null;", ".smooth = " + smooth + ";")
        )
        head = t[: m.start()]
        match = re.search(r", (\w+)(?:, null)?\);", blob.splitlines()[0])
        k = match[1] if match else ""
        if k and k != "0" and mode < 2:
            a = head.rfind("\n" + pad + "if (" + k + " == null)")
            j = head.rfind("\n" + pad + "if (", 0, a)
            if a >= 0 and j >= 0 and "groups.exists(" in head[j : head.index("\n", j + 1)] and a - j < 1450:
                d = head[j + 1 : a + 1]
                if "0 < 0" in d:
                    slot = fresh("rpFrame")
                    pd += pad + f"var {slot}: Int = 0;\n"
                    d = d.replace("0 < 0", slot + " < 0").replace(
                        ".frames.length <= 0", ".frames.length <= " + slot
                    )
                if mode == 0:
                    head = head[: j + 1] + pd + d + sd + head[a + 1 :]
                    pd = sd = ""
                else:
                    head = head[: j + 1] + sd + pd + d + head[a + 1 :]
                    pd = sd = ""
        t = head + sd + pd + body + t[m.end() :]
    return t


def statblocks(t):
    return brace(
        brace(
            t, "    var n: Int =", "    var var102: String" if "var langT2:" not in t else "    var langT2:"
        ),
        "    var var102: String" if "var langT2:" not in t else "    var langT2:",
        "    var rpMobs",
    )


def statparent(t):
    return t.replace(
        "var fContent2: h2d.Flow = this.fContent;", "var fContent2: h2d.Object<Dynamic> = this.fContent;"
    ).replace("                    var rpFrame = 0;\n", "")


def stompcount(t):
    return (
        t.replace("var count: Array<Int> = [0];", "var count: Int = 0;")
        .replace("var var4: Array<Int> = count;\n            var4[0] =", "count =")
        .replace(
            "var var18: Array<Int> = count;\n        var var53: Int = var18[0] - 1;\n        var18[0] = var53;\n        if (var53 > 0)",
            "if (--count > 0)",
        )
    )


def stompground(t):
    t = (
        t.replace("cast(var95.props.move, Float)", "cast(props2.move, Float)")
        .replace("fx2: Fx = var98._level.fx", "fx2: Fx = var99.fx")
        .replace("dx * var104.dir", "dx * dir2")
    )
    return t.replace(
        "            var var103: Int = this.cx + this.dir * Std.int(propsMove2);\n            var var104: en.mob.Stomper = this;\n            var dir2: Int = var104.dir;\n            fx2.groundAreaAnnounce((var103 + dx * dir2",
        "            fx2.groundAreaAnnounce((this.cx + this.dir * Std.int(propsMove2) + dx * this.dir",
    )


def storm83(t):
    return t.replace("    var var83: Float;\n", "").replace(
        "            var83 = var72 - var75;", "            var var83: Float = var72 - var75;"
    )


def switchall(t):
    a = t.index("                if (higherDamageType == null) {")
    b = t.index("                    switch (var214)", a)
    c = t.index("                tool.atk.AttackUtils.hit(atk, mob);", b)
    return (
        t[:a]
        + textwrap.indent(
            textwrap.dedent(
                t[b : t.rindex("\n                }", b, c)].replace(
                    "switch (var214)", "switch (higherDamageType)"
                )
            ),
            "                ",
        )
        + "\n"
        + t[c:]
    )


def tilesky(t):
    n = 0

    def f(m):
        nonlocal n
        n += 1
        v = "rpGroup" + str(n)
        return m[1] + f"var {v} = {m[3]};\n" + m[1] + m[2] + v + m[4].replace(", 0.0, 0.0,", ", null, null,")

    t = re.sub(r'^( +)([^\n]*?atlas\.getTileRandom\()("bg/" \+ "\w+")(,.+)$', f, t, flags=re.MULTILINE)
    t = re.sub(
        r"^( +)var (\w+): LibGroup = (.+);\n\1for \((\w+) in \2\.anim\)",
        r"\1for (\4 in \3.anim)",
        t,
        flags=re.MULTILINE,
    )
    return re.sub(r"atlas.getTile\((\w+), (\w+)\)", r"atlas.getTile(\1, \2, 0.0, 0.0)", t)


def timed(t):
    return re.sub(
        r"if \((\w+) == null \|\| !\((\w+) < \1\.frames\) \|\| !false\)",
        r"if (!(\1 != null && \2 < \1.frames && false))",
        t,
    )


def timeroll(t):
    return t.replace(
        "    this.cd._setF(1262485504, this.duration * this.getNoDodgeCancelRatio() * this.cd.baseFps,",
        "    var rpCooldown = this.cd;\n    var rpTimer = this.cd;\n    rpCooldown._setF(1262485504, this.duration * this.getNoDodgeCancelRatio() * rpTimer.baseFps,",
    )


def trhit(t):
    return t.replace(
        "this.owner.dx = e1Dx2 + e1.bdx;",
        "var rpKnockback = e1Dx2 + e1.bdx;\n                    this.owner.dx = rpKnockback;",
    ).replace(
        'this.owner._level.fx.playWeaponFx(this.owner, "fxTridentAtkC", 1.0, null, null, null);',
        'owner11._level.fx.playWeaponFx(this.owner, "fxTridentAtkC", (null : Array<Int>), null, null);',
    )


def trigassign(t):
    t = re.sub(
        r"^( +)var (\w+): Float;\n\1\2 = (Math\.\w+\(.*\));\n\1(\w+).posChanged = true;\n\1\4\.(\w+) = (.*)\b\2(.*);",
        r"\1var \2: Float = \6\3\7;\n\1\4.posChanged = true;\n\1\4.\5 = \2;",
        t,
        flags=re.MULTILINE,
    )
    return t.replace(
        "var var68: Float;\n        var68 = Math.cos(this.ftime * 0.08 + 6.28 * i / this.outlines.length);\n        var ta: Float;\n        ta = outlineColorW * (0.5 + 0.5 * var68);",
        "var ta: Float = outlineColorW * (0.5 + 0.5 * Math.cos(this.ftime * 0.08 + 6.28 * i / this.outlines.length));",
    )


def trims(s):
    return re.sub(
        r"^( +)var (\w+): [^;\n]+;\n",
        lambda m: "" if len(re.findall(r"\b" + m[2] + r"\b", s)) == 1 else m[0],
        s,
        flags=re.MULTILINE,
    )


def trlife(t):
    x = "        if (stabbedEntity2.life > 0 && !stabbedEntity2.destroyed) {"
    a = t.index(x)
    b = t.index("        } else {\n            var137 = false;", a)
    return (
        t[:a]
        + "        if (stabbedEntity2.life <= 0 || stabbedEntity2.destroyed) {\n            var137 = false;\n        } else {"
        + t[a + len(x) : b]
        + t[b + len("        } else {\n            var137 = false;") :]
    )


def trread(t):
    t = (
        t.replace("var propsTick: Float = cast(inf.props.tick", "var propsTick: Float = cast(infProps.tick")
        .replace("propsTick * e1.cd.baseFps", "propsTick * e1Cd2.baseFps")
        .replace("if (e1Cd.fastCheck.exists(1415577600))", "if (fastCheck2.exists(1415577600))")
    )
    t = t.replace(
        "            var infCharge: Float = inf.charge;\n            var var1099: Float = var972 / inf.charge;\n",
        "",
    )
    t = re.sub(r"^ +var infProps2: .+;\n", "", t, flags=re.MULTILINE)
    t = t.replace("atk.overrideBaseDamage(var1099 *", "atk.overrideBaseDamage(var972 / inf.charge *")
    t = re.sub(
        r"^ +(?:var infProps[34]: .*;|infProps[34] = inf.props;|var propsBump: Float = .*;|var owner8: en.Hero = .*;)\n",
        "",
        t,
        flags=re.MULTILINE,
    )
    t = t.replace("e1.bump(propsBump *", "e1.bump(cast(inf.props.bump, Float) *")
    t = (
        t.replace("var1129: Float = Math.abs(e1.bdx + e1.dx)", "var1129: Float = Math.abs(e1Dx + e1.bdx)")
        .replace("var ownerDx: Float = this.owner.dx;", "var ownerDx: Float = owner9.dx;")
        .replace("Math.abs(ownerDx + this.owner.bdx)", "Math.abs(ownerDx + owner10.bdx)")
        .replace("this.owner.dx = e1.bdx + e1.dx;", "this.owner.dx = e1Dx2 + e1.bdx;")
    )
    return (
        t.replace("var1146: Float = cast(inf.props.tick", "var1146: Float = cast(infProps5.tick")
        .replace("var1146 * this.cd.baseFps", "var1146 * cd3.baseFps")
        .replace("if (cd2.fastCheck.exists(", "if (fastCheck5.exists(")
    )


def trspeed(t):
    for k, v in [("2", "var787"), ("3", "var870")]:
        t = t.replace(
            "var speedComboRun" + k + ": Float =",
            "var rpFactor" + k + " = 1.0;\n        var speedComboRun" + k + ": Float =",
        ).replace("var " + v + ": Float = 1.0 +", "var " + v + ": Float = rpFactor" + k + " +")
    return t


def uppercell(s):
    fresh = crd._names(s)
    p = r"^( +)(\w+ = \w+ >= 0 && \w+ < \w+\.wid && )(\w+ - 1)( >= 0 && \3 < \w+\.hei && .+? & 512 != 0;)"

    def f(m):
        v = fresh("rpAbove")
        return (
            m[1]
            + "var "
            + v
            + " = "
            + m[3]
            + ";\n"
            + m[1]
            + m[2]
            + v
            + m[4].replace("(" + m[3] + ")", v).replace(m[3], v)
        )

    return re.sub(p, f, s, flags=re.MULTILINE)


def vegdefaults(s):
    return s.replace(
        "(k, k1, cx, cy, sx, sy, xr) -> {",
        "function(k, k1, cx, cy, sx, sy: Null<Float> = 0.5, xr: Null<Float> = 0.5) {",
    )


def vertcolors(s):
    for name in ["var68", "var75", "var420", "var430"]:
        m = re.search("    var " + name + r": Int = .+;\n", s)
        if m:
            s = (
                s[: m.end()]
                + f"    var rp{name}: Float = {name};\n"
                + s[m.end() :].replace(" = " + name + ";", " = rp" + name + ";")
            )
    for name in ["var92", "var106"]:
        s = re.sub(
            r"    var " + name + r": Float = .*?;\n",
            lambda m, name=name: m[0] + "    var rpAlpha" + name + ": Float = 1.0;\n",
            s,
        )
    return s


def villagealias(t):
    t = re.sub(r"^ +var rpThis = this;\n", "", t, flags=re.MULTILINE)
    return re.sub(r"^( +)(var levelSlib\d*[: ])", r"\1var rpThis = this;\n\1\2", t, flags=re.MULTILINE)


def villagevars(t):
    t = t.replace("        scrollY = -0.149", "        var scrollY = -0.149")
    for a in (
        "p1 = super.createParallaxBatch",
        "p2 = super.createParallaxGroup",
        "p = super.createParallax(",
        "tiles = ([] : Array",
        "var81 = p.vhei",
        "l = p1.createLayer",
    ):
        t = t.replace("    " + a, "    var " + a)
    return t.replace(
        'this.level.slib.getTile("bg/linearGradientAlpha")',
        'this.level.slib.getTile("bg/linearGradientAlpha", 0)',
    )


def wall159(t):
    t = t.replace(
        "((gameHero.cx + gameHero.xr) * 24.0 < (this.cx + this.xr) * 24.0 ? -1 : 1)",
        "({ var rpX = (this.cx + this.xr) * 24.0; (gameHero.cx + gameHero.xr) * 24.0 < rpX ? -1 : 1; })",
    )
    t = re.sub(
        r"        var var11: Int = (.*);\n        var11 = var28\(var11\);",
        r"        var var11: Int = var28(\1);",
        t,
    )
    return re.sub(
        r"\(__anon_\d+\)\.bind\(spr1, _\)",
        "function(rpValue: Dynamic): Void { spr1.posChanged = true; spr1.y = cast(rpValue, Float); }",
        t,
    )


def wallidx(t):
    a = t.index("        var3 = this.cx;")
    b = t.index("        if (var123 <", a)
    return (
        t[:a]
        + "        var var123: Float = Math.abs(this.cx - this.wallPos[this.get_otherWallIdx()].cx);\n"
        + t[b:]
    )


def water(t):
    return t.replace(
        "!(waterBounds2.xMin >= waterBounds2.xMax) && !(waterBounds2.yMin >= waterBounds2.yMax)",
        "!(waterBounds2.xMax <= waterBounds2.xMin) && !(waterBounds2.yMax <= waterBounds2.yMin)",
    )


def _rules(s, original, rebuilt, module, walk=None, number=None):
    return (
        (
            "trap-damage-range",
            (
                "function onTouch(e: Entity)",
                "if (null == null)",
                "Cdb.NO_RANDOM",
                "var126 = (null.seed * 16807.0)",
            ),
            lambda: sink(ranges(s)),
        ),
        (
            "claw-damage-range",
            ("function clawFuryUpdate(", "var85 = (null.seed * 16807.0)", "if (!false && !Cdb.NO_RANDOM)"),
            lambda: sink(conv(s, number)) if number is not None else None,
        ),
        (
            "vegetation-defaults",
            ("function renderFrontVegetation(", "var addElem:", "(k, k1, cx, cy, sx, sy, xr) -> {"),
            lambda: vegdefaults(fixgrid(s)),
        ),
        (
            "wall-sprite-setter",
            (
                "function show(",
                "WallCorps",
                "WallHands",
                "(__anon_30232).bind(spr1, _)",
                "var11 = var28(var11)",
            ),
            lambda: inlinewall(face159(wall159(spriteopts(pivots(s))))),
        ),
        (
            "grass-pivot-and-time",
            (
                "function updateTitleScreen(",
                "for (e in this.grass)",
                "e.e.x = eOx",
                "var var1422:",
                "rawTileHeight14",
            ),
            lambda: batcd(grassdirect(rgrass(pivots(s)))),
        ),
        (
            "per-throw-angles",
            (
                "function sickleThrow(airSickle",
                "angle = Math.PI * 3.0",
                "var115 = (null.seed",
                "this.doThrowSickle(",
                "this.sicklesAr.push(sickle2)",
            ),
            lambda: (
                sicklelast(sicklesplit(sicklevars(trims(ground._ground_support(conv(s, number))))))
                if number is not None
                else None
            ),
        ),
        (
            "jump-axes-and-cooldowns",
            (
                "function normalJump()",
                "var125:",
                "var147:",
                "var hero6:",
                "1260388352",
                "getMovementSticks(true)",
            ),
            lambda: jumpfields(jumpcd(horizontal(axes(sink(ic.fold(s)))))),
        ),
        (
            "nested-darkness-flags",
            (
                "function postUpdate()",
                "var var327: Bool;",
                "var var49: Bool;",
                "GameplayMod.ForcedDarkness",
                "var var424:",
                "this._pauseAfterFrames - 1;",
            ),
            lambda: flagreuse(
                gameset(gamerecv(trigassign(flagset(pivots(s))).replace("((r - 0.5) * 2.0 <", "(var424 <")))
            ),
        ),
        (
            "vertex-color-scope",
            (
                "function onResize()",
                "var var223: String",
                "this.botGradient",
                "var var430: Int",
                "bgColor8.addVertex(",
            ),
            lambda: bgsplit(bgtype(inlinevertex(bgcast(vertcolors(rgbextract(pivots(s))))))),
        ),
        (
            "pet-speed-scope",
            (
                "function postUpdate()",
                "this._level.fx.buffedOwl",
                "var var307: Float",
                "var spr4: HSprite",
                "var cd3: tool.Cooldown",
                "var27 = this.dx",
            ),
            lambda: owlfall(owlmerge(owlscope(owlfcd(sink(owlsp(owlcd(fixgrid(s)))))))),
        ),
        (
            "dodge-input-timing",
            (
                "function onStart()",
                "hero7.collisionMode",
                "var var640:",
                "var var480:",
                "var var652:",
                "var var683:",
            ),
            lambda: quickfall(
                dry39(
                    heroorn(
                        horizontal(shiftspot(guide(axes(sink(fixgrid(ground._ground_support(ic.fold(s))))))))
                    )
                )
            ),
        ),
        (
            "nullable-ladder-frames",
            (
                "function renderLadder(",
                "outer: 7972425",
                "var var21: LevelMap",
                "var var126: LevelMap",
                "var159 = (null == null",
                "if (var136 != null",
            ),
            lambda: ladderdown(ladderkey(ladderrnd(ladderinit(spriteopts(s))))),
        ),
        (
            "farm-skill-effects",
            (
                "function initSkills()",
                "atkShovel.playReleaseSfx(",
                "atkPitchFork.playReleaseSfx(",
                "sickleCd2 = sickle.cd;",
                "sickle.cd._setS(1971322880,",
                "fxGardenerAtkFork",
            ),
            lambda: sicklecd(farmfx(conv(s, number))) if number is not None else None,
        ),
        (
            "platform-corners-and-frame",
            (
                "function chooseSprite(cx: Int",
                "var __dcNp: Null",
                "var216.frames.length",
                "var var110: Int = cx + 1",
                "var62 >= 0",
                "breakableWoodenPlatform",
            ),
            lambda: cornersprite(corner(fixgrid(s))),
        ),
        (
            "boss-cell-capture-order",
            (
                "function tryToPreventDeath(",
                "var pickBossCellThenDo:",
                "var var143:",
                "var var168: Int",
                "var225.id",
                "new QueenDefeated(",
                "__anon_29942(",
            ),
            lambda: queenorder(queencell(endqueen(sink(expanding(s, original, rebuilt, module))))),
        ),
        (
            "native-stomp-count",
            (
                "function initSkills()",
                "__anon_28809(",
                "__anon_28811(",
                "var count: Array<Int> = [0];",
                "var var83: Float;",
                "this.teleJump.listAlikes",
            ),
            lambda: storm83(
                ground._ground_support(stompground(stompcount(expanding(s, original, rebuilt, module))))
            ),
        ),
        (
            "ordered-animation-events",
            (
                "function fixedUpdate()",
                "this.createFireBall()",
                "this.get_otherWallIdx()",
                "var259 == 5",
                "objects3[",
                "this.cd._hasSetF(1658847232,",
                "this.cd._hasSetF(1660944384,",
            ),
            lambda: (
                qextra(queueexit(qreset(qwhile(br.track_events(wallidx(conv(s, number)))))))
                if number is not None
                else None
            ),
        ),
        (
            "parallax-tile-captures",
            (
                "function renderBackground()",
                "var tilesA: Array<h2d.Tile>",
                "l2.hfill(tilesC",
                "var var131: String",
                "var atlas: SpriteLib",
                '"towerClouds"',
            ),
            lambda: cavealias(
                cavesky(caveopt(cavetower(caveowner(tilesky(hb.recover(s, original, rebuilt, module))))))
            ),
        ),
        (
            "typed-affect-receiver",
            (
                "function postHitResultUpdate(atk:",
                "(this.parent : Dynamic).removeAllAffects(86);",
                "Bresenham.iterateDisc(",
                "__anon_35950(",
                "propsDuration7",
                "parent2.setAffectS(90,",
            ),
            lambda: sink(timed(poison(hb.recover(s, original, rebuilt, module)))).replace(
                "(this.parent : Dynamic)", "this.parent"
            ),
        ),
        (
            "cloud-layer-scopes",
            (
                "function renderBackground()",
                "onSkyCloudAdd:",
                "var nlayers: Int = 3",
                'getTile("bg/bgA"',
                "p2 = super.createParallaxGroup",
                "var p2: ParallaxGroup",
                "waterBounds2.xMin",
            ),
            lambda: cscope(water(villagealias(villagevars(cloudloop(clouds(cloud(s))))))),
        ),
        (
            "charge-attack-order",
            (
                "function doChargeAttack(",
                "stabbedEntity2.life > 0",
                "speedComboRun3",
                "propsTick: Float",
                "var var137:",
                '"fxTridentAtkC"',
                "this.owner.dx = e1.bdx",
            ),
            lambda: (
                ordertrident(trhit(trlife(trspeed(trread(sink(ground._ground_support(conv(s, number))))))))
                if number is not None
                else None
            ),
        ),
        (
            "typed-effect-lists",
            (
                "function doActive()",
                "mob.getAllAffects();",
                "Unauthorized higherDamageType ",
                "var var30: String;",
                "effectList[0].a != 89",
                "var var209:",
                "var217 = ",
                "case 91:",
            ),
            lambda: fxitem(switchall(effectslog(effectsloop(halfdist(effectlist(s)))))),
        ),
        (
            "roll-speed-and-cooldown",
            (
                "function onStart()",
                "var var248: Bool;",
                "hero6.collisionMode",
                "__anon_35992(hero12)",
                "var spdComboKills2: Float",
                "this.getNoDodgeCancelRatio()",
                "var var784: Null<Float>",
            ),
            lambda: timeroll(
                rollspeed(
                    rollcd(dodgeinput(roll(ground._ground_support(hb.recover(s, original, rebuilt, module)))))
                )
            ),
        ),
        (
            "attack-item-and-flags",
            (
                "function shoryuken(e: Entity)",
                "var var91: Null<Int>",
                "infosFlagsProps = ",
                "var var13: String;",
                "var625 = infosFlagsProps.",
                "propsPower == null",
            ),
            lambda: (
                itemcase(numhex(longflags(halfdist(fixgrid(ground._ground_support(conv(s, number)))))))
                if number is not None
                else None
            ),
        ),
        (
            "particle-capture-and-position",
            (
                "function initGfx()",
                "var sb: HSpriteBatch = cast null;",
                "var var42: __ClosureCtx_7971;",
                "var41 = (__anon_21224).bind(var42);",
                "emitterConfs",
                "particleEmitter.activeCond",
            ),
            lambda: mobfx(sink(expanding(s, original, rebuilt, module))),
        ),
        (
            "head-parts-and-state-hooks",
            (
                "function initCustomHead()",
                "for (props in var19.properties)",
                "colorDark = props.colorDark;",
                "var var36: Null<Float>;",
                "this.headParts.push(spr);",
                "var getStateAnimPrio:",
            ),
            lambda: headdelay(
                sink(
                    headprops(
                        ground._ground_support(cb.lift(hb.recover(s, original, rebuilt, module), module))
                    )
                )
            ),
        ),
        (
            "typed-throw-positions",
            (
                "function chooseThrowingSpot(): tool.CPoint",
                "var var54: Int = cast(inf.props.range, Int) + 1;",
                "var hasSpikerZone:",
                "var var73: Int;",
                "for (var355 in 0...(dh.elementsCount))",
                "var var22: Int;",
            ),
            lambda: ptabs(
                ptbefore(
                    sink(
                        ptrange(
                            ptground(
                                ptline(
                                    dbridge(
                                        br.guided.selfalias(ground._ground_support(s), "Pitcher"),
                                        "tool.CPoint",
                                    )
                                )
                            )
                        )
                    )
                )
            ),
        ),
        (
            "disc-and-link-sprites",
            (
                "function snap()",
                "this._level.fx.ceilTurretSnap(",
                "Bresenham.iterateDisc(this.cx, this.cy, 4,",
                "var var38: Int = dh.elementsCount;",
                "ceilTurretLink",
                "while (i < 5) {",
                "this.links.push(e);",
            ),
            lambda: ceiloop(
                ceilframes(
                    ceiling(
                        helper_loops.fold(pivots(hb.recover(s, original, rebuilt, module)), "tool.CPoint")
                    )
                )
            ).replace("    var e: HSprite;\n", "", 1),
        ),
        (
            "shared-food-roll",
            (
                "function pickHealing(chanceSmall: Int",
                "var var58: CustomGameData;",
                "if (var58.prctOfInfectedFood >= 0.0)",
                "var var24: Bool;",
                "var91 = this.rseed;",
                'i.addAffix("CleanFood", true);',
            ),
            lambda: foodmerge(s),
        ),
        (
            "monster-stat-width-and-frames",
            (
                "function showMonster()",
                "var var13: Dynamic = var103;",
                "cast(var85, Int);",
                "cast(var148, Int);",
                "walterWhite",
                "atlas/monsters.atlas",
                "var var338:",
                "st_counterReducing",
            ),
            lambda: statblocks(
                statparent(sizeprop(mstats(estats(sink(cellshift(dropvars(keystrings(s))))))))
            ).replace('"walterWhite");', '"walterWhite", 0);'),
        ),
        (
            "elite-gradient-scopes",
            (
                "function elite(e: Entity, angry: Bool)",
                "var16 = Math.ffloor(var67",
                "var rcRatio462:",
                "var rcRatio463:",
                "this._eliteGradient",
                "cd2.fastCheck.exists(var66)",
                "var var699:",
            ),
            lambda: elitescales(
                elitergb2(
                    elitecolors(
                        elitergb(
                            elitepivot(elitefade(elitevalues(eliteclr(elitecd(ground._ground_support(s))))))
                        )
                    )
                )
            ),
        ),
        (
            "particle-ranges-and-optional-slots",
            (
                "function generateParticleFromConf(",
                "sprName, (null : Null<Float>), (null : Null<Float>), null, null",
                "offsetY + var177, false, null",
                "var var309: Float",
                "var var334: Float",
                "p.playAnimAndKill(",
                "p.frictY = var103;",
            ),
            lambda: compact(
                partfrict(partgx(partinline(particlereuse(particlepos(partternary(particleopt(s)))))))
            ),
        ),
        (
            "crenel-guards-and-grid",
            (
                "function addCrenels()",
                "this.lmap.listDecoPlatforms(4, 512, 0, 0, 147722);",
                "var var107: Int;",
                "var var123: Int =",
                "var28 = collisions2[var28];",
                "crenelFront",
                "pf.cy - 14",
            ),
            lambda: indent_guards(roofterms(roofgrid(sink(roofguards(roofstart(s)))))),
        ),
        (
            "dash-cooldown-and-tile-flags",
            (
                "function new(o: Entity, i: tool.InventItem, isBack: Bool)",
                "this.predictCase = 0.0;",
                "var var308: Int = Std.int(this.range + 1.0);",
                "var var321: Int;",
                "var16 = Math.ffloor(5.0 * o.cd.baseFps * 1000.0);",
                "var var406: Bool;",
                "Std.is(entity, en.inter.BreakableTile)",
            ),
            lambda: dashflow(dashcool(dashlocal(dashspot(longflags(ground._ground_support(s)))))),
        ),
        (
            "sky-color-and-layer-scopes",
            (
                "function renderBackground()",
                "Type.typeof(6405550)",
                "14155417 >>> 16",
                "var nstars: Int",
                "var var435:",
                "var var185: Int",
                'getTile("bg/moon"',
            ),
            lambda: astroclose(
                astroblocks(
                    astroswitch(
                        astrocolors(astrosky(channel.recover(s, original["ops"], rebuilt["ops"], "")))
                    )
                )
            ),
        ),
        (
            "rectangle-filters-and-corner-tiles",
            (
                "function decorateLevel()",
                "var var283: hl.NativeArray",
                "var var433: Int;",
                "var var71: Float;",
                "for (var717 in ys)",
                "__anon_33068(this.setSmogGradientBossFightMode)",
                "__anon_33069(this.setSmogGradientBossFightMode)",
                "wallTopCornerSmall",
            ),
            lambda: lightdivide(
                lightbounds(lightfilters(lightct(lightarrays(lightrects(compact(sink(s)))))))
            ),
        ),
        (
            "chase-distance-and-move-order",
            (
                "function behaviourAi()",
                "var var290: Float;",
                "var var401: Float;",
                "var var348: Float;",
                "var var480: Float;",
                "var var437: Bool;",
                "this.didIntroduce != false",
                "wreckingBallThrow",
                "var avoidedByBump: Bool;",
            ),
            lambda: amazonabs(
                amazonscope(
                    amazonbump(
                        amazondist(
                            amazonmove(
                                amazonintro(
                                    br.ffactor(br.reversepos(br.dirlocal(compact(ground._ground_support(s)))))
                                )
                            )
                        )
                    )
                )
            ),
        ),
        (
            "bolt-vector-temporaries",
            (
                "function trueLightningBolt(",
                "var var42: Float;",
                "var var118: Float;",
                "var newEndY4: Float;",
                "var var51: Float;",
                "newEnd.normalize();",
                "this.trueLightningBolt(stop.x",
            ),
            lambda: boltdy(boltangle(bolttile(bolt(sink(s)).replace("        var var51: Float;\n", "")))),
        ),
        (
            "ice-arrow-sprite-and-shot",
            (
                "function shoot(bulletsOut:",
                "var var181: Int = (Std.random == null",
                "var bSpr: HSprite = b.spr;",
                "iceArrow",
                "var var258: Float = startX - curPx;",
                "b.shootFromWeapon(mainWeapon, cast 0);",
                "var glowColor2: Int",
            ),
            lambda: iceglow(
                icy(
                    ground._ground_support(
                        s.replace(
                            "playReleaseSfx(null, null, false, null, null)", "playReleaseSfx(null, null)"
                        )
                    )
                )
            ),
        ),
        (
            "selection-size-and-tween-adapters",
            (
                "function select(newDesc: NewItemDesc",
                "var var254: ((Dynamic) -> Void)",
                "var255 = var254;",
                'var46 = "ts_speedCursor";',
                "this.riDesc.alpha",
                "var guiById: haxe.ds.StringMap<Dynamic>",
            ),
            lambda: selblocks(selsizes(selscope(selectsize(keystrings(s))))),
        ),
        (
            "salvo-parameters-and-tier-values",
            (
                "function onSkillSuccess(i: tool.InventItem",
                "ArrowSalve",
                "magicArrow",
                "P_DmgSkl",
                "var var144: Float;",
                "var bSpr: HSprite;",
                "var var225: Float;",
                "var random4: Float;",
            ),
            lambda: (
                heromass(herolifetime(heromirror(heroranges(herosalvo(conv(s, number))))))
                if number is not None
                else None
            ),
        ),
        (
            "typed-legendary-room-and-point-loops",
            (
                "function generateLegendaries()",
                "var var244: Int;",
                "if (var213 <= 1 || pf.occupations",
                "var dhElementsCount5: Int;",
                "RoomLoot.LegendaryAltar",
                "var x: { function hasNext(): Bool;",
                "legendaryAltarBonus = -999.0;",
            ),
            lambda: legendreads(legendaries(s)).replace(
                "var x = new IntIterator", "var x: Iterator<Int> = new IntIterator"
            ),
        ),
    )


def _eligible(src):
    # Avoid conflicts with new temporaries and duplicate metadata.
    return bool(src and "@:analyzer(ignore)" not in src and not re.search(r"\b(?:ctl|rp)[A-Z]\w*", src))


def accepts_source(src):
    """Test only the source anchors, before computing image signatures."""
    if not _eligible(src):
        return False
    return any(all(marker in src for marker in markers) for _, markers, _ in _rules(src, None, None, ""))


# Each proposal has both a structural source guard and a paired-image guard.
# Keep this module opt-in. The manifest belongs to the caller.
def candidates(src, original, rebuilt, module="", *, walk=None, number=None):
    """Propose rewrites for a mismatch in a generated Haxe method.

    Requires complete paired records, including strict digests. The caller
    must recompile and validate changes, including their effects on callers.
    A recipe name is a suggestion and does not imply a successful match.
    """
    if not _eligible(src) or not original or not rebuilt or not original.get("ops") or not rebuilt.get("ops"):
        return
    if not original.get("type") or original["type"] != rebuilt.get("type"):
        return
    if original.get("reason") or rebuilt.get("reason"):
        return
    if not original.get("digest") or not rebuilt.get("digest"):
        return
    if original["digest"] == rebuilt["digest"]:
        return
    for label, markers, emit in _rules(src, original, rebuilt, module, walk, number):
        if not all(marker in src for marker in markers):
            continue
        try:
            candidate = emit()
        except (ValueError, IndexError, AttributeError):
            continue
        if candidate and candidate != src:
            yield label, re.sub(r"[ \t]+$", "", candidate, flags=re.MULTILINE)
