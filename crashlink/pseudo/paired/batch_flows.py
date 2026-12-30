"""Recover early returns, local decision points and collision probes."""

import re
import textwrap


def flipdx(s):
    return re.sub(
        r"\((\w+)\.cx \+ \1\.xr\) \* 24\.0 < \((\w+)\.cx \+ \2\.xr\) \* 24\.0 \? -1 : 1",
        r"(\2.cx + \2.xr) * 24.0 > (\1.cx + \1.xr) * 24.0 ? -1 : 1",
        s,
    )


def collide(s):
    def f(m):
        pad, out, x, mp, y = m.groups()
        pr = ""
        for key, val in [("rtProbeX", x), ("rtProbeY", y)]:
            if " " in val:
                pr += f"{pad}var {key} = {val};\n"
                if val == x:
                    x = key
                else:
                    y = key
        return (
            pr
            + f"{pad}{out} = ({x} >= 0 && {x} < {mp}.wid && {y} >= 0 && {y} < {mp}.hei ? {mp}.collisions[{x} + {y} * {mp}.wid] & 1 != 0 : true);"
        )

    return re.sub(
        r"^( +)(\w+) = (\w+(?: - \w+)?) < 0 \|\| \3 >= (\w+)\.wid \|\| (\w+(?: - \w+)?) < 0 \|\| \5 >= \4\.hei \|\| \4\.collisions\[.+\] & 1 != 0;",
        f,
        s,
        flags=re.MULTILINE,
    )


def collision_ifs(s):
    return re.sub(
        r"^( +)(?:var )?(var\d+)(?:: Bool)? = ([^\n]+);\n\1if \((!?)\2\) \{",
        r"\1if (\4(\3)) {",
        s,
        flags=re.MULTILINE,
    )


def tight(s):
    return re.sub(
        r"^( +)var (var\d+): Int;\n\1\2 = 0;\n\1while \(true\) \{\n\1    if \(\2 >= (\w+)\.length\) \{\s+break;\s+\}\s+var (\w+): [^\n]*;\n\1    \4 = \3\[\2\];\n\1    \2\+\+;",
        r"\1for (\4 in \3) {",
        s,
        flags=re.MULTILINE,
    )


def probes2(s):
    t = s.replace(
        "e.sightCheckCase(tcx - dirToE, tcy, false, null)", "e.sightCheckCase(tcx - dirToE, tcy, null, null)"
    )
    t = re.sub(
        "var36 = var192 < 0 .*?;",
        r"var rtY = tcy + 1;\n            var36 = (var192 >= 0 && var192 < map6.wid && rtY >= 0 && rtY < map6.hei ? map6.collisions[var192 + rtY * map6.wid] & 1 != 0 : true);",
        t,
    )
    t = re.sub(
        r"var231 = !\(tcx - dirToE .*?;",
        lambda m: "var rtX = tcx - dirToE;\n            " + m[0].replace("tcx - dirToE", "rtX"),
        t,
    )
    return t


def lifetest(s):
    return re.sub(
        r"^( +)if \((\w+)\.life > 0 && !\2\.destroyed\) \{\n([\s\S]*?)\1\} else \{\n\1    (\w+) = false;\n\1\}",
        r"\1if (\2.life <= 0 || \2.destroyed) {\n\1    \4 = false;\n\1} else {\n\3\1}",
        s,
        flags=re.MULTILINE,
    )


def floor_switch(s):
    t = lifetest(s)

    def down(m):
        return (
            m[1]
            + "if (this.currentFloor > 0) {\n"
            + textwrap.indent(m[2], "    ")
            + m[1]
            + "} else {\n"
            + m[1]
            + "    return;\n"
            + m[1]
            + "}\n"
        )

    t = re.sub(
        r"^( +)if \(this.currentFloor <= 0\) \{\s+return;\s+\}\n([\s\S]*?\1activeButtonGlowColor\.w = [^\n]+\n)",
        down,
        t,
        flags=re.MULTILINE,
    )

    def up(m):
        return (
            m[1]
            + "if (var10) {\n"
            + m[1]
            + "    if (this.currentFloor + 1 < this.elevatorDoors.length) {\n"
            + m[1]
            + "        var var1340: Null<Float> = 0.7;\n"
            + textwrap.indent(m[2], "    ")
            + textwrap.indent(m[3], "        ")
            + m[1]
            + "    } else {\n"
            + m[1]
            + "        return;\n"
            + m[1]
            + "    }\n"
            + m[1]
            + "} else {\n"
            + m[1]
            + "    return;\n"
            + m[1]
            + "}\n"
        )

    t = re.sub(
        r"^( +)if \(!var10\) \{\s+return;\s+}\s+var var1340: Null<Float>;\s+if \(this.currentFloor \+ 1 < this.elevatorDoors.length\) \{\s+var1340 = 0.7;\n([\s\S]*?)\1\} else \{\s+return;\s+}\n([\s\S]*?\1this.currentFloor\+\+;\n)",
        up,
        t,
        flags=re.MULTILINE,
    )
    return t.replace(
        "((this.cy + this.yr) * 24.0 < this.ty ? 1 : -1)", "(this.ty > (this.cy + this.yr) * 24.0 ? 1 : -1)"
    )


def floor_music(s):
    t = lifetest(s).replace(
        "this.elevatorDoors.length > 0 ? (this.elevatorDoors[this.currentFloor]._closed ? 3 : 1) : 1",
        "this.elevatorDoors.length > 0 && this.elevatorDoors[this.currentFloor]._closed ? 3 : 1",
    )
    t = t.replace(
        "this.lastMusicPos += this._level.game.data.gameTimeS - this.oldTime;",
        "var rtElapsed = this._level.game.data.gameTimeS - this.oldTime;\n        this.lastMusicPos += rtElapsed;",
    )
    return re.sub(
        r"^( +)var (\w+): Float;\n\1if \((\w+) < 0.0\) \{\s+\2 = 0.0;\s+} else \{\s+if \((\w+) < \3\) \{\s+\2 = \4;\s+\} else \{\s+\2 = \3;\s+}\s+\}\s+(\w+.fade\w+)\(\2,",
        r"\1\5((\3 < 0.0 ? 0.0 : (\4 < \3 ? \4 : \3)),",
        t,
        flags=re.MULTILINE,
    )


def floors(s):
    if "this.lastMusicPos +=" in s:
        return (
            floor_music(s)
            .replace("var var14: Bool = this.focused;\n    if (var14)", "if (this.focused)")
            .replace("var downButtonArea2:", "var var14: Bool;\n            var downButtonArea2:")
        )
    # A single Bool reused across the two tests can alias holdWhile's Ref.
    t = floor_switch(s)
    return (
        t.replace("    var var10: Bool;\n", "")
        .replace("var10 = by.useRectHitbox;\n        if (var10)", "if (by.useRectHitbox)")
        .replace("var10 = downButtonArea2.isCircle;\n            if (var10)", "if (downButtonArea2.isCircle)")
        .replace("var10 = (var13 -", "var49 = (var13 -")
        .replace("                var49 = var10;\n", "")
        .replace("var upButtonArea2: tool.Area", "var var10: Bool;\n        var upButtonArea2: tool.Area")
    )


def mobs(s):
    t = s.replace("    if (!this.inStone)", "    var rtSelf = this;\n    if (!this.inStone)").replace(
        "this.user", "rtSelf.user"
    )
    t = re.sub(r"^ +var (cx|cy|id): [^\n]+;\n", "", t, flags=re.MULTILINE)
    t = re.sub(r"^( +)(cx|cy|id) = (m\.mobId|r\.[xy])", r"\1var \2 = \3", t, flags=re.MULTILINE)
    t = re.sub(
        r"^( +)if \(rtSelf.user.br_getDifficulty\(\) >= var33.minDifficulty\) \{[\s\S]*?\1    var19.push\(var33\);\n\1\}",
        r"\1if (rtSelf.user.br_getDifficulty() >= var33.minDifficulty && (var33.maxDifficulty == null || rtSelf.user.br_getDifficulty() <= cast(var33.maxDifficulty, Int))) {\n\1    var19.push(var33);\n\1}",
        t,
        flags=re.MULTILINE,
    )
    return tight(t)


def damage(s):
    """Keep each affect guard in the arm where its value is read."""
    t = s[: s.index("    if (atk.carrier")]
    for j, k in enumerate((99, 98, 101)):
        u = "atk.carrier != null && " if j == 0 else ""
        t += (
            ("    " if j == 0 else " else ")
            + f"if ({u}atk.hitResult == HitResult.Partial && this.parent.affects[{k}].length > 0) {{\n        dmgReduceMul *= 1.0 - this.parent.getHighestAffectValue({k});\n    }}"
        )
    t += "\n" + s[s.index("    if (this.parent.affects[120]") :]
    return t.replace("(this.parent : Dynamic)", "this.parent").replace(
        "var dmgReduceMul: Float = 1.0 * ", "var dmgReduceMul: Float = 1.0;\n    dmgReduceMul *= "
    )


def teleport(s):
    from .batch_frames import bound

    if "targetAmmo" not in s:
        t = probes2(collide(flipdx(s)))
        return collision_ifs(t.replace("dirToE, tcy, null, null)", "dirToE, tcy, (null : Null<Int>))"))
    a = s.index("    var tcx:")
    c = s.index("        tcx =")
    d = s.index("    } else {\n        super.onOut")
    e = s.index("    var map2:")
    t = (
        s[:a]
        + "    if (targetAmmo == null || targetAmmo.magneting) {\n"
        + s[d + len("    } else {\n") : e]
        + textwrap.indent(textwrap.dedent(s[c:d]), "    ")
        + s[e:]
    )
    for k in ("tcx", "tcy", "txr"):
        t = t.replace("    " + k + " = targetAmmo.", "    var " + k + " = targetAmmo.")
    t = collision_ifs(collide(flipdx(t)))
    t = re.sub(
        r"    (var owner3: .*;)\n    if \(targetAmmo == null\) \{\n        dirToAmmo = owner3.dir;\n    } else \{\n        dirToAmmo = (.*);\n    }",
        r"    \1\n    var dirToAmmo = (targetAmmo == null ? owner3.dir : \2);",
        t,
    )
    t = bound(t, "var owner4: en.Hero", "owner4.dir = var202;")
    return re.sub(r"var var188: Int = (.*);\s+var var202: Int = \(var188", r"var var202: Int = (\1", t)


def deserialize(s):
    from .batch_frames import bound

    if "bonusQuarterScrollLevels" in s or "this.heroHeadSkin = var389;" in s:
        t = re.sub(
            r"while \(true\) \{\s+(\w+)--;\s+if \(\1 <= 0\) \{\s+break;\s+\}", r"while (--\1 > 0) {", s
        )
    else:
        t = re.sub(
            r"^ +var (inPos\w+): Int = __ctx.inPos\+\+;\n( +.*?\.get\()\1\)",
            r"\2__ctx.inPos++)",
            s,
            flags=re.MULTILINE,
        )
    t = re.sub(
        r"^( +)(\w+ = __ctx.input.getString\(__ctx.inPos, )(\w+) - 1, null\);\n\1__ctx.inPos \+= \3 - 1;",
        r"\1\3--;\n\1\2\3, null);\n\1__ctx.inPos += \3;",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"^( +)(?:var )?(\w+)(?:: Int)? = (var\d+) - 1;\n\1for \((\w+) in 0\.\.\.\2\)",
        r"\1\3--;\n\1for (\4 in 0...\3)",
        t,
        flags=re.MULTILINE,
    )
    if "this.heroHeadSkin = var389;" in s:
        return user_fields(t)
    if "bonusQuarterScrollLevels" in s:
        # Materialize the argument first. This places the null check after the comparison.
        t = t.replace(
            "var63 = new haxe.ds.StringMap<Dynamic>();",
            "var rtMap: haxe.Constraints.IMap<Dynamic, Dynamic> = new haxe.ds.StringMap<Dynamic>();",
        )
        t = t.replace(
            "var63.set(k0, get2 != 0);", "var rtFlag = get2 != 0;\n            rtMap.set(k0, rtFlag);"
        )
        return t.replace(
            "        }\n    }\n    this.bonusQuarterScrollLevels",
            "        }\n        var63 = rtMap;\n    }\n    this.bonusQuarterScrollLevels",
        )
    t = bound(t, "var input14:", "this.children = var280;")
    return bound(t, "var input15:", "this.links = var305;")


def serialize(s):
    # Keep Haxe from erasing the small-int fallback at a constant schema index.
    return (
        s.replace(
            "affects2: Array<Dynamic> = this.affects;", "affects2: Array<Array<Affect>> = this.affects;"
        )
        .replace("var var1263: Int;", "var rtIndex = 0;\n                        var var1263: Int;")
        .replace("0 + 1 >= 0 && 0 + 1 < 128", "rtIndex + 1 >= 0 && rtIndex + 1 < 128")
    )


def user_fields(t):
    """Reuse the declared row shape and keep each lookup and its throw in one scope."""
    from .batch_frames import bound
    from .batch_inline import sink

    m = re.search(r"var group2: Int = .*?: (\{ .*? \})\).group;", t)
    if not m:
        return None
    t = re.sub(
        r"(var13 = )(Data.item.byId.get\(var\d+\));",
        lambda x: x[1] + "(cast " + x[2] + " : " + m[1] + ");",
        t,
    )
    t = bound(t, "var var25: String = v0;", "this.heroSkin = var25;")
    t = bound(t, "var var389: String = v0;", "this.heroHeadSkin = var389;")
    t = sink(t)
    start = t.index("    var v: Int = input2.get(")
    end = t.index("    this.flags = new hxbit.EnumFlagsProxy.EnumFlagsData(v);", start)
    # Keep the scalar read separate from the optional argument's reference.
    return (
        t[:start]
        + "    var rtV: Int = {\n"
        + textwrap.indent(t[start:end], "    ")
        + "        v;\n    };\n"
        + t[end:].replace("EnumFlagsData(v);", "EnumFlagsData(rtV);", 1)
    )
