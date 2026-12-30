"""Restore inline arguments and narrow the lexical scope of generated locals."""

import re

from .batch_flows import lifetest


def sink(s):
    lines = s.splitlines()
    decls = {}
    for j, line in enumerate(lines):
        m = re.fullmatch(r"( +)var (\w+): ([\w.<>?, ]+);", line)
        if m and m[2] not in decls:
            decls[m[2]] = (j, m[1], m[3])
    indices = {k: [] for k in decls}
    stack = []
    contexts = []
    for j, line in enumerate(lines):
        # A Haxe switch arm is a scope even without braces. Use negative
        # frame IDs for arms, so a destination at an arm boundary is never
        # an insertion line. Keep locals shared across arms above the switch.
        stripped = line.lstrip()
        arm = re.match(r"(?:case\b|default\s*:)", stripped) is not None
        closing = stripped.startswith("}")
        if (arm or closing) and stack and stack[-1] < 0:
            stack.pop()
        if closing and stack:
            stack.pop()
        if arm:
            stack.append(-1 - j)
        contexts.append(tuple(stack))
        if line.rstrip().endswith("{"):
            stack.append(j)
        for w in set(re.findall(r"\b\w+\b", line)):
            if w in indices and j != decls[w][0]:
                indices[w].append(j)
    insertions = {}
    for v, (j, pad, typ) in decls.items():
        locs = indices[v]
        if not locs or j > locs[0]:
            continue
        a, b = contexts[locs[0]], contexts[locs[-1]]
        if not a or not b:
            continue
        k = 0
        while k < min(len(a), len(b)) and a[k] == b[k]:
            k += 1
        if k < len(contexts[j]):
            continue
        dest = locs[0] if k == len(a) else a[k]
        if dest <= j or lines[dest].strip().startswith(("}", "case ", "default:")):
            continue
        simple = dest == locs[0] and lines[dest].lstrip().startswith(v + " = ")
        p = " " * (len(lines[dest]) - len(lines[dest].lstrip()))
        if simple:
            lines[dest] = p + "var " + v + ": " + typ + lines[dest][len(p) + len(v) :]
        else:
            insertions[dest] = insertions.get(dest, "") + p + lines[j].lstrip() + "\n"
        lines[j] = ""
    return "\n".join(
        insertions.get(j, "") + line_text for j, line_text in enumerate(lines) if line_text or j in insertions
    )


def drops(s):
    for field, el, ty in [
        ("blueprints", "blueprint", "{ var item: String; var minDifficulty: Int; var rarity: String; }"),
        ("metaItems", "metaItem", "{ var item: String; var minDifficulty: Int; }"),
    ]:
        s = s.replace(
            "for (" + el + " in this._infos." + field + ") {",
            "var rtList"
            + el
            + ": Array<"
            + ty
            + "> = cast this._infos."
            + field
            + ";\n        var rti"
            + el
            + " = 0;\n        while (rti"
            + el
            + " < rtList"
            + el
            + ".length) {\n            var "
            + el
            + " = rtList"
            + el
            + "[rti"
            + el
            + "++];",
        )
    return s.replace("!game2.hero.inventory.hasAspect()", "!hero2.inventory.hasAspect()").replace(
        "                    var2 = false;\n", ""
    )


def colors(s):
    def local(m):
        pad, out, source, factor = m.groups()
        lines = [f"var rt{v} = {float(v == 'w' or out == 'color4')};" for v in "xyzw"] + [
            "var " + factor + " = 1.0 - depthFactor;"
        ]
        for v in "xyzw":
            lines.extend(
                [
                    f"var rtPrev{v} = {source}.{v};",
                    f"var rtNext{v} = rtPrev{v} + {factor} * (rt{v} - rtPrev{v});",
                ]
            )
        lines += [f"{out}.{v} = rtNext{v};" for v in "xyzw"]
        return pad + ("\n" + pad).join(lines)

    return re.sub(
        r"^( +)var (color\d+): h3d.Vector;\n(?=\1\2 = [^\n]+\n\1var (color\d+): h3d.Vector;\n\1[^\n]+\n\1var (\w+): Float;)(?:\1[^\n]*\n){3}\1var \4: Float;\n(?:\1[^\n]+\n){12}\1\2\.w = [^\n]+;",
        lambda m: "\n".join(m[0].splitlines()[:4]) + "\n" + local(m),
        s,
        flags=re.MULTILINE,
    )


def candle(s):
    s = s.replace(
        "var hSprite: HSprite;",
        "var rtParent: h2d.Object<Dynamic> = null;\n                    var rtSmooth: Null<Bool> = null;\n                    var hSprite: HSprite;",
    ).replace('"hotelFx");', '"hotelFx", 0);')
    return re.sub(
        r"if \(null != null\) \{\s+null.addChild\(hSprite\);",
        r"if (rtParent != null) {\n                        rtParent.addChild(hSprite);",
        re.sub(
            r"if \(null != null\) \{\s+hSprite.smooth = null;",
            r"if (rtSmooth != null) {\n                        hSprite.smooth = rtSmooth;",
            s,
        ),
    )


def queen(s):
    s = lifetest(s)
    s = re.sub(
        r"cast\((this\.\w+\.props\.count), Int\) < (this\.attackReceivedMemory\.\w+)",
        r"\2 > cast(\1, Int)",
        s,
    )
    return s.replace(
        "(this.cx + this.xr) * 24.0 < (grenade.cx + grenade.xr) * 24.0",
        "(grenade.cx + grenade.xr) * 24.0 > (this.cx + this.xr) * 24.0",
    )


def loot_switch(s):
    # Switch cases assign directly to the local tested after the join.
    t = (
        drops(s)
        .replace("var210 = hasDlc;", "var211 = hasDlc;")
        .replace("var210 = var2;", "var211 = false;")
        .replace("                var211 = var210;\n", "")
    )
    return t.replace("hasDlc = tool.", "var211 = tool.").replace(
        "                        var211 = hasDlc;\n", ""
    )


def parallax(s):
    return colors(candle(s)).replace(
        "var fallingObjFilterLength: Int = fallingObjFilter.length;\n        if (fallingObjFilterLength > 0)",
        "if (fallingObjFilter.length > 0)",
    )
