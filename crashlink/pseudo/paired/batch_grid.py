"""Lift repeated collision probes, bit checks and typed grid limits."""

import re


def tilecoll(s):
    def sub(m):
        pad, stmt, x, mp, y, tail = m.groups()
        outs = ""
        for v, rep in ((x, "rtCol"), (y, "rtRow")):
            if " " in v:
                var = rep + str(m.start())
                outs += pad + f"var {var} = {v};\n"
                if v == x:
                    x = var
                else:
                    y = var
        return (
            outs
            + pad
            + stmt
            + f"({x} >= 0 && {x} < {mp}.wid && {y} >= 0 && {y} < {mp}.hei ? {mp}.collisions[{x} + {y} * {mp}.wid] & 1 != 0 : true)"
            + tail
        )

    s = re.sub(
        r"^( +)([^;\n]+?)(\w+(?: [-+] \w+)?) < 0 \|\| \3 >= (\w+)\.wid \|\| (\w+(?: [-+] \w+)?) < 0 \|\| \5 >= \4\.hei \|\| \4\.collisions\[.*?\] & 1 != 0(.*)$",
        sub,
        s,
        flags=re.MULTILINE,
    )
    return s


def platform(s):
    t = (
        tilecoll(s)
        .replace("for (cx in room.x...var40)", "for (cx in room.x...room.x + room.wid)")
        .replace("for (cy in room.y...var41)", "for (cy in room.y...room.y + room.hei)")
    )
    t = re.sub(
        r"^ +(?:var var40: Int = room.x \+ room.wid|var var41: Int|var41 = room.y \+ room.hei);\n",
        "",
        t,
        flags=re.MULTILINE,
    )
    return t.replace("room.map.wid >= cx + wid", "cx + wid <= room.map.wid")


def bitfields(s):
    t = platform(s)
    for v, bit in [("74", "17"), ("130", "3"), ("189", "3")]:
        a = t.index("var var" + v + ": Int;")
        z = t.index(" << " + bit, a) + len(" << " + bit)
        pad = t[t.rfind("\n", 0, a) + 1 : a]
        key = "rtBit" + v
        sub = t[a:z].replace("31 < " + bit, "31 < " + key).replace(" << " + bit, " << " + key)
        t = t[:a] + f"var {key}: Int = {bit};\n" + pad + sub + t[z:]
    return t


def transition(s):
    """Recover each grid default before the bounds check, with a loop-local selector result."""
    from .batch_inline import sink

    t = s.index("    if (nrm != 0")
    left_branch = s.index("        if (nrm == 3)")
    r = s.index("        if (nrm == 0)")
    end = s.index("    return result;", r)
    s = (
        s[:t]
        + "    if (nrm == 0 || nrm == 2) {\n"
        + s[r : end - len("    }\n")]
        + "    } else {\n"
        + s[left_branch : r - len("    } else {\n")]
        + "    }\n"
        + s[end:]
    )

    def grid(m):
        pad, v, x, y, src, sel = m.groups()
        return f"{pad}var rtOutside{v} = {sel}.outsideVal;\n{pad}var {v}: Int = if ({x} < 0 || {x} >= this.wid) rtOutside{v} else if ({y} < 0 || {y} >= this.hei) rtOutside{v} else {src};"

    t = re.sub(
        r"^( +)(\w+) = \((\w+) >= 0 && \3 < this.wid && (\w+) >= 0 && \4 < this.hei\) \? (this.grid\[.*?\]) : (\w+).outsideVal;",
        grid,
        s,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"^( +)(\w+ = new Segment\([^\n]+?)(this\.(?:hei|wid))(.*)",
        r"\1var rtLimit = \3;\n\1\2rtLimit\4",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"^ +(?:var23 = var22|var23(?:10|5) = var23|var (?:start|var17|var67|var126|var162): Int|var (?:var22|var23|var2310|var235): Bool);\n",
        "",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(r"^( +)valid = false;\n\1(var23(?:10|5)) = valid;", r"\1var23 = false;", t, flags=re.MULTILINE)
    t = re.sub(r"\bvar23(?:10|5)\b", "var23", t)
    t = t.replace("            start = -1;\n            for", "            var start = -1;\n            for")
    t = t.replace("if (sA.earlyFilter !=", "var var22: Bool;\n                if (sA.earlyFilter !=")
    t = t.replace("if (var22) {", "var var23: Bool;\n                if (var22) {")
    return sink(t)


def pillars(s):
    """Avoid constant folding nullable feature flags. Preserve the shared result at the loop exit."""
    t = tilecoll(s)
    t = re.sub(
        r"^( +)if \(0 >= 0 && (levelSlib\d?\.groups.*\.frames\.length) > 0\)",
        r"\1var rtFrame = 0;\n\1if (rtFrame >= 0 && \2 > rtFrame)",
        t,
        flags=re.MULTILINE,
    )
    t = t.replace("cy + hei >= 0 && cy + hei < lmap3.hei", "var91 >= 0 && var91 < lmap3.hei").replace(
        "(rng2.seed *", "(seed2 *"
    )
    flags = ["rt" + f + "Flags" for f in ("loot", "gameplay", "meta", "visual")]
    for name in flags:
        t = t.replace("null != null", name + " != null", 1).replace(
            "cast(null, Int)", "cast(" + name + ", Int)", 1
        )
    t = t.replace(
        "var40 = 0;",
        "var40 = 0;" + "".join("\n                        var " + v + ": Null<Int> = null;" for v in flags),
    )
    t = re.sub(
        r"^( +)var47 = null == null \|\| (.*);",
        r"\1if (rtvisualFlags != null) {\n\1    var47 = \2;\n\1} else {\n\1    var47 = true;\n\1}",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(
        r"^( +)var tHeight\d?: Int;\n\1tHeight\d? = t.height;\n\1var (\w+): Float;\n\1\2 = t.height;\n\1\2 /= 24.0;\n\1th = Std.int\(\2\);",
        r"\1th = Std.int(t.height / 24.0);",
        t,
        flags=re.MULTILINE,
    )
    t = re.sub(r"^ +var var47: Bool;\n", "", t, flags=re.MULTILINE)
    return t.replace("var47", "var215").replace(
        "th = Std.int(t.height / 24.0);", "var th = Std.int(t.height / 24.0);"
    )
