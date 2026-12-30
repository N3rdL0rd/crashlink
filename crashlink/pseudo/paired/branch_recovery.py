"""Opt-in source recovery for branch joins, typed callbacks and evaluation order.

These rules target specific generated Haxe shapes and preserved local names.
The table in _rules lists the required anchors and the order of transforms.
They are heuristic proposals for paired recovery only. Always confirm the
rebuilt parent and every closure against the input image before accepting.
"""

import re
import textwrap
from collections import Counter

from . import callback_bindings, helper_loops, traversal
from . import ground_inputs as ground
from . import guided_recovery as guided
from .batch_captures import guikeys
from .batch_inline import sink


def advance(t):
    return t.replace(
        "var var49: Float = time * this.timeScale * state2.timeScale;",
        "var var49: Float = time * this.timeScale;\n    var49 *= state2.timeScale;",
    )


def air_shot(s):
    t = sink(ffactor(s))
    t = tacguard(tacdist(tacfirst(t))).replace(
        "if (this.cy < this.aTarget.cy)", "if (this.aTarget.cy > this.cy)"
    )
    return target_y(props(tacscope(t)))


def allrooms(s):
    a = s.index("var var26: Room;")
    b = s.index("var var153: Int;", a)
    c = s.index("\n                } else {\n                    var201 = false;", b)
    d = s.index("\n            } else {", c)
    x = "(this._level == null ? null : (this._level == null ? null : this._level.map).getRoomAt(this.cx, this.cy)) != null"
    return (
        s[:a]
        + "if ("
        + x
        + " && "
        + x.replace("this.", "e1.")
        + ") {\n"
        + textwrap.indent(textwrap.dedent(s[b - 20 : c]), "                ")
        + s[d:]
    )


def alternate(t):
    a = t.index("var var224: Bool;")
    b = t.index("if (!var224)", a)
    c = t[t.index("if (cx3", a) + 4 : t.index(") {", t.index("if (cx3", a))]
    d = t[t.index("var224 = ", a) + 9 : t.index(";", t.index("var224 = ", a))]
    return t[:a] + f"if (!({c} ? {d} : true))" + t[b + len("if (!var224)") :]


def animate(s):
    """Keep track and queue operations in source order during Haxe optimization."""
    t = track_slot(track_loop(track_size(queue_reads(queue_dispatch(s)))))
    return "@:analyzer(ignore) " + track_choice(t)


def array_location(t, k):
    for j, name in enumerate(["currentTierBosses", "var59"]):
        if not (1 << j) & k:
            continue
        m = re.search(r"^    var " + name + r": (Array<.*>);\n", t, re.MULTILINE)
        if m:
            t = t.replace(m[0], "").replace(name + " = ([]", "var " + name + ": " + m[1] + " = ([]", 1)
    return t


def assigns(s):
    return re.sub(
        r"^( +)var (\w+): Float = (\(.+\?.+\));\n\1(\w+\.\w+ = )\2", r"\1\4\3", s, flags=re.MULTILINE
    )


def beforetarget(s):
    return re.sub(
        r"(\(\w+\.cx \+ \w+\.xr\) \* 24.0) < \(this.cx \+ this.xr\) \* 24.0 \? -1 : 1",
        r"{ var ctlPos = (this.cx + this.xr) * 24.0; \1 < ctlPos ? -1 : 1; }",
        s,
    )


def bodydir(s):
    return re.sub(
        r"^( +)var var984: Int;[\s\S]*?^\1}\n\1var998 =",
        r"\1var var984: Int = (item7 == null ? body3.dir : ((body3.cx + body3.xr) * 24.0 > (item7.cx + item7.xr) * 24.0 ? -1 : 1));\n\1var998 =",
        s,
        flags=re.MULTILINE,
    )


def bodyscale(s):
    return s.replace("this.bodyScale", "(this : WeakHomunculusHead).bodyScale")


def borderdir(s):
    return re.sub(r"(\(aTarget\d+.cx \+ aTarget\d+.xr\) \* 24.0) < (element\d+.x)", r"\2 > \1", s)


def long_mode_loop(s):
    return re.sub(
        r"^( +)i = 0;\n\1var dataLongModeLength: Int = data.longModeLength;\n\1while \(i < dataLongModeLength\) \{\n\1    i\+\+;",
        r"\1for (i in 0...data.longModeLength) {",
        s,
        flags=re.MULTILINE,
    )


def filter_loop(s):
    return s.replace(
        "for (var110 in array) {",
        "var ctlIdx = 0;\n    var ctlFilter = array;\n    while (ctlIdx < ctlFilter.length) {\n        var var110 = ctlFilter[ctlIdx];\n        ctlIdx++;",
    )


def boss_loop(s):
    return re.sub(
        r"^( +)for \(b in (\(cast data\.bosses : Array<.+>\))\) \{",
        r"\1var ctlBosses = \2;\n\1var ctlI = 0;\n\1while (ctlI < ctlBosses.length) {\n\1    var ctlPos = ctlI++;\n\1    var b = ctlBosses[ctlPos];",
        s,
        flags=re.MULTILINE,
    )


def stage_failure(t):
    a = t.index("    if (array.length != 0 &&")
    b = t.index("\n", a)
    c = t.rindex("    } else {\n        tool.log.LogUtils.logError")
    d = t.index("\n    }", c + 12)
    return (
        t[:a]
        + "    if (array.length == 0 || (this.length != tool.bossRush.BossRushModeLength.Short && array.length < data.longModeLength)) {"
        + t[c + 12 : d]
        + "\n    }\n"
        + textwrap.dedent(t[b + 1 : c]).replace("\n", "\n    ").join(["    ", ""]).rstrip()
        + t[d + 6 :]
    )


def stage_length(t):
    return t.replace("Array<{}>).length", "Array<{ var id: String; }>).length")


def brutal_flip(s):
    a = s.index("        if (!(2.5 >= Math.abs(")
    b = s.index("\n", a) + 1
    c = s.index("\n        } else {", b)
    d = s.index("\n        }\n        if (super.insideRoom()", c)
    return (
        s[:a]
        + "        if (Math.abs(this.aTarget.cy + this.aTarget.yr - (this.cy + this.yr)) <= 2.5 || Math.abs(this.aTarget.cx + this.aTarget.xr - (this.cx + this.xr)) > 0.7) {"
        + s[c + len("\n        } else {") : d]
        + "\n        } else {\n"
        + s[b:c]
        + s[d:]
    )


def cached_bool(t):
    """Use the just-computed comparison when the same expression guards the branch."""
    return re.sub(
        r"^( +)var (\w+): Bool = (\w+ (?:[<>]=?|[!=]=) (?:\w+|-?\d+\.?\d*));\n\1if \(\3\)",
        r"\1var \2: Bool = \3;\n\1if (\2)",
        t,
        flags=re.MULTILINE,
    )


def callbackret(s):
    s = re.sub(
        r"^( +)(\w+\.(?:remove|score)\(function\(element\d+\) \{\n)\1var (\w+): Bool;",
        r"\1\2\1    var \3: Bool;",
        s,
        flags=re.MULTILINE,
    )
    return return_selection(s)


def return_selection(s):
    def f(m):
        outer, p, _v, inner, cond, st, expr, fallback = m.groups()
        return (
            outer
            + inner
            + p
            + "return "
            + cond
            + " ? {\n"
            + st
            + p
            + "    "
            + expr
            + ";\n"
            + p
            + "} : "
            + fallback
            + ";"
        )

    return re.sub(
        r"(^ +\w+\.(?:remove|score)\(function\(element\d+\) \{\n)( +)var (\w+): Bool;\n((?:(?!^[ ]*\}\);)[\s\S])*?)^\2if \(([^\n]+)\) \{\n((?:\2    [^\n]*\n)*?)\2    \3 = (.+);\n\2} else \{\n\2    \3 = (true|false);\n\2}\s+return \3;",
        f,
        s,
        flags=re.MULTILINE,
    )


def void_callback(t):
    return re.sub(
        r"^( +\w+\.cm\.__add\()\(\) -> (.*), (-?\d+), null\);",
        r"\1function(): Void { \2; }, \3, null);",
        t,
        flags=re.MULTILINE,
    )


def chase(s):
    a = s.index("    if (this.didIntroduce != false")
    b = s.index("\n", a) + 1
    c = s.index("\n    } else {", b)
    d = s.index("\n    }", c + 9)
    return (
        s[:a]
        + "    if (this.didIntroduce == false || this.cd.fastCheck.exists(1042284544) || this._level.game.hasCinematic() || this.cd.fastCheck.exists(1048576000) || this.aTarget == null) return;\n"
        + textwrap.indent(textwrap.dedent(s[b:c]), "    ")
        + s[d + len("\n    }") :]
    )


def chasegoto(s):
    return re.sub(
        r"^( +)var var351: Int = (.*);\n\1var var365: Int = (.*);\n\1var pf3: Platform;\n\1pf3 = super.get_pf\(\);\n\1move2.goto\(var365, pf3.walkY\);",
        lambda m: m[1] + "move2.goto(" + m[3].replace("var351", m[2]) + ", super.get_pf().walkY);",
        s,
        flags=re.MULTILINE,
    )


def chickvel(s):
    return re.sub(
        r"(?m)^([^\n]*(?:\bdx[23]\b|\bdy[23]\b)[^\n]+)$",
        lambda m: m[0].replace("this.dx", "(this : Chicken).dx").replace("this.dy", "(this : Chicken).dy"),
        s,
    )


def collapse(t):
    return re.sub(
        r"^( +)var (\w+): Int;\n\1\2 = (\w+\.wid);\n(\1[^\n]* \* )\3\]", r"\4\3]", t, flags=re.MULTILINE
    )


def collision_flags(s):
    """Collapse the all-true fallback into a short-circuit expression."""
    p = r"^( +)var (\w+): Bool;\n\1if \((\w+)\) \{\n\1    \2 = (levelMap[356]\.collisions\[.*?\] & 289 == 1 \|\| .+?);\n\1} else \{\n\1    \2 = true;\n\1}\n\1(\w+) = \2;"
    return re.sub(p, r"\1\5 = !\3 || \4;", s, flags=re.MULTILINE)


def combat(t):
    a = t.index("    dh.remove(function(element2)")
    b = t.index("    dh.remove(function(element3)", a)
    p = 'element2.countParents("Combat")'
    expr = p + " < m.minCombatsBefore && (m.maxCombatsBefore < 0 || " + p + " > m.maxCombatsBefore)"
    u = "return " + expr + ";"
    return t[:a] + "    dh.remove(function(element2) {\n        " + u + "\n    });\n" + t[b:]


def conn(s):
    a = s.index("if (var153 != var170)")
    b = s.index("var201 = true;", a) + len("var201 = true;\n                    }")
    u = "(this._level == null ? null : (this._level == null ? null : this._level.map).getRoomAt(this.cx, this.cy))"
    v = u.replace("this.", "e1.")
    expr = u + ".isConnected(" + v + ")"
    ret = "var201 = var153 == var170 || " + expr + ";"
    return s[:a] + ret + s[b:]


def coord(s):
    return re.sub(
        r"^( +)var activeCells2: haxe\.ds\.IntMap<Dynamic> = this.activeCells;[\s\S]*?\1var exists3: Bool = activeCells2.exists\(coordId2\);",
        r"\1var exists3 = this.activeCells.exists(Const.coordId(e.cx - this.cx, e.cy - this.cy));",
        s,
        flags=re.MULTILINE,
    )


def ctimes(s):
    return re.sub(
        r"^( +)(cd\d+\._setF\((-?\d+), (.*? \* ))this\.cd\.baseFps, false\);",
        lambda m: m[1] + "var ctlCD = this.cd;\n" + m[1] + m[2] + "ctlCD.baseFps, false);",
        s,
        flags=re.MULTILINE,
    )


def declare_entries(s):
    keys = re.findall(r"^( +)var (\w+): ListEntry = \(", s, re.MULTILINE)
    return re.sub(r"^( +)var (\w+): ListEntry = \(", r"\1\2 = (", s, flags=re.MULTILINE).replace(
        "    var prevIndex:",
        "".join("    var " + v + ": ListEntry;\n" for _, v in keys) + "    var prevIndex:",
    )


def defcoef(t):
    return re.sub(
        r"^( +)(var\d+ = this\.cy \+ this\.yr - 0\.020833333333333332.*?;)",
        lambda m: (
            m[1]
            + "var ctlRatio = 0.020833333333333332;\n"
            + m[1]
            + m[2].replace("0.020833333333333332", "ctlRatio")
        ),
        t,
        flags=re.MULTILINE,
    )


def defdir(t):
    def f(m):
        pad, v, target = m.groups()
        return (
            pad
            + "var "
            + v
            + " = ("
            + target
            + " == null ? this.dir : ((this.cx + this.xr) * 24.0 > ("
            + target
            + ".cx + "
            + target
            + ".xr) * 24.0 ? -1 : 1));"
        )

    return re.sub(
        r"^( +)var (var1153|var1170): Int;\n\1if \((aTarget[78]) == null\) \{[\s\S]*?^\1}$",
        f,
        t,
        flags=re.MULTILINE,
    )


def defend(s, original, rebuilt, walk):
    if not walk:
        return s
    t = guided.scoped_walk(s, original, rebuilt, walk, scoped=False)
    if not t or t == s:
        return s
    t = trim_filter(defcoef(defscope(t)))
    t = iternext(guided.selfalias(t, "Defender"))
    return defget(defview(defdir(t)))


def defget(t):
    return t.replace(
        "var x: Null<Int> = dh.getBest();",
        "var x: Null<Int> = (cast dh : tool.DecisionHelper<Null<Int>>).getBest();",
    )


def defscope(t):
    t = t.replace("    var var7: Float;\n", "")
    t = re.sub(
        r"^( +)(if \(aTarget[23] == null\) \{\n\1    var7 = 99999.0;)",
        r"\1var var7: Float;\n\1\2",
        t,
        flags=re.MULTILINE,
    )
    return t.replace("var7 = (var135", "var var7 = (var135")


def defview(t):
    a = t.index("var dhElementsCount7")
    b = t.index("var x: Null<Int> = dh.getBest()", a)
    return t[:a] + t[a:b].replace("this.", "(this : Defender).") + t[b:]


def deinit(s):
    return re.sub(r'(var \w+: [\w.<>]+) = (?:""|cast null|null|false|0\.0|0);', r"\1;", s)


def typed_filter(t, ty="Entity"):
    return re.sub(r"(DecisionHelper|DecisionElement|Array)(<Dynamic>)", r"\1<" + ty + ">", t).replace(
        ": Dynamic;", ": " + ty + ";"
    )


def trim_filter(s):
    s = re.sub(
        r"^( +)var (dhAll\d*): Array<tool.DecisionHelper.DecisionElement<\w+>>;\n\1\2 = cast dh\.all;\n",
        r"",
        s,
        flags=re.MULTILINE,
    )
    return re.sub(r"^ +var (item\d+): Dynamic;\n[\s]*\1 = \w+\.item;\n", "", s, flags=re.MULTILINE)


def dirlocal(s):
    return re.sub(
        r"^( +)(if \(this.onDirChange != null && this.dir != (-?1)\) \{\n\1    this.onDirChange\(\3\);\n\1}\n\1this.dir = \3;)",
        lambda m: m[1] + "var ctlFacing = " + m[3] + ";\n" + m[1] + m[2].replace(m[3], "ctlFacing"),
        s,
        flags=re.MULTILINE,
    )


def discowner(s):
    a = s.index("var var263: LevelMap;")
    b = s.index("var h: tool.DecisionHelper", a)
    return s[:a] + s[a:b].replace("this._level", "(this : U28_VacuumCleaner)._level") + s[b:]


def queue_dispatch(t):
    """Expose the six event branches as tests with a common loop exit."""
    pat = r"^( +)if \(true\) \{\n\1    switch \((\w+)\) \{\n([\s\S]*?)^\1    }\n\1}"

    def dispatch(m):
        pad, v, body = m.groups()
        cases = re.split("^" + pad + r"        case (\d+):\n", body, flags=re.MULTILINE)
        if (
            cases[0].strip()
            or cases[1::2] != list("012345")
            or re.search("^" + pad + r"        (?:default\b|case\b(?! [0-5]:\n))", body, re.MULTILINE)
            or not all(branch.strip() for branch in cases[2::2])
        ):
            return m[0]
        lines = [pad + "while (true) {"]
        for z, b in zip(cases[1::2], cases[2::2]):
            lines.append(pad + "    if (" + v + " == " + z + ") {")
            lines.append(textwrap.indent(textwrap.dedent(b.rstrip()), pad + "        "))
            lines.extend((pad + "        break;", pad + "    }"))
        lines.extend((pad + "    break;", pad + "}"))
        return "\n".join(lines)

    return re.sub(pat, dispatch, t, flags=re.MULTILINE)


def dropreads(s):
    """Propose eliding single-use field aliases. The paired check must reject lost reads."""
    counts = Counter(re.findall(r"\b\w+\b", s))
    return re.sub(
        r"^( +)var (\w+): [\w.<>]+ = (?:cast )?(\w+\.\w+);\n",
        lambda m: "" if counts[m[2]] == 1 else m[0],
        s,
        flags=re.MULTILINE,
    )


def dynclass(t):
    p = r"^( +)case TClass\((\w+)\):\n\1    if \(\2 != hl\.types\.ArrayBase\) \{\n\1        if \(\2 != String\) \{\n\1            (\w+) = 0\.0;\n\1        } else \{\n([\s\S]+?)^\1        }\n\1    } else \{\n([\s\S]+?)^\1    }\n\1default:\n\1    \3 = 0\.0;"

    def piece(m):
        pad, _v, result, st, arr = m.groups()
        return (
            pad
            + "case TClass(Array):\n"
            + textwrap.indent(textwrap.dedent(arr), pad + "    ")
            + pad
            + "case TClass(String):\n"
            + textwrap.indent(textwrap.dedent(st), pad + "    ")
            + pad
            + "default:\n"
            + pad
            + "    "
            + result
            + " = 0.0;"
        )

    return re.sub(p, piece, t, flags=re.MULTILINE)


def early_brutal(s):
    a = s.index("    if (this.aTarget != null && !this._level.game.hasCinematic()) {")
    b = s.index("\n", a) + 1
    c = s.rindex("\n    }\n}")
    return (
        s[:a]
        + "    if (this.aTarget == null || this._level.game.hasCinematic()) return;\n"
        + textwrap.indent(textwrap.dedent(s[b:c]), "    ")
        + "\n}"
    )


def edge(t):
    a = t.index("if (var94 &&")
    b = t.index("var stillInTheMap:", a)
    c = t.index("\n    super.updateAmbianceBlends", b)
    gate = "var ctlWidth = this.level.viewport.wid / 24.0;\n        var ctlCell = hero.cx;\n        if (this.lmap.wid - Std.int(ctlWidth) < ctlCell"
    return (
        t[:a]
        + "if (var94) {\n        "
        + gate
        + " && !hero.cd.fastCheck.exists(264241152)) {\n    "
        + textwrap.indent(t[b - 8 : c], "    ")
        + "\n    }"
        + t[c:]
    )


def entries(s):
    t = guikeys(s)
    t = t.replace('", 0, 0.0, 0.0, null)', '")').replace("}, null, -ptY,", "}, null, newY,")
    return declare_entries(t)


def eventidx(s):
    return re.sub(
        r"^( +)var (\w+): Int = (\w+);\n\1\3\+\+;\n\1var (\w+): Dynamic = (\w+)\[\2 \+ 2\];",
        r"\1var \4: Dynamic = \5[\3++ + 2];",
        s,
        flags=re.MULTILINE,
    )


def ffactor(s):
    return re.sub(
        r"^( +)((?:var )?\w+(?:: Float)? = \w+.cx \+ \w+.xr - .+;\n\1(?:var )?\w+(?:: Float)? = \w+.cy \+ \w+.yr - 0\.020833333333333332 .*?;)",
        lambda m: (
            m[1]
            + "var ctlHalf = 0.020833333333333332;\n"
            + m[1]
            + m[2].replace("0.020833333333333332", "ctlHalf")
        ),
        s,
        flags=re.MULTILINE,
    )


def fixvue(t):
    t = viewport(skipcx(t))
    return t.replace("this.cx - e1Cx", "this.cx - e1.cx").replace("this.cy - e1Cy", "this.cy - e1.cy")


def fori(s):
    return s.replace("var i: Int = 0;\n    while (i < n) {\n        i++;", "for (i in 0...n) {")


def garden(s):
    a = s.index("    if (!super.aiLocked()")
    b = s.index("\n", a) + 1
    c = s.index("\n    }\n    var gameHero: en.Hero")
    return (
        s[:a]
        + "    if (super.aiLocked() || this.isWateringIntroAnim || this.isAngryIntroAnim) {\n"
        + textwrap.indent(s[c + 7 :].rstrip().removesuffix("}").rstrip(), "    ")
        + "\n        return;\n    }\n"
        + textwrap.indent(textwrap.dedent(s[b:c]), "    ")
        + "\n}"
    )


def giant(s):
    s = s.replace("if (rate < 0.25)", "var ctlMax = 24;\n        if (rate < 0.25)").replace(
        "cast 24", "ctlMax"
    )
    s = s.replace(
        "var var2243: Float = (var241 > 1.0 ? 1.0 : var241);", "if (var241 > 1.0) var241 = 1.0;"
    ).replace("var2243 * 24.0", "var241 * 24.0")
    s = s.replace("var var9100: Int = (var519 > 2 ? 2 : var519);", "if (var519 > 2) var519 = 2;").replace(
        "var9100", "var519"
    )
    s = re.sub(
        r"^( +)var (\w+): Float = (Math.cos\(pr.Game.ME.ftime.+);\n\1(this\.\w+\.alpha = 0.7 \+ \()\2",
        r"\1\4\3",
        s,
        flags=re.MULTILINE,
    )
    t = "this.lastGroundedHand"
    s = s.replace(
        "if ((" + t + ".cx + " + t + ".xr)",
        "var ctlHand = " + t + ";\n            if ((ctlHand.cx + ctlHand.xr)",
    )
    return s.replace(
        "entitiesByClass.get(23388) : Array<Dynamic>", "entitiesByClass.get(23388) : Array<Entity>"
    )


def gridand(s):
    return re.sub(
        r"^( +)var (\w+): Int = (\(.*?\.decoGrid\[.*?\] : 0\));\n\1(\w+ = )\2 (& \d+ != 0;)",
        r"\1\4\3 \5",
        s,
        flags=re.MULTILINE,
    )


def hoistheight(s):
    return re.sub(
        r"^( +)var (var\d+): Float;\n\1(\2 = this.cx \+ this.xr - \([^\n]+\);\n\1var (\w+): Float;\n\1\4 = this.cy \+ this.yr - [^;\n]+;)",
        lambda m: (
            m[1]
            + "var ctlHalf = 0.020833333333333332;\n"
            + m[1]
            + "var "
            + m[2]
            + ": Float;\n"
            + m[1]
            + m[3].replace("0.020833333333333332", "ctlHalf")
        ),
        s,
        flags=re.MULTILINE,
    )


def inwarn(t):
    return re.sub(r" +var var282: String = (.*);\n( +var275.push.+?var263 \+ )var282", r"\2\1", t)


def iternext(s):
    return s.replace(
        "var291.push(intIterator.next());", "var ctlX = intIterator.next();\n            var291.push(ctlX);"
    )


def join_platform_bound(s):
    return re.sub(
        r"^( +)if \(left2 \+ this.pfEndMinDist >= var136\) \{\n\1    var36 = (.*);\n\1} else \{\n\1    var36 = false;\n\1}",
        r"\1var36 = left2 + this.pfEndMinDist >= var136 && \2;",
        s,
        flags=re.MULTILINE,
    )


def lastpeer(t):
    a = t.index("var eCd3: tool.Cooldown = e.cd;")
    b = t.index("\n                }\n            }", a)
    return t[:a] + "e.cd._setF(662700032, (10.0 + Math.random() * 3.0) * e.cd.baseFps, false);" + t[b:]


def liftzero(s, module):
    s = re.sub(
        r"function\(\): Void \{ (__anon_\d+\(__ClosureCtx_\d+\.Ctx\(\w+(?:, \w+)+\)\)); \}", r"() -> \1", s
    )
    return callback_bindings.lift(s, module)


def markers(s):
    return s.replace("mArray: Array<Dynamic>", "mArray: Array<tool.CRect>").replace(
        "(cast mArray : Array<tool.CRect>)", "mArray"
    )


def medium(s):
    a = s.index("            if (this.state != en.mob.VacuumState.Medium && (this.state !=")
    b = s.index("                if (this.aTarget.get_pf()", a)
    c = s.index("\n            }\n        } else", b)
    return (
        s[:a]
        + "            if (this.state == en.mob.VacuumState.Medium || (this.state == en.mob.VacuumState.Small && this._level.game.user.br_hasAggressiveMobs())) {\n"
        + s[b:c]
        + "\n            } else {\n                var35 = false;"
        + s[c:]
    )


def minrooms(s):
    return re.sub(
        r"^(            )(var min[24]: Int;[\s\S]*?^            })\n\1(var min[35]: Int;)",
        r"\1{\n\1    \2\n\1}\n\1\3",
        s,
        flags=re.MULTILINE,
    )


def mixalpha(s):
    return re.sub(
        r"^( +)(\w+\.interruptAlpha \*= Std.int\(Math.min\(1.0, Std.int\()(\w+\.mixTime / \w+\.mixDuration)(\)\)\);)",
        r"\1var ctlMix = \3;\n\1\2ctlMix\4",
        s,
        flags=re.MULTILINE,
    )


def mixread(s):
    return re.sub(
        r"^( +)var (\w+): Float = (\w+\.mixTime);\n\1\3 \+= ",
        r"\1var \2: Float = \3;\n\1\3 = \2 + ",
        s,
        flags=re.MULTILINE,
    )


def morphcd(s):
    a = s.index("var cd2: tool.Cooldown")
    b = s.index("\n        super.lookAt", a)
    return (
        s[:a]
        + "this.cd._setF(696254464, (0.5 + Math.random() * 0.5) * this.cd.baseFps, false);\n        this.phase = 1;\n        this.cd._setF(662700032, (7.0 + Math.random()) * this.cd.baseFps, false);"
        + s[b:]
    )


def morphdist(s):
    s = s.replace(
        "var11 = this.cx;\n                    var11 += this.xr;\n                    var11 -= e.cx + e.xr;",
        "var11 = this.cx + this.xr - (e.cx + e.xr);",
    )
    s = re.sub(r"^( +)var9 = 99999.0;\n\1var155 = 99999.0;", r"\1var155 = 99999.0;", s, flags=re.MULTILINE)
    return ffactor(s)


def morphfix(t):
    t = re.sub(
        r"var var11: Float = this.cx;\s+var11 \+= this.xr;\s+var11 -= e.cx \+ e.xr;",
        r"var var11: Float = this.cx + this.xr - (e.cx + e.xr);",
        t,
    )
    return ffactor(t)


def morphpeer(s):
    a = s.index("var eCd: tool.Cooldown")
    b = s.index("\n            }\n        }", a)
    return s[:a] + "e.cd._setF(662700032, (9.0 + Math.random()) * e.cd.baseFps, false);" + s[b:]


def morphsplit(s):
    s = s.replace("    var var9: Float;\n", "").replace("    var var11: Float;\n", "")
    s = s.replace("var var8: Float;", "var var8: Float;\n        var var9: Float;").replace(
        "var var155: Float;", "var var155: Float;\n            var var9: Float;"
    )
    s = s.replace("var11 = this.cx", "var var11: Float = this.cx").replace(
        "var9 = (var76", "var var9: Float = (var76"
    )
    return s


def morphview(t):
    return re.sub(
        r"^( +)var var9: Float = (\(var76.*?\));\n\1if \(\(viewport2.wid >> 1\) \+ -5 >= var9\) \{\n\1    var9 =",
        r"\1if (\2 <= (viewport2.wid >> 1) + -5) {\n\1    var var9: Float =",
        t,
        flags=re.MULTILINE,
    )


def negate(s):
    return re.sub(
        r"^( +)var var11: Float = (var\d+);\n\1var (\w+): Float = var9 - var11;\n\1var11 = .+?;\n\1(\w+) = var11;",
        r"\1var \3: Float = var9 - \2;\n\1\4 = \3 < 0.0 ? -\3 : \3;",
        s,
        flags=re.MULTILINE,
    )


def offset(s):
    return s.replace(" + Math.sin(this.laughRate)", ";\n    shoulderOffsetY += Math.sin(this.laughRate)")


def onion(t):
    return t.replace("fromEntity(this, null, 8601536, 0.3, false)", "fromEntity(this, null, 8601536, false)")


def opalias(t):
    return t.replace("super.isOpponent(", "(this : WeakHomunculusHead).isOpponent(").replace(
        "super.sightCheckCase(", "(this : WeakHomunculusHead).sightCheckCase("
    )


def opponents(s):
    s = guided.selfalias(hoistheight(typed_filter(s)), "WeakHomunculusHead")
    return bodyscale(bodydir(opalias(invert_victim_guard(s))))


def ossuary(t):
    a = t.index("        if (leftFirst) {")
    b = t.index("        if (z.flags & 2048", a)
    left = t[:a].replace("        var t: h2d.Tile;", "")
    mid = re.sub(r"this\.(groupBackProps|lmap|sbAddProps|sbBodySmoke)\b", r"(cast this : Ossuary).\1", t[a:b])
    return minrooms(
        gridand(
            left
            + mid
            + t[b:].replace(
                "t = super.addTile(this.groupBackProps, var3110",
                "var t = super.addTile(this.groupBackProps, var3110",
            )
        )
    )


def owldir(t):
    return t.replace(
        "if ((this.cx + this.xr) * 24.0 - 30.0 >= this.tx)",
        "if (this.tx <= (this.cx + this.xr) * 24.0 - 30.0)",
    )


def owlfacing(s):
    t = sink(deinit(ground._ground_support(s)))
    t = reversepos(dirlocal(ffactor(owlvel(t))))
    return owlsame(owlheight(owldir(owltest(t))))


def owlheight(t):
    return t.replace(
        "var883: Float = parent6.cy + parent6.yr;", "var883: Float = (parent6.cy + parent6.yr) * 24.0;"
    ).replace("var915: Float = var883 * 24.0 -", "var915: Float = var883 -")


def owlsame(s):
    return s.replace("var var1288: Int =", "var1274 =").replace("var1288", "var1274")


def owltest(t):
    return re.sub(
        r"^( +)var var773: Bool;\n\1if \((target4\.life .*)\) \{\n\1    var773 = (.*);\n\1} else \{\n\1    var773 = false;\n\1}\n\1var774 = !var773;",
        r"\1var774 = !(\2 && \3);",
        t,
        flags=re.MULTILINE,
    )


def owlvel(t):
    return re.sub(
        r"(?m)^([^\n]*(?:\bdx2\b|\bdy2\b)[^\n]+)$",
        lambda m: m[0].replace("this.dx", "(this : Owl).dx").replace("this.dy", "(this : Owl).dy"),
        t,
    )


def paircd(t):
    return re.sub(
        r"^( +)(this|e)\.cd\._setF\((\d+), (.*? \* )\2\.cd\.baseFps, false\);",
        lambda m: (
            m[1]
            + f"var ctlCD = {m[2]}.cd;\n"
            + m[1]
            + f"var ctlRate = {m[2]}.cd;\n"
            + m[1]
            + f"ctlCD._setF({m[3]}, {m[4]}ctlRate.baseFps, false);"
        ),
        t,
        flags=re.MULTILINE,
    )


def peer_timing(s):
    t = sink(ground._ground_support(s))
    t = t.replace(
        "this.cd._hasSetS(698351616, 99999.0, false)",
        "this.cd._hasSetF(698351616, 99999.0 * this.cd.baseFps, false)",
    )
    t = morphsplit(morphpeer(morphcd(morphdist(t))))
    return paircd(lastpeer(morphview(morphfix(t))))


def pfcost(t):
    x = t.index("var pfMobs:")
    y = t.index("placed++;", x)
    ty = t[t.index("var var45: ", x) + 11 : t.index(" = get3;", x)]
    k = "pf.left + pf.collY * 10000"
    return (
        t[:x]
        + f"pf.mobs.push(m);\n        this.pfMaxMobs.set({k}, cast(this.pfMaxMobs.get({k}), Float) - (cast Data.mob.byId.get(m.mobId) : {ty}).pfCost);\n        "
        + t[y:]
    )


def platform_edges(s):
    t = splitsnake(sink(s)).replace("var var11 = var", "var var11: Float = var")
    t = t.replace(
        "var var106: Float = this.cx + this.xr;", "var var106: Float = (this.cx + this.xr) * 24.0;"
    ).replace("var9 < var106 * 24.0", "var9 < var106")
    return reversepos(inline_destination(snakebranch(beforetarget(negate(t)))))


def preload(t):
    return re.sub(
        r"function\(\): Void \{ this\._level\.lAudio\.playEvent\(\(cast \(\{ var loader = hxd.Res.get_loader\(\); (loader.loadCache\(.+?\)); \}\)",
        r"function(): Void { var ctlAudio = this._level.lAudio; var loader = hxd.Res.get_loader(); ctlAudio.playEvent((cast \1",
        t,
    )


def props(t):
    return re.sub(
        r"^( +)var propsRange: Float = (.+);\n\1var var298: Bool;\n\1if \(var245 < propsRange",
        r"\1var var298: Bool;\n\1if (var245 < \2",
        t,
        flags=re.MULTILINE,
    )


def ptdh(t):
    t = re.sub(r"(DecisionHelper(?:\.DecisionElement)?)<Dynamic>", r"\1<tool.CPoint>", t)
    t = re.sub(r"(dh[2-4] = )this\.dh;", r"\1cast this.dh;", t)
    return re.sub(r"\((dh\d+\.all\[\w+\]\.item) : tool\.CPoint\)", r"\1", t)


def qread(t):
    return re.sub(
        r"^( +)var (\w+): [\w.<>]+ = (\w+\.(?:objects|AnimationState_this));\n\1\3\.",
        r"\1var \2 = \3;\n\1\2.",
        t,
        flags=re.MULTILINE,
    )


def reversepos(s):
    s = re.sub(
        r"\(\{ var ctlPos = \(this.cx \+ this.xr\) \* 24.0; (\(\w+.cx \+ \w+.xr\) \* 24.0) < ctlPos \? -1 : 1; }\)",
        r"((this.cx + this.xr) * 24.0 > \1 ? -1 : 1)",
        s,
    )
    s = re.sub(
        r"(\(\w+\.cx \+ \w+\.xr\) \* 24.0) < \(this.cx \+ this.xr\) \* 24.0 \? -1 : 1",
        r"(this.cx + this.xr) * 24.0 > \1 ? -1 : 1",
        s,
    )
    return re.sub(
        r"^( +)var (var\d+): Int;\n\1if \((aTarget\d+) == null\) \{\n\1    \2 = this.dir;\n\1\} else \{\n(?:\1    .*?\n){2,6}?\1\}",
        r"\1var \2: Int = \3 == null ? this.dir : ((this.cx + this.xr) * 24.0 > (\3.cx + \3.xr) * 24.0 ? -1 : 1);",
        s,
        flags=re.MULTILINE,
    )


def room(t):
    return t.replace(
        'return roomAt == null || !roomAt.hasMarkerAt("CustomSpot", element2.x, element2.y);',
        'return roomAt != null ? !roomAt.hasMarkerAt("CustomSpot", element2.x, element2.y) : true;',
    )


def rooms(s):
    s = allrooms(conn(s))
    return alternate(collapse(fixvue(s)))


def rootarr(t):
    return re.sub(
        r"^( +)var var1002: Float;[\s\S]*?\1var990 = var1002;",
        r"\1var990 = (var116.length == 1 ? var116[0] : (var116[0] + var116[1]) * 0.5);",
        t,
        flags=re.MULTILINE,
    )


def rootfx(t):
    t = t.replace("var76 = spr2.groupName;", "")
    t = re.sub(
        r"^( +)var cx5: Int = this.cx;[\s\S]+?fx2.rootTrapClosed\(.*;",
        r"\1fx2.rootTrapClosed((this.cx + this.xr) * 24.0, (this.cy + this.yr) * 24.0, 8032689);",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"^( +)var loadCache2: hxd\.res\.Resource = (loader\.loadCache\(.*\));[\s\S]*?lAudio2.playEventAt\(.*?;",
        r"\1lAudio2.playEventAt((cast \2 : hxd.res.Sound), (this.cx + this.xr) * 24.0, (this.cy + this.yr) * 24.0, null, null, null);",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"^( +)var d([xy])2: Float = (victim[78]).*;\n\1var var\d+: Float = .*;\n\1\3\.d\2 = .*;",
        r"\1\3.d\2 *= 0.5;",
        t,
        flags=re.MULTILINE,
    )
    return (
        t.replace("var var939: pr.Level = this._level;", "")
        .replace("var victim9: en.Mob = this.victim;", "")
        .replace("var baseFps2: Float = cd2.baseFps;", "")
        .replace("var fastCheck2: haxe.ds.IntMap<Dynamic> = cd3.fastCheck;", "")
    )


def scalartween(s):
    return s.replace("var offset: Array<Float> = [0.2];", "var offset: Float = 0.2;").replace(
        "offset[0]", "offset"
    )


def inline_destination(t):
    def sub(m):
        p, x, v, y, mv = m.groups()
        return p + mv + ".goto(" + y.replace(v, x) + ", super.get_pf().walkY);"

    return re.sub(
        r"^( +)var (?:var196|var1503): Int = (.*);\n\1var (?:var205|var1513): Int = (?=\(?-?(var\d+))([^\n]+);\n\1var pf[47]: Platform = super.get_pf\(\);\n\1(move[23]).goto\([^\n]+;",
        sub,
        t,
        flags=re.MULTILINE,
    )


def side_tween(s, module):
    t = callback_bindings.lift(s, module)
    if s == t:
        return s
    t = sideanim(animate(event_locals(sink(t))))
    return tickqueue(twx(twfloor(scalartween(t))))


def sideanim(t):
    s = re.sub(r"^ +var var49: (spine\.support\.[^;]+);\n", r"", t, flags=re.MULTILINE)
    s = s.replace(
        "var49 = get5[var218];",
        "var var49: spine.support.utils.AnimationStateMap.Entry_AnimationStateMap<spine.AnimationStateData.AnimationStateDataKey> = get5[var218];",
    )
    return track_slot(track_loop(s))


def sighttype(s):
    return re.sub(r"(\.sightCheckCase\([^;\n]*?), false, null\)", r"\1, (null : Null<Int>))", s)


def skipcx(s):
    return s.replace("var e1Cx: Int = e1.cx;", "").replace("var e1Cy: Int = e1.cy;", "")


def snakebranch(t):
    p = t.index("if (!var1585 &&")
    q = t.index("var aTarget13: Entity", p)
    r = t.index("\n        }\n        if (var1653", q)
    return (
        t[:p]
        + "if (var1585 || this.collisionMode == CollisionMode.Ladder || this.collisionMode == CollisionMode.WallGrab) {\n            "
        + t[q:r]
        + "\n        } else {\n            var1653 = false;"
        + t[r:]
    )


def track_events(s):
    return inline_tween_kind(animate(event_locals(sink(s))))


def spawncapture(s):
    s = s.replace("var pt: tool.CPoint;", "var ctlOwner = this;\n                    var pt: tool.CPoint;")
    a = s.index("this._level.game.delayer.addS(null, function(): Void {")
    b = s.index("}, 0.4);", a)
    return s[:a] + s[a:b].replace("this", "ctlOwner") + s[b:]


def spawnearly(s):
    return s.replace("dr2 = this.dr;", "dr2 = ctlOwner.dr;")


def spawnlife(s):
    return re.sub(
        r"^( +)this\.life = life3 - (Std\.int\(.+\));",
        r"\1var ctlCost = \2;\n\1ctlOwner.life = life3 - ctlCost;",
        s,
        flags=re.MULTILINE,
    )


def spawnpoint(s, module):
    t = callback_bindings.lift(s, module)
    if not t or t == s:
        return s
    t = spawnview(spawncapture(ctimes(typept(ptdh(t)))))
    t = t.replace("ctlOwner._level.game.delayer", "this._level.game.delayer")
    return spawnlife(spawnearly(t))


def spawnview(t):
    a = t.index("for (var373 in ")
    b = t.index("var maxChildren", a)
    return t[:a] + t[a:b].replace("this.cd.fastCheck", "(this : en.mob.Spawner).cd.fastCheck") + t[b:]


def event_callbacks(t):
    def piece(m):
        s = "function scope() {\n" + m[2] + "\n}"
        return m[1] + event_locals(sink(s))[len("function scope() {\n") : -2] + m[3]

    return re.sub(
        r"^( +\w+\.\w+ = (?:\(\) ->|function[^\n]+) \{\n)([\s\S]*?)(\n\};)", piece, t, flags=re.MULTILINE
    )


def inline_tween_kind(t):
    return re.sub(
        r"^( +)var (\w+): TType = (\(.*\));\n\1(var _tween: Tween = .+?, )\2,",
        r"\1\4\3,",
        t,
        flags=re.MULTILINE,
    )


def event_lengths(t):
    def adjust(m):
        p, v, obj = m.groups()
        if not re.search(r"^ +var " + v + r": Int;", t, re.MULTILINE):
            return m[0]
        return p + "var " + v + ": Int = " + obj + ".length;"

    decls = re.findall(
        r"^( +)(\w+) = (\w+)\.length;\n\1for \(\w+ in 0\.\.\.\2\) \{\n\1    var \w+: spine\.support",
        t,
        re.MULTILINE,
    )
    for p, v, obj in decls:
        t = re.sub(r"^ +var " + v + r": Int;\n", "", t, flags=re.MULTILINE)
        t = t.replace(
            "\n" + p + v + " = " + obj + ".length;", "\n" + p + "var " + v + ": Int = " + obj + ".length;"
        )
    return t


def splitf(s):
    s = re.sub(r"^( +)var var[78]: Float;\n", "", s, flags=re.MULTILINE)
    s = re.sub(
        r"^( +)var (var(?:333|1010|1409)): Float;",
        r"\1var var7: Float;\n\1var \2: Float;",
        s,
        flags=re.MULTILINE,
    )
    return re.sub(
        r"^( +)(var[78]) = (?!99999|var\d+ \*)(.*);", r"\1var \2: Float = \3;", s, flags=re.MULTILINE
    )


def splitsnake(t):
    t = t.replace("        var var9: Float;\n", "").replace("        var var11: Float;\n", "")
    t = re.sub(
        r"^( +)if \((aTarget[35]) == null\) \{\n\1    var9",
        r"\1var var9: Float;\n\1if (\2 == null) {\n\1    var9",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"^( +)(var11 = this.cx \+ this.xr - .*?;)\n\1(var \w+: Float = this.cy .*?;)",
        lambda m: (
            m[1]
            + "var ctlHalf = 0.020833333333333332;\n"
            + m[1]
            + "var "
            + m[2]
            + "\n"
            + m[1]
            + m[3].replace("0.020833333333333332", "ctlHalf")
        ),
        t,
        flags=re.MULTILINE,
    )
    return (
        t.replace("var9 = (aTarget", "var var9 = (aTarget")
        .replace("var9 = this.cx", "var var9 = this.cx")
        .replace("var11 = var182;", "var var11 = var182;")
        .replace("var11 = var837;", "var var11 = var837;")
    )


def event_locals(t):
    t = typesp(dropreads(event_lengths(t)))
    return re.sub(
        r"^( +)var (\w+): Array<spine.AnimationState.TrackEntry> = cast (\w+\.tracks);\n\1\2\[",
        r"\1\3[",
        t,
        flags=re.MULTILINE,
    )


def spotearly(t):
    return re.sub(
        r"^( +)(var var314: Int;[\s\S]*?)^ +var spotK: Int = 17;\n",
        r"\1var spotK: Int = 17;\n\1\2",
        t,
        flags=re.MULTILINE,
    )


def queue_reads(s):
    return qread(mixalpha(mixread(eventidx(s))))


def spritedirect(s):
    return re.sub(r"^( +)var (\w+): HSprite = (this\.\w+);\n +\2\.set\(", r"\1\3.set(", s, flags=re.MULTILINE)


def typed_stage(t):
    """Recover array element types from the enclosing method signature."""
    t = t.replace("(cast (Data.bossRush.all)).length", "(cast Data.bossRush.all : Array<{}>).length")
    t = re.sub(r"^ +length2 = (.*?);\n( +for .*?)length2\)", r"\2\1)", t, flags=re.MULTILINE)
    boss_type = re.search("bossData: (.*?); var state:", t)
    if boss_type is None:
        raise ValueError("Missing boss data type")
    t = t.replace(
        "for (b in data.bosses)",
        "for (b in (cast data.bosses : Array<" + boss_type[1] + ">))",
    )
    return t.replace("this.game.user.userStats.", "(this : tool.bossRush.BossRushMode).game.user.userStats.")


def swap_diff(s):
    a = s.index("            if (diffY <= 2 && diffY >= -6) {")
    b = s.index("\n", a) + 1
    c = s.index("\n            } else {", b)
    d = s.index("\n            }\n        }\n        if (this.aTarget", c)
    return (
        s[:a]
        + "            if (diffY > 2 || diffY < -6) {"
        + s[c + len("\n            } else {") : d]
        + "\n            } else {\n"
        + s[b:c]
        + s[d:]
    )


def tacdist(s):
    s = s.replace("var var16: Float;", "").replace("var var14: Float;", "")
    s = (
        s.replace(
            "var14 = this.cx",
            "var ctlDistance = 0.020833333333333332;\n                var var14: Float = this.cx",
        )
        .replace("var14 = gameHero.cy", "var var14: Float = gameHero.cy")
        .replace("var16 = this.cy", "var var16: Float = this.cy")
    )
    return re.sub(
        r"^( +)var var256: Float = (.*);\n\1var16 = (.*);\n\1var11 = var14 \* var14 \+ .*?;",
        lambda m: (
            m[1]
            + ("var var256: Float = " + m[2] + " - (" + m[3] + ");").replace(
                "0.020833333333333332", "ctlDistance"
            )
            + "\n"
            + m[1]
            + "var11 = var14 * var14 + var256 * var256;"
        ),
        s,
        flags=re.MULTILINE,
    )


def tacfirst(s):
    s = re.sub(r"^( +)var var11: Float;\n", "", s, flags=re.MULTILINE)
    return (
        s.replace("var11 = this.cy;", "var var11: Float = this.cy;")
        .replace("var var245: Float;", "var var11: Float;\n        var var245: Float;")
        .replace("var11 = this.get_shootStartY()", "var var11: Float = this.get_shootStartY()")
    )


def tacguard(s):
    s = re.sub(
        r"if \((super\.inBossRoom\(\) && !this\.manager\.noChase && !super\.hasSkillCharging\(\))\) \{\n( +)var var28: LevelMap = (.*);\n\2var var153: Float = (.*);\n\2if \(var153 > 1\.0\) \{",
        lambda m: (
            "if (" + m[1] + " && Math.abs(" + m[3] + ".getGroundY(this.cx, this.cy) - this.cy) > 1.0) {"
        ),
        s,
    )
    return re.sub(r"\n +} else \{\n +var210 = false;\n +}\n( +} else \{\n +var210 = false;)", r"\n\1", s)


def tacscope(s):
    s = s.replace(
        "        var var11: Float;\n        var var245: Float;",
        "        var var245: Float;\n        {\n        var var11: Float;",
    )
    s = s.replace("        var propsRange: Float", "        }\n        var propsRange: Float").replace(
        "var aTarget3: Entity = this.aTarget;",
        "var aTarget3: Entity = this.aTarget;\n            var var11: Float;",
    )
    return s


def target_y(t):
    return t.replace(
        "var distToHero: Float = Math.sqrt((var312",
        "var ctlY = var11 + 0.5;\n        var distToHero: Float = Math.sqrt((var312",
    ).replace("var14 - (var11 + 0.5)", "var14 - ctlY")


def tickarea(t):
    return re.sub(
        r"^( +)var var33: Int = (.+);\n\1var var37: Float = (.+);\n\1var area: tool.Area = new tool.Area\(var33, var37\);",
        r"\1var area: tool.Area = new tool.Area(\2, \3);",
        t,
        flags=re.MULTILINE,
    )


def tickfx(t):
    return re.sub(
        r'^( +)var lDisp2: LevelDisp = this._level.lDisp;[\s\S]*?var p: HParticle = fx2.playMamaAnim\(mTickVfxTop2, "fxMamaTickAtk2", px, py, var330.dir, null, null\);',
        r'\1var p: HParticle = fx2.playMamaAnim(Std.downcast(this._level.lDisp, SwampHeart).mTickVfxTop, "fxMamaTickAtk2", px, py, this.dir, null, null);',
        t,
        flags=re.MULTILINE,
    )


def tickqueue(t):
    return track_choice(
        t.replace("    var queue9: spine.AnimationState.TrackEntry;\n", "").replace(
            "    if (0 < animState.tracks.length) {\n        queue9 =",
            "    var queue9: spine.AnimationState.TrackEntry;\n    if (0 < animState.tracks.length) {\n        queue9 =",
        )
    )


def track_size(s):
    """Materialize the resize target before reading the old track count."""
    s = re.sub(r"(\w+\.tracks)\.length > 0\b", r"0 < \1.length", s)
    p = r"^( +)((?:var )?(\w+)(?:: (?:std\.)?Array<[\w.]+>)? = (?:cast )?\w+\.tracks;)\n\1((?:var )?(\w+)(?:: Int)? = \3\.length;)\n\1if \(\5 > 1\) \{\n\1    \3\.splice\(1, 1 - \5\);\n\1} else \{\n\1    if \(\5 < 1\) \{\n\1        \3\[1 - 1\] = null;"

    def emit(m):
        pad, arr, v, length, z = m.groups()
        arr = arr.replace("Array<Dynamic> = ", "Array<spine.AnimationState.TrackEntry> = cast ")
        return (
            pad
            + arr
            + "\n"
            + pad
            + "var ctlSize = 1;\n"
            + pad
            + length
            + "\n"
            + pad
            + f"if (ctlSize < {z}) "
            + "{\n"
            + pad
            + f"    {v}.splice(ctlSize, ctlSize - {z});\n"
            + pad
            + "} else {\n"
            + pad
            + f"    if ({z} < ctlSize) "
            + "{\n"
            + pad
            + f"        {v}[ctlSize - 1] = null;"
        )

    return re.sub(p, emit, s, flags=re.MULTILINE)


def trap_effects(s, original, rebuilt, walk):
    if not walk:
        return ""
    t = guided.scoped_walk(s, original, rebuilt, walk)
    if not t or t == s:
        return ""
    t = coord(ffactor(t)).replace("this._level.fx;", "var852.fx;")
    return rootarr(dynclass(dropreads(rootfx(t))))


def track_slot(s):
    return re.sub(
        r"^( +)(var \w+: spine\.support\..*? = \w+)\[(\w+)\+\+\];",
        r"\1var ctlSlot = \3++;\n\1\2[ctlSlot];",
        s,
        flags=re.MULTILINE,
    )


def track_loop(s):
    return re.sub(
        r"^( +)var (\w+): Int = (\w+).length;\n\1for \((\w+) in 0\.\.\.\2\) \{\n\1    (var \w+: spine\.support\..*? = \3)\[\4\];",
        r"\1var \4 = 0;\n\1var \2 = \3.length;\n\1while (\4 < \2) {\n\1    \5[\4++];",
        s,
        flags=re.MULTILINE,
    )


def track_choice(t):
    return re.sub(
        r"^( +)var (\w+): spine.AnimationState.TrackEntry;\n\1if \((.+?\.tracks.length)\) \{\n\1    \2 = (.+?);\n\1} else \{\n([\s\S]+?)^\1    \2 = null;\n\1}",
        r"\1var \2: spine.AnimationState.TrackEntry = \3 ? \4 : {\n\5\1    null;\n\1};",
        t,
        flags=re.MULTILINE,
    )


def twfloor(s):
    return re.sub(
        r"^( +)var var75: Int = Math.floor\(curOff\);\n\1for \(i in 1\.\.\.var75\)",
        r"\1for (i in 1...Math.floor(curOff))",
        s,
        flags=re.MULTILINE,
    )


def twx(t):
    return re.sub(
        r"^ +var x: Float;\n(.*?curOff: Float = .*?;\n)    if \(side == 1\) \{\n        x = this.rightSide \+ 4.5;\n    } else \{\n        x = this.leftSide - 3.5;\n    }",
        r"\1    var x = (side == 1 ? this.rightSide + 4.5 : this.leftSide - 3.5);",
        t,
        flags=re.DOTALL | re.MULTILINE,
    )


def typept(s):
    return s.replace(
        "pt = this.dh.getBest();", "pt = (cast this.dh : tool.DecisionHelper<tool.CPoint>).getBest();"
    )


def typesp(t):
    listen = "Array<{ function start(a0: spine.AnimationState.TrackEntry): Void; function interrupt(a0: spine.AnimationState.TrackEntry): Void; function event(a0: spine.AnimationState.TrackEntry, a1: spine.Event): Void; function end(a0: spine.AnimationState.TrackEntry): Void; function dispose(a0: spine.AnimationState.TrackEntry): Void; function complete(a0: spine.AnimationState.TrackEntry): Void; }>"
    entry = "Array<spine.support.utils.AnimationStateMap.Entry_AnimationStateMap<spine.AnimationStateData.AnimationStateDataKey>>"

    def fix(m):
        k = listen if m[2].startswith("listeners") else entry
        return m[1] + "var " + m[2] + ": " + k + " = cast " + m[3] + ";"

    t = re.sub(
        r"^( +)var (\w+): Array<Dynamic> = (\w+\.(?:animationToMixTime\.get\(.+|AnimationState_this.listeners));",
        fix,
        t,
        flags=re.MULTILINE,
    )
    for m in list(re.finditer(r"^ +var (\w+): (Array<\{ function start[^\n]+}>);\n", t, re.MULTILINE)):
        t = t.replace(m[0], "").replace(m[1] + " = cast ", "var " + m[1] + ": " + m[2] + " = cast ")
    return t


def vacgoto(s):
    return re.sub(
        r"^( +)var aTargetCx: Int = this.aTarget.cx;\n\1var var79: Int = (.+);\n\1var pf2: Platform = super.get_pf\(\);\n\1move2.goto\(.*\);",
        r"\1move2.goto(this.aTarget.cx - \2 * 2, super.get_pf().walkY);",
        s,
        flags=re.MULTILINE,
    )


def vacuum(t):
    t = t.replace("    var var21: Float;\n", "").replace("var21 = this.cy;", "var var21: Float = this.cy;")
    t = t.replace("x4 = element3.x;", "x4 = element3.x;\n                var elemY = element3.y;").replace(
        "element3.y >= pf.walkY && pf.collY >= element3.y", "elemY >= pf.walkY && pf.collY >= elemY"
    )
    return t.replace("bestX = best.x;", "bestX = best.x;\n                var bestY = best.y;").replace(
        "best.y >= pf3.walkY && pf3.collY >= best.y", "bestY >= pf3.walkY && pf3.collY >= bestY"
    )


def vacuum_filter(s):
    t = ground._ground_support(helper_loops.fold(s))
    t = spotearly(discowner(medium(t)))
    return vacuum(t.replace("best.y, false, null", "best.y, (null : Null<Int>)"))


def velocities(s):
    s = chickvel(ffactor(splitf(viewreuse(onion(sink(s))))))
    a = s.index("var var1010: Float;")
    b = s.index("if (parent7 == null)", a)
    c = s.index("if (parent7 == null)", b + 1)
    p = s.rindex("var var7: Float;", 0, a)
    return s[:p] + s[a:c] + "var var7: Float;\n                    " + s[c:]


def viewport(s):
    for a, b in [
        ("this._level.viewport;", "var18.viewport;"),
        ("this._level.viewport;", "var112.viewport;"),
        ("viewport2.wid /", "wid6 /"),
        ("viewport3.hei /", "hei2 /"),
        ("this.cx - e1.cx", "this.cx - e1Cx"),
        ("this.cy - e1.cy", "this.cy - e1Cy"),
    ]:
        s = s.replace(a, b, 1)
    return s


def viewreuse(s):
    return re.sub(
        r"^( +)var (\w+): ([\w.]+) = ([\w.]+);\n\1(var [^=]+ = [^\n]*?)\4\b",
        r"\1var \2: \3 = \4;\n\1\5\2",
        s,
        flags=re.MULTILINE,
    )


def invert_victim_guard(t):
    p = t.index("if (victim2.life > 0 && !victim2.destroyed) {")
    q = t.index("\n        } else {\n            this.comeBack();", p)
    return (
        t[:p]
        + "if (victim2.life <= 0 || victim2.destroyed) {\n            this.comeBack();\n        } else {"
        + t[t.index("\n", p) : q]
        + t[q + len("\n        } else {\n            this.comeBack();") :]
    )


def walk_body(s, original, rebuilt, walk):
    """Require a confirmed traversal segment before retrying its surrounding code."""
    if not walk:
        return ""
    t, segments = traversal.restore(s, original, rebuilt, walk)
    return t if segments else ""


def _rules(s, original, rebuilt, module, walk=None):
    """Defer each rewrite until its method header and body anchors agree."""
    return (
        (
            "typed-marker-rectangles",
            ("function pickASpotToTP(", "room.getMarkerRects(", "cast mArray : Array<tool.CRect>"),
            lambda: markers(helper_loops.fold(s)),
        ),
        (
            "room-budget-filter",
            ("function placeSingleRoomMobs(", "m.maxCombatsBefore", "pf.mobs.push(m);", "var282", "Data.mob"),
            lambda: inwarn(fori(pfcost(combat(helper_loops.fold(s))))),
        ),
        (
            "room-connectivity",
            ("function inDanger(", "var var224:", "isConnected(var35)", "var153 != var170", "e1.cy;"),
            lambda: rooms(walk_body(s, original, rebuilt, walk)),
        ),
        (
            "typed-opponent-filter",
            (
                "function fixedUpdate(",
                "body3.dir;",
                "this.bodyScale",
                "victim2.destroyed",
                "dh.all[var894]",
                "super.isOpponent(item3)",
            ),
            lambda: opponents(walk_body(s, original, rebuilt, walk)),
        ),
        (
            "two-platform-edges",
            (
                "function behaviourAi(",
                "this.javelinAndTeleportPhase",
                "var var106: Float",
                "var1513",
                "var1653",
                "move3.goto(",
            ),
            lambda: platform_edges(guided.scoped_walk(s, original, rebuilt, walk, scoped=False)),
        ),
        (
            "pet-velocity",
            (
                "function fixedUpdate(",
                "fromEntity(this, null, 8601536, 0.3, false)",
                "parent7",
                "var1010",
                "dx3",
                "var7 = 0.3",
            ),
            lambda: velocities(guided.scoped_walk(s, original, rebuilt, walk, scoped=False)),
        ),
        (
            "viewport-before-edge",
            (
                "function postUpdate(",
                "hero.onFatalFallStart(",
                "lightningParallaxes",
                "if (var94",
                "264241152",
            ),
            lambda: assigns(edge(ground._ground_support(s))),
        ),
        (
            "approach-target",
            (
                "function walkToTarget(",
                "var79",
                "move2.goto(aTargetCx",
                "left2 + this.pfEndMinDist >= var136",
            ),
            lambda: vacgoto(ffactor(sink(reversepos(join_platform_bound(ground._ground_support(s)))))),
        ),
        (
            "melee-facing",
            ("function meleeAtk(", "this.onDirChange(", "this.startDashPhase(", "if (!(2.5 >= Math.abs("),
            lambda: dirlocal(early_brutal(brutal_flip(ground._ground_support(s)))),
        ),
        (
            "teleport-or-chase",
            (
                "function duringChaseOrBossFightWithSisters(",
                "move2.goto(var365",
                "diffY <= 2",
                "super.pickASpotToTP(false)",
            ),
            lambda: chasegoto(reversepos(chase(swap_diff(ground._ground_support(s))))),
        ),
        (
            "air-shot-lifetimes",
            (
                "function defaultBehaviour(",
                "this.bossRoomJumpAway",
                "var var245:",
                "get_shootStartY()",
                "var var300:",
                "var var11: Float;",
            ),
            lambda: air_shot(ground._ground_support(s)),
        ),
        (
            "intro-state-order",
            (
                "function behaviourAi(",
                "this.isAngryIntroAnim",
                "this.fallFloorStun(",
                "mush.gardenerBoss",
                "var gameHero: en.Hero",
            ),
            lambda: garden(ground._ground_support(s)),
        ),
        (
            "selection-entry-joins",
            (
                "function select(",
                "var prevIndex:",
                "var var12: ListEntry;",
                "newY = -ptY;",
                'Assets.ui.getTile("boxSelectRed"',
                '"ts_speedCursor"',
            ),
            lambda: entries(s),
        ),
        (
            "conditional-teleport-filters",
            ("function pickBestTeleportPoint(", "getDisc(", "battleZoneLeftX", 'hasMarkerAt("CustomSpot"'),
            lambda: callbackret(room(borderdir(helper_loops.fold(s)))),
        ),
        (
            "disc-spot-selection",
            (
                "function behaviourAi(",
                "for (var62 in Bresenham.getDisc(",
                "this.groundSpikeRange",
                "var spotK: Int = 17;",
            ),
            lambda: vacuum_filter(s),
        ),
        (
            "peer-cooldown-order",
            (
                "function fixedUpdate(",
                "eCd3.fastCheck.get(662700032)",
                "this.phase = 1;",
                "Array<en.mob.Morpher>",
                "_hasSetS(698351616, 99999.0, false)",
            ),
            lambda: peer_timing(s),
        ),
        (
            "pet-direction-join",
            (
                "function fixedUpdate(",
                "this.tx >= (this.cx + this.xr) * 24.0 + 30.0",
                "var1288 = (var1274 >= 0 ? 1 : -1);",
                "var773 = target4.affects[28].length",
                "parent6.cy + parent6.yr",
            ),
            lambda: owlfacing(walk_body(s, original, rebuilt, walk)),
        ),
        (
            "advance-tracks",
            (
                "function advanceTime(",
                "var var49: Float = time * this.timeScale * state2.timeScale;",
                "queue9.drainDisabled",
                "state2.tracks[var8]",
                "mixingFrom",
            ),
            lambda: advance(animate(sink(s))),
        ),
        (
            "track-events",
            (
                "function onCooldownEnd(",
                "animState.tracks.length > 0",
                "queue8.drainDisabled",
                "animationToMixTime.get(",
                "timelinesRotation",
                "case 5:",
            ),
            lambda: animate(sink(s)),
        ),
        (
            "track-events",
            (
                "function impale(",
                "animState.tracks.length > 0",
                "queue8.drainDisabled",
                "animationToMixTime.get(",
                "timelinesRotation",
                "case 5:",
            ),
            lambda: animate(sink(s)),
        ),
        (
            "track-event-arguments",
            (
                "function submerge(",
                "animState.tracks.length > 0",
                "this.leftArm.stopAnnounce();",
                "this.changePosInf.charge",
                "animationToMixTime.get(",
                "case 5:",
            ),
            lambda: track_events(s),
        ),
        (
            "track-event-arguments",
            (
                "function complete(entry: spine.AnimationState.TrackEntry)",
                "queue29.drainDisabled",
                "animState4.tracks.length > 0",
                "animationToMixTime.get(",
                "case 5:",
            ),
            lambda: track_events(s),
        ),
        (
            "typed-event-callbacks",
            (
                "function initSlash(",
                "new tool.Area(var33, var37)",
                "atk.dynOnChargeStart",
                "this.slashHit",
                "atk.dynOnAttackAnim",
                "animationToMixTime.get(",
            ),
            lambda: tickfx(tickarea(animate(event_callbacks(s)))),
        ),
        (
            "trap-effects",
            (
                "function fixedUpdate(",
                'spr2.set(null, "rootTrapClosed")',
                "activeCells2.exists(coordId2)",
                "case TClass(var113):",
                "this.victim.getAffectResist(15)",
                "var1002 = (var116[0] + var116[1]) * 0.5;",
            ),
            lambda: trap_effects(s, original, rebuilt, walk),
        ),
        (
            "sprite-receiver-lifetime",
            (
                "function postUpdate(",
                "this.lastGroundedHand",
                "var var9100: Int",
                "this.cd._getRatio(1602224128)",
                "this._level.entitiesByClass.get(23388)",
                "this.jawsOffsetY",
                "BREATHE_SPEED",
            ),
            lambda: spritedirect(offset(giant(sink(s)))),
        ),
        (
            "capture-event-handler",
            (
                "function initHarvest(",
                "dynOnChargeStart = function(): Void { __anon_",
                "this.leftArm.anim.state",
                "animationToMixTime.get(",
                "case 5:",
            ),
            lambda: animate(event_callbacks(liftzero(s, module))),
        ),
        (
            "grid-branch-lifetimes",
            (
                "function decorateZone(",
                "var t: h2d.Tile;",
                "if (leftFirst)",
                "t = super.addTile(this.groupBackProps, var3110",
                "sbBodySmoke",
                "var min4: Int;",
                "if (z.flags & 2048",
            ),
            lambda: ossuary(s),
        ),
        (
            "cinematic-event-callbacks",
            (
                "function tryToPreventDeath(",
                "gc.cm.__add(() -> this._level.lAudio.playEvent(",
                "animationToMixTime.get(",
                "super.notifyHeroOfDeath();",
                "queue8.drainDisabled",
            ),
            lambda: preload(void_callback(track_events(s))),
        ),
        (
            "capture-scalar-tween",
            (
                "function goToSide(",
                "var offset: Array<Float> = [0.2];",
                "var49 = get5[var218];",
                "this.delayer.addS(null, () -> __anon_",
                "this.changeSideInf.charge",
            ),
            lambda: side_tween(s, module),
        ),
        (
            "cached-ray-direction",
            (
                "function canBeActivated(",
                "var741 = var738 > var740;",
                "if (var738 > var740)",
                "by.sightCheckCase(this.cx + 1, this.cy, false, null)",
                "by.isPositionEmptyWithoutOneWay",
            ),
            lambda: cached_bool(sink(sighttype(ground._ground_support(s)))),
        ),
        (
            "defense-filter-lifetimes",
            (
                "function behaviourAi(",
                "this.protege",
                "var291.push(intIterator.next());",
                "var dhElementsCount7: Int;",
                "var x: Null<Int> = dh.getBest();",
                "if (var1153 == 1",
            ),
            lambda: defend(s, original, rebuilt, walk),
        ),
        (
            "spawn-point-capture",
            (
                "function fixedUpdate(",
                "for (var373 in 0...elementsCount4)",
                "pt = this.dh.getBest();",
                "this._level.game.delayer.addS(null, () -> __anon_",
                ".Ctx(closest, this, pt, tx, ty)",
                "var pt: tool.CPoint;",
            ),
            lambda: spawnpoint(s, module),
        ),
        (
            "collision-flag-joins",
            (
                "function getAltColorFor(",
                "var236 = var235;",
                "var292 = var291;",
                "var349 = var348;",
                "levelMap6.collisions",
                "this.waterMarkers",
            ),
            lambda: collision_flags(sink(s)),
        ),
        (
            "tier-array-lifetimes",
            (
                "function getAvailableBosses(",
                "Data.bossRush.all",
                "for (b in data.bosses)",
                "for (var110 in array)",
                "this.skippedStage + this.currentStage",
                "array.length != 0 &&",
                "var currentTierBosses:",
            ),
            lambda: array_location(
                boss_loop(filter_loop(long_mode_loop(stage_length(stage_failure(sink(typed_stage(s))))))), 1
            ),
        ),
    )


def _eligible(src):
    # Avoid conflicts with new temporaries and duplicate metadata.
    return bool(src and "@:analyzer(ignore)" not in src and not re.search(r"\bctl[A-Z]\w*", src))


def accepts_source(src):
    """Test only the source anchors, before computing image signatures."""
    if not _eligible(src):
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
    for label, markers, emit in _rules(src, original, rebuilt, module, walk):
        if not all(marker in src for marker in markers):
            continue
        try:
            candidate = emit()
        except (ValueError, IndexError, AttributeError):
            continue
        if candidate and candidate != src:
            yield label, re.sub(r"[ \t]+$", "", candidate, flags=re.MULTILINE)
