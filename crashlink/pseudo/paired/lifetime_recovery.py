"""Propose Haxe rewrites for local lifetimes and nested callbacks.

These patterns are specific to the generated source under test. They are not
general optimizations. Callers must rebuild, check the complete closure tree
and reject unrelated changes. The default decompiler never calls these rules.
"""

import re
import textwrap

from . import (
    channel_inputs,
    channels,
    traversal,
)
from . import checked_reads as crd
from . import ground_inputs as ground
from . import helper_bodies as hb
from . import input_calls as ic
from . import shape_recovery as sh
from .batch_inline import sink
from .guided_recovery import multictx, scoped_walk
from .shape_recovery import _eligible, compact, fixgrid, pivots, ranges


def adjusted(body, collapse=False):
    getter = set(re.findall(r"var (\w+): \(Void -> Dynamic\)", body))
    setter = set(re.findall(r"var (\w+): \(\(Dynamic\) -> Void\)", body))

    def get(m):
        if m[2] not in getter:
            return m[0]
        return m[1] + "function(): Dynamic { return " + m[3] + "; };"

    def put(m):
        if m[2] not in setter:
            return m[0]
        return m[1] + "function(" + m[3] + ": Dynamic): Void { " + m[4] + "; };"

    t = re.sub(
        r"^( +(?:var )?(\w+)(?:: \(Void -> Dynamic\))? = )\(\) -> ([\w.]+);$",
        get,
        body,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"^( +(?:var )?(\w+)(?:: \(\(Dynamic\) -> Void\))? = )\((\w+)\) -> ([^;\n]+);$",
        put,
        t,
        flags=re.MULTILINE,
    )
    if collapse:

        def lower(m):
            if m[1] not in getter:
                return m[0]
            return m[1]

        t = re.sub(r"\((\w+) == null \? null : \(\) -> cast\(\1\(\), Float\)\)", lower, t)

        def lower_branch(m):
            if m[2] not in getter:
                return m[0]
            return m[1] + m[3] + " = " + m[2] + ";"

        t = re.sub(
            r"^( +)if \((\w+) == null\) \{\s+(\w+) = null;\s*\} else \{\s+\3 = \(\) -> cast\(\2\(\), Float\);\s*\}",
            lower_branch,
            t,
            flags=re.MULTILINE,
        )
    return t


def direct(s):
    """Give the compiler the original getter and setter types."""
    s = re.sub(r"(\(\) -> )\(this\)\.", r"\1this.", s)
    t = adjusted(s, True)
    pair = re.compile(
        r"^( +)(?:var )?(\w+)(?:: \(Void -> Dynamic\))? = (function\(\): Dynamic \{ return [\w.]+; \});\n"
        r"\1(?:var )?(\w+)(?:: \(Void -> Float\))? = \2;\n"
        r"\1(?:var )?(\w+)(?:: \(\(Dynamic\) -> Void\))? = (function\(\w+: Dynamic\): Void \{ [^{}\n]+; \});\n"
        r"\1(?:var )?(\w+)(?:: \(\(Float\) -> Void\))? = \5;\n"
        r"\1((?:var )?(?:\w+)(?:: Tween)? = )?((?:\w+\.create_\()|(?:Tweenie\.inlineL357\(\w+, ))\4, \7, ([^\n]+)$",
        re.MULTILINE,
    )

    def move(m):
        indent, _, g, _, _, setter, _, assign, call, args = m.groups()
        if call.startswith("Tweenie.inlineL357"):
            z = re.fullmatch(r"([^,]+), ([^,]+), ([^,;]+)\);", args)
            if not z:
                return m[0]
            receiver = call.split("(")[1].split(",")[0]
            call = receiver + ".create_("
            args = z[1] + ", " + z[2] + ", null, " + z[3] + ");"
        return indent + (assign or "") + call + g + ", " + setter + ", " + args

    return pair.sub(move, t)


def typed_pairs(t):
    pat = r"^( +)(?:var (\w+): \(Void -> Dynamic\);\s*)?(?:var )?(\w+)(?:: \(Void -> Dynamic\))? = (function\(\): Dynamic \{ return [\w.]+; \});\s+(?:var )?(\w+)(?:: \(Void -> Float\))? = \3;\s+(?:var (\w+): \(\(Dynamic\) -> Void\);\s*)?(?:var )?(\w+)(?:: \(\(Dynamic\) -> Void\))? = (function\(\w+: Dynamic\)(?:: Void)? \{[^{}]{0,550}\});\s+(?:var \w+: \(\(Float\) -> Void\);\s*)?(\w+) = \7;\s+((?:(?:var )?\w+(?:: Tween)? = )?(?:\w+\.create_\(|Tweenie\.inlineL357\(\w+, ))\5, \9, "

    def f(m):
        if m[2] and m[2] != m[3] or m[6] and m[6] != m[7]:
            return m[0]
        return m[1] + m[10] + m[4] + ", " + m[8] + ", "

    return re.sub(pat, f, t, flags=re.MULTILINE)


def direct_tween(t):
    return re.sub(
        r"Tweenie\.inlineL357\((\w+), (function\(\): Dynamic \{ return [\w.]+; \}, function\(\w+: Dynamic\)(?:: Void)? \{[^{}]+\}, [^,\n]+, [^,\n]+), ([^,\n;]+)\);",
        r"\1.create_(\2, null, \3);",
        t,
    )


def void_events(t):
    return re.sub(r"(\.(?:onEnd|onUpdate) = )\(\) -> ([^{}\n;]+);", r"\1function(): Void { \2; };", t)


def typed_callbacks(s):
    return void_events(direct_tween(typed_pairs(direct(s))))


def tween_target(s):
    return (
        s.replace("this.tweensBack[i] = _tween;", "this.tweensBack[i] = t;")
        .replace("_tween.onUpdate", "t.onUpdate")
        .replace("_tween.onEnd", "t.onEnd")
    )


def tween_scope(t):
    t = t.replace("        var _tween: Tween;\n", "").replace("        var t: Tween;\n", "")
    return re.sub(
        r"^            _tween = (cTw4?\.create_)",
        r"            var t = \1",
        t.replace("            t = _tween;\n", "").replace(
            "                _tween = cTw", "                var _tween = cTw"
        ),
        flags=re.MULTILINE,
    )


def scoped(t):
    return re.sub(
        r"^( +)var (\w+): Int = (.*);\n\1for \((\w+) in 0\.\.\.\2\)",
        r"\1for (\4 in 0...\3)",
        t,
        flags=re.MULTILINE,
    )


def gui_key(s):
    fresh = crd._names(s)

    def f(m):
        if m[4].count(m[3]) != 1:
            return m[0]
        ref = fresh("rpGuiKey")
        return m[1] + "var " + ref + " = " + m[3] + ";\n" + m[1] + m[2] + ref + m[4].replace(m[3], ref)

    return re.sub(
        r'^( +)([^\n]*Data\.gui\.byId\.get\()("[^"]+")(\)[^\n]*\n(?: +.*\n){1,3}? +throw "Castle - GUI [^"\n]+" \+ \3;)',
        f,
        s,
        flags=re.MULTILINE,
    )


def gui_sprite(s):
    def f(m):
        if m[3] + ".addChild(" not in m[5]:
            return m[0]
        return m[1] + m[6] + "\n" + m[1] + m[2] + "h2d.Object<Dynamic>" + m[4] + m[5].rstrip()

    return re.sub(
        r"^( +)((?:var )?(\w+): )h2d\.(?:Flow|Mask|Layers|Object)( = [^\n]+;\n\1(?:var )?\w+(?:: HSprite)? = new HSprite\([^\n]+;\n)((?:[^\n]*\n){2,15}?)\1(var \w+: Null<Bool> = null;)",
        f,
        s,
        flags=re.MULTILINE,
    )


def gui(s):
    return gui_key(gui_sprite(s))


def achieve(t):
    t = re.sub(r'(\.achievements\.getTile\(Std\.string\(.*?\) \+ \(.*?\? "" : "Off"\)), 0,', r"\1, null,", t)
    return gui(t)


def achievement_blocks(s):
    p = r"^(    var \w+: EAchievement = EAchievement\.)"
    return (
        re.sub(p, r"    }\n    {\n\1", s, flags=re.MULTILINE)
        .replace("    }\n    {", "    {", 1)
        .rstrip()[:-1]
        + "    }\n}"
    )


def achievement_padding(s):
    return re.sub(
        r"^( +)var (\w+): Int = (Std.int\(this.get_pixelScale\(\) \* 3.0\));\n\1\2 = -\2;\n\1(\w+)\.set_paddingTop\(\2\);(\n[^;]+;\n[^;]+;\n\1)\2 = ",
        r"\1\4.set_paddingTop(-\3);\5var \2 = ",
        s,
        flags=re.MULTILINE,
    )


def smooth_blocks(t):
    return re.sub(r"^(    var zzSmooth\w+: Null<Bool> = null;)", r"    }\n    {\n\1", t, flags=re.MULTILINE)


def music(t):
    return (
        re.sub(r"var (\w+): Array<Dynamic> = musicChanged;\s+\1\[0\] = true;", r"musicChanged = true;", t)
        .replace("var musicChanged: Array<Dynamic> = [false];", "var musicChanged = false;")
        .replace("musicChanged[0]", "musicChanged")
    )


def music_position(t):
    return t.replace("    nameBossTxt.x = var81;", "    nameBossTxt.x = rpX;").replace(
        "    nameBossTxt.posChanged = true;",
        "    var rpX: Float = var81;\n    nameBossTxt.posChanged = true;",
        1,
    )


def stage(t):
    return re.sub(
        r"var (\w+): Int;\s+if \(Process\.(CUSTOM_STAGE_\w+) > 0\) \{\s+\1 = Process\.\2;\s+} else \{\s+\1 = (hxd.Window.*?);\s+}\s+(var \w+: Float = )\1 / ",
        r"\4(Process.\2 > 0 ? Process.\2 : \3) / ",
        t,
    )


def particle_defaults(t):
    return re.sub(
        r"(\.alloc\([^\n]+?), false, null, null\);", r"\1, (null : { var __alloc: Int; }), null);", t
    )


def pause_check(t):
    return t.replace(
        "if (this.kfs[this.cur] != null) {\n        if (this.kfs[this.cur].pause) {",
        "if (this.kfs[this.cur] != null && this.kfs[this.cur].pause) {",
    ).replace("        } else {\n            this.clb.alpha = 0.0;\n        }\n", "")


def forge_layout(t):
    a = t.index("    this.boxScroller =")
    t = t[:a] + scoped(sink(t[a:]))
    t = t.replace("    var zzSmooth1: Null<Bool> = null;\n", "").replace(
        "var choiceMask2: h2d.Mask",
        "var zzSmooth1: Null<Bool> = null;\n    var choiceMask2: h2d.Object<Dynamic>",
    )
    t = t.replace("var81.hero.inventory", "hero2.inventory").replace(
        "var101.hero.inventory", "hero3.inventory"
    )
    t = re.sub(
        r"var var1: Int = 0;\s+while \(true\) \{\s+var length2: Int = fs.length;\s+if \(var1 >= length2\) \{\s+break;\s+}\s+f = fs\[var1\];\s+var1\+\+;",
        r"for (f in fs) {",
        t,
    )
    t = (
        t.replace("cast(var47.fb.minWidth, Int);", "cast(fb2.minWidth, Int) >> 1;")
        .replace("(fbMinWidth >> 1)", "fbMinWidth")
        .replace("            pixelScale = var124.get_pixelScale;\n", "")
    )
    return pivots(t)


def investment_timer(t):
    a = t.index("var var25: Float = Math.ffloor")
    b = t.index("var23 = false;", a)
    t = t[:a] + "cd2._setCd(50331648, var91, false, null);\n        " + t[b:]
    t = t.replace(
        '"iconCell", 0, (null : libs.heaps.slib.TileFlipMode)', '"iconCell", 0, 0.0, 0.0, null'
    ).replace("if (0.0 < 0.05", "var rpMin = 0.0;\n    if (rpMin < 0.05")
    a = t.index("var root2: h2d.Layers")
    b = t.index("for (i in 0...20)", a)
    t = (
        t[:a]
        + "var t = this.root.globalToLocal(bar.localToGlobal(new h2d.col.Point(bar.padX + bar.innerWid * bar.primaryPos.to, bar.padY)));\n            "
        + t[b:]
    )
    t = (
        re.sub(r"var var19: Array<Dynamic> = assetsFxTile\._fxDotWhite;\s+", "", t)
        .replace("tY + var62.innerHei", "tY + innerHei2")
        .replace("pixelScale = var156.get_pixelScale;", "")
    )
    return t


def investment_color(t):
    t = t.replace("var var79: Float = ", "var rpBlend = 1.0;\n                var var79: Float = ")
    for x, z, a, b, c in [
        ("r", ">>> 16", 79, 41, 31),
        ("g", ">>> 8 & 255", 97, 43, 104),
        ("b", "& 255", 116, 45, 121),
    ]:
        t = t.replace("16777215 " + z + ";", "(((16777215 : UInt) " + z + ") : UInt);").replace(
            "(get2 " + z + ");", "((get2 " + z + ") : UInt);"
        )
        m = f"var{a} + (var{b} - var{a}) * 1.0"
        t = t.replace(m + " >", f"var{c} >").replace(m + ";", m[:-3] + "rpBlend;")
    return t


def report_fields(s):
    t = re.sub(r"^(    var .*?: [^\n]+) = (?:cast null|null|0);$", r"\1;", s, flags=re.MULTILINE)
    t = t.replace("var var22: Dynamic;", "var var22: haxe.Int64;").replace(
        "(cast (haxe.Int64.toStr(var22)) : String)", "haxe.Int64.toStr(var22)"
    )
    t = re.sub(
        r"^ +var53 = cast \{\};\n[\s\S]+?^ +obj.user = var53;",
        r"""            obj.user = {
                userId: u1UserId,
                itemProgress: cast var116,
                permanentItems: cast u1.itemMeta.permanentItems,
                bossRuneActivated: u1.bossRuneActivated,
                flags: u1.flags,
                deathMoney: u1.deathMoney,
                maxHealings: u1.itemMeta.getHealingsCount(),
                story: u1.story == null ? null : tool.ErrorHandler.prepareStoryObject(u1.story),
                heroSkin: u1.heroSkin,
                heroHeadSkin: u1.heroHeadSkin
            };""",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"^( +)if \(var45 == null\) \{\s+var46 = null;\s+\} else \{\s+var29 = Data.item.byId.get\(var45.itemId\);\s+if \(var29 == null\) \{\s+var126 = null;\s+\} else \{\s+var126 = (.*?);\n\s+}\s+var46 = .*?;\s+}\s+var116.push\(var46\);\s+continue;",
        r"""\1var116.push(var45 == null ? null : {
\1    item: Data.item.byId.get(var45.itemId) == null ? null : \2,
\1    isUnlocked: var45.unlocked,
\1    investedCells: var45.investedCells
\1});""",
        t,
        flags=re.MULTILINE,
    )
    return t


def adapts(t):
    return re.sub(
        r"\(cast Data.item.byId.get\(var45.itemId\) : (\{.+?\})\) == null",
        r"((cast Data.item.byId : haxe.ds.StringMap<\1>).get(var45.itemId)) == null",
        t,
    )


def report_record(s):
    # The cast must precede get(), otherwise the compiler adds an adapter.
    t = report_fields(s)
    match = re.search(
        r"\(cast \(cast Data\.item\.byId : (haxe.Constraints.IMap<Dynamic, Dynamic>)\).get\(var45.itemId\) : (\{ .*? \})\)\.id,",
        t,
    )
    if not match:
        return
    t = t.replace(
        "Data.item.byId.get(var45.itemId) == null",
        "(cast Data.item.byId.get(var45.itemId) : " + match[2] + ") == null",
    )
    t = t.replace(
        "(cast Data.item.byId : " + match[1] + ")",
        "({ var rtMap: " + match[1] + " = Data.item.byId; rtMap; })",
    )
    t = sink(t)
    t = re.sub(
        r"^( +)var116.push\(var45 == null \? null : \{\n +item: (.*?),\n +isUnlocked:.+?\n +investedCells:.+?\n +}\);",
        r"\1var116.push(var45 == null ? null : { item: \2, isUnlocked: var45.unlocked, investedCells: var45.investedCells });",
        t,
        flags=re.MULTILINE,
    )
    return "@:analyzer(ignore) " + adapts(t)


def smash_clock(s):
    t = ic.fold(sink(compact(direct(s))))
    t = t.replace(
        "this.waitForActionFrame[0] < this.kfs[this.cur].curFrame",
        "this.kfs[this.cur].curFrame > this.waitForActionFrame[0]",
    )
    t = t.replace(
        "    var var83: Float = (2.0 + Math.random() * 2.0) * this.cd.baseFps;",
        "    var rpClock = this.cd;\n    var var83: Float = (2.0 + Math.random() * 2.0) * rpClock.baseFps;",
    )
    return stage(pause_check(particle_defaults(t)))


def achievement_groups(t):
    # Each item reuses many of the same typed registers.
    t = achieve(t).replace(' : "Off"), null, (null : libs.heaps.slib.TileFlipMode)', ' : "Off")')
    if not re.search(
        r"^    var \w+: EAchievement = EAchievement\.", t, re.MULTILINE
    ) or not t.rstrip().endswith("}"):
        raise ValueError("no achievement groups")
    t = smooth_blocks(achievement_blocks(achievement_padding(t)))
    return t


def expand_walk(s, o, b, module, walk, grid=False):
    if not walk:
        raise ValueError("Traversal pattern required")
    t = multictx(hb.recover(s, o, b, module), module)
    if grid:
        t = sink(compact(fixgrid(t)))
    out, slices = traversal.restore(t, o, b, walk)
    if not slices:
        raise ValueError("No supported traversal")
    return trimowners(receivers(out))


def packed(s, o, b):
    return effect_locals(channel_inputs.recover(s, o["ops"], b["ops"], ""))


def nested_channels(t, o, b):
    def image(v):
        yield from v["ops"]
        for c in v.get("children", {}).values():
            yield from image(c)

    return channels.recover(t, "\n".join(image(o)), "\n".join(image(b)))


def receivers(t):
    starts = list(re.finditer(r"var (tr\d+_rtOwner0):Entity = this;", t))
    for k in range(len(starts) - 1, -1, -1):
        m = starts[k]
        end = starts[k + 1].start() if k + 1 < len(starts) else len(t)
        t = t[: m.start()] + t[m.start() : end].replace("(this : Entity)._level", m[1] + "._level") + t[end:]
    return t


def trimowners(t):
    return re.sub(
        r"^( +)var (\w+): Entity = this;\n((?:\1var \w+: [^\n]+\n){0,3}\1var tr\d+_\w+: level.LevelMap;)",
        r"\1\3",
        t,
        flags=re.MULTILINE,
    )


def anchorarray(t):
    return t.replace(
        "Array<Dynamic> = this.oneWayToDestroyCandidates",
        "Array<en.inter.BreakableOneWay> = this.oneWayToDestroyCandidates",
    ).replace(
        "(Void -> Array<Dynamic>) = () -> {\n    this._level.fx.playEnmAnim",
        "(Void -> Array<en.inter.BreakableOneWay>) = () -> {\n    this._level.fx.playEnmAnim",
    )


def anchorhit(t):
    a = t.index("if (this_ == null)", t.index("this.anchorBullet.onBulletHit = function"))
    b = t.index("this_.setAffectS(8, propsDuration);", a)
    return (
        t[:a]
        + """this_.bump((this_ == null ? this.dir : {
                var rpX = (this.cx + this.xr) * 24.0;
                (this_.cx + this_.xr) * 24.0 < rpX ? -1 : 1;
            }) * cast(inf.props.bump, Float), 0.1, null);
            this_.setAffectS(8, cast(inf.props.duration, Float));"""
        + t[b + len("this_.setAffectS(8, propsDuration);") :]
    )


def normdir(t):
    p = r"\{\s+var rpX = \(this.cx \+ this.xr\) \* 24.0;\s+\(this_.cx \+ this_.xr\) \* 24.0 < rpX \? -1 : 1;\s+\}"
    return re.sub(p, "((this.cx + this.xr) * 24.0 > (this_.cx + this_.xr) * 24.0 ? -1 : 1)", t)


def shield_slash(t):
    a = t.index("var var702: en.mob.Enforcer")
    b = t.index("if (Std.is(e1, en.Hero))", a)
    u = (
        t[:a]
        + """var a: tool.atk.AttackData = tool.atk.AttackUtils.createFromMobAndHit(this, inf.power, null, e1);
                if (a.isSuccess()) {
                    e1.bump(this.dir * cast(inf.props.bump, Float), 0.0, null);
                    e1.setAffectS(8, cast(inf.props.stunTime, Float));
                }
                """
        + t[b:]
    )
    u = re.sub(r"var aHitResult: HitResult = a.hitResult;\s+res = a.hitResult;", r"res = a.hitResult;", u)
    u = re.sub(
        r"var e1Cx5: Int = e1.cx;\s+var dir4: Int = this.dir;\s+var33 = 2;\s+x = e1Cx5 - dir4 \* 2;",
        r"x = e1.cx - this.dir * 2;",
        u,
    )
    return u


def shield_limit(t):
    a = t.index("var dir5: Int = this.dir;")
    b = t.index("x = var87(var736, x);", a)
    return (
        t[:a]
        + "x = var87(this.dir == -1 ? pf.left : pf.left + pf.wid - 1, x);"
        + t[b + len("x = var87(var736, x);") :]
    )


def fixcolor(t):
    return re.sub(r"\(\(\((\d+) (>>> 16|>>> 8 & 255|& 255)\) : UInt\)", r"((((\1 : UInt) \2) : UInt)", t)


def position_read(t):
    return re.sub(
        r"^( +)(?:var )?(\w+)(?:: Float)? = this\.cx \+ this\.xr;\n\1([^\n]+ < )\2 \* 24\.0 \?",
        r"\1var rpPosX = (this.cx + this.xr) * 24.0;\n\1\3rpPosX ?",
        t,
        flags=re.MULTILINE,
    )


def heading(t):
    p = r"^( +)var (\w+): Int;\n\1if \((\w+) == null\) \{\s+\2 = (\w+)\.dir;\s+} else \{\s+var (\w+): Float = \4\.cx \+ \4\.xr;\s+\2 = \(\(\3\.cx \+ \3\.xr\) \* 24\.0 < \5 \* 24\.0 \? -1 : 1\);\s+}"
    return re.sub(
        p,
        r"\1var \2 = \3 == null ? \4.dir : ((\4.cx + \4.xr) * 24.0 > (\3.cx + \3.xr) * 24.0 ? -1 : 1);",
        t,
        flags=re.MULTILINE,
    )


def half_height(t):
    p = r"^( +)((?:var )?\w+(?:: Float)? = \w+\.cx \+ \w+\.xr - [^;\n]+;\n(?:\1var \w+: Float;\n)?\1[^\n;]+0\.020833333333333332 [^;\n]+;)"
    fresh = crd._names(t)

    def f(m):
        n = fresh("rpHalf")
        return (
            m[1] + "var " + n + " = 0.020833333333333332;\n" + m[1] + m[2].replace("0.020833333333333332", n)
        )

    return re.sub(p, f, t, flags=re.MULTILINE)


def tagfor(t):
    p = r"^( +)var (\w+): Int = 0;\n\1while \(true\) \{\s+var (\w+): Int = (\w+).length;\s+if \(\2 >= \3\) \{\s+break;\s+}\s+var (\w+): Int = \4\[\2\];\s+\2\+\+;"
    return re.sub(p, r"\1for (\5 in \4) {", t, flags=re.MULTILINE)


def melee_contact(t):
    a = (
        t.index("                var var687: Int;")
        if "                var var687: Int;" in t
        else t.index("var var687: Int;")
    )
    b = t.index("__lam0.bump(var707, var713, null);", a)
    return (
        t[:a]
        + "__lam0.bump((__lam0 == null ? this.dir : ((this.cx + this.xr) * 24.0 > (__lam0.cx + __lam0.xr) * 24.0 ? -1 : 1)) * cast(inf.props.bump, Float), -0.1 * cast(inf.props.bump, Float), null);"
        + t[b + len("__lam0.bump(var707, var713, null);") :]
    )


def attack_memory(t):
    return re.sub(
        r"var (attackDealtMemory\d+): \{[^{}\n]+\}(?: = this.attackDealtMemory;|;\s+\1 = this.attackDealtMemory;)\s+\1\.",
        r"this.attackDealtMemory.",
        t,
    )


def spike_frames(t):
    a = t.index("var diffLayer2:", t.index("this.skewTimer = 0.0;"))
    b = t.index("var43.tcy = var8.getGroundY(baseX, baseY);", a)
    return (
        t[:a]
        + """var baseX = this.diffLayer == 0 ? this.aTarget.cx : this.cx;
        var baseY = this.diffLayer == 0 ? this.aTarget.cy : this.cy;
        this.tcy = (this._level == null ? null : this._level.map).getGroundY(baseX, baseY);"""
        + t[b + len("var43.tcy = var8.getGroundY(baseX, baseY);") :]
    )


def spike_rotation(t):
    t = (
        t.replace("var var73: Int = this.right + 1;", "")
        .replace("this.left...var73", "this.left...this.right + 1")
        .replace("var78 = var77.tcy + 1;", "")
        .replace("hasColl(tcx, var78)", "hasColl(tcx, tcy2 + 1)")
    )
    t = (
        t.replace(
            "if (eName == null || 0 < 0",
            "var rpRandom:Int->Int = null;\n                    var rpFrame = 0;\n                    if (eName == null || rpFrame < 0",
        )
        .replace("frames.length <= 0", "frames.length <= rpFrame")
        .replace("(null == null ? Std.random : null)", "(rpRandom == null ? Std.random : rpRandom)")
    )
    a = t.index("if (Main.ME != null && Main.ME.options.noBlood")
    b = t.index("if (var111)", a)
    t = (
        t[:a]
        + """if (Main.ME == null || Main.ME.options.noBlood != false) {
                        var lib = Assets.gameElements;
                        var id = eName + "_noblood";
                        if (id == null || eFrame < 0 || !lib.groups.exists(id)) {
                            var111 = false;
                        } else {
                            get2 = lib.groups.get(id);
                            var111 = eFrame < get2.frames.length && get2.frames[eFrame] != null;
                        }
                    } else {
                        var111 = false;
                    }
                    """
        + t[b:]
    )
    for v in ("var41", "var125"):
        t = t.replace(
            "if (" + v + " == null) {",
            "var rpSmooth:Null<Bool> = null;\n                        var rpParent:h2d.Object<Dynamic> = null;\n                        if ("
            + v
            + " == null) {",
        )
    t = re.sub(
        r"if \(null != null\) \{\s+null.addChild\(e\);",
        "if (rpParent != null) {\n                            rpParent.addChild(e);",
        t,
    )
    t = re.sub(
        r"if \(null != null\) \{\s+e.smooth = null;",
        "if (rpSmooth != null) {\n                            e.smooth = rpSmooth;",
        t,
    )
    t = (
        t.replace("var143._level.scroller", "var144.scroller")
        .replace("(var155.tcy + 1)", "(tcy3 + 1)")
        .replace("var var165: Float = Math.random()", "var rpRot = -1.57 + Math.random()")
        .replace(
            "0.2;\n                var var172: Float = Std.random(2) * 2 - 1;",
            "0.2 * (Std.random(2) * 2 - 1);",
        )
        .replace("-1.57 + var165 * var172", "rpRot")
    )
    return re.sub(
        r"if \(e2.cx >= this.left && this.right >= e2.cx\) \{\s+if \(e2.cy != this.tcy && !\(e2.cy == this.tcy - 1 && e2.yr >= 0.33\)\) \{\s+continue;\s+}",
        r"if (e2.cx >= this.left && e2.cx <= this.right && (e2.cy == this.tcy || e2.cy == this.tcy - 1 && e2.yr >= 0.33)) {",
        t,
    )


def effect_types(t):
    t = re.sub(r"^( +var (?:i?rnd\d*|sfxFunction\d*): .*?)\?Null<Bool>", r"\1?Bool", t, flags=re.MULTILINE)
    t = t.replace("?Bool, ?Null<Float>, Null<Float>) -> Void", "?Bool, ?Float, Null<Float>) -> Void")
    return t


def pow_local(t):
    fresh = crd._names(t)
    return re.sub(
        r"^( +)(.*?= MLib.toRad;)\n(?= +.*?= MLib.sMod;)",
        lambda m: m[0] + m[1] + "var " + fresh("rpPower") + " = Math.pow;\n",
        t,
        flags=re.MULTILINE,
    )


def effect_locals(t):
    t = effect_types(t)
    t = pow_local(t)
    return t


def effect_temporaries(t):
    t = re.sub(
        r"^( +)var (pT\d*): h2d.Tile;\n\1\2 = p.t;\n\1(p.scale[XY] = [^\n]+?)p.t\.",
        r"\1var \2 = p.t;\n\1\3\2.",
        t,
        flags=re.MULTILINE,
    )
    return re.sub(
        r"^( +)var (pScaleX\d*): Float;\n\1\2 = p.scaleX;\n\1p.scaleX \*= ",
        r"\1var \2 = p.scaleX;\n\1p.scaleX = \2 * ",
        t,
        flags=re.MULTILINE,
    )


def white_particles(t):
    t = re.sub(
        r"^( +)var (\w+): Float;\n\1\2 = (x \+ d \* 40.0 \* irnd\(1, 1, true\));\n\1p = fx\.allocTop\(fxDotWhite, \2, ",
        r"\1p = fx.allocTop(fxDotWhite, \3, ",
        t,
        flags=re.MULTILINE,
    )
    t = (
        t.replace("time *= 2.0;", "var rpFrequency = time * 2.0;")
        .replace("cos(time)", "cos(rpFrequency)")
        .replace("sin(time)", "sin(rpFrequency)")
    )
    return t


def norefs(t):
    return re.sub(
        r"^ +var (\w+): hl\.Ref<Bool> = new hl.Ref\((\w+)\);\n",
        lambda m: "" if len(re.findall(r"\b" + m[1] + r"\b", t)) == 1 else m[0],
        t,
        flags=re.MULTILINE,
    )


def boolean_arguments(t):
    return re.sub(
        r"^( +)(?:var )?(\w+)(?:: Bool)? = true;\n\1([^\n]*?\bi?rnd\([^\n;]*?, )\2\)",
        r"\1\3true)",
        norefs(t),
        flags=re.MULTILINE,
    )


def eye_receiver(t):
    t = (
        t.replace("this.eyeDir * 4.0", "(this : tool.HeroHead).eyeDir * 4.0")
        .replace("0.6 * this.hero.spr.alpha", "0.6 * (this : tool.HeroHead).hero.spr.alpha")
        .replace("p.a = var446 * heroSpr.alpha;", "p.a = var446 * alpha2;")
    )
    t = re.sub(
        r"var var352: Float = (.*?);\s+var var357: Float = var352 \+ (.*?);\s+var var360: Float = (.*?);\s+p = fxClass.allocBgNormal\(fxDotWhite, var357, var360",
        r"p = fxClass.allocBgNormal(fxDotWhite, \1 + \2, \3",
        t,
    )
    return t


def spines(t):
    t = spike_rotation(spike_frames(tagfor(half_height(heading(t)))))
    return t.replace("var41 = eFrame;", "var var41:Null<Int> = eFrame;").replace(
        "eFrame < get2.frames.length", "get2.frames.length > eFrame"
    )


def shield(t, o, b):
    t = nested_channels(sink(position_read(t)), o, b)
    t = fixcolor(shield_limit(shield_slash(t)))
    t = t.replace("    var var33: Int;\n    while", "    while").replace(
        "if (var757 == -1) {", "var var33: Int;\n                if (var757 == -1) {"
    )
    return t.replace("var life2: Int = this.life;", "").replace("if (life2 > 0", "if (this.life > 0")


def blade(t):
    t = anchorarray(t).replace("Void -> Array<Dynamic>", "Void -> Array<en.inter.BreakableOneWay>")
    return normdir(anchorhit(t))


def screen_receiver(t):
    t = t.replace("cos = Math.cos;", "cos = Math.cos;\n            var rpOwner = this;")
    t = t.replace("if (this.fxPool != null && frame", "if ((this : KillQueenCinem).fxPool != null && frame")
    t = t.replace("var89.curLevel.fx.makeFxTile", "curLevel2.fx.makeFxTile").replace(
        '"fxDotLarge", 0.0, 0.0, null, null', '"fxDotLarge", null, null'
    )
    t = re.sub(
        r"var var256: Float = (.*?);\s+var var261: Float = (.*?);\s+p = this.fxPool.alloc\(this.fxSbAdd, makeFxTile2, centerX - var256, centerY - var261,",
        r"var rpX = centerX - \1;\n                var rpY = centerY - \2;\n                p = rpOwner.fxPool.alloc(rpOwner.fxSbAdd, makeFxTile2, rpX, rpY,",
        t,
    )
    return t.replace("var pFps2: Float = p.fps;", "var pFps2: Float = pFps;").replace(
        "var350 * pFps2 < 0.0", "var353 < 0.0"
    )


def screen_layers(t):
    t = t.replace("case 0, 1, 3, 4, 5, 6:", "case 0:\n            case 1:")
    z = t.rindex("\n        }")
    return t[:z] + "".join("\n            case " + str(k) + ":" for k in range(3, 7)) + t[z:]


def screen_particle(t):
    return screen_layers(
        screen_receiver(t).replace('"fxDotLarge", null, null', '"fxDotLarge", (null : Int -> Int), null')
    )


def current_frame(t):
    return t.replace("        var cur2: Int = this.cur;\n", "").replace("switch (cur2)", "switch (this.cur)")


def void_queue(t):
    return re.sub(
        r'(gc\.cm\.__add(?:Parallel)?\()\(\) -> (.+?)(, \d+, (?:null|"[^"]+")\);)$',
        r"\1function(): Void { \2; }\3",
        t,
        flags=re.MULTILINE,
    )


def zoom(t, m):
    for z in hb._DECL.finditer(m):
        if (
            z[2] == "arg0: Viewport, var1: Dynamic"
            and z[3] == "Void"
            and z[4].strip() == "arg0.set_zoom(cast(var1, Float));"
        ):
            t = re.sub(
                r"\(" + z[1] + r"\)\.bind\((\w+), _\)",
                r"function(rpZoom: Dynamic): Void { \1.set_zoom(cast(rpZoom, Float)); }",
                t,
            )
    return t


def blood(t):
    p = r"^( +)var (\w+): Int = \((gameHero\d*) == null \? this.dir : \(\(\3.cx \+ \3.xr\) \* 24.0 < \(this.cx \+ this.xr\) \* 24.0 \? -1 : 1\)\);\n\1([^\n]+(?:\.bloodHitFree\([^\n]+, -|\.bump\())\2"
    return re.sub(
        p,
        r"\1\4(\3 == null ? this.dir : ((this.cx + this.xr) * 24.0 > (\3.cx + \3.xr) * 24.0 ? -1 : 1))",
        t,
        flags=re.MULTILINE,
    )


def herobump(t):
    a = re.search(
        r"^([ ]+)var (gameHero\d*): Entity = this\._level\.game\.hero;\n\1var (gameHero\d*): en.Hero = (?:this\._level\.game\.hero|\w+);",
        t,
        re.MULTILINE,
    )
    if not a:
        return t
    key = a[2]
    b = t.index(a[3] + ".bump(", a.end())
    c = t.index(";", b)
    return (
        t[: a.end()]
        + "\n"
        + a[1]
        + a[3]
        + ".bump(("
        + key
        + " == null ? this.dir : ((this.cx + this.xr) * 24.0 > ("
        + key
        + ".cx + "
        + key
        + ".xr) * 24.0 ? -1 : 1)) * (1.0 + Math.random() * 0.19999999999999996), -(0.2 + Math.random() * 0.3), null)"
        + t[c:]
    )


def amazon(t):
    p = "    if (!this.inFirstBossFight && !this.inSecondBossFight) {\n"
    a = t.index(p, t.index("gc.cm.__beginNewQueue();"))
    b = t.index("\n    } else {\n", a)
    c = t.index("\n    }\n", b + 13)
    return (
        t[:a]
        + "    if (this.inFirstBossFight || this.inSecondBossFight) {\n"
        + t[b + len("\n    } else {\n") : c]
        + "\n    } else {\n"
        + t[a + len(p) : b]
        + t[c:]
    )


def hover_direction(t):
    t = re.sub(
        r"var focusedActiveCx: Int = this.focusedActive.cx;\s+var var233: Int = [^;]+;\s+move2.goto\(focusedActiveCx - var233 \* 2,",
        r"move2.goto(this.focusedActive.cx - (focusedActive3 == null ? this.dir : ((this.cx + this.xr) * 24.0 > (focusedActive3.cx + focusedActive3.xr) * 24.0 ? -1 : 1)) * 2,",
        t,
    )
    return t.replace(
        "(focusedActive4.cx + focusedActive4.xr) * 24.0 < (this.cx + this.xr) * 24.0",
        "(this.cx + this.xr) * 24.0 > (focusedActive4.cx + focusedActive4.xr) * 24.0",
    ).replace(
        "rpData.setF64(rpSlot << 3, 0.0);",
        "var rpValue = 0.0;\n            rpData.setF64(rpSlot << 3, rpValue);",
    )


def hover_storage(t):
    return t.replace(
        "var hoverRatio: Array<Float> = [0.0];",
        "var rpData = new hl.Bytes(8);\n            var rpSlot = 0;\n            rpData.setF64(rpSlot << 3, 0.0);\n            rpSlot++;\n            var hoverRatio: Array<Float> = cast hl.types.ArrayBase.allocF64(rpData, 1);",
    )


def hover_tween(t):
    a = t.index("var life2: Int = this.life;", t.index("_tween.onUpdate ="))
    b = t.index("};\n            var audioTmp2", a)
    c = t.index("this.colorize(1118481", a)
    d = t.index("\n", t.index("this.dy = 0.3", c))
    u = (
        t[:a]
        + """if (this.life <= 0 || this.destroyed) {
                        this.tw.terminate_(function(): Dynamic { return hoverRatio[0]; }, function(rpSet:Dynamic):Void { hoverRatio[0] = cast(rpSet,Float); }, false);
                    } else {
                        """
        + t[c:d]
        + "\n                    }\n            "
        + t[b:]
    )
    return (
        u.replace(
            "if (this.onDirChange != null && this.dir != 1)",
            "var rpDir = 1;\n            if (this.onDirChange != null && this.dir != rpDir)",
        )
        .replace("this.onDirChange(1);", "this.onDirChange(rpDir);")
        .replace("this.dir = 1;", "this.dir = rpDir;")
    )


def queue_callbacks(t):
    return re.sub(
        r'((?:\w+\.)?cm\.__add(?:Parallel)?\()\(\) -> (.+?)(, \d+, (?:null|"[^"]+")\);)$',
        r"\1function(): Void { \2; }\3",
        t,
        flags=re.MULTILINE,
    )


def equal_slopes(t):
    # Fold only the two identical slope checks
    pat = r"^( +)if \((\w+\.hasColl\([^\n]+\))\) \{\n((?:\1    [^\n]+\n){1,10}?)\1    if \((\w+ >= groundYr\w* && \w+\.dy == 0.0)\) \{\n\1        (\w+) = true;\n\1    } else \{\n(.*?)\n\1    }\n\1} else \{\n(.*?)\n\1}"

    def f(m):
        pad, cond, head, ok, var, a, b = m.groups()
        if textwrap.dedent(a) != textwrap.dedent(b):
            return m[0]
        return (
            pad
            + "if ("
            + cond
            + " && {\n"
            + head
            + pad
            + "    "
            + ok
            + ";\n"
            + pad
            + "}) {\n"
            + pad
            + "    "
            + var
            + " = true;\n"
            + pad
            + "} else {\n"
            + b
            + "\n"
            + pad
            + "}"
        )

    return re.sub(pat, f, t, flags=re.MULTILINE | re.DOTALL)


def ground_expression(t):
    def f(m):
        pad, pre, owner = m.groups()
        return (
            pad
            + "if ("
            + pre
            + " && "
            + owner
            + ".yr >= ("
            + owner
            + "._level == null ? null : "
            + owner
            + "._level.map).getGroundYr("
            + owner
            + ".cx, "
            + owner
            + ".cy, "
            + owner
            + ".xr, "
            + owner
            + ".yr) && "
            + owner
            + ".dy == 0.0) {"
        )

    t = re.sub(
        r"^( +)if \((\w+\.hasColl\([^\n]+\)) && \{\n +var \w+: Float = (\w+)\.yr;\n[\s\S]{1,600}?\n\1}\) \{",
        f,
        t,
        flags=re.MULTILINE,
    )
    return t


def scene_change(t):
    return re.sub(
        r"^( +)nameBossTxt.posChanged = true;\n\1nameBossTxt.x = (\w+);",
        r"\1var rpX: Float = \2;\n\1nameBossTxt.posChanged = true;\n\1nameBossTxt.x = rpX;",
        t,
        flags=re.MULTILINE,
    )


def hero_position(t):
    p = r"^( +)var gameHero: en.Hero = arg0Boss\._level.game.hero;.*?\1gameHero\.setPosCase\(var77, var79.y \+ marker2.cy, null, null\);"

    def f(m):
        if "var69.x + marker2.cx;" not in m[0] or len(m[0]) > 1550:
            return m[0]
        room = "(arg0Boss._level == null ? null : (arg0Boss._level == null ? null : arg0Boss._level.map).getRoomAt(arg0Boss.cx, arg0Boss.cy))"
        return (
            m[1]
            + "arg0Boss._level.game.hero.setPosCase("
            + room
            + ".x + marker2.cx, "
            + room
            + ".y + marker2.cy, null, null);"
        )

    return re.sub(p, f, t, flags=re.MULTILINE | re.DOTALL)


def boss_position(t):
    p = r"^( +)if \(arg0Boss\._level == null\) \{\n\1    var118 = null;.*?\1var32\.setPosCase\(var126, var128.y \+ marker2.cy, null, null\);"

    def f(m):
        room = "(arg0Boss._level == null ? null : (arg0Boss._level == null ? null : arg0Boss._level.map).getRoomAt(arg0Boss.cx, arg0Boss.cy))"
        return (
            m[1] + "var32.setPosCase(" + room + ".x + marker2.cx, " + room + ".y + marker2.cy, null, null);"
        )

    return re.sub(p, f, t, flags=re.MULTILINE | re.DOTALL)


def boss_scope(t):
    t = re.sub(
        r"^( +)(if \(arg0Boss\._level == null\) \{\n\1    var90 = null;[\s\S]*?\1arg0Boss.setPosCase\(var98, var100.y \+ marker.cy, null, null\);)",
        lambda m: m[1] + "{\n" + textwrap.indent(m[0], "    ") + "\n" + m[1] + "}",
        t,
        flags=re.MULTILINE,
    )
    return t


def bounds(t):
    return t.replace(
        "var i: Int = 0;\n    var c: UpgradeCell;\n    while (i < 100) {\n        i++;\n        c = new UpgradeCell",
        "for (i in 0...100) {\n        var c = new UpgradeCell",
    )


def cell_scene(t):
    if "__dcNp" in t:
        t = empty_cells(t)
        t = re.sub(
            r"(var (curLevel\d*): pr.Level = (\w+).curLevel;\s+)\3.curLevel.scroller", r"\1\2.scroller", t
        )
    return t


def empty_cells(t):
    t = re.sub(r"^    var __dcN[ps]: [^\n]+\n", "", t, flags=re.MULTILINE)

    def f(m):
        return (
            m[1]
            + "var __dcNs: Null<Bool> = null;\n"
            + m[1]
            + "var __dcNp: Null<h2d.Object<Dynamic>> = null;\n"
            + m[0]
        )

    return re.sub(
        r"^( +)if \(\w+ == null\) \{(?=\n\1    \w+ = 0.0;\n(?:[^\n]+\n){5,9}\1var blueGlow: HSprite)",
        f,
        t,
        flags=re.MULTILINE,
        count=1,
    )


def heal(t):
    return t.replace(
        "this.hero.heal.bind(heroHealAmount)", "function(): Void { this.hero.heal(heroHealAmount); }"
    ).replace(
        "this.hitQueenFor.bind(queenDmgAmount)", "function(): Void { this.hitQueenFor(queenDmgAmount); }"
    )


def carry_signal(t):
    return re.sub(
        r'var var5: \(Void -> Void\) = function\(\): Void \{\s+\(this.cm.signal\)\("anim"\);\s+};',
        'var rpSignal = this.cm.signal;\n        var var5 = function(): Void { rpSignal("anim"); };',
        t,
    )


def uid(t):
    fresh = crd._names(t)
    return re.sub(
        r"^( +)hxbit.Serializer.SEQ << 24;\n\1hxbit.Serializer.UID\+\+;",
        lambda m: (
            m[1] + "var " + fresh("rpUid") + " = (hxbit.Serializer.SEQ << 24) | ++hxbit.Serializer.UID;"
        ),
        t,
        flags=re.MULTILINE,
    )


def throw_lock(t):
    return re.sub(
        r"var (\w+): Array<Dynamic> = tLocked;\s+\1\[0\] = (true|false);",
        r"tLocked = \2;",
        t.replace("var tLocked: Array<Bool> = [false];", "var tLocked = false;").replace(
            "tLocked[0]", "tLocked"
        ),
    )


def pitch(t):
    t = t.replace(
        "var dHardy: tool.DecisionHelper<Dynamic> = new tool.DecisionHelper(",
        "var dHardy = new tool.DecisionHelper<en.mob.ThrowableMushroom>(",
    )
    t = t.replace(
        "tool.DecisionHelper.DecisionElement<Dynamic> = dHardy.",
        "tool.DecisionHelper.DecisionElement<en.mob.ThrowableMushroom> = dHardy.",
    )
    return t.replace("var groupId: String = this.rockSprite.group.id;", "").replace(
        "bSpr.set(null, groupId, 0);", "bSpr.set(null, this.rockSprite.group.id, 0);"
    )


def throw_inputs(t):
    t = t.replace(
        "dHardy.all[var190].item;", "var rpEntry: en.mob.ThrowableMushroom = dHardy.all[var190].item;"
    ).replace(
        "(arg0THardy.cx + arg0THardy.xr) * 24.0 < (this.cx + this.xr) * 24.0",
        "(this.cx + this.xr) * 24.0 > (arg0THardy.cx + arg0THardy.xr) * 24.0",
    )
    return t.replace(
        "bSpr.set(null, this.rockSprite.group.id, 0);", "bSpr.set(null, this.rockSprite.group.id);"
    )


def stretch(t):
    a = t.index("var get3: (Void -> Dynamic) = function(): Dynamic { return this.plantStretch; };")
    b = t.index("return _tween;", a)
    return (
        t[:a]
        + """var _tween = arg0Tw.create_(function(): Dynamic { return this.plantStretch; }, function(_setV: Dynamic): Void { this.plantStretch = cast(_setV, Float); }, null, 1.2, TType.TEase, (get2 == null ? 0.0 : get2.frames) / this.cd.baseFps * 1000.0);
        """
        + t[b:]
    )


def fire_receiver(t):
    a = t.index("var pool2:")
    b = t.index("var heroHead:", a)
    return t[:a] + "var rpOwner = this;\n        " + t[a:b].replace("this.", "rpOwner.") + t[b:]


def pool_reads(t):
    t = t.replace(
        "if (rpOwner.eye != null && rpOwner.eye.visible", "if (this.eye != null && this.eye.visible"
    )
    t = re.sub(
        r"var pool(\d): ParticlePool = rpOwner.pool;\s+var headAddSb\1: HSpriteBatch = rpOwner.headAddSb;\s+p = pool\1.alloc\(headAddSb\1,",
        r"p = rpOwner.pool.alloc(rpOwner.headAddSb,",
        t,
    )
    t = re.sub(
        r"var heroHeadPool: ParticlePool = heroHead.pool;.*?p = heroHeadPool.alloc\(heroHeadHeadAddSb, fxDotWhite, var779, 1.0 \+ var784,",
        r"p = heroHead.pool.alloc(heroHead.headAddSb, fxDotWhite, rnd(0.0, 1.7, true) + heroHead.eyeDir * 4.0, 1.0 + rnd(0.0, 1.7, true),",
        t,
        flags=re.DOTALL,
    )
    return t.replace("var alpha2: Float = heroSpr.alpha;", "")


def fire_timer(t):
    a = t.index("var var134: Float = Math.ffloor")
    b = t.index("var25 = false;", a)
    return t[:a] + "cd2._setF(1027604480, var130, false);\n        " + t[b:]


def dirt_particles(t):
    return re.sub(
        r"^( +)var pool([234]): ParticlePool = rpOwner.pool;[\s\S]{120,700}?\n\1((?:var )?p(?:: HParticle)? = )pool\2.alloc\(headAddSb\2, fxDirt, \w+,",
        r"\1\3rpOwner.pool.alloc(rpOwner.headAddSb, fxDirt, (rpOwner.forcedPos != null ? 1 : rpOwner.hero.dir * (Assets.checkBackFrames(rpOwner.hero.spr, 1) ? -1 : 1)) * rnd(0.0, 3.0),",
        t,
        flags=re.MULTILINE,
    )


def jump_effect(t):
    t = re.sub(
        r"var fx2: Fx = this._level.fx;\s+var8 = (.*?);\s+var var25: LevelMap = (.*?);\s+fx2.khRaiseStones\(this, var8, \(var25\.",
        r"this._level.fx.khRaiseStones(this, \1, (\2.",
        t,
    )
    return re.sub(
        r"if \(super\.get_mvWalk\(\)\.curJump == null && !this\.cd\.fastCheck\.exists\(-1518338048\)\) \{\s+var201 = false;\s+} else \{\n(.*?)var201 = !var176;\s+}",
        r"if (super.get_mvWalk().curJump != null || this.cd.fastCheck.exists(-1518338048)) {\n\1var201 = !var176;\n    } else {\n        var201 = false;\n    }",
        t,
        flags=re.DOTALL,
    )


def hand_extent(t):
    a = t.index("var clamp:")
    b = t.index("var lastHandX:")
    c = t.index("var tracked:", b)
    t = t[:a] + t[b:c] + "        " + t[a:b] + t[c:]
    t = re.sub(r"var (width|height)\d+: Int = (pT\d*)\.\1;\s+", r"", t)
    return t.replace("n = 2;", "var rpCount = 2;").replace("while (i < n) {", "while (i < rpCount) {", 1)


def jump_clock(t):
    return (
        t.replace("    var var8: Float;\n", "")
        .replace("var8 = 0.12", "var var8 = 0.12")
        .replace("var8 = 0.01", "var var8 = 0.01")
    )


def hand_receiver(t):
    return t.replace("tracked.lastHand", "this.lastHand").replace("tracked.get_hand", "this.get_hand")


def charge_speed(t):
    return re.sub(
        r"^( +)(play2.stack\[play2.stack.length - 1\].speed) = (\w+.anim.length \* .*?);",
        r"\1var rpSpeed = \3;\n\1\2 = rpSpeed;",
        t,
        flags=re.MULTILINE,
    )


def frenzy_fields(t):
    t = charge_speed(t).replace("this.dir, false, 90, 1.0, atk", "this.dir, null, 90, 1.0, atk")
    a = t.index("var var16: Float;", t.index("var var41: en.mob.Medusa = this;"))
    b = t.index("var41.sightConeHeight = var16;", a)
    t = (
        t[:a]
        + "var41.sightConeHeight = var36 < 0.0 ? 0.0 : (propsHeight < var36 ? propsHeight : var36);"
        + t[b + len("var41.sightConeHeight = var16;") :]
    )
    a = t.index("if (gameHero == null) {")
    b = t.index("var40.frenzyDirToHero = var41;", a)
    t = (
        t[:a]
        + """var40.frenzyDirToHero = gameHero == null ? this.dir : ((this.cx + this.xr) * 24.0 > (gameHero.cx + gameHero.xr) * 24.0 ? -1 : 1);"""
        + t[b + len("var40.frenzyDirToHero = var41;") :]
    )
    return t.replace("var var7 = gameHero == null ?", "var42.frenzyDirToHero = gameHero == null ?").replace(
        "var42.frenzyDirToHero = var7;", ""
    )


def suffix_array(t):
    return t.replace(
        "var frenzyFollowUpAnimSuffixes2: Array<Dynamic> = this.frenzyFollowUpAnimSuffixes;",
        "var frenzyFollowUpAnimSuffixes2 = this.frenzyFollowUpAnimSuffixes;",
    )


def announce(t):
    t = re.sub(r"var (announced\d*): Array<Bool> = \[false\];", r"var \1=false;", t)
    t = re.sub(
        r"(?:var )?(\w+)(?:: Array<Dynamic>)? = (announced\d*);\s+\1\[0\] = (true|false);", r"\2 = \3;", t
    )
    return re.sub(r"(announced\d*)\[0\]", r"\1", t)


def loop_receiver(t):
    return re.sub(
        r"^( +)o1 = o.next\(\);",
        r"\1var o1 = o.next();",
        t.replace("var o1: Entity;", ""),
        flags=re.MULTILINE,
    )


def invert_life_check(t):
    return re.sub(
        r"^( +)if \(o1.life > 0 && !o1.destroyed\) \{\n(.*?)^\1} else \{\n\1    (\w+) = false;\n\1}",
        r"\1if (o1.life <= 0 || o1.destroyed) {\n\1    \3 = false;\n\1} else {\n\2\1}",
        t,
        flags=re.DOTALL | re.MULTILINE,
    )


def horizontal_range(t):
    for v in ("741", "737"):
        a = t.index("var areaHor3: tool.Area = this.areaHor;", t.index("var" + v + " = ("))
        b = t.index("Std.int(var" + v + " - areaHor5.widPx * 0.5)", a)
        c = t.index("...", b)
        t = t[:a] + "var rpStart = " + t[b:c] + ";\n                " + t[a:b] + "rpStart" + t[c:]
    return t


def local_distances(t):
    return re.sub(
        r"^( +)(var(?:442|452|779|886|890)) = ",
        r"\1var \2 = ",
        re.sub(r"var var(?:442|452|779|886|890): (?:Float|Int);", "", t),
        flags=re.MULTILINE,
    )


def _loop_key(block, area):
    """Compare the tests after normalizing local declarations and temporary names."""
    if any(s in block for s in ('"', "'", "/*", "//")):
        raise ValueError("unexpected literal or comment in area test")
    code = block.replace(area, "areaHor")
    code = re.sub(
        r"^\s*var (?:var\d+|relativeTo\d+): (?:Bool|Float|Entity);\s*$", "", code, flags=re.MULTILINE
    )
    code = re.sub(r"\bvar (\w+)(?:: (?:Float|Entity|Bool|Int))? = ", r"\1 = ", code)
    keys = {}
    code = re.sub(r"\b(var\d+|relativeTo\d+)\b", lambda x: keys.setdefault(x[0], "v" + str(len(keys))), code)
    return re.sub(r"\s+", "", code)


def lance_model(t):
    # Only reuse a local layout after every condition and use agrees, including
    # repeated uses of the same temporary. Keep each loop's own attack body.
    p = re.compile(
        r"^( +)while \(o\.hasNext\(\)\) \{\n[^\n]+\n\1    var (area(?:Hor|VertUp|VertBot))2: tool\.Area = this\.\2;\n.*?^\1    if \((var\d+)\) \{\n",
        re.DOTALL | re.MULTILINE,
    )
    sites = list(p.finditer(t))
    if [site[2] for site in sites] != ["areaHor"] * 3 + ["areaVertUp", "areaVertBot"]:
        raise ValueError("unexpected hit test inventory")
    if len({_loop_key(site[0], site[2]) for site in sites}) != 1:
        raise ValueError("hit tests differ")
    sample = textwrap.dedent(sites[0][0])
    return p.sub(lambda m: textwrap.indent(sample.replace("areaHor", m[2]), m[1]), t)


def hue_branches(t):
    rgb = re.compile(
        r"^( +)var (\w+): Float = \((\w+) >> 16 & 255\) / 255.0;\n\1var (\w+): Float = \(\3 >> 8 & 255\) / 255.0;\n\1var (\w+): Float = \(\3 & 255\) / 255.0;",
        re.MULTILINE,
    )

    def split(m):
        pad, r, color, g, b = m.groups()
        return textwrap.indent(
            f"""var rpR = {color} >> 16 & 255;
var rpG = {color} >> 8 & 255;
var rpB = {color} & 255;
var {r}: Float = rpR / 255.0;
var {g}: Float = rpG / 255.0;
var {b}: Float = rpB / 255.0;""",
            pad,
        )

    t = rgb.sub(split, t)
    p = re.compile(
        r"^([ ]+)var (\w+): Int;\n\1var (\w+): Int;\n\1var (\w+): Int;\n\1if \((\w+) == 0.0\) \{\n\1    var (\w+): Int = Math.round\(([\d.]+) \* 255.0\);\n.*?\n\1} else \{\n\1    var (\w+): Float = (\w+) \* 6.0;\n\1    var (\w+): Int = Math.floor\(\9 \* 6.0\);\n(.*?)^\1    var (\w+): Float;\n\1    var (\w+): Float;\n\1    var (\w+): Float;\n\1    if \(\10 != 0 && \10 != 6\) \{\n\1        switch \(\10\) \{\n(.*?)^\1        }\n\1    } else \{\n(.+?)^\1    }\n(?=\1    \4 = Math.round)",
        re.MULTILINE | re.DOTALL,
    )

    def rewrite(m):
        pad, blue, greenhouse_markers, red, sat, allv, v, h6, h, index, maths, r, g, b, cases, first = (
            m.groups()
        )
        if any(x not in cases for x in ["case 1:", "case 2:", "case 3:", "case 4:", "default:"]):
            raise ValueError
        seq = re.split("(?:case [1234]|default):", cases)[1:]
        body = f"""var rpValue = {v};
var {red} = 0;
var {greenhouse_markers} = 0;
var {blue} = 0;
var {r} = 0.0;
var {g} = 0.0;
var {b} = 0.0;
if ({sat} == 0.0) {{
    var {allv} = Math.round(rpValue * 255.0);
    {blue} = {allv};
    {greenhouse_markers} = {allv};
    {red} = {allv};
}} else {{
    var {h6} = {h} * 6.0;
    var {index} = Math.floor({h6});
"""
        body += textwrap.indent(textwrap.dedent(maths.replace(v + " *", "rpValue *")), "    ")
        body += f"    if ({index} == 0 || {index} == 6) "
        for j, group in enumerate([first, *seq]):
            if j:
                body += f" else if ({index} == {j}) " if j < 5 else " else "
            body += (
                "{\n"
                + textwrap.indent(
                    textwrap.dedent(group.replace("= " + v + ";", "= rpValue;")).strip("\n"), "        "
                )
                + "\n    }"
            )
        return textwrap.indent(body + "\n", pad)

    return p.sub(rewrite, t)


def body_direction(t):
    return hue_branches(
        t.replace("var bodyDir: Int = this.body.dir;", "var bodyDir: Int = -this.body.dir;").replace(
            "sprY, -bodyDir,", "sprY, bodyDir,"
        )
    )


def boss_cell(t):
    t = t.replace(
        "var bossCellEntity: Array<en.loot.BossCell> = [null];",
        "var bossCellEntity: en.loot.BossCell = null;",
    )
    t = re.sub(
        r"var (\w+): Array<en.loot.BossCell> = bossCellEntity;\s+\1\[0\] = ", r"bossCellEntity = ", t
    ).replace("bossCellEntity[0]", "bossCellEntity")
    return re.sub(
        r'play2\.onEnd\(function\(\): Void \{\s+\(this.cm.signal\)\("anim"\);\s+}\);',
        r'play2.onEnd(this.cm.signal.bind("anim"));',
        t,
    )


def direction_local(t):
    return re.sub(
        r"^( +)if \((\w+).onDirChange != null && \2.dir != (1|-1)\) \{\s+\2.onDirChange\(\3\);\s+}\s+\2.dir = \3;",
        r"\1var rpFace = \3;\n\1if (\2.onDirChange != null && \2.dir != rpFace) {\n\1    \2.onDirChange(rpFace);\n\1}\n\1\2.dir = rpFace;",
        t,
        flags=re.MULTILINE,
    )


def expand_workshop(t, m):
    a = m.index("    public static function __anon_35933(")
    b = m.index("\n    }", a)
    body = textwrap.dedent(m[m.index("\n", a) + 1 : b])
    body = re.sub(
        r"\(switch \(warn\) \{ case __ClosureCtx_21832.Ctx\(__param, _\): __param; \}\)", r"warn", body
    )
    body = body.replace("filesContent", "rpFolder").replace(
        "(switch (warn) { case __ClosureCtx_21832.Ctx(_, __param): __param; })", "filesContent"
    )
    body = re.sub(r"var var(?:43|47): Array<Dynamic>;\n", "", body)
    body = (
        body.replace("var var8: Array<Dynamic> = warn;\n", "")
        .replace("var8[0] =", "warn =")
        .replace("warn[0]", "warn")
    )
    body = re.sub(r"var43 = warn;\s+var19 = var42;\s+var43\[0\] = var19;", "warn = var42;", body).replace(
        "var47 = warn;\n        var47[0] = true;", "warn = true;"
    )
    t = t.replace("var warn: Array<Dynamic> = [false];", "var warn = false;").replace(
        "if (warn[0])", "if (warn)"
    )
    t = t.replace(
        "() -> __anon_35931(__ClosureCtx_21825.Ctx(this.getItemMenu, rtLiftedArg0))",
        "this.getItemMenu.bind(rtLiftedArg0)",
    )
    a = t.index("(__lam0: String, __lam1: hxd.fmt.pak.FileSystem.PakEntry,")
    b = t.index(", null, filesContent);", a)
    return (
        t[:a]
        + """function(rpFolder: String, _subDirName: hxd.fmt.pak.FileSystem.PakEntry, _entry: String): Bool {
"""
        + textwrap.indent(body, " " * 24)
        + "\n                    }"
        + t[b:]
    )


def metadata_tag(t):
    return re.sub(
        r"var var108: hl.NativeArray<String> = new hl.NativeArray<String>\(1\);[\S\s]+?h.setTags\(cast hl.types.ArrayObj.alloc\(var108\)\);",
        r"h.setTags([dat.category]);",
        t,
    ).replace('text = text + line + ", ";', 'text += line + ", ";')


def folder_condition(t):
    return t.replace(
        'warn = toLowerCase2 == "item/";',
        'var rpItem = toLowerCase2 == "item/";\n                        warn = rpItem;',
    )


def manager_capture(t):
    a = t.index("    var updateItem: ")
    b = t.index("    if (item == null) {", a)
    return t[:a] + "    var rpManager = this;\n" + t[a:b].replace("this.appId", "rpManager.appId") + t[b:]


def cure(t):
    t = re.sub(
        r"(\(chan\) -> )(.+?\(this.state != .+?\? 0 : 1\).+?\* 0.1\))\);",
        lambda m: (
            "function(chan:hxd.snd.Channel): Void { "
            + m[2].replace("!=", "==").replace("&&", "||").replace("? 0 : 1", "? 1 : 0")
            + "; });"
        ),
        t,
    )
    a = t.index("cells2 = cast this.cells;")
    b = t.index("cells2.push(var35);", a)
    t = (
        t[:a]
        + """this.cells.push({c:c, scale:c.cellScale, baseY:c.y, speedX:10.0 + Math.random() * 10.0, rangeX:0.25 + Math.random() * 0.25});"""
        + t[b + len("cells2.push(var35);") :]
    )
    return t.replace("var maxCells3: Int = this.maxCells;", "")


def wind_layers(t):
    # Place the bound variables in capture order. Both callbacks use the same
    # references, and the later particle layer needs its own receiver.
    t = (
        t.replace("var z: Float;", "")
        .replace("z = Math.random() * 0.9;", "var z = Math.random() * 0.9;")
        .replace("z = rnd1(0.5, 0.9);", "var z = rnd1(0.5, 0.9);")
    )
    t = (
        t.replace("var fxLevelWind: SpriteLib = Assets.tryGetAtlas(DynamicLoadAtlas.LevelWind);", "")
        .replace(
            "var assetsFx: SpriteLib = fxLevelWind;",
            "var assetsFx = Assets.tryGetAtlas(DynamicLoadAtlas.LevelWind);",
        )
        .replace("fxLevelWind.getTileRandom", "assetsFx.getTileRandom")
    )
    a = t.index("    var fxWindGustArray:")
    b = t.index("    var fxWindIDArray:", a)
    c = t.index("    var bgWind:", b)
    d = t.index("    if (bgWindLayer)", c)
    callbacks = (
        t[c:d]
        .replace("this.", "rpWindFx.")
        .replace("spawnLeaves", "rpLeaves")
        .replace("fxLevelWind", "rpAtlas")
    )
    return (
        t[:a]
        + "    var rpWindFx = this;\n"
        + t[a:b]
        + "    var rpAtlas = assetsFx;\n"
        + t[b:c]
        + "    var rpLeaves = spawnLeaves;\n"
        + callbacks
        + t[d:]
    )


def wind_arguments(t):
    t = (
        t.replace("var wid3: Int = viewport7.wid;", "")
        .replace("var wid4: Int = viewport6.wid;", "")
        .replace("var hei2: Int = viewport8.hei;", "")
    )
    t = t.replace("var viewportHei: Float = this.viewport.hei;", "var rpHeight: Float = this.viewport.hei;")
    t = (
        t.replace(
            "var var132: Float = viewport6.realX + viewport6.wid * 0.5;",
            "var var132: Float = viewport6.realX + viewport6.wid * 0.5 + cast(var29, Float);",
        )
        .replace("var var133: Float = cast(var29, Float);", "")
        .replace("var132 + var133 - var127", "var132 - var127")
    )
    t = t.replace("var var147: Float = viewport8.realY - viewport8.hei * 0.5;", "").replace(
        "var var149: Float = Math.random() * viewportHei;", ""
    )
    t = (
        t.replace(
            "var141, var147 - var149 *",
            "var141, viewport8.realY - viewport8.hei * 0.5 - Math.random() * rpHeight *",
        )
        .replace("var164 + var169 > 0.0", "var170 > 0.0")
        .replace("var203 + var207 > 0.0", "var208 > 0.0")
    )
    return t.replace(", (null : Null<Bool>), null, null);", ", (null : { var __alloc: Int; }), null);")


def wind_receiver(t):
    a = t.index("    var leaves: Array<")
    b = t.index("    wrap = MLib.fwrap;", a)
    return t[:a] + "    var rpLeavesFx = this;\n" + t[a:b].replace("this.", "rpLeavesFx.") + t[b:]


def platform_ranges(t):
    t = (
        t.replace("    var dp: DecoPlatform = null;\n", "")
        .replace("for (dp_it in ", "for (dp in ")
        .replace("        dp = dp_it;\n", "")
    )
    t = re.sub(
        r"var var13: Int = dp.cx;\s+var13 = dp.cx \+ 1;\s+var var18: Int = dp.cx;\s+var18 = dp.cx \+ dp.wid;\s+for \(cx in var13\.\.\.var18\)",
        r"for (cx in dp.cx + 1...dp.cx + dp.wid)",
        t,
    )
    t = re.sub(
        r"var var174: Int = dp.cx \+ dp.wid;\s+for \(cx in dp.cx\.\.\.var174\)",
        r"for (cx in dp.cx...dp.cx + dp.wid)",
        t,
    )
    return (
        t.replace("&& cy + (cMaxHei >> 1)", "&& var91")
        .replace("var var33: Float = rng2.seed;\n            var33 =", "var var33: Float =")
        .replace("var var36: Float = rng3.seed;\n            var36 =", "var var36: Float =")
        .replace("rng4.seed * 16807.0", "seed2 * 16807.0")
        .replace("rng5.seed * 16807.0", "seed3 * 16807.0")
    )


def platform_rng(t):
    t = t.replace(
        "if (var99 & 2 != 0 || cMaxHei < 5) {",
        "if (var99 & 2 != 0) continue;\n            if (cMaxHei < 5) {",
    )
    t = t.replace("cx = x << 1;", "var cx = x << 1;").replace("cy = y << 1;", "var cy = y << 1;")
    a = t.index("var level2: pr.Level = this.level;")
    b = t.index(")).init();", a)
    t = (
        t[:a]
        + "(new en.deco.DeadCorpse(this.level, px + (-12.0 + ((Std.int(var127) & 1073741823) : Int) % 10007 / 10007.0 * 24.0), py + hei"
        + t[b:]
    )
    return (
        t.replace("var35 = pMaxHei;\n            var35 *= 0.25;", "var rpMin = pMaxHei * 0.25;")
        .replace("Std.int(var35 +", "Std.int(rpMin +")
        .replace("0.75 - var35", "0.75 - rpMin")
    )


def neighbor_cells(t):
    for v, dim in [("309", "x"), ("348", "y"), ("390", "y")]:
        k = t.index("var" + v + " = !(")
        line_end = t.index(";", k)
        t = (
            t[:k]
            + "var rpNext = c"
            + dim
            + " + 1;\n                "
            + t[k:line_end].replace("c" + dim + " + 1", "rpNext").replace("(rpNext)", "rpNext")
            + t[line_end:]
        )
    return t


def arch_position(t):
    a = t.index("var43 = ((Std.int(var201)")
    b = t.index("super.addTile(", a)
    return (
        t[:a]
        + "var cx = Std.int(dpCx + ((Std.int(var201) & 1073741823) : Int) % 10007 / 10007.0 * (var196 - dpCx));\n            "
        + t[b:]
    )


def perlin_scope(t):
    return t.replace(
        "if (var390 && threshold < (perlin.perlin(this.level.map.seed, cx * scale, cy * scale, 4) + 1.0) * 0.5) {",
        "if (var390) {\n                var rpPerlin = (perlin.perlin(this.level.map.seed, cx * scale, cy * scale, 4) + 1.0) * 0.5;\n                if (threshold < rpPerlin) {",
    ).replace(
        "flags, flags, null, null, null, null);", "flags, flags, null, null, null, null);\n                }"
    )


def greenhouse_markers(t):
    t = re.sub(
        r"var13 = mcy \+ m.height;\s+var13 -= 1;\s+this.placeWindow\(mcx, var13,",
        r"this.placeWindow(mcx, mcy + m.height - 1,",
        t,
    )
    t = re.sub(
        r"^( +)if \((mcy|this.horizonCY) >= (this.horizonCY|mcy)\) \{\s+continue;\s+}\n\1(.*?;)$",
        r"\1if (\2 < \3) {\n\1    \4\n\1}",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"var level2: pr.Level = this.level;[^{}]+?DoubleFountain\(level2, var122, var13\)",
        r"(new en.deco.GreenhouseDoubleFountain(this.level, mcx + (m.width >> 1), mcy + m.height - 1)",
        t,
    )
    t = re.sub(
        r'var var26: Float = m.width;[^{}]+?"GreenhouseRedWindow"\);',
        r'super.addDecoLight((mcx + m.width / 2.0) * 24.0, (mcy + m.height / 2.0) * 24.0, "GreenhouseRedWindow");',
        t,
    )
    t = (
        t.replace("this.horizonCY < r.y + marker.cy", "r.y + marker.cy > this.horizonCY")
        .replace("    var z: DecoZone;", "")
        .replace("            z = new DecoZone(", "            var z = new DecoZone(")
        .replace("        z = this.rng.", "        var z:DecoZone = this.rng.")
    )
    t = re.sub(
        r"var13 = r.x;[^{}]*?if \(var13 != 0 && z.flags",
        r"""z.xmin = r.x + marker.cx + x;
            z.xmax = z.xmin + 3;
            z.ymin = r.y + marker.cy - 4;
            z.ymax = z.ymin + 3;
            z.init(this.lmap);
            if (z.flags & 8 != 0 && z.flags""",
        t,
    )
    t = re.sub(
        r"var zYmax:.*?for \(cx in z.xmin\.\.\.var13\)",
        r"for (cy in z.ymin...z.ymax) {\n            for (cx in z.xmin...z.xmax)",
        t,
        flags=re.DOTALL,
    )
    t = re.sub(
        r"var decoGrid2: Array<Int> = lmap2.decoGrid;[^{}]*? \| 262144;",
        r"lmap2.decoGrid[cx + cy * lmap2.wid] = lmap2.decoGrid[cx + cy * lmap2.wid] | 262144;",
        t,
    )
    t = t.replace("var frames: Array<Dynamic> = ", "var frames = ").replace(
        "if (t == null) {\n            }", ""
    )
    return t


def greenhouse_grid(t):
    return t.replace(
        "lmap2.decoGrid[cx + cy * lmap2.wid] = lmap2.decoGrid",
        "var rpGrid = lmap2.decoGrid;\n                rpGrid[cx + cy * lmap2.wid] = lmap2.decoGrid",
    )


def wall_width(t):
    return t.replace(
        "var wid: Int = (pf.left + pf.wid - 1 - 2 - (pf.left + 3)) * 24;",
        "var rpEnd = pf.left + pf.wid - 1 - 2;\n        var wid: Int = (rpEnd - (pf.left + 3)) * 24;",
    )


def copy_items(s):
    return re.sub(
        r"^( +)var all: (Array<.*>) = cast \(cast \(Data.item.all\)\).copy\(\);",
        r"\1var ctlRead: \2 = cast Data.item.all;\n\1var all: \2 = ctlRead.copy();",
        s,
        flags=re.MULTILINE,
    )


def locked(t):
    return t.replace('new HSprite(Assets.ui, "locked")', 'new HSprite(Assets.ui, "locked", 0, null)')


def lock_smoothing(t):
    return t.replace("                var zzSmooth5: Null<Bool> = null;\n", "").replace(
        'var hSprite: HSprite = new HSprite(Assets.ui, "locked"',
        'var zzSmooth5: Null<Bool> = null;\n                var hSprite: HSprite = new HSprite(Assets.ui, "locked"',
    )


def item_lock(t):
    return t.replace("var itemMeta2: tool.ItemMetaManager = cgUser.itemMeta;", "").replace(
        "var hasUnlockedItem2: Bool = cgUser.itemMeta.hasUnlockedItem(s.id);\n            var isLocked: Bool = !hasUnlockedItem2;",
        "var isLocked: Bool = !cgUser.itemMeta.hasUnlockedItem(s.id);",
    )


def invert_group(t):
    t = t.replace('var var15: String = "";', "var var15: String;").replace(
        'var var14: String = "";', "var var14: String;"
    )
    a = t.index("if (var103.group != 4 && var103.group != 5 && var103.group != 6) {")
    b = t.index("var ii3:", a)
    c = t.rindex("} else {", a, t.index("var var113: Skill;", b))
    d = t.index("this.curSkillSelected = var113;", c) + len("this.curSkillSelected = var113;")
    return (
        t[:a]
        + t[a:b].replace("!=", "==").replace("&&", "||")
        + t[c + 8 : d].lstrip()
        + "\n                } else {\n                    "
        + t[b:c].rstrip()
        + t[d:]
    )


def item_selection(t):
    t = re.sub(
        r"(\w+) = cast \{\};\s+\1\.acts = \[16\];\s+var15 = (\w+);\s+\1.label = \2;\s+\1.cond = null;",
        r"\1 = { acts: [16], label: \2, cond: null };",
        t,
    )
    a = t.index("var49 = (this_) -> {")
    b = t.index("};", a) + 2
    expr = t[a:b].replace("this.", "rpUI.").replace("item.", "rpSelection.")
    return (
        t[:a]
        + "var rpUI = this;\n            var rpSelection = item;\n            "
        + expr.replace("\n", "\n            ")
        + t[b:]
    )


def label_assignment(t):
    return re.sub(
        r"(\w+ = \{ acts: \[16\], label: )(get[45])(, cond: null };)", r"\1{ var15 = \2; \2; }\3", t
    )


def fire_visibility(t):
    a = t.index("var var80: Float = viewport.x;")
    b = t.index("if (!var84) {", a)
    t = (
        t[:a]
        + """var rpMargin = 100;
            var rpX = rx - viewport.x;
            var var84: Bool;
            if ((rpX < 0.0 ? -rpX : rpX) <= (viewport.wid >> 1) + rpMargin) {
                var rpY = ry - viewport.y;
                var84 = (rpY < 0.0 ? -rpY : rpY) <= (viewport.hei >> 1) + rpMargin;
            } else {
                var84 = false;
            }
            """
        + t[b:]
    )
    t = t.replace("var var81: Float;", "")
    a = t.index("var tile2:")
    b = t.index("var frontInfColor:", a)
    t = (
        t[:a]
        + """var p = fx.allocExternal(sbFireFront, fx.getTile("fxDotLarge"), x1 + rnd(0.0, 15.0, true), y1 - rnd(30.0, 35.0), (null : { var __alloc: Int; }));
                """
        + t[b:]
    )
    t = t.replace("var81 = (((16777215", "var var81: Float = (((16777215")
    for c in ("rnd(0.5, 2.0)", "rnd(0.4, 1.1)"):
        t = t.replace(
            "var80 = " + c + ";\n                var80 = -var80;\n                p.dy = var80;",
            "p.dy = -" + c + ";",
        )
    t = re.sub(
        r"var80 = rnd\(0.0, 0.05\);.*?p.delayF = var231;",
        r"""var rpDelay = rnd(0.0, 0.05) + 0.2 * i / n;
                var rpF = rpDelay * p.fps;
                var rpTime = (rpF < 0.0 ? 0.0 : rpF);
                p.visible = !p.killed && rpTime <= 0.0;
                p.delayF = rpTime;""",
        t,
        flags=re.DOTALL,
    )
    t = re.sub(r"var80 = (rnd\(.+?\));\s+p.(\w+)\(var80\);", r"p.\2(\1);", t)
    t = (
        t.replace("var80 = rnd(0.02, 0.03, true);", "var var80 = rnd(0.02, 0.03, true);")
        .replace("var81 = rnd(0.0, 4.0, true);", "")
        .replace("rx + var81,", "rx + rnd(0.0, 4.0, true),")
        .replace("var81 = rnd(0.5, 1.0);", "")
        .replace("p.setScale(var81);", "p.setScale(rnd(0.5, 1.0));")
    )
    t = (
        t.replace("var pFps3: Int = p.fps;", "")
        .replace("var pFps4: Float = p.fps;", "")
        .replace("var288 * pFps4 < 0.0", "var291 < 0.0")
        .replace("var288 * pFps4;", "var288 * p.fps;")
    )
    return t


def fire_loops(t):
    t = (
        t.replace("    var n: Int;", "")
        .replace("            n = 3;", "            var n = 3;")
        .replace("            n = 2;", "            var n = 2;")
        .replace("        n = irnd(", "        var n = irnd(")
    )
    return (
        t.replace("            x = rnd(", "            var x = rnd(")
        .replace("            y = rnd(", "            var y = rnd(")
        .replace("p = fx.allocExternal(fxBgDisplaceSb", "var p = fx.allocExternal(fxBgDisplaceSb")
        .replace("p = fx.allocExternal(sb,", "var p = fx.allocExternal(sb,")
    )


def effect_inputs(t):
    for pat, start in [
        ("var sbFireFront:", "var levelViewport: Viewport"),
        ("var sb: HSpriteBatch", "var parallax_: Parallax ="),
    ]:
        a = t.index("        " + pat)
        b = t.index("        " + start)
        d = t.index("\n", t.index("\n", a) + 1) + 1
        if "sbFire" in pat:
            d = t.index("\n", d) + 1
        c = t[a:d]
        w = ""
        for x in c.splitlines():
            match = re.search(r"var (\w+): ", x)
            if match is None:
                raise ValueError("Missing effect input declaration")
            k = match[1]
            w += "        var " + k + " = rp" + k + ";\n"
            c = c.replace("var " + k + ": ", "var rp" + k + ": ")
        if a < b:
            t = t[:a] + c + t[d:]
            t = t.replace("        var viewport: Viewport", w + "        var viewport: Viewport")
        else:
            t = t[:b] + c + t[b:a] + w + t[d:]
    return t


def fire_channels(t):
    a = t.index("var rtChannelWeight")
    b = t.index("p.setFadeS", a)
    return (
        t[:a]
        + "{\n                    "
        + t[a:b].replace("\n                ", "\n                    ").rstrip()
        + "\n                }\n                "
        + t[b:]
    )


def cine_wrap(s, o, b, module):
    # The setter argument shadows a captured name in this particular expansion.
    module = re.sub(
        r"function\(gc: Dynamic\): Void \{ ([^\n{}]*?\(switch [^\n]+? = cast\()gc, Float\); }",
        r"function(rpValue: Dynamic): Void { \1rpValue, Float); }",
        module,
    )
    return multictx(hb.recover(s, o, b, module), module)


def cine(s, o, b, module):
    return sink(compact(typed_callbacks(cine_wrap(s, o, b, module))))


def death(s, o, b, module):
    t = half_height(cine(s, o, b, module))
    if "Math.random() * 0.19999999999999996;" not in t:
        return
    return void_queue(herobump(t))


def amazon_scene(t, module):
    t = zoom(void_queue(t), module)
    if "    if (!this.inFirstBossFight && !this.inSecondBossFight) {" in t:
        t = amazon(t)
    return t


def aim(t):
    t = re.sub(r"\(__anon_\d+\).bind\((var7)\)", r"() -> cast(\1(), Float)", t)
    return hover_direction(hover_storage(hover_tween(half_height(sink(compact(typed_callbacks(t)))))))


def post_scene(t):
    t = particle_defaults(sink(compact(t)))
    t = screen_particle(t)
    t = t.replace(
        "var frame: Float = this.kfs[this.cur].curFrame;",
        "var rpHeight: Float = var237;\n                var frame: Float = this.kfs[this.cur].curFrame;",
    ).replace("var hei: Float = var237;", "var hei: Float = rpHeight;")
    return stage(current_frame(t))


def frame_limit(t):
    return re.sub(
        r"^( +)(\w+) = \((\w+) < 0\.0 \? -\3 : \3\);",
        r"\1\2 = {var rpTmp: Float = \3; rpTmp < 0.0 ? -rpTmp : rpTmp;};",
        t,
        flags=re.MULTILINE,
    )


def toss(t, o, b, m):
    t = multictx(hb.recover(t, o, b, m), m)
    t = uid(scoped(sink(compact(ground._ground_support(t)))))
    t = throw_inputs(
        pitch(throw_lock(t)).replace(
            "Array<en.mob.ThrowableMushroom.NunchuckThrowableMushroom>", "Array<en.mob.ThrowableMushroom>"
        )
    )
    prefix = t.index("    var var18: Array<Int> =")
    init = t.index('    inf1 = super.getOldSkillInfos("throwHardy");', prefix)
    body = (
        t[init:]
        .replace("inf1", "rpInfo")
        .replace("    rpInfo =", "    var rpInfo =")
        .replace("var18[0]", "rpY[0]")
        .replace("var21[0]", "rpX[0]")
        .replace("Array<Int> = var21;", "Array<Int> = rpX;")
        .replace("Array<Int> = var18;", "Array<Int> = rpY;")
    )
    return t[:init] + body.replace(
        "    this.throwHardyAtk = super",
        "    var rpX = var21;\n    var rpY = var18;\n    this.throwHardyAtk = super",
        1,
    )


def scene(t, o, b, m):
    return zoom(queue_callbacks(cine(t, o, b, m)), m)


def collapse_ground(t):
    return ground_expression(equal_slopes(t))


def fire(t):
    t = fire_receiver(boolean_arguments(particle_defaults(sink(compact(t)))))
    t = t.replace(
        "        var pool2: ParticlePool = rpOwner.pool;", "    var pool2: ParticlePool = rpOwner.pool;"
    )
    t = fire_timer(pool_reads(t))
    t = t.replace("var eyeColor: Int = 13049661;", "").replace(
        "        clamp = MLib.fclamp;", "        var eyeColor: Int = 13049661;\n        clamp = MLib.fclamp;"
    )
    return dirt_particles(t)


def arm(t):
    return hand_receiver(jump_clock(hand_extent(jump_effect(particle_defaults(sink(compact(t)))))))


def volley(s, o, rebuilt, walk):
    t = scoped_walk(s, o, rebuilt, walk)
    if t == s:
        raise ValueError("need a restored traversal")
    t = scoped(sink(compact(typed_callbacks(t))))
    # Pass the incremented loop's old index explicitly. Keep the upper
    # bound nullable until the comparison on each iteration.
    t = t.replace(
        "for (i in 0...cast(n, Int)) {",
        "var i = 0;\n    var rpN = n;\n    while (i < rpN) {\n        var rpI = i++;",
    ).replace(" * i /", " * rpI /")
    for a, b in (
        ("curSkillInf.props.speed", "props2.speed"),
        ("curSkillInf2.props.range", "props3.range"),
        ("curSkillInf3.props.duration", "props4.duration"),
        ("var185.owner._level.map", "owner2._level.map"),
        ("item4._itemData.props.duration", "var863.props.duration"),
        ("dataItem2.byId.get(var13)", "byId2.get(var13)"),
        ("dataItem3.byId.get(var13)", "byId3.get(var13)"),
    ):
        t = t.replace(a, b)
    t = t.replace("this.playHitSfx(null, null, false, null, null);", "this.playHitSfx(null, null);")
    t = t.replace("(b : Entity)._level", "tr0_rtOwner0._level")
    t = t.replace("var wid2: Int = map2.wid;", "")
    # Restore argument order around calls and omit the already lowered
    # nullable-argument conversion. Haxe creates the reference itself.
    for start, after, body in [
        (
            "var cx2: Float = b.cx;",
            "var owner3: en.Hero",
            "fx2.smallIceGrenade((b.cx + b.xr) * 24.0, (b.cy + b.yr) * 24.0 - b.hei * 0.5, r, 9944774, 0.4);",
        ),
        (
            "if (e1.life > 0 && !e1.destroyed) {",
            "var var239: Bool;",
            """if (e1.life > 0 && !e1.destroyed && e1.canBeHitBy(b)) {
    var rpDist: Float;
    if (e1 == null) {
        rpDist = 99999.0;
    } else {
        var rpX = (b.cx + b.xr) * 24.0;
        var rpY = (b.cy + b.yr) * 24.0 - b.hei * 0.5;
        var rpEX = (e1.cx + e1.xr) * 24.0;
        var rpEY = (e1.cy + e1.yr) * 24.0 - e1.hei * 0.5;
        rpDist = Math.sqrt((rpX - rpEX) * (rpX - rpEX) + (rpY - rpEY) * (rpY - rpEY));
    }
    var41 = rpDist <= r + e1.radius;
} else {
    var41 = false;
}""",
        ),
        ("var var202: MiniGrenade = b;", "var tr0_rtFlag0:", ""),
        (
            "var e1Affects: Array<Dynamic> = e1.affects;",
            "tool.atk.AttackUtils.hit(a, e1);",
            "a.setTag(2, e1.affects[94].length > 0 || e1.cd.fastCheck.exists(10485760));",
        ),
        ("var e1Cd2:", "var var841:", "e1.cd._setF(1509949440, 0.2 * e1.cd.baseFps, false);"),
        (
            "var var889: Float = cast(propsDuration, Float);",
            "e1.setAffectS(133, var889, propsCount, null);",
            "",
        ),
        (
            "var shootX: Float = super.get_shootX();",
            "b.getTailColor());",
            "fx3.shoot(super.get_shootX(), this.get_shootY(), Math.atan2(b.dy + b.bdy, b.dx + b.bdx), ",
        ),
    ]:
        lo = t.index(start)
        hi = t.index(after, lo)
        pad = t[t.rfind("\n", 0, lo) + 1 : lo]
        if pad.strip() or t.count(start) != 1:
            raise ValueError("ambiguous start of block")
        tail = "\n" + pad if body.endswith((";", "}")) else ""
        t = t[:lo] + body.replace("\n", "\n" + pad) + tail + t[hi:]
    return t.replace(
        "e1.setAffectS(133, var889, propsCount, null);",
        "e1.setAffectS(133, cast(propsDuration, Float), item5._itemData.props.count, null);",
    )


def frenzy(s, o, b, m):
    t = uid(cine_wrap(s, o, b, m))
    t = frame_limit(scoped(heading(compact(sink(typed_callbacks(t))))))
    return suffix_array(frenzy_fields(t)).replace("this.dir, null, 90", "this.dir, 90")


def lancer(s, o, b, m):
    t = uid(cine_wrap(s, o, b, m))
    t = scoped(compact(sink(typed_callbacks(t))))
    t = local_distances(horizontal_range(invert_life_check(loop_receiver(announce(t)))))
    return lance_model(t)


def workshop(s, o, b, m):
    t = cine_wrap(s, o, b, m)
    if "__anon_35933(" not in t or "rtLiftedArg0" in s:
        return
    t = re.sub(r"__lam0\b(?!: String|, __lam1)", "rtLiftedArg0", t)
    t = scoped(sink(compact(t)))
    return manager_capture(folder_condition(metadata_tag(expand_workshop(t, m))))


def cure_graphics(s):
    return cure(scoped(sh.spriteopts(compact(sink(typed_callbacks(s))))))


def gusts(s):
    t = scoped(boolean_arguments(effect_locals(compact(sink(typed_callbacks(s))))))
    return wind_receiver(wind_layers(wind_arguments(t)))


def arches(s):
    t = scoped(fixgrid(compact(sink(typed_callbacks(s)))))
    t = (
        platform_ranges(t)
        .replace("cy = dp.cy;", "var cy = dp.cy;")
        .replace("hei = Std.int(", "var hei = Std.int(")
    )
    t = platform_rng(t).replace(
        "var var36: Float = rng3.seed * 16807.0;\n            var36 %= 2147483647.0;",
        "var var36 = (rng3.seed * 16807.0) % 2147483647.0;",
    )
    return perlin_scope(arch_position(neighbor_cells(t)))


def greenhouse(s):
    t = greenhouse_markers(scoped(compact(sink(s))))
    t = t.replace("randDeck.pop()", "(randDeck.pop(): Null<Int>)")
    return wall_width(greenhouse_grid(t))


def item_click(s, o, b, m):
    t = item_lock(lock_smoothing(locked(sink(copy_items(cine_wrap(s, o, b, m))))))
    t = scoped(sink(typed_callbacks(t)))
    return label_assignment(item_selection(invert_group(t)))


def arena(s, o, b):
    # The two effect expansions reuse many names. The second block must
    # release its loop variables before the cooldown takes their addresses.
    t = scoped(boolean_arguments(effect_locals(compact(sink(typed_callbacks(packed(s, o, b)))))))
    t = t.replace("    var width: Int = 0;", "").replace("width = 300;", "var width = 300;")
    a = t.index("var var9: Bool;")
    b = t.index("var PIHALF:", a)
    t = (
        t[:a]
        + """var var9: Bool;
    if (cd2.fastCheck.exists(415236096)) {
        var9 = true;
    } else {
        cd2._setCd(415236096, var113, false, null);
        var9 = false;
    }
    """
        + t[b:]
    )
    a = t.index("        var sbFireFront:")
    b = t.index("        var viewport:", a)
    c = t.index("        var levelViewport:")
    t = t[:c] + t[a:b] + t[c:a] + t[b:]
    t = t.replace("for (cx in -23...width)", "var rpWidth = 23;\n        for (cx in -rpWidth...rpWidth)")
    t = effect_inputs(fire_loops(fire_visibility(t))).replace("rnd = Lib.rnd;", "var rnd = Lib.rnd;")
    t = fire_channels(t.replace("p.setScale(rnd(0.5, 1.0));", "p.scaleX = p.scaleY = rnd(0.5, 1.0);"))
    a = t.index("        wrap = MLib.fwrap;", t.index("if (!var9) {"))
    b = t.index("        var cd4:", a)
    return t[:a] + "        {\n" + textwrap.indent(t[a:b], "    ") + "        }\n" + t[b:]


def cutscene(s):
    t = direct(s)
    t = re.sub(r"^    var __dcN[ps]: [^\n]+\n", "", t, flags=re.MULTILINE)
    pos = ["    if (var14 == null) {", "    var hSprite2: HSprite =", "    if (var140 == null) {"]
    if (
        t.count("new HSprite(") != 3
        or t.count("__dcNs") != 6
        or t.count("__dcNp") != 6
        or any(t.count(x) != 1 for x in pos)
    ):
        raise ValueError("unexpected sprite layout")
    for k, x in enumerate(pos):
        t = (
            t.replace(
                x,
                f"    var rpSmooth{k}: Null<Bool> = null;\n    var rpParent{k}: h2d.Object<Dynamic> = null;\n"
                + x,
                1,
            )
            .replace("__dcNs", "rpSmooth" + str(k), 2)
            .replace("__dcNp", "rpParent" + str(k), 2)
        )
    t = re.sub(r"new HSprite\(([^\n;]+)\);", r"new HSprite(\1, 0);", t)
    return re.sub(
        r"\((chan)\) -> (chan\.set_volume\(.*?\))\);", r"function(\1: hxd.snd.Channel): Void { \2; });", t
    )


def slider(t):
    return re.sub(
        r"\(v\) -> (Main\.ME\.options\.[^,;\n]+ = v(?: / 10\.0)?),",
        lambda m: (
            "function(v: " + ("Int" if "gameContinue" in m[1] else "Float") + "): Void { " + m[1] + "; },"
        ),
        t,
    )


def options_array(t):
    """Recognize all entries in a constant-size localized string list."""

    def literal(m):
        name, size, body, result = m.groups()
        lines = body.splitlines()
        if len(lines) != 2 * int(size):
            raise ValueError("incomplete option list")
        cells = []
        for i in range(int(size)):
            owner = re.fullmatch(r"    var (langT\d*): GetText = Lang.t;", lines[2 * i])
            if not owner:
                raise ValueError("unexpected label binding")
            expr = re.fullmatch(
                r"    " + name + r"\[" + str(i) + r"\] = (GetText\.inlineL113\(" + owner[1] + r", [^;]+\));",
                lines[2 * i + 1],
            )
            if not expr:
                raise ValueError("unexpected label expression")
            cells.append(expr[1].replace("(" + owner[1] + ",", "(Lang.t,", 1))
        return "var " + result + ": Array<String> = [\n        " + ",\n        ".join(cells) + "\n    ];"

    return re.sub(
        r"var (var\d+): hl.NativeArray<String> = new hl.NativeArray<String>\((\d+)\);\n((?:    [^\n]*\n)+?)    var (\w+): Array<String> = cast hl.types.ArrayObj.alloc\(\1\);",
        literal,
        t,
    )


def assist(t):
    t = (
        slider(t)
        .replace("0.025, this.scrollerFlow, true, false, 0.2", "this.scrollerFlow, true, 0.2")
        .replace("0.2, this.scrollerFlow, true, false, 0.2", "0.2, this.scrollerFlow, true, 0.2")
    )
    t = t.replace(
        "scrollerFlow2.set_paddingLeft(Std.int(var13 * 0.03));",
        "var rpPad = var13 * 0.03;\n    scrollerFlow2.set_paddingLeft(Std.int(rpPad));",
    )
    a = t.index("        var13 = Main.ME.options.assistMode.gameContinue;")
    b = t.index("        super.addListWidget(var268", a)
    items = re.findall(r"var56\[\d+\] = (.*);", t[a:b])
    if len(items) != 5 or len(t[a:b].splitlines()) != 8:
        raise ValueError("expected five continuation choices")
    t = t[:a] + t[b:]
    return t.replace(
        "var13, 5, cast hl.types.ArrayObj.alloc(var56)",
        "Main.ME.options.assistMode.gameContinue, 5, [\n            "
        + ",\n            ".join(items).replace("langT,", "Lang.t,")
        + "\n        ]",
    )


def thresholds(t, module):
    t = options_array(slider(t))
    m = re.search(
        r"public static function (__anon_\d+)\(v: Int\): Void \{\n        (Main.ME.options.sfxThresholdId = v;)\n        switch \(v\) \{(.*?)\n        }\n    }",
        module,
        re.DOTALL,
    )
    if not m:
        raise ValueError
    cases = re.findall(r"case (\d+):\s+(Main.ME.options.sfxThreshold = -?\d+;)", m[3])
    if [k for k, _ in cases] != ["0", "1", "2", "3"] or re.sub(
        r"case \d+:\s+Main\.ME\.options\.sfxThreshold = -?\d+;", "", m[3]
    ).strip():
        raise ValueError("unexpected sound preset branch")
    body = (
        "function(v: Int): Void {\n        "
        + m[2]
        + "\n        "
        + " else ".join("if (v == " + i + ") {\n            " + stmt + "\n        }" for i, stmt in cases)
        + "\n    }"
    )
    return t.replace(", " + m[1] + ",", ", " + body + ",")


def mods(t):
    t = re.sub(
        r"    var var64: Int = (.*);\n    text.set_maxWidth\(\(var64 : Float\)\);",
        r"    text.set_maxWidth((\1 : Int));",
        t,
    )
    t = t.replace(
        "() -> this.activatedMods = ([] : Array<haxe.Int64>),",
        "function(): Void { this.activatedMods = ([] : Array<haxe.Int64>); },",
    )
    t = t.replace(": Array<Dynamic>", ": Array<haxe.Int64>").replace(": Dynamic;", ": haxe.Int64;")
    t = re.sub(
        r"var39 = var35.high != int642.high;[\s\S]+?var39 = true;\s+}",
        r"var39 = var35.high != int642.high || var35.low != int642.low;",
        t,
    )
    t = re.sub(
        r"if \(!enable && !modState.isCompatibleWith\(cast this.activatedMods\)\) \{\n            (.*)\n        } else \{\n([\s\S]*?)\n        }\n        var var40",
        r"if (enable || modState.isCompatibleWith(cast this.activatedMods)) {\n\2\n        } else {\n            \1\n        }\n        var var40",
        t,
    )
    t = re.sub(
        r"var var100: String;\s+if \((enable .*?)\) \{\s+if \(modState.shouldWarn\) \{\s+var100 = (.*);\s+} else \{\s+var100 = null;\s+}\s+} else \{\s+var100 = (.*);\s+}",
        r"var var100: String = \1 ? (modState.shouldWarn ? \2 : null) : \3;",
        t,
    )
    t = (
        t.replace("    var var8: haxe.Int64;\n    var int64: haxe.Int64;\n", "")
        .replace("                var8 = this.activatedMods", "                var var8 = this.activatedMods")
        .replace("                int64 = (modState", "                var int64 = (modState")
    )
    t = t.replace(
        "var var39: Bool;\n        while (true) {", "while (true) {\n            var var39: Bool;"
    ).replace("        var39 = enable;\n", "")
    return t


def _rules(s, original, rebuilt, module, walk=None, number=None):
    def step(grid=False):
        return expand_walk(s, original, rebuilt, module, walk, grid)

    def fx():
        return packed(s, original, rebuilt)

    return (
        (
            "three-sprite-sound-callback",
            (
                "function new(",
                "this.rayOfLight",
                "this.dissolutionLevel",
                "chan.set_volume(",
                "this.deadHero",
                "var __dcNp",
            ),
            lambda: cutscene(s),
        ),
        (
            "assist-widget-defaults",
            (
                "function showMain(",
                "U29_AUTO_BREAK_DOORS_OPTION",
                "U29_TRAP_DAMAGE",
                "U29_INFINITE_CONTINUE",
                "var56[4] =",
                "var13 * 0.03",
            ),
            lambda: assist(s),
        ),
        (
            "sound-preset-callbacks",
            (
                "function showSfxAdvanced(",
                "sfxReductionOptions",
                "sfxPrioritiesOptions",
                "U29_SFX_REDUCTION_WIDGET",
                ".sfxActPriority = v / 10.0",
            ),
            lambda: thresholds(s, module),
        ),
        (
            "mod-list-int64",
            (
                "function showMods(",
                "this.activatedMods[index]",
                "var35.high != int642.high",
                "var39 = enable;",
                "modState.shouldWarn",
                "var var64: Int = ",
                "var var100: String;",
            ),
            lambda: mods(s),
        ),
        (
            "tween-receiver-scope",
            ("function updateCells(add: Bool)", "this.tweensBack[i]", "_tween.onUpdate"),
            lambda: tween_scope(tween_target(typed_callbacks(s))),
        ),
        (
            "map-movement-inputs",
            ("function handleWorldMapMovements()", "this.worldMapVpX", "this.controller"),
            lambda: scoped(sink(ic.fold(typed_callbacks(s)))),
        ),
        (
            "boxed-music-flag",
            ("var musicChanged: Array<Dynamic> = [false];", "nameBossTxt.x = var81;", "musicChanged[0]"),
            lambda: music_position(music(direct(s))),
        ),
        (
            "item-progress-map",
            ("function prepareCommonObj<", "obj.user = var53;", "var45.itemId", "var116.push(var46);"),
            lambda: report_record(s),
        ),
        (
            "achievement-scopes",
            ("function showAchievements()", "var zzSmooth", "EAchievement.", ".achievements.getTile("),
            lambda: achievement_groups(s),
        ),
        (
            "boss-clock-dimensions",
            ("this.waitForActionFrame[0]", "fxLightningA", "this.clb.alpha", "this.kfs[this.cur]"),
            lambda: smash_clock(s),
        ),
        (
            "forge-flow-receiver",
            ("function initUndergroundForge()", "sliderButtonOff", "choiceMask2", "fbMinWidth"),
            lambda: forge_layout(typed_callbacks(s)),
        ),
        (
            "investment-cooldown-callback",
            ("function onTryToInvest(upLevel: Int)", '"iconCell"', "50331648", "bar.padX"),
            lambda: investment_color(
                investment_timer(particle_defaults(typed_callbacks(sink(compact(direct(s))))))
            ),
        ),
        (
            "anchor-contact-direction",
            ("this.isAnchorMode", "this.anchorTargetCX", "anchorThrow"),
            lambda: blade(step()),
        ),
        (
            "shield-traversal-cells",
            ("shieldedSlash", "shieldlessSlash1", "this.shielded"),
            lambda: shield(step(), original, rebuilt),
        ),
        (
            "attack-memory-receiver",
            ("function initMeleeAtk(skillName:", "this.initialAttackDone", "this.chainComboAttack"),
            lambda: attack_memory(tagfor(half_height(heading(melee_contact(step(True)))))),
        ),
        (
            "spike-grid-arguments",
            ("mushroomSpike", "this.skewTimer = 0.0;", "this.spikes.push("),
            lambda: spines(step(True)),
        ),
        (
            "force-field-frequency",
            ("time *= 2.0;", "fxLongChargeLine", "fxDotWhite", "barrier.cHei"),
            lambda: white_particles(effect_temporaries(fx())),
        ),
        (
            "eye-line-arguments",
            ("function tailEyeFx(", "this.eyeDir", "BaseFlame", "fxLineWhite"),
            lambda: eye_receiver(boolean_arguments(sink(compact(fx())))),
        ),
        (
            "screen-sizes-switch",
            ("function postUpdate()", "fxDotLarge", "case 0, 1, 3, 4, 5, 6:", "this.fxPool"),
            lambda: post_scene(fx()),
        ),
        (
            "knockback-cinematic",
            ("function tryToPreventDeath(", "gc.cm.__add(", "gameHero3.bump", "0.19999999999999996"),
            lambda: death(s, original, rebuilt, module),
        ),
        (
            "viewport-death-queue",
            (
                "function tryToPreventDeath(",
                "viewport2.zoom",
                "this.manager.activeAmazon",
                "this.startDeathAnim()",
            ),
            lambda: amazon_scene(cine(s, original, rebuilt, module), module),
        ),
        (
            "blood-effect-direction",
            ("function tryToPreventDeath(", "viewport2.zoom", "lethalHit", "bloodHitFree"),
            lambda: blood(zoom(void_queue(cine(s, original, rebuilt, module)), module)),
        ),
        (
            "hover-release",
            ("function behaviourAi(", "hoverRatio", "focusedActive3", "this.onDirChange"),
            lambda: aim(cine_wrap(s, original, rebuilt, module)),
        ),
        (
            "corpse-landing-captures",
            ("function new(", "heroHealAmount", "corpseStabilized", "queenDmgAmount"),
            lambda: heal(collapse_ground(scene(s, original, rebuilt, module))),
        ),
        (
            "collector-end-cell-loop",
            ("function new(", "collectorMet", "fxGlowBlue", "var __dcNp"),
            lambda: bounds(cell_scene(collapse_ground(scene(s, original, rebuilt, module)))),
        ),
        (
            "collector-marker-scopes",
            ("function new(", "marker2", "fxGlowBlue", "nameBossTxt", "arg0Boss"),
            lambda: boss_scope(
                bounds(
                    boss_position(
                        scene_change(hero_position(cell_scene(scene(s, original, rebuilt, module))))
                    )
                )
            ),
        ),
        (
            "tier-item-signal",
            ("function new(", "BrutalityUp", "TacticUp", "carryItem"),
            lambda: frame_limit(carry_signal(collapse_ground(scene(s, original, rebuilt, module)))),
        ),
        (
            "throw-target-captures",
            ("function initSkills(", "throwHardy", "dHardy", "tLocked"),
            lambda: toss(s, original, rebuilt, module),
        ),
        (
            "plant-stretch-arguments",
            ("function close(", "previousStretch", "this.plantStretch", "arg0Tw.create_"),
            lambda: stretch(compact(sink(typed_callbacks(sink(ranges(s)))))),
        ),
        (
            "arm-tracking-clock",
            ("function postUpdate(", "this.lastHandX", "khRaiseStones", "this.get_headTracks()"),
            lambda: arm(fx()),
        ),
        (
            "fire-pool-receiver",
            ("function mainFireFx(", "heroHeadPool", "this.forcedPos", "13049661"),
            lambda: fire(fx()),
        ),
        (
            "volley-traversal-arguments",
            (
                "function onExecute()",
                "fx2.smallIceGrenade(",
                "var e1CanBeHitBy:",
                "e1.setAffectS(133, var889, propsCount, null);",
                "1509949440",
                "9944774",
            ),
            lambda: volley(s, original, rebuilt, walk),
        ),
        (
            "frenzy-animation-speed",
            (
                "function initSkills(",
                "this.frenzyFollowUpAnimSuffixes",
                "DynamicLoadAtlas.FxMedusa",
                "sightConeHeight",
            ),
            lambda: frenzy(s, original, rebuilt, module),
        ),
        (
            "lance-repeated-hit-tests",
            (
                "function initSkills(",
                "lancerFxAtk",
                "lancerGoThroughWall",
                "var announced: Array<Bool> = [false];",
            ),
            lambda: lancer(s, original, rebuilt, module),
        ),
        (
            "body-color-branches",
            (
                "function new(hom: en.Homunculus",
                "homunculusEntrance(",
                "homunculusIntrospect(",
                "bossCellEntity",
            ),
            lambda: body_direction(boss_cell(direction_local(scene(s, original, rebuilt, module)))),
        ),
        (
            "workshop-nested-captures",
            (
                "function updateProperties(item: Item",
                "Pkg_steam_ugc_Query_Result",
                "__anon_35929(",
                "__anon_35932(",
            ),
            lambda: workshop(s, original, rebuilt, module),
        ),
        (
            "wind-layers-and-sprites",
            (
                "function biomeTumulus(",
                "fxWindGust1/fxWindGust1",
                "this._ash",
                "this.viewport",
                "spawnLeaves",
            ),
            lambda: gusts(s),
        ),
        (
            "machine-cells-and-volume",
            ("function initGfx()", "cureMachineBack", "CMState.ShakeSteam", "new UpgradeCell("),
            lambda: cure_graphics(s),
        ),
        (
            "arch-platform-scopes",
            (
                "function decorateLevel(",
                "roomsWithBigArch",
                "stampPipe",
                "new en.deco.DeadCorpse(",
                "var var390:",
            ),
            lambda: arches(s),
        ),
        (
            "greenhouse-marker-branches",
            (
                "function decorateRoom(",
                "GreenhouseDoubleFountain",
                "GreenhouseRedWindow",
                "GH_Entrance",
                "placeWindow(",
            ),
            lambda: greenhouse(s),
        ),
        (
            "selection-closure-slots",
            (
                "function showGroup(",
                "f.onBeforeReflow",
                "inter.onClick",
                "this.curSkillSelected",
                "var526.acts",
            ),
            lambda: item_click(s, original, rebuilt, module),
        ),
        (
            "arena-effects-cooldown",
            (
                "function updateBiomeFx(",
                "sbFireFront",
                "this.parallaxComets",
                "415236096",
                "dispFire",
                "this.cometsInf",
            ),
            lambda: arena(s, original, rebuilt),
        ),
    )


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
    if (
        not accepts_source(src)
        or not original
        or not rebuilt
        or not original.get("ops")
        or not rebuilt.get("ops")
    ):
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
        if not candidate:
            continue
        cleaned = re.sub(r"[ \t]+$", "", candidate, flags=re.MULTILINE)
        if cleaned != src and not re.search(r"\b__slice\d+\(", cleaned):
            yield label, cleaned
