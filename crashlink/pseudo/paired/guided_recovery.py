"""Candidate generation for compiler-sensitive Haxe expressions.

These rules apply only to paired recovery of generated source. They address
source order, nullable arguments, type inference, and temporary lifetimes.
A caller must rebuild, verify the parent with all children, and reject any
regression before accepting a candidate. No bytecode is edited.
"""

import re
import textwrap

from . import channel_inputs as channel
from . import ground_inputs as ground
from . import input_calls, skills, traversal, traversal_filters, traversal_inputs
from .batch_captures import guikeys
from .batch_inline import sink
from .batch_scopes import snames


def access_once(s):
    return re.sub(
        r"^( +)(\w+) = (\w+\.\w+);\n\1(var [^\n]+\n\1\w+ = (?:\(cast )?)\3\.",
        r"\1\2 = \3;\n\1\4\2.",
        s,
        flags=re.MULTILINE,
    )


def aliases(s):
    return re.sub(
        r"^( +)(\w+\.decoGrid)(\[[^\]\n]+\]) = \2\3 ([|&]) ([^;\n]+);",
        lambda m: (
            f"{m[1]}var ctlGrid{m.start()} = {m[2]};\n{m[1]}ctlGrid{m.start()}{m[3]} = {m[2]}{m[3]} {m[4]} {m[5]};"
        ),
        s,
        flags=re.MULTILINE,
    )


def anchoredinline(t):
    return (
        t.replace("var var61: Float;", "")
        .replace("var61 = cast(anchoredDeltaT, Float);", "")
        .replace("var61 = Math.abs(var61);", "")
        .replace(
            "Lang.sprTime(var61, true, false)",
            "Lang.sprTime(Math.abs(cast(anchoredDeltaT, Float)), true, false)",
        )
        .replace("if (var61 < 0.0)", "if (cast(anchoredDeltaT, Float) < 0.0)")
    )


def aoemap(s):
    def f(m):
        p, expr, key = m.groups()
        ref = "ctlMap" + str(m.start())
        return f"{p}var {ref} = {key};\n{p}" + expr.replace(key, ref, 2)

    return re.sub(
        r"^( +)([^\n]+? >= 0 && \w+ < (\w+\.map)\.wid && \w+ >= 0 && \w+ < \3\.hei \? [^\n]+\.fastAoeAccess[^\n]+)",
        f,
        s,
        flags=re.MULTILINE,
    )


def axis(s):
    def body(m):
        pad, argument, comparison = m.groups()
        return (
            pad
            + "var ctlDead: Float = "
            + argument
            + ";\n"
            + pad
            + """var ctlAxis: Float;
                    if (e.device != null) {
                        var ctlIndex: Int = libs.heaps.GamePad.MAPPING[i];
                        var ctlVal = ctlIndex > -1 && ctlIndex < e.device.values.length ? e.device.values[ctlIndex] : 0.0;
                        var ctlDz:Float = ctlDead < 0.0 ? e.deadZone : ctlDead;
                        ctlAxis = ctlVal < -ctlDz ? -1.0 : (ctlDz < ctlVal ? 1.0 : 0.0);
                    } else {
                        ctlAxis = 0.0;
                    }
                    pressed = ctlAxis """
            + comparison
            + ";"
        )

    return re.sub(
        r"^( +)pressed = GamePad.axisValue\(e, i, ([^\)]+)\) ([!<>=]+ 0\.0);", body, s, flags=re.MULTILINE
    )


def backhook(t):
    return re.sub(
        r"if \((this.grapplingWid \* this.grapplingWid) >= (.*ctlWy4.*)\) \{", r"if (\2 <= \1) {", t
    )


def blockcd(s):
    return s.replace(
        "cdInst = e1.cx - this.owner.cx;", "var ctlDelta:Float = e1.cx - this.owner.cx;"
    ).replace("(cdInst < 0.0 ? -cdInst : cdInst)", "(ctlDelta < 0.0 ? -ctlDelta : ctlDelta)")


def bolt(s):
    t = ground._ground_support(s).replace(
        "playReleaseSfx(null, null, false, null, null)", "playReleaseSfx(null, null)"
    )
    t = t.replace(
        "    var lib2: SpriteLib = bSpr.lib;",
        "    var ctlGroup: SpriteLib = null;\n    var ctlRandom = Std.random;\n    var lib2: SpriteLib = bSpr.lib;",
    )
    t = t.replace(
        'if (0 < 0 || !lib2.groups.exists("smallBolt")',
        'var ctlFrame = 0;\n    if (ctlFrame < 0 || !lib2.groups.exists("smallBolt")',
    )
    t = t.replace("LibGroup).frames.length <= 0", "LibGroup).frames.length <= ctlFrame").replace(
        "(Std.random == null ? Std.random : Std.random)", "(ctlRandom == null ? Std.random : ctlRandom)"
    )
    return t.replace("bSpr.set(null,", "bSpr.set(ctlGroup,").replace(
        "b.shootFromWeapon(this, cast 0, cast -2);", "b.shootFromWeapon(this, 0, -2);"
    )


def border(s):
    return (
        re.sub(
            r"^( +)var (viewport\d+): Viewport;",
            r"\1var ctlPad\2 = 100;\n\1var \2: Viewport;",
            s,
            flags=re.MULTILINE,
        )
        .replace(" >> 1) + 100", " >> 1) + ctlPadviewport2", 2)
        .replace(" >> 1) + 100", " >> 1) + ctlPadviewport3")
    )


def bridge(s):
    a = s.index("        var spr2: HSprite")
    b = s.index("        for (var44", a)
    return s[:a] + '        this.spr.set(null, "End");\n' + s[b:]


def bself(s):
    a = s.index("        if (this._level == null)")
    b = s.index("        if (var54 == var68)", a)
    return s[:a] + s[a:b].replace("this.", "(this : BridgeLever).") + s[b:]


def callback_and(t):
    t = re.sub(
        r"(this.owner.isOpponent\(e1\))\) \{\s*if \(e1.affects\[3\].length <= 0\) \{",
        r"\1 && e1.affects[3].length <= 0) {",
        t,
    )
    return re.sub(r"(\} else \{\s*var18 = false;\s*\})\s*\} else \{\s*var18 = false;\s*\}", r"\1", t)


def callback_y(t):
    return re.sub(
        r"^( +)if \((\(var107 .*)\) \{\n\1    ownerShootY = (.*);\n\1    var29 = (.*) >= ownerShootY;\n\1} else \{\n\1    var29 = false;\n\1}",
        r"\1var29 = \2 && \3 <= \4;",
        t,
        flags=re.MULTILINE,
    )


def cdexpr(s):
    pat = r"^( +)var (gameCd\d+): Cooldown;\n\1\2 = (.*);\n\1var (\w+): Int;\n\1\4 = (.*);\n\1var (\w+): Int;\n\1\6 = (.*);\n\1var (\w+): LevelMap;\n\1if \(this._level == null\) \{\n\1    \8 = null;\n\1} else \{\n\1    \8 = this._level.map;\n\1}\n\1var (\w+): Int;\n\1\9 = (.*);\n\1\2\._setCd\(\9,"

    def f(m):
        expr = (
            m[10]
            .replace(m[4], m[5])
            .replace(m[6], m[7])
            .replace(m[8], "(this._level == null ? null : this._level.map)")
        )
        return m[1] + m[3] + "._setCd(" + expr + ","

    return re.sub(pat, f, s, flags=re.MULTILINE)


def cdfps(t):
    return re.sub(
        r"^( +)(\w+\._setF\(\d+, \([^\n]+Math.random\(\)[^\n]+ \* )this.cd.baseFps,",
        r"\1var ctlRate = this.cd;\n\1\2ctlRate.baseFps,",
        t,
        flags=re.MULTILINE,
    )


def cds(t):
    return re.sub(r"this\.cd\._hasSetS\((\d+), ([\d.]+),", r"this.cd._hasSetF(\1, \2 * this.cd.baseFps,", t)


def cdseconds(s):
    pat = r"^( +)([\w.]+)\._setS\((\-?\d+), (.*), (true|false)\);"
    return re.sub(pat, r"\1\2._setF(\3, \4 * \2.baseFps, \5);", s, flags=re.MULTILINE)


def columns(s):
    return re.sub(
        r'id != "column([RL])Corner" && id != "columnCorners" \? null : "columnTileCorner(\w+)"',
        r'id == "column\1Corner" || id == "columnCorners" ? "columnTileCorner\2" : null',
        s,
    )


def directwish(s):
    t = wish(snames(s)).replace('var18 = "P_Wishes";', "")
    return t


def dlc_window(t):
    # Separate the callback captures from later locals with the same printed names.
    t = t.replace(
        "    var var16: (Void -> Void)", "    var rtCd = 1.0;\n    var var16: (Void -> Void)"
    ).replace("Math.ffloor(1.0 *", "Math.ffloor(rtCd *")
    t = t.replace(
        "var18 == null || !(var11 < var18.frames) || !false",
        "!(var18 != null && var11 < var18.frames && false)",
    )
    t = t.replace("tool.DLC.installMaskCacheDirty = false;", "tool.DLC.installMaskCacheDirty = var39;")
    t = t.replace("var8 = pixel(3.0);", "var rtY:Float = pixel(3.0);").replace(
        "tSlot.y = var8;", "tSlot.y = rtY;"
    )
    t = t.replace("    var zzSmooth0: Null<Bool> = null;\n", "").replace(
        '    var line: HSprite = new HSprite(Assets.ui, "walterWhite");',
        '    var zzSmooth0: Null<Bool> = null;\n    var line: HSprite = new HSprite(Assets.ui, "walterWhite", 0);',
    )
    t = re.sub(
        r"^( +)if \(!line.pivot.isUndefined && (!?)line.pivot.usingFactor\)",
        r"\1var rtP = line.pivot;\n\1if (!rtP.isUndefined && \2rtP.usingFactor)",
        t,
        flags=re.MULTILINE,
    )
    t = t.replace("getTile(dlcInfo.img)", "getTile(dlcInfo.img, 0, 0.0, 0.0, null)").replace(
        "tDesc.maxWidthWanted = wid - pixel(12.0);",
        "var rtMax: Float = wid - pixel(12.0);\n    tDesc.maxWidthWanted = rtMax;",
    )
    return ends2(ends(t))


def earlyaffix(t):
    a = t.index("    if (k != null")
    b = t.index("\n", a) + 1
    d = t.rindex("\n    }\n    return false;")
    return sink(
        t[:a]
        + "    if (k == null || !this.canReceiveAffixes()) return false;\n"
        + textwrap.indent(textwrap.dedent(t[b:d]), "    ")
        + "\n}"
    )


def earlyhook(t):
    t = re.sub(
        r"e1?\._team != this.owner._team\) \{\n +if \(e.affects\[3\].length <= 0\) \{",
        "e._team != this.owner._team && e.affects[3].length <= 0) {",
        t,
    )
    return re.sub(r"(var33 = true;\s*})\s*} else \{\s*var33 = true;\s*}", r"\1", t)


def ends(t):
    return (
        t.replace("    var screenCd: Cooldown = screen.cd;", "    {\n    var screenCd: Cooldown = screen.cd;")
        .replace("    var box: UIBox", "    }\n    var box: UIBox")
        .replace("        var8 = 0;", "        var var8 = 0;")
        .replace("    var var17: Float;", "    var var11: Float;\n    var var17: Float;")
    )


def ends2(t):
    return t.replace("    var var159: Int =", "    {\n    var var159: Int =").replace(
        "    var imageSlot:", "    }\n    var imageSlot:"
    )


def exitfirst(s):
    return re.sub(
        r"^    if \((\w+).life > 0 && !\1.destroyed\) \{\n([\s\S]*?)    \} else \{\n        this.destroyed = true;\n        return;\n    \}",
        lambda m: (
            f"    if ({m[1]}.life <= 0 || {m[1]}.destroyed) {{\n        this.destroyed = true;\n        return;\n    }}\n"
            + textwrap.indent(textwrap.dedent(m[2]), "    ").rstrip()
        ),
        s,
        flags=re.MULTILINE,
    )


def fastall(t):
    return re.sub(
        r"^( +)(\w+\.all\[\w+\].item);",
        r"\1var ctlIgnored:{var x:Int;var y:Int;} = \2;",
        t,
        flags=re.MULTILINE,
    )


def fontcast(s):
    return re.sub(
        r"^( +)(\w+) = (cast\(v0\d+, Float\));\n\1(var \w+: Text;\n\1\w+ = new Text\(\w+, null, null, )\2,",
        r"\1\4\3,",
        s,
        flags=re.MULTILINE,
    )


def fontskip(t):
    return t.replace("new Text(timeFlowP, true, null, 1.0, null, {", "new Text(timeFlowP, true, null, {")


def forge_panel(s):
    t = pivotvar(guikeys(s))
    t = forgesplit(forgereg(forgenear(forgechain(t))))
    t = framegap(txblock(frameinner(t)))
    return newlinewidth(wraprange(t, "var fCount2:", "var fb2:"))


def forgechain(s):
    s = re.sub(
        r"^( +)this.choiceMask.(width|height) = (\w+);\n\1(interactive\d+).\2 = \3;",
        r"\1\4.\2 = this.choiceMask.\2 = \3;",
        s,
        flags=re.MULTILINE,
    )
    return s.replace(
        "this.fb.getProperties(this.subText).paddingBottom = var264;\n    properties.paddingTop = var264;",
        "properties.paddingTop = this.fb.getProperties(this.subText).paddingBottom = var264;",
    )


def forgenear(t):
    return (
        t.replace(
            "emptyText3.maxWidthWanted = this.choiceMask.width;",
            "var ctlWidth: Float = this.choiceMask.width;\n        emptyText3.maxWidthWanted = ctlWidth;",
        )
        .replace(
            "emptyText4.posChanged = true;\n        emptyText4.y = choiceMaskHeight - var245 >> 1;",
            "var ctlY:Float = choiceMaskHeight - var245 >> 1;\n        emptyText4.posChanged = true;\n        emptyText4.y = ctlY;",
        )
        .replace(
            "var var278: Int = cast(fbMinWidth, Int) - Std.int(pixelScale2 * 12.0);",
            "var ctlGap = pixelScale2 * 12.0;\n    var var278: Int = cast(fbMinWidth, Int) - Std.int(ctlGap);",
        )
    )


def forgereg(t):
    return t.replace("var var382: Int =", "var var382: Float =").replace(
        "itemDesc2.posChanged = true;\n        itemDesc2.x = var404 - fbPaddingRight;",
        "var ctlX:Float = var404 - fbPaddingRight;\n        itemDesc2.posChanged = true;\n        itemDesc2.x = ctlX;",
    )


def forgesplit(s):
    t = lineblock(s)
    t = wraprange(t, "var boxScroller2:", "if (this.emptyText != null)")
    t = wraprange(t, "var fb4:", "if (this.itemDesc != null)")
    return t


def framegap(t):
    t = t.replace("var pixelScale2: Float = this.get_pixelScale();", "").replace(
        "var ctlGap = pixelScale2 * 12.0;", "var ctlGap = this.get_pixelScale() * 12.0;"
    )
    return t


def frameinner(t):
    return t.replace("var var47Line:Float;", "").replace("var47Line = ", "var var47Line: Float = ")


def gameint(s):
    return (
        s.replace("    var var8: Int;\n", "")
        .replace("var8 = (cast Data.item", "var var8: Int = (cast Data.item")
        .replace(
            "var8 = this.itemMeta.getDeathMoneyRetrieval",
            "var var8: Int = this.itemMeta.getDeathMoneyRetrieval",
        )
    )


def grant_wish(s):
    t = newwish(sink(directwish(s)))
    a = t.index("switch (itemToLegKind4)")
    b = t.index("var var334", a)
    u = (
        t[:a]
        + "var ctlLabel: String;\n            "
        + t[a:b].replace("var22 =", "ctlLabel =")
        + t[b:].replace("textWithTitle(var22,", "textWithTitle(ctlLabel,")
    )
    return labelshadow(wisheskey(u))


def gridbits(s):
    t = columns(readfirst(aliases(s)))
    t = t.replace("lmap3 = this.lmap;", "lmap3 = this.lmap;\n            var ctlRemoveBits = 32;").replace(
        "(32 ^ -1)", "(ctlRemoveBits ^ -1)"
    )
    return t


def hashguard(s):
    return re.sub(
        r"^( +)for \((\w+) in 0\.\.\.attachmentName.length\) \{\n(.*?)\n\1}",
        lambda m: (
            f"{m[1]}if (attachmentName.length != 0) {{\n{m[1]}    for ({m[2]} in 0...attachmentName.length) {{\n{m[1]}        var char{m[2]} = attachmentName.charCodeAt({m[2]});\n    "
            + m[3].replace("attachmentName.charCodeAt(" + m[2] + ")", "char" + m[2])
            + f"\n{m[1]}    }}\n{m[1]}}}"
        ),
        s,
        flags=re.MULTILINE,
    )


def hashspine(s):
    t = typedhash(s)
    t = re.sub(
        r"(Array<spine.support.utils.AttachmentMap.Entry<[^;]+>>) = cast (\w+.attachments).get",
        r"\1 = (cast \2 : haxe.ds.IntMap<\1>).get",
        t,
    )
    return slots(t)


def heldaxis(t):
    pat = r"^( +)(\w+)\.getMovementSticks\(true\);\n((?:\1[^\n]+\n){2})\1var (\w+): Float;\n\1if \(!\2.manualLock[^\n]+ \{\n([\s\S]*?)\n\1} else \{\n\1    \4 = 0.0;\n\1}"

    def f(m):
        p, r, setup, out, body = m.groups()
        c = re.findall(r"get_bindings\(\).primary\[(\d+)\]", body)
        scale = re.search(r" = -1.0 \* (\w+);", body)
        if c != ["12", "10"] or not scale:
            return m[0]
        rev = "ctlBack" + out
        pos = "ctlForward" + out
        return (
            p
            + r
            + ".getMovementSticks(true);\n"
            + p
            + "var "
            + rev
            + " = 12;\n"
            + p
            + "var "
            + pos
            + " = 10;\n"
            + setup
            + p
            + "var "
            + out
            + ": Float;\n"
            + p
            + f"if ({r}.isInputLocked()) {{\n{p}    {out} = 0.0;\n{p}}} else if ({r}.parent.isHeld({rev})) {{\n{p}    {out} = -1.0 * {scale[1]};\n{p}}} else if ({r}.parent.isHeld({pos})) {{\n{p}    {out} = 1.0 * {scale[1]};\n{p}}} else {{\n{p}    {out} = 0.0;\n{p}}}"
        )

    return re.sub(pat, f, t, flags=re.MULTILINE)


def hold_timer(t):
    t = press(invert(t))
    t = t.replace(
        "tool.Controller.SHORT_PRESS >= var166 - this.pressTimers[act]",
        "Sys.time() - this.pressTimers[act] <= tool.Controller.SHORT_PRESS",
    )
    t = t.replace("var166 = Sys.time();", "")
    return t.replace("var94 = var19;", "var ctlTmp: Bool = var19;\n            var94 = ctlTmp;", 1)


def hook(t):
    t = omitted(exitfirst(t))
    t = hookcos(wy(order_hook(t)))
    return inlinehook(earlyhook(backhook(t)))


def hookcos(s):
    return re.sub(
        r"^( +)var (var\d+): Float;\n\1\2 = (Math.(?:sin|cos)\(angBack\));\n\1(this.d[xy] = var\d+ \* )\2;",
        r"\1\4\3;",
        s,
        flags=re.MULTILINE,
    )


def inlinehook(t):
    return re.sub(
        r"^( +)var (var71[16]): Int;\n\1\2 = (.*);\n\1(this.d[xy] = )\2 \*",
        r"\1\4\3 *",
        t,
        flags=re.MULTILINE,
    )


def invert(s):
    return re.sub(
        r"^( +)if \((this\.mode & [\w.]+ != 0) && (\w+) >= 0\) \{\n\1    (\w+) = (hxd\.Key\.\w+\(\3\));\n\1\} else \{\n\1    \4 = false;",
        lambda m: (
            f"{m[1]}if ({m[2].replace('!=', '==')} || {m[3]} < 0) {{\n{m[1]}    {m[4]} = false;\n{m[1]}}} else {{\n{m[1]}    {m[4]} = {m[5]};"
        ),
        s,
        flags=re.MULTILINE,
    )


def labelshadow(q):
    a = q.index("switch (itemToLegKind4)")
    b = q.index("var var334:", a)
    return (
        q[:a]
        + q[a:b]
        .replace("var rtName = ", "var18 = ")
        .replace("(rtName : LocaleString)", "(var18 : LocaleString)")
        + q[b:]
    )


def lineblock(t):
    t = t.replace(
        "    var line3: HSprite = this.line;", "    var var47Line:Float;\n    var line3: HSprite = this.line;"
    )
    a = t.index("    var line3:")
    b = t.index("    this.fb.set_verticalSpacing")
    t = t[:a] + re.sub(r"\bvar47\b", "var47Line", t[a:b]) + t[b:]
    t = t.replace("    var47 = var368", "    var var47:Float = var368")
    return wraprange(t, "var var47Line:", "this.fb.set_verticalSpacing")


def lineend(t):
    a = t.index("var line4:")
    b = t.index("}", a)
    return t[:a] + "}\n    " + t[a:b].rstrip() + t[b + 1 :]


def lockcd(t):
    pat = r"^( +)var eCd: tool.Cooldown;\n\1eCd = e.cd;\n\1var \w+: Float;\n\1\w+ = Math.ffloor\((.*) \* e.cd.baseFps \* 1000.0\) / 1000.0;[\s\S]*?eCd.cdList.push\(\w+\);\n\1    }\n\1}"
    return re.sub(
        pat,
        r"\1var ctlRate = e.cd;\n\1e.cd._setF(320864256, \2 * ctlRate.baseFps, false);",
        t,
        flags=re.MULTILINE,
    )


def maskbounds(s):
    def f(m):
        p, x, v = m.groups()
        return f"{p}var ctlLimit{x} = {v};\n{p}for ({x} in 0...ctlLimit{x})"

    return re.sub(r"^( +)for \((\w+) in 0\.\.\.(\d+)\)", f, s, flags=re.MULTILINE)


def movegui(s):
    def f(m):
        pad, t, lit, rest = m.groups()
        key = "ctlKey" + str(m.start())
        return pad + f"var {key} = {lit};\n" + pad + t + key + rest + key + ";"

    return re.sub(
        r'^( +)((?:var dataGui.*\n(?:\1.*\n){0,6}?\1[^\n]*\.get\())("[^"]+")(\)[^\n]+\n(?:\1[^\n]*\n){0,5}?\1    throw [^\n]+ \+ )\3;',
        f,
        s,
        flags=re.MULTILINE,
    )


def multictx(s, module):
    pat = r"(?:function\(([^()\n]*)\): Void \{ |\(([^()\n]*)\) -> )(__anon_\d+)\((__ClosureCtx_\d+\.Ctx\(\w+(?:, \w+)+\))((?:, __lam\d+)*)\)(?:; })?"

    def f(m):
        args = [a.split(":")[0].strip() for a in (m[1] or m[2] or "").split(",") if a]
        if m[5] != "".join(", " + a for a in args):
            return m[0]
        bind = "(" + m[3] + ").bind(" + m[4] + ", _" * len(args) + ")"
        found = skills._BIND.fullmatch(bind)
        if not found:
            return m[0]
        lifted = skills._lift(found, module)
        if lifted == bind:
            return m[0]
        indent_prefix = s[s.rfind("\n", 0, m.start()) + 1 : m.start()]
        return lifted.replace("\n", "\n" + indent_prefix[: len(indent_prefix) - len(indent_prefix.lstrip())])

    return re.sub(pat, f, s)


def newgame(t):
    match = re.search(r"var8 = \(cast Data.item.byId.get\(var90\) : (.*)\).group;", t)
    if match is None:
        raise ValueError("missing typed item lookup")
    ty = match[1]
    t = t.replace('if ("PrisonerDefault" == null)', "if (var90 == null)").replace(
        "var13 = Data.item.byId.get(var90);\n            if (var13 == null)",
        "var ctlSkin:" + ty + " = Data.item.byId.get(var90);\n            if (ctlSkin == null)",
    )
    return t


def newlinewidth(t):
    t = lineend(t)
    return wraprange(t, "var line4:", "this.fb.set_verticalSpacing")


def newwish(s):
    t = s.replace("var var18: String;", "").replace(
        'if (var17 == "P_Wishes")', 'var var18: String = "P_Wishes";\n        if (var17 == var18)'
    )
    return t


def nullable(s):
    return s.replace("dh.getBest()", "(cast dh : tool.DecisionHelper<Null<Int>>).getBest()")


def omitted(s):
    return re.sub(r"(sightCheckCase\([^\n;]*?), false, null\)", r"\1, (null:Null<Int>))", s).replace(
        "playReleaseSfx(null, null, false, null, null)", "playReleaseSfx(null, null)"
    )


def order_hook(t):
    return re.sub(
        r"    if \(!this.owner.isUnconscious\(\)\) \{\n        if \(this.owner.affects\[23\].length <= 0\) \{([\s\S]*?)\n        } else \{\n            var89 = true;\n        }",
        lambda m: "    if (!this.owner.isUnconscious() && this.owner.affects[23].length <= 0) {" + m[1],
        t,
    )


def padblock(t):
    return wraprange(t, "var pixelScale: Float;", "var textF1:")


def padmath(s):
    return re.sub(
        r"^( +)var pixelScale: Float;\n\1pixelScale = this.get_pixelScale\(\);\n\1var var47: Float;\n\1var47 = cast\(v03, Float\);\n\1var var131: Int;\n\1var131 = Std.int\(pixelScale \* var47\);",
        r"\1var var131 = Std.int(this.get_pixelScale() * cast(v03, Float));",
        s,
        flags=re.MULTILINE,
    )


def panel_keys(t):
    keys = re.findall(r"var (ctlKey\d+) = ", t)
    if len(keys) != 8:
        raise ValueError("expected eight GUI lookups")
    t = wraprange(t, "var " + keys[1], "var textF1:")
    t = wraprange(t, "var " + keys[2], "var textDelta:")
    return re.sub(r"(t\.set_textColor\(var175\);\n)( +)\{\n( +)\}", r"\1\3}\n\3{", t)


def pipearray(s):
    return re.sub(
        r"    var var280: hl.NativeArray.*\n.*\n.*",
        r"    var pipes: Array<Dynamic> = [{parent: null, child: p}];",
        s,
    )


def pipeitem(s):
    ty = "{ var childs: Array<DynElem>; var cx: Int; var cy: Int; }"
    s = re.sub(r"^( +)var (child2|infoChild2|infoParent): Dynamic;\n\1\2 = .*;\n", "", s, flags=re.MULTILINE)
    return s.replace(
        "pipes.push({ parent: pipe, child: pipe.childs[j] });",
        "var ctlPair = { parent: pipe, child: (cast pipe.childs : Array<"
        + ty
        + ">)[j] };\n            pipes.push(ctlPair);",
    )


def pipes(s):
    return s.replace(
        "for (c in p.childs)",
        "for (c in (cast p.childs : Array<{ var childs: Array<DynElem>; var cx: Int; var cy: Int; }>))",
    )


def pivotvar(s):
    return re.sub(
        r"^( +)if \(!(\w+).pivot.isUndefined && (!?)\2.pivot.usingFactor\) \{",
        r"\1var ctlPivot = \2.pivot;\n\1if (!ctlPivot.isUndefined && \3ctlPivot.usingFactor) {",
        s,
        flags=re.MULTILINE,
    )


def pointliteral(s):
    a = s.index("        var var20: { var cx:")
    b = s.index("var71.push(var20);", a) + len("var71.push(var20);")
    return (
        s[:a]
        + """        var71.push({cx: i, cy: (this._level == null ? null : this._level.map).getCeilY(i, pf.walkY, null, null), walkY: pf.walkY});"""
        + s[b:]
    )


def posinfos(s):
    return re.sub(
        r"^( +)var (\w+): haxe.PosInfos = cast \{\};\n\1\2.fileName = (.*?);\n\1\2.lineNumber = (.*?);\n\1\2.className = (.*?);\n\1\2.methodName = (.*?);",
        r"\1var \2 = {fileName: \3, lineNumber: \4, className: \5, methodName: \6};",
        s,
        flags=re.MULTILINE,
    )


def press(s):
    start = s.index("        if (Sys.time() >= this.suspendTimer)")
    found = s.index("this.needRelease[act] = false;", start)
    end = s.index("        } else {", s.index("this.pressTimers[act] = -1.0;", found))
    return (
        s[:start]
        + "        if (Sys.time() >= this.suspendTimer && this.needRelease[act]) {\n            this.needRelease[act] = false;\n"
        + s[end:]
    )


def readfirst(s):
    return re.sub(
        r"^( +)(\w+\[\w+\]) = \2 ([|&]) ([^;\n]+);",
        lambda m: f"{m[1]}var ctlCell{m.start()} = {m[2]};\n{m[1]}{m[2]} = ctlCell{m.start()} {m[3]} {m[4]};",
        s,
        flags=re.MULTILINE,
    )


def reorder(s):
    return re.sub(
        r"if \((\(\(viewport[23].wid >> 1\) \+ ctlPadviewport[23] : Float\)) >= (\(var\d+ < 0.0 \? -var\d+ : var\d+\))\)",
        r"if (\2 <= \1)",
        s,
    )


def samearms(s):
    return s.replace(
        "if (Math.abs(this.spr.rotation - this.parent.spr.rotation) < Math.PI) {",
        "var ctlDelta: Float = Math.abs(this.spr.rotation - this.parent.spr.rotation);\n                if (ctlDelta < Math.PI) {",
    )


def samples(t):
    pat = r"^( +)(\w+) = \((\w+) >= 0 && \3 < this.wid && (\w+) >= 0 && \4 < this.hei\) \? (this.grid\[.*\]) : s.outsideVal;\n\1if \(s.earlyFilter != null && !s.earlyFilter\(\2\)\) \{\n\1    (\w+) = false;[\s\S]*?\n\1\}$"

    def sample(m):
        p, v, x, y, grid, b = m.groups()
        return f"{p}var ctlOutside{v} = s.outsideVal;\n{p}{v} = {x} < 0 || {x} >= this.wid ? ctlOutside{v} : ({y} < 0 || {y} >= this.hei ? ctlOutside{v} : {grid});\n{p}{b} = ctlTest(s, {v});"

    z = re.search(pat, t, re.MULTILINE)
    if not z:
        return t
    body = textwrap.dedent(z[0]).split("\n", 1)[1].replace(z[2], "v").replace(z[6] + " = ", "")
    body = (
        "    inline function ctlTest(s: Selector, v: Int): Bool {\n"
        + textwrap.indent("return " + body, "        ")
        + "\n    }\n"
    )
    return re.sub(pat, sample, t, flags=re.MULTILINE).replace(" {\n", " {\n" + body, 1)


def scarf(s):
    a = s.index("        var thickMovement2:")
    b = s.index("0.07 * var974;", a) + len("0.07 * var974;")
    return (
        s[:a]
        + "        this.thickMovement += {\n"
        + textwrap.indent(
            s[s.index("        var var955:", a) : s.index("        this.thickMovement =", a)], "    "
        )
        + "            0.07 * var974;\n        };"
        + s[b:]
    )


def scorealias(t):
    return re.sub(
        r"^( +)for \(\w+ in 0\.\.\.dhElementsCount\d*\) \{\n[\s\S]*?^\1\}",
        lambda m: m[0].replace("this.", "(this : Mob)."),
        t,
        flags=re.MULTILINE,
    )


def scoregame(s):
    for n, v in [("var107", "false"), ("var157", "true")]:
        pat = (
            r"^( +)switch \(mode\) \{\n\1    case NewScoringGame:\n\1        "
            + n
            + " = "
            + v
            + r";\n\1    default:\n([\s\S]*?\n\1        "
            + ("var107 = !var104;" if n == "var107" else "}")
            + r")\n\1\}"
        )
        s = re.sub(
            pat,
            lambda m, n=n, v=v: (
                m[1]
                + "if (mode != LaunchMode.NewScoringGame) {\n"
                + textwrap.indent(textwrap.dedent(m[2]), m[1] + "    ")
                + "\n"
                + m[1]
                + "} else {\n"
                + m[1]
                + "    "
                + n
                + " = "
                + v
                + ";\n"
                + m[1]
                + "}"
            ),
            s,
            flags=re.MULTILINE,
        )
    return s


def scoreinline(s):
    return re.sub(
        r"        var score2: Int = this._infos.score;\n[\s\S]*?        game2.addScore\(this, score2 \* var429\);",
        r"        game2.addScore(this, this._infos.score * (this.elite ? this.scoreModeEliteValue : 1));",
        s,
    )


def selfalias(t, ty):
    pat = r"^([ ]+)for \(\w+ in 0\.\.\.\(?\w+\.elementsCount\)?\) \{\n[\s\S]*?^\1\}"
    return re.sub(pat, lambda m: m[0].replace("this.", f"(this : {ty})."), t, flags=re.MULTILINE)


def slots(s):
    def f(m):
        p, v, arr = m.groups()
        var = "ctlIndex" + v
        return p + f"for ({var} in 0...{arr}.length) {{\n{p}    var {v} = {arr}[{var}];"

    return re.sub(r"^( +)for \((\w+) in (get\d+)\) \{", f, s, flags=re.MULTILINE)


def speed_panel(s):
    t = fontskip(widthcast(fontcast(access_once(movegui(s)))))
    return padmath(panel_keys(speedblock(padblock(anchoredinline(t)))))


def speedblock(t):
    return wraprange(t, "var textDelta:", "var textF2:")


def tagged(s):
    return taglocal(tags(earlyaffix(s)))


def taglocal(s):
    return re.sub(
        r"^( +)if \(fa.affix == aInf.id\)",
        r"\1var20 = fa.affix;\n\1if (var20 == aInf.id)",
        s,
        flags=re.MULTILINE,
    )


def tags(s):
    return s.replace("aInf.forbiddenTags)", "(cast aInf.forbiddenTags : Array<{ var tag: String; }>))")


def telelock(s):
    t = cds(nullable(scorealias(ground._ground_support(cdexpr(s)))))
    # Keep the first limit local and use the member directly on later loops.
    t = re.sub(
        r"^ +var (dhElementsCount\d+): Int = dh\.elementsCount;\n( +for \(\w+ in 0\.\.\.)\1\)",
        r"\2dh.elementsCount)",
        t,
        flags=re.MULTILINE,
    )
    return lockcd(t)


def tentacle(t):
    t = t.replace("this.playHitSfx(null, null, false, null, null);", "this.playHitSfx(null, null);")
    return re.sub(
        r"^( +)var propsSpeed: Null<Float> = cinf.props.speed;\n\1(\w+.speed) = cast\(propsSpeed, Float\);",
        r"\1\2 = cast(cinf.props.speed, Float);",
        t,
        flags=re.MULTILINE,
    )


def tilemask(t):
    # The four samples for each cell are evaluated clockwise. The last bit is
    # converted to an integer after loading the start matrix, unlike the rest.
    t = samples(t)
    for start, end, initial in [
        ("var13 = x - 1;", "if (Parser.START_MATRIX[", "first"),
        ("var var237: Int = x1 - 1;", "var sample: Int =", "var sample: Int = "),
        ("var var430: Int = x1 - 1;", "sample = var540", "sample = "),
    ]:
        a = t.index(start)
        b = t.index(end, a)
        section = t[a:b]
        refs = list(re.finditer(r"\bvar\d+ = ctlTest\(s, (var\d+)\);", section))
        if len(refs) != 4:
            raise ValueError("Expected four corner probes")
        bits = []
        cursor = 0
        for i, m in enumerate(refs):
            prefix = []
            for line in section[cursor : m.start()].splitlines():
                stmt = line.strip()
                if stmt.startswith(m[1] + " = "):
                    prefix.append(stmt[len(m[1]) + 3 :])
                elif re.fullmatch(r"var\d+ = \w+ - 1;", stmt):
                    prefix.append("var " + stmt)
                elif stmt.startswith("var ctlOutside") or re.fullmatch(r"var var\d+: Int = \w+ - 1;", stmt):
                    prefix.append(stmt)
            probe = "ctlTest(s, ({ " + " ".join(prefix) + " }))"
            bits.append("(" + probe + " ? 1 : 0)" + (" << " + str(i) if i else ""))
            cursor = m.end()
        pad = t[t.rfind("\n", 0, a) + 1 : a]
        sep = " |\n" + pad + "    "
        if initial == "first":
            out = (
                "var ctlBase = "
                + sep.join(bits[:3])
                + ";\n"
                + pad
                + "var ctlBit = "
                + probe
                + ";\n"
                + pad
                + "if (Parser.START_MATRIX[ctlBase | (ctlBit ? 1 : 0) << 3]) {"
            )
        else:
            out = initial + sep.join(bits) + ";"
        t = t[:a] + out + t[t.index("\n", b) :]
    return t


def tileref(s):
    return re.sub(
        r"switch \(iKind2\) \{\n( +case Weapon\(enumParam821\):[\s\S]*?)\n( +)}",
        lambda m: (
            "var var60: h2d.Tile = switch (iKind2) {\n" + m[1].replace("var60 = ", "") + "\n" + m[2] + "};"
        ),
        s.replace("    var var60: h2d.Tile = cast null;\n", ""),
    )


def txblock(t):
    for a, b in [
        ("var boxScroller2:", "var sliderScroller2:"),
        ("var sliderScroller2:", "var sliderScroller3:"),
        ("var sliderScroller3:", "var choicesFlow2:"),
    ]:
        t = wraprange(t, a, b)
    return t.replace("var choicesFlow2: h2d.Flow =", "var var47:Float;\n    var choicesFlow2: h2d.Flow =")


def typedhash(t):
    t = hashguard(t)
    return re.sub(r"Std.int\((31 \* \(31 \+ \w+\) \+ slotIndex)\)", r"Std.int((\1 : Float))", t)


def widthcast(t):
    return re.sub(
        r"^( +)(?:var )?(\w+) = (cast\(v0\d+, Float\));\n\1(var \w+: Null<Int>;\n\1\w+ = \w+.set_maxWidth\(Std.int\(\w+ \* )\2",
        r"\1\4\3",
        t,
        flags=re.MULTILINE,
    )


def wish(s):
    t = (
        s.replace("0, true, true, false, 0, null", "true, true, (null:Array<String>)")
        .replace('var var18: String = "P_Wishes";', "var var18: String;")
        .replace("var143 = (cast itemToLeg._itemData);", "")
    )
    return t


def wisheskey(t):
    t = re.sub(
        r"^( +)var22 = (var\d+);\n\1var18 = \2;",
        r"\1var ctlValue = \2;\n\1var18 = ctlValue;",
        t,
        flags=re.MULTILINE,
    )
    return t.replace("var var22: String;", "")


def wraprange(t, a, b):
    p = t.index(a)
    q = t.index(b, p + len(a))
    k = t.rfind("\n", 0, p) + 1
    h = t.rfind("\n", 0, q) + 1
    pad = t[k:p]
    return t[:k] + pad + "{\n" + textwrap.indent(t[k:h], "    ") + pad + "}\n" + t[h:]


def wy(s):
    for k, j in ((3, ""), (4, "2")):
        s = s.replace(
            f"wx{k}: Float = this.wx;", f"wx{k}: Float = this.wx;\n        var ctlWy{k} = this.wy;"
        ).replace(f"wx{k} = this.wx;", f"wx{k} = this.wx;\n        var ctlWy{k} = this.wy;")
        s = s.replace(f"(ownerShootYHook{j} - this.wy)", f"(ownerShootYHook{j} - ctlWy{k})")
    return s


def scoped_walk(s, original, rebuilt, walk, *, scoped=True):
    """Restore a learned traversal while limiting further rewrites to its caller."""
    if walk is None:
        return s
    text, spans = traversal.restore(s, original, rebuilt, walk)
    if not spans:
        return s
    # Do not re-inline or rename expressions inside a verified expansion.
    markers = []
    for idx, (pad, block) in enumerate(spans):
        token = pad + f"__slice{idx}();"
        if token in text or text.count(block) != 1:
            return s
        markers.append((token, block))
        text = text.replace(block, token)
    text = ground._ground_support(text)
    text = traversal_inputs.local(text, original["ops"])
    text = traversal_filters.recover(text, original)
    text = traversal_filters.scoring(text, original)
    text = cdfps(aoemap(text))
    if scoped:
        text = snames(sink(access_once(text)))
    for token, block in markers:
        if text.count(token) != 1:
            return s
        text = text.replace(token, block)
    return text


def platform_walk(s, original, rebuilt, walk):
    t = scoped_walk(s, original, rebuilt, walk, scoped=False)
    if t == s:
        return s
    t = wraprange(t, "var var18: Float;", "var var923: Bool;")
    # Keep the receiver null check before the first argument branches.
    pattern = (
        r"^( +)var var837: Int = (.*);\n\1var var851: Int = (.*);\n"
        r"\1var pf: Platform;\n\1pf = super\.get_pf\(\);\n\1move2\.goto\(var851, pf\.walkY\);"
    )

    def emit(m):
        pad, direction, edge = m.groups()
        if edge.count("var837") != 1:
            return m[0]
        return pad + "move2.goto(" + edge.replace("var837", direction) + ", super.get_pf().walkY);"

    out = re.sub(pattern, emit, t, flags=re.MULTILINE)
    return out if out != t else s


def _rules(s, original, rebuilt, module, walk=None):
    """Delay all image-dependent work until a matching rule is evaluated."""
    return (
        (
            "grid-load-before-store",
            ("function renderFloorStamps(", "decoGrid2[", "decoGrid2: Array<Int>"),
            lambda: readfirst(maskbounds(aliases(s))),
        ),
        (
            "grid-load-before-store",
            ("function addVaniaTorch(", "decoGrid2[", "decoGrid2: Array<Int>"),
            lambda: readfirst(maskbounds(aliases(s))),
        ),
        (
            "corner-clear",
            (
                "function decorateRoom(",
                "lmap2.decoGrid[var22 +",
                "lmap3 = this.lmap;",
                "decoGrid2[",
                "(32 ^ -1)",
            ),
            lambda: gridbits(s),
        ),
        (
            "column-clear",
            ("function decorateRoom(", "columnCorners", "lmap3 = this.lmap;", "(32 ^ -1)"),
            lambda: sink(gridbits(s)),
        ),
        ("gamepad-dead-zone", ("pressed = GamePad.axisValue(e, i,", "function update("), lambda: axis(s)),
        (
            "press-timer",
            ("var166 = Sys.time();", "this.pressTimers[act]", "this.needRelease[act]", "var94 = var19;"),
            lambda: hold_timer(s),
        ),
        (
            "typed-attachment-buckets",
            ("attachmentName.charCodeAt(", "Array<spine.support.utils.AttachmentMap.Entry", "slotIndex"),
            lambda: hashspine(s),
        ),
        (
            "forbidden-tag-elements",
            ("aInf.forbiddenTags)", "fa.affix == aInf.id", "this.canReceiveAffixes()"),
            lambda: tagged(s),
        ),
        (
            "ray-receiver",
            ("this.godRays.a = 0.8 +", ".getGroundYr("),
            lambda: ground._ground_support(s).replace(
                "this.godRays.a = 0.8", "var ctlRays = this.godRays; ctlRays.a = 0.8"
            ),
        ),
        (
            "ambush-points",
            ("var71.push(var20);", "function setAmbush(", ".elementsCount"),
            lambda: selfalias(pointliteral(s), "Fugitive"),
        ),
        (
            "viewport-cost",
            ("function getJumpingSpot(", ".elementsCount", "viewport2.wid", "viewport3.wid"),
            lambda: reorder(fastall(border(selfalias(s, "ShopMimic")))),
        ),
        (
            "scarf-angle",
            ("thickMovement2:", "this.parent.spr.rotation", "0.07 * var974;"),
            lambda: samearms(scarf(channel.recover(s, original["ops"], rebuilt["ops"], ""))),
        ),
        (
            "typed-pipe-edges",
            ("for (c in p.childs)", "var var280: hl.NativeArray", "child: pipe.childs[j]"),
            lambda: pipearray(pipeitem(pipes(s))),
        ),
        (
            "optional-shot-offsets",
            (
                '"smallBolt"',
                "b.shootFromWeapon(this, cast 0, cast -2);",
                "var lib2: SpriteLib = bSpr.lib;",
                "bSpr.set(null,",
            ),
            lambda: bolt(s),
        ),
        (
            "typed-score-argument",
            ("game2.addScore(this, score2 * var429);", "switch (iKind2)", "case Weapon(enumParam821):"),
            lambda: tileref(scoreinline(cdfps(snames(s)))),
        ),
        (
            "area-map-owner",
            (".fastAoeAccess[", "._setF(331350016,", "this.queuedOldSkill", "getGroundYr("),
            lambda: aoemap(cdfps(sink(ground._ground_support(s)))),
        ),
        (
            "shared-teleport-cost",
            (
                "this.btTarget.cx + -2",
                "dhElementsCount",
                "this.aggrTeleport.isReady()",
                "e.canUseAggressiveTeleport()",
                "eCd.cdList.push(cdInst2);",
            ),
            lambda: telelock(s),
        ),
        (
            "bridge-frame",
            (
                "var spr2: HSprite = this.spr;",
                'spr2.groupName = "End";',
                "var54 == var68",
                "en.inter.PurpleBridge",
            ),
            lambda: sink(bself(bridge(s))),
        ),
        (
            "sickle-probes",
            ("function sickles(", "groundYr3", "getGroundYr("),
            lambda: sink(ground._ground_support(s)),
        ),
        (
            "bound-tentacle-callbacks",
            (
                "this.chain.onHook = (",
                "this.chain.onReachWall = () ->",
                "this.chain.onReachNothing = () ->",
                "__ClosureCtx_",
            ),
            lambda: blockcd(callback_and(callback_y(tentacle(ground._ground_support(multictx(s, module)))))),
        ),
        (
            "sampled-tile-selector",
            ("function getCollisionPolygons(", "if (Parser.START_MATRIX[", "var var430:", "s.outsideVal;"),
            lambda: tilemask(s),
        ),
        (
            "hook-retraction",
            ("ownerShootXHook2", "sightCheckCase(", "this.grapplingWid * this.grapplingWid", "var711 = "),
            lambda: hook(s),
        ),
        (
            "dlc-window-lifetimes",
            (
                "screenCd._getCdObject(var8);",
                "dlcInfo.img",
                "var zzSmooth0",
                "tDesc.maxWidthWanted = wid - pixel(12.0);",
            ),
            lambda: dlc_window(s),
        ),
        (
            "vertical-input",
            (
                "function isUsingInputs(",
                "heroController2.getMovementSticks(true);",
                "heroController3.getMovementSticks(true);",
                "731906048",
                "725614592",
            ),
            lambda: cdseconds(sink(heldaxis(input_calls.fold(s)))),
        ),
        (
            "mode-and-skin",
            (
                "function newGame(",
                "var13 = Data.item.byId.get(var90);",
                "case NewScoringGame:",
                "var8 = this.itemMeta.getDeathMoneyRetrieval(",
            ),
            lambda: gameint(
                scoregame(newgame(sink(posinfos(s)))).replace(
                    "mode != LaunchMode.NewScoringGame", "!mode.match(LaunchMode.NewScoringGame)"
                )
            ),
        ),
        (
            "wishes-label",
            (
                "function tryToApplyWishesPerk(",
                'var18 = "P_Wishes";',
                "switch (itemToLegKind4)",
                "ig.generateStats(offhand",
            ),
            lambda: grant_wish(s),
        ),
        (
            "platform-walk-order",
            (
                "function behaviourAi(",
                "if (null != null)",
                ".isPositionEmptyWithoutOneWay",
                "var var18: Float;",
                "var var923: Bool;",
                "move2.goto(var851, pf.walkY);",
                "var var837: Int = (aTarget6 == null",
            ),
            lambda: platform_walk(s, original, rebuilt, walk),
        ),
        (
            "paired-hero-walks",
            (
                "function fixedUpdate(",
                "super.sightCheckCase(gameHero.cx - 1,",
                "super.sightCheckCase(gameHero5.cx - 1,",
                "if (null != null)",
                ".isPositionEmptyWithoutOneWay",
            ),
            lambda: scoped_walk(s, original, rebuilt, walk),
        ),
        (
            "delta-time-labels",
            (
                "function initSpeedrunPanel(",
                "shp_levelParentFlowVPad",
                "var textF1:",
                "t.set_textColor(var175);",
                "var textDelta:",
                "Lang.sprTime(var61, true, false)",
            ),
            lambda: speed_panel(s),
        ),
        (
            "forge-pivot-scopes",
            (
                "function onResize(",
                "this.itemDesc.onResize(cast -1, this.choiceMask.height)",
                "line2.pivot.usingFactor",
                "var sliderScroller3:",
                "var fCount2:",
            ),
            lambda: forge_panel(s),
        ),
    )


def accepts_source(src):
    """Test only the source anchors, before computing image signatures."""
    if not src:
        return False
    return any(all(marker in src for marker in markers) for _, markers, _ in _rules(src, None, None, ""))


# Each proposal has both a structural source guard and a paired-image guard.
# Keep this module opt-in. The manifest belongs to the caller.
def candidates(src, original, rebuilt, module="", *, walk=None):
    """Propose rewrites for a mismatch in a generated Haxe method.

    Requires complete paired records, including strict digests. The caller
    must recompile and validate changes, including their effects on callers.
    A recipe name is a suggestion and does not imply a successful match.
    """
    if not src or not original or not rebuilt or not original.get("ops") or not rebuilt.get("ops"):
        return
    if not original.get("type") or original["type"] != rebuilt.get("type"):
        return
    if original.get("reason") or rebuilt.get("reason"):
        return
    if not original.get("digest") or not rebuilt.get("digest"):
        return
    if original["digest"] == rebuilt["digest"]:
        return
    for label, markers, emit in _rules(src, original, rebuilt, module, walk):
        if not all(marker in src for marker in markers):
            continue
        try:
            candidate = emit()
        except (ValueError, IndexError):
            continue
        if candidate and candidate != src:
            yield label, re.sub(r"[ \t]+$", "", candidate, flags=re.MULTILINE)
