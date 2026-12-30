"""Source candidates for local lifetimes and evaluation order in paired Haxe builds.

These shapes are deliberately narrow. Their output needs a fresh compilation
and a comparison of the entire program, including callers and callbacks.
"""

import re

from . import site_patterns


def _count(src, key):
    return len(re.findall(rf"(?<![.\w]){key}\b", src))


def _stores(src, left, right):
    # The source currently asks Array to grow; the original stores directly
    # through the existing Single buffer. Require a complete linear write run.
    if (
        "Array<Single>" not in src
        or "__expand." in left
        or "hl.types.ArrayBytes_Single.__expand." not in right
    ):
        return src
    write = re.compile(
        r"^( +)var (\w+): Array<Single> = (this\.\w+);\n"
        r"\1var (\w+): Int = (\w+);\n\1\5\+\+;\n\1\2\[\4\] = (\w+|\(0 : Single\));$",
        re.MULTILINE,
    )
    rows = list(write.finditer(src))
    if len(rows) < 2 or len({(m[3], m[5]) for m in rows}) != 1:
        return src
    if any(_count(src, k) != 2 for m in rows for k in (m[2], m[4])):
        return src
    direct = re.findall(
        r"Field\. (r\d+)\. r\d+\. 1\nInt\. r\d+\. 2\nShl\. (r\d+)\.[^\n]+\n"
        r"(?:Int\.[^\n]+\n)?ToSFloat\. (r\d+)\.[^\n]+\nSetMem\. \1\. \2\. \3\b",
        left,
    )
    if len(direct) != len(rows) or right.count("ArrayBytes_Single.__expand.") != len(rows):
        return src
    return write.sub(r"\1@:privateAccess (cast \3 : hl.types.ArrayBytes<Single>).bytes[\5++] = \6;", src)


def _parameter(src, left, right):
    if not left.startswith("JNotNull.") or "Unref." not in left or "Ref." not in right:
        return src
    head = re.match(r"[^\n]+function (\w+)\((\w+): Int = -?\d+\): Void \{", src)
    if not head or _count(src, head[2]) != 1:
        return src
    name, arg = head.groups()
    match = re.search(
        r"(?m)^    var (\w+): Int = switch \(\w+\) \{\n((?:        (?:case [^\n]+|default): -?\d+;\n)+)    };?\n    super\."
        + name
        + r"\(\1\);\n}$",
        src,
    )
    if not match or _count(src, match[1]) != 2:
        return src
    return src[: match.start()] + match[0].replace("var " + match[1] + ": Int", arg).replace(
        "(" + match[1] + ");", "(" + arg + ");"
    )


def _switches(src, left, right):
    if left.count("Switch.") != 2 or right.count("Switch.") != 2 or "rtCase" in src:
        return src
    # One selector is also the default accumulator. A second selector
    # must leave that accumulator intact in its default arm.
    pat = re.compile(
        r"(?m)^( +)var (\w+): Int;\n\1var (\w+): Int;\n\1if \(([\w.]+)\) \{\n"
        r"\1    (\w+) = ([\w.]+);\n\1    var (\w+): Int;\n\1    switch \(\5\) \{\n"
        r"((?: +case \d+:\n +\2 = -?\d+;\n +\7 = \2;\n)+) +default:\n +\7 = \5;\n"
        r"\1    }\n\1    \3 = \7;\n\1} else \{\n"
        r"\1    var (\w+): Int = \6;\n\1    var (\w+): Int;\n\1    switch \(\9\) \{\n"
        r"((?: +case \d+:\n +\2 = -?\d+;\n +\10 = \2;\n)+) +default:\n +\10 = \5;\n"
        r"\1    }\n\1    \3 = \10;\n\1}\n\1(\w+\.add\(cast \w+, )\3\);"
    )
    m = pat.search(src)
    if not m or not re.search(r"var " + m[5] + r": Int = \w+;", src[: m.start()]):
        return src
    pad, tmp, result, cond, acc, field, first, arms, other, second, arms2, call = m.groups()
    if any(
        re.search(rf"\b{k}\b", src[: m.start()] + src[m.end() :]) for k in (tmp, result, first, second, other)
    ):
        return src

    def cases(rows):
        return re.sub(r"(?m)^ +\w+ = " + tmp + r";\n", "", rows).replace(tmp + " = ", acc + " = ")

    block = (
        f"{pad}if ({cond}) {{\n{pad}    {acc} = {field};\n{pad}    var rtCase = {acc};\n"
        f"{pad}    switch (rtCase) {{\n{cases(arms)}{pad}    }}\n{pad}}} else {{\n"
        f"{pad}    var {other}: Int = {field};\n{pad}    switch ({other}) {{\n"
        f"{cases(arms2)}{pad}    }}\n{pad}}}\n{pad}{call}{acc});"
    )
    return src[: m.start()] + block + src[m.end() :]


def _margin(src, left, right):
    if "rtMargin" in src or "rtTarget" in src or ".wid >> 1" not in src:
        return src
    lines = src.splitlines()
    edits = []
    for i, line in enumerate(lines):
        m = re.fullmatch(
            r"( +)if \((\(\((\w+)\.wid >> 1\) \+ (\d+) : Float\)) >= (\((\w+) < 0.0 \? -\6 : \6\))\) \{", line
        )
        if not m or i < 4 or i + 3 >= len(lines):
            continue
        pad, extent, vp, n, dist, _ = m.groups()
        header = lines[i - 4]
        if not re.fullmatch(r" +for \(\w+ in this\.\w+\) \{", header):
            continue
        y = f"(({vp}.hei >> 1) + {n} : Float)"
        if not lines[i + 3].endswith(" <= " + y + ";"):
            continue
        edits.append((i, pad, extent, dist, n))
    if not edits or len({m[-1] for m in edits}) != 1:
        return src
    const = rf"(?m)^Int\. r\d+\. {edits[0][-1]}$"
    if len(re.findall(const, right)) - len(re.findall(const, left)) != len(edits):
        return src
    for i, pad, extent, dist, n in edits:
        lines[i - 4] += f"\n{pad}var rtMargin: Int = {n};"
        lines[i] = f"{pad}if ({dist} <= {extent.replace('+ ' + n + ' :', '+ rtMargin :')}) {{"
        lines[i + 3] = lines[i + 3].replace("+ " + n + " :", "+ rtMargin :")
    return re.sub(
        r"(?m)^( +)(\w+\.\w+)\.(\w+) = (\d+\.\d+ \+ [\w.]+ \* \d+\.\d+ \+ Math.random\(\) \* \d+\.\d+);$",
        r"\1var rtTarget = \2;\n\1rtTarget.\3 = \4;",
        "\n".join(lines),
    )


def _icons(src, left, right):
    if (
        "set_minWidth(" not in src
        or "createItemIcon(" not in src
        or right.count("Null. ") <= left.count("Null. ")
    ):
        return src
    # A string used in an earlier comparison leaked into an unrelated
    # enum extraction in the loop. Only drop it if every read is dominated
    # by the first exhaustive switch in this generated pattern.
    bank = re.search(r'(?m)^    var (\w+): String = ("\w+");\n    if \(\w+ == \2 && ', src)
    if not bank:
        return src
    name = bank[1]
    first = re.search(r"\b" + name + r"\b", src[bank.end() :])
    if not first or not src[bank.end() + first.start() :].startswith(name + " = "):
        return src
    start = src.rfind("switch (", bank.end(), bank.end() + first.start())
    end = src.find("\n            }", bank.end() + first.start())
    if start < 0 or end < 0:
        return src
    cases = src[start:end]
    if cases.count("case ") < 2 or cases.count("case ") != cases.count(name + " = "):
        return src
    q = src.replace(bank[0], bank[0].replace(" = " + bank[2], ""))
    q = re.sub(
        r"if \((\w+)\) \{\s+(\w+) = (\d+\.\d+);\s+} else \{\s+\2 = (this\.get_maxAlpha\(\));\s+}\s+(\w+)\.alpha = \2;",
        r"\5.alpha = \1 ? \3 : \4;",
        q,
    )
    return re.sub(
        r"var (\w+): h2d.Flow = (this\.\w+);\s+var (\w+): h2d.Flow = \2;\s+if \(([\w.]+\.hasPerk\(\))\) \{\s+(\w+) = (\d+);\s+} else \{\s+\5 = (\d+);\s+}\s+\1.set_minWidth\(\3.set_minHeight\(\5\)\);",
        r"\2.set_minWidth(\2.set_minHeight(\4 ? \6 : \7));",
        q,
    )


def _enum_slot(src, left, right):
    if (
        ".tier2 != null;" not in src
        or left.count("EnumField.") != right.count("EnumField.")
        or left.count("Switch.") < 3
    ):
        return src
    pat = re.compile(r"(?m)^( +)(this\.\w+) = \w+\.byId\.get\((\w+)\);\n( +)}\n\4(\w+ = \2\.tier2 != null;)")
    match = pat.search(src)
    if not match or len(pat.findall(src)) != 1:
        return src
    slot = match[3]
    if "var " + slot + ": String" not in src[: match.start()]:
        return src
    tail = src[match.end() :]
    # Don't invalidate an incoming value used by a later read.
    next_use = re.search(rf"\b{slot}\b", tail)
    if not next_use or not tail[next_use.start() :].startswith(slot + " = "):
        return src
    return src[: match.start()] + match[0].replace(match[5], slot + " = null;\n" + match[4] + match[5]) + tail


def _parallax(src, left, right):
    if "rtSelf" in src or "rtX" in src or "rtY" in src or "getTileRandom(" not in src:
        return src
    if not left.startswith("Mov.") or left.count("Ref. ") - right.count("Ref. ") != 2:
        return src
    if left.count("SpriteLib.getTile.") != 1 or right.count("SpriteLib.getTile.") != 1:
        return src
    guard = re.search(r'(?m)^( +)if \((\w+\.name) != ("\w+") && (\w+) != \3\) \{$', src)
    if not guard:
        return src
    pad, a, lit, b = guard.groups()
    split = src.find("\n" + pad + "} else {", guard.end())
    if split < 0:
        return src
    first = src[guard.end() : split]
    begin = split + len("\n" + pad + "} else {")
    end = src.find("\n" + pad + "}", begin)
    if end < 0:
        return src
    second = src[begin:end]
    if "super.renderParallax(" not in first or "this.rng.random" not in second:
        return src
    match = re.search(r'(?m)^( +)((?:var )?(\w+)(?:: String)? = "[^"\n]+" \+ "[^"\n]+";)$', second)
    if not match:
        return src
    tab = match[1]
    tile = re.compile(r"(\w+\.getTile\(" + match[3] + r", \w+)\)")
    if len(tile.findall(second)) != 1:
        return src
    second = (
        second[: match.start()]
        + f"{tab}var rtX: Null<Float> = null;\n{tab}var rtY: Null<Float> = null;\n"
        + second[match.start() :]
    )
    second = tile.sub(r"\1, rtX, rtY)", second).replace("this.rng.random", "rtSelf.rng.random")
    q = (
        src[: guard.start()]
        + f"{pad}if ({a} == {lit} || {b} == {lit}) {{"
        + second
        + "\n"
        + pad
        + "} else {"
        + first
        + src[end:]
    )
    return q.replace("{\n", "{\n    var rtSelf = this;\n", 1)


def _loot(src, left, right):
    if (
        "rtSelf" in src
        or "rtLoot" in src
        or "new level.LootGen(" not in src
        or "ArrayStd.shuffle(" not in src
    ):
        return src
    if not left.startswith("Mov.") or left.count("SafeCast. ") != right.count("SafeCast. ") + 1:
        return src
    q = re.sub(
        r"var (\w+): User = (\(this\._level == null \? null : this\._level\.game\.user\));\s+var (\w+): level\.LootGen = new level\.LootGen\(\1,",
        r"var \3: level.LootGen = new level.LootGen(\2,",
        src,
    )
    q = re.sub(
        r"var (\w+): Null<Int>;\s+\1 = ([^;\n]+);\s+var (\w+): Room;\s+if \(this\._level == null\) \{\s+\3 = null;\s+} else \{\s+var (\w+): LevelMap = (\(this\._level == null \? null : this\._level\.map\));\s+\3 = \4.getRoomAt\(this.cx, this.cy\);\s+}\s+(\w+\.finalizeItem\(\w+, )\1, \3,",
        r"\6\2, (this._level == null ? null : \5.getRoomAt(this.cx, this.cy)),",
        q,
    )
    loop = re.search(r"(?m)^( +)for \(\w+ in this\._infos\.blueprints\) \{\n(?:\1    [^\n]*\n)+\1}", q)
    if not loop or q == src:
        return src
    q = q[: loop.start()] + loop[0].replace("this._level", "rtSelf._level") + q[loop.end() :]
    q = q.replace("{\n", "{\n    var rtSelf = this;\n", 1)
    return re.sub(
        r"\(cast \(ArrayStd.shuffle\(\(cast (this\.loots) : Array<Dynamic>\), null\)\)\);",
        r"var rtLoot: Array<LootType> = cast ArrayStd.shuffle(\1, null);",
        q,
    )


def _frames(src, left, right):
    # The receiver of the indirect call is checked before evaluating the
    # lookup. Its result feeds Ref directly, without an intermediate Mov.
    if ".getTile(" not in src or "StringMap<LibGroup>" not in src:
        return src
    direct = r"CallClosure\. (r\d+)\. r\d+\. \[\d+\]\n(?:[^\n]+\n){1,6}Ref\. r\d+\. \1\n"
    copied = r"CallClosure\. (r\d+)\. r\d+\. \[\d+\]\n(?:[^\n]+\n){1,6}Mov\. (r\d+)\. \1\nRef\. r\d+\. \2\n"
    if not re.search(direct, left) or not re.search(copied, right):
        return src
    pat = re.compile(
        r"(?m)^([ \t]+)var (\w+): haxe\.ds\.StringMap<LibGroup> = (\w+\.groups);\n"
        r"\1var (\w+): LibGroup = \2\.get\((\"\w+\")\);\n"
        r"\1var (\w+): Int = (\w+)\(\4\.frames\.length\);\n"
        r"(?=\1\w+ = [\w.]+\.getTile\(\5, \6, )"
    )
    m = pat.search(src)
    if not m or any(_count(src, k) != 2 for k in (m[2], m[4], m[6])):
        return src
    if f"var {m[7]}: ((Int) -> Int)" not in src[: m.start()]:
        return src
    return pat.sub(r"\1var \6: Int = 0;\n\1\6 = \7(\3.get(\5).frames.length);\n", src, count=1)


def _arrays(src, left, right):
    if ".inPos" not in src or " - 1] = cast" not in src:
        return src
    # Extra loop-local array lifetimes prevent the compiler coalescing
    # the loop accumulator with the nullable result at the join.
    join = r"(?m)^JAlways\. -\d+\nMov\. (r\d+)\. r\d+\nSetThis\. \d+\. \1$"
    count = len(re.findall(join, left)) - len(re.findall(join, right))
    if count <= 0:
        return src
    pat = re.compile(
        r"(?m)^( +)var (\w+): (Array<[\w.<>]+>);\n(?:\1var \w+: \w+;\n)?"
        r"\1if \((\w+) == 0\) \{\n\1    \2 = null;\n\1} else \{\n"
        r"\1    var (\w+): Int = \4 - 1;\n\1    var (\w+): \3 = (?:\[\]|\(\[\] : \3\));\n"
        r"\1    if \(\5 > 0\) \{\n\1        \6\[\5 - 1\] = cast[^;]*;\n\1    }\n"
        r"\1    for \((\w+) in 0\.\.\.\5\) \{\n(?:\1        [^\n]*\n)+?"
        r"\1        \6\[\7\] = \w+;\n\1    }\n\1    \2 = \6;\n"
        r"(?=\1}\n\1this\.\w+ = \2;)"
    )
    matches = list(pat.finditer(src))
    if len(matches) != count or any(_count(src, m[6]) != 4 or _count(src, m[2]) != 4 for m in matches):
        return src
    return pat.sub(r"\g<0>\1    \6 = null;\n", src)


def _depth(src, left, right):
    """Fold two marker checks, then split the unrelated loop-distance locals."""
    if "super.initSprite(" not in src or ".hasMarker(" not in src:
        return src
    if (
        left.count("LevelMap.hasMarker.") != 2
        or right.count("LevelMap.hasMarker.") != 2
        or left.count("JAlways.") >= right.count("JAlways.")
    ):
        return src
    from .site_callbacks import _ROOM, _room

    # Collapse only full, side-effect-free staging sequences. Keep the
    # repeated room read on the right of the short-circuit null test.
    level = r"if \(this\._level == null\) \{\s+(\w+) = null;\s+} else \{\s+\1 = this\._level\.map;\s+}"
    head = re.search(
        r"(?m)^( +)var (\w+): Null<Float> = (\d+\.\d+);\n"
        r"\1var (\w+): Float = (cast \d+);\n\1var (\w+): Null<Float> = \4;\n",
        src,
    )
    if not head:
        return src
    pad, x, xval, dist, yval, y = head.groups()
    if _count(src, x) != 2 or _count(src, y) != 2 or _count(src, dist) != 5:
        return src
    rest = src[head.end() :].lstrip()
    markers = []
    slot = None
    gone = []
    for _ in range(2):
        pat = (
            level
            + r"\s+"
            + (r"var (\w+): String" if slot is None else r"(" + slot + r")")
            + r' = ("\w+");\s+var (\w+): Bool = \1\.hasMarker\(\3, this\.cx, this\.cy\);\s+if \(!\4\) \{\s+'
        )
        m = re.match(pat, rest)
        if not m or _count(src, m[4]) != 2:
            return src
        slot = m[2]
        gone.append(m[1])
        markers.append(f"(this._level == null ? null : this._level.map).hasMarker({m[3]}, this.cx, this.cy)")
        rest = rest[m.end() :]
    for i in range(2):
        m = _ROOM.match(rest)
        if not m or m[1] != "this":
            return src
        gone.extend([m[2], m[3]])
        rest = rest[m.end() :].lstrip()
        if i == 0:
            cond = re.match(r"if \(" + m[2] + r" != null\) \{\s+", rest)
            if not cond:
                return src
            rest = rest[cond.end() :]
    tail = re.match(
        r"if \(" + m[2] + r'\.(\w+) == ("\w+")\) \{\s+(\w+) = ([\w.]+);\s+} else \{\s+\3 = ([\w.]+);\s+}'
        r"\s+} else \{\s+\3 = \5;\s+}(?:\s+} else \{\s+\3 = \4;\s+}){2}\s+"
        r'(super\.initSprite\(\w+, "\w+", )' + x + r", " + y + r", \3, null, null, null\);",
        rest,
    )
    if not tail:
        return src
    field, special, depth, yes, no, call = tail.groups()
    gone.append(depth)
    start, after = src[: head.start()], rest[tail.end() :]
    markers.append(f"({_room('this')} != null && {_room('this')}.{field} == {special})")
    arg = " || ".join(markers)
    # Keep the original string slot for later enum projections.
    draw = f"{pad}var {slot}: String;\n{pad}{call}{xval}, {yval}, ({arg} ? {yes} : {no}), null, null, null);"
    loop = re.search(
        r"(?m)^( +)if \((\w+) == null\) \{\n\1    " + dist + r" = \d+\.\d+;\n\1} else \{\n"
        r"\1    if \(\2 == null\) \{\n\1        (\w+) = \d+\.\d+;\n\1    } else \{\n"
        r"\1        (\w+) = this\.cx [^;\n]+;\n\1        (\w+) = this\.cy [^;\n]+;\n"
        r"\1        \3 = \4 \* \4 \+ \5 \* \5;\n\1    }\n\1    " + dist + r" = Math\.sqrt\(\3\);\n\1}",
        after,
    )
    if not loop:
        return src
    indent, _, sq, dx, dy = loop.groups()
    fragment = loop[0].replace(
        "\n" + indent + "    if (", f"\n{indent}    var {sq}: Float;\n{indent}    if (", 1
    )
    for name in dx, dy:
        fragment = fragment.replace(f" {name} = ", f" var {name}: Float = ", 1)
    after = after[: loop.start()] + indent + f"var {dist}: Float;\n" + fragment + after[loop.end() :]
    for name in [*gone, sq, dx, dy]:
        start, n = re.subn(r"(?m)^ +var " + name + r": (?:LevelMap|Room|Null<Int>|Float);\n", "", start)
        if n != 1 or _count(start, name) or (name in gone and _count(after, name)):
            return src
    return start + draw + after


def _velocity(src, left, right):
    # Compound updates of this.dx/dy lower to checked Field/SetField
    # through a local receiver. The final speed cap is a call argument.
    if "rtBody" in src or "Math.atan2(" not in src or ".setAffectS(" not in src:
        return src
    if left.count("SetField. r0.") - right.count("SetField. r0.") != 2:
        return src
    if not re.search(r"std\.math_atan2\.[^\n]+\nNullCheck\. r0\nField\. r\d+\. r0\.", left):
        return src
    cap = re.compile(
        r"if \((\w+) < (\w+)\) \{\s+(\w+) = \1;\s+} else \{\s+\3 = \2;\s+}\s+"
        r"(\w+\.setAffectS\(\d+, )\3, (\d+\.\d+, null\);)"
    )
    limit = cap.search(src)
    if not limit or _count(src, limit[3]) != 4:
        return src
    q = cap.sub(r"\4\1 < \2 ? \1 : \2, \5", src, count=1)
    q = re.sub(r"(?m)^ +var " + limit[3] + r": Float;\n", "", q)
    for field, fn in (("dx", "cos"), ("dy", "sin")):
        pair = re.search(r"(?m)^( +)(\w+) = this\." + field + r";\n\1(\w+) = Math\." + fn + r"\(\w+\);", q)
        if not pair:
            return src
        store = (
            r"(?m)^"
            + pair[1]
            + r"this\."
            + field
            + r" = "
            + pair[2]
            + r" \+ "
            + pair[3]
            + r" \* cast\(\w+\.props\.speed, Float\);$"
        )
        end = re.search(store, q)
        if not end or end.start() < pair.end():
            return src
        q = q[: end.start()] + end[0].replace("this.", "rtBody.") + q[end.end() :]
        intro = pair[1] + "var rtBody = this;\n" if field == "dx" else ""
        q = q[: pair.start()] + intro + pair[0].replace("this.", "rtBody.") + q[pair.end() :]
    return q


def _affect(src, left, right):
    # A temporary holding baseFps was reused for the nullable count.
    # Let Haxe perform the Int -> Float conversion at the actual call.
    if (
        "new hl.Ref(" not in src
        or ".setAffectS(" not in src
        or right.count("Ref. ") != left.count("Ref. ") + 2
    ):
        return src
    if not re.search(r"Null\. r\d+\nNull\. r\d+\nCallN\. r\d+\. Entity\.sightCheckCase\.", left):
        return src
    if not re.search(
        r"Bool\. (r\d+)\. False\nRef\. r\d+\. \1\nNull\. r\d+\nCallN\. r\d+\. Entity\.sightCheckCase\.", right
    ):
        return src
    speed = re.search(
        r"var (\w+): Float = (cast\(\w+\.props\.duration, Float\));\s+"
        r"(\w+) = (\w+\.baseFps);\s+var (\w+): Float = \1 \* \3;",
        src,
    )
    if not speed or _count(src, speed[1]) != 2 or _count(src, speed[3]) != 5:
        return src
    rate = speed[3]
    call = re.search(
        r"var (\w+): Float = (cast\(\w+, Float\));\s+var (\w+): Null<Int> = (\w+\.props\.count);\s+"
        r"if \(\3 == null\) \{\s+(\w+) = null;\s+} else \{\s+" + rate + r" = cast\(\3, Int\);\s+"
        r"\5 = new hl\.Ref\(" + rate + r"\);\s+}\s+(\w+\.setAffectS\(\d+, )\1, \3, null\);",
        src,
    )
    if not call or call.start() < speed.end():
        return src
    if (_count(src, call[1]), _count(src, call[3]), _count(src, call[5])) != (2, 4, 3):
        return src
    sight = re.compile(r"(super\.sightCheckCase\((\w+)\.dx \+ \2\.e\.cx, \2\.dy \+ \2\.e\.cy), false, null\)")
    if len(sight.findall(src)) != 1:
        return src
    q = (
        src[: speed.start()]
        + f"var {speed[5]}: Float = {speed[2]} * {speed[4]};"
        + src[speed.end() : call.start()]
    )
    q += call[6] + call[2] + ", " + call[4] + ", null);" + src[call.end() :]
    q = re.sub(r"(?m)^ +var (?:" + rate + r": Float|" + call[5] + r": hl\.Ref<Float>);\n", "", q)
    return sight.sub(r"\1, (null : Null<Int>))", q)


def _input_axis(src, left, right):
    # Haxe checks the target before evaluating the conditional operand.
    # Fold only reads which live in a complete recognized input query.
    if (
        "ControllerAccess.getMovementSticks." not in left
        or "ControllerAccess.getMovementSticks." not in right
    ):
        return src
    if ".get_bindings()" not in src or "manualLock" not in src:
        return src
    from . import input_calls

    q = input_calls.fold(src)
    if q == src or ".axisValue(" not in q:
        return src
    write = re.compile(
        r"var (\w+): en\.Hero = (this\.\w+);\s+var (\w+): Float;\s+"
        r"if \((\w+)\) \{\s+\3 = (0\.0);\s+} else \{\s+"
        r"\3 = (\2\.dir \* cast\([\w.]+\.power, Float\) \* cast\([\w.]+\.pct, Float\));\s+}\s+\1\.dx = \3;"
    )
    m = write.search(q)
    if m and _count(q, m[1]) == 2 and _count(q, m[3]) == 4:
        return write.sub(r"\2.dx = \4 ? \5 : \6;", q, count=1)
    if left.count("SetField. r0.") != right.count("SetField. r0.") + 2 or "rtBody" in q:
        return src
    # A bounce reads and writes both velocities through the same alias.
    # Compare x first without changing unordered floating point behavior.
    test = re.compile(r"!\((\((\w+) < 0\.0 \? -\2 : \2\)) < (\((\w+) < 0\.0 \? -\4 : \4\))\) && \w+ != 0\.0")
    cmp = test.search(q)
    if not cmp:
        return src
    for delta, axis in ((cmp[2], "Y"), (cmp[4], "X")):
        if not re.search(r"\b" + delta + r" = \w+ - this\.chainHitPos" + axis + r";", q[: cmp.start()]):
            return src
    q = q[: cmp.start()] + cmp[0].replace(cmp[1] + " < " + cmp[3], cmp[3] + " > " + cmp[1]) + q[cmp.end() :]
    for axis, fn in (("x", "cos"), ("y", "sin")):
        field = "chainD" + axis
        pat = re.compile(
            r"(?m)^( +)var (\w+): Float;\n\1\2 = this\." + field + r";\n"
            r"\1var (\w+): Float;\n\1\3 = Math\." + fn + r"\(\w+\);\n"
            r"\1var (\w+): Float;\n\1\4 = this\.chainD[xy];\n\1this\."
            + field
            + r" = \2 \+ \3 \* \(\4 < 0\.0 \? -\4 : \4\) \* this\.bouncePct;"
        )
        m = pat.search(q)
        if not m or m.start() < cmp.start():
            return src
        intro = m[1] + "var rtBody = this;\n" if axis == "x" else ""
        q = q[: m.start()] + intro + m[0].replace("this." + field, "rtBody." + field) + q[m.end() :]
    return q


RULES = {
    **site_patterns.RULES,
    "input-axis": _input_axis,
    "affect": _affect,
    "velocity": _velocity,
    "depth": _depth,
    "arrays": _arrays,
    "frames": _frames,
    "stores": _stores,
    "parameter": _parameter,
    "switches": _switches,
    "margin": _margin,
    "icons": _icons,
    "enum-slot": _enum_slot,
    "parallax": _parallax,
    "loot": _loot,
}
