"""Fold inlined sprite library bodies back into the calls the source made.

`HSprite` builds its draw tile in an inline method, `SpriteLib` tests a group and
a frame number in an inline method, and `AnimManager` guards its setters. Haxe
expands each body at the call site. Written out again, a body reads the sprite,
the pivot and the tile in an order the call does not have.

The target project must declare `HSprite.syncTile`, `SpritePivot.setCenterRatio`,
`SpritePivot.isUsingCoord`, `SpritePivot.isUsingFactor` and `SpriteLib.exists` as
inline. Every
rewrite is a proposal: rebuild and compare it.
"""

import re

from .skills import _QUOTED

_ID = r"[A-Za-z_]\w*"
_PATH = rf"{_ID}(?:\.{_ID})*"
_TILE = re.compile(
    rf"(?P<i> *)if \(!(?P<s>{_PATH})\.destroyed && (?P=s)\.lib != null && "
    rf"(?P=s)\.groupName != null && (?P=s)\.frameData != null\) \{{"
)
_RATIO = re.compile(rf"(?P<i> *)(?:var )?(?P<p>{_ID})(?:: SpritePivot)? = (?P<from>{_PATH}\.pivot);")
_TEST = re.compile(rf"!(?P<p>{_PATH})\.isUndefined && (?P<not>!)?(?P=p)\.usingFactor\b")
_GROUP = rf"(?P<l>{_PATH})\.groups"
# A field read as the name would be bound to a temporary by the call.
_NAME = rf'(?<![\w.])(?P<g>{_ID}|"\w*")'
_LENGTH = r"\((?P=l)\.groups\.get\((?P=g)\) : LibGroup\)\.frames\.length"
_HAS = re.compile(
    rf"{_NAME} != null && (?P<f>\w+) >= 0 && {_GROUP}\.exists\((?P=g)\) && "
    rf"(?:(?P=f) < {_LENGTH}|{_LENGTH} > (?P=f))"
)
_LACKS = re.compile(
    rf"{_NAME} == null \|\| (?P<f>\w+) < 0 \|\| !{_GROUP}\.exists\((?P=g)\) \|\| "
    rf"(?:(?P=f) >= {_LENGTH}|{_LENGTH} <= (?P=f))"
)
# A literal name and frame 0 leave no null test behind.
_HAS_FIRST = re.compile(rf"(?<![\w.])(?P<f>0) >= 0 && {_GROUP}\.exists\({_NAME}\) && {_LENGTH} > 0")


def _mask(line):
    return _QUOTED.sub(lambda m: '"' + "_" * (len(m[0]) - 2) + '"', line)


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def _word(name):
    return re.compile(rf"(?<![\w.]){re.escape(name)}\b")


def _close(lines, start):
    """The line closing the block that `lines[start]` opens."""
    depth = _indent(lines[start])
    for at in range(start + 1, len(lines)):
        row = lines[at]
        if row.strip() and _indent(row) <= depth and not row.strip().startswith("} else"):
            return at if row.strip() == "}" else None
    return None


def _alias(lines, at, sprite):
    """The local `sprite` was copied from, which the decompiler may name inside the expansion."""
    set_ = re.compile(rf" *(?:var {re.escape(sprite)}: HSprite = |{re.escape(sprite)} = )(.*);")
    for row in range(at - 1, -1, -1):
        if m := set_.fullmatch(lines[row]):
            return m[1] if re.fullmatch(_ID, m[1]) else None
    return None


def _tile_body(rows, sprite, point):
    """Whether `rows` only build the draw tile of `sprite`, a pattern, into the offset `point`."""
    s, p = sprite, re.escape(point)
    pivot = rf"(?:{s}\.pivot|{_ID})"
    value = rf"(?:{s}\.rawTile\.(?:width|height)|{s}\.pivot\.\w+|{s}\.frameData|-?{_ID}(?:\.{_ID})?)"
    allowed = re.compile(
        rf"|\}}|\}} else \{{"
        rf"|var {_ID}: (?:Float|Int|FrameData)(?: = {value})?;"
        rf"|{_ID} = {value};"
        rf"|var {_ID}(?:: SpritePivot)? = {s}\.pivot;"
        rf"|{s}\.rawTile\.set(?:Position|Size)\({value}, {value}\);"
        rf"|{p} = new h2d\.col\.IPoint\(\);"
        rf"|if \((?:!?{pivot}\.(?:isUndefined|usingFactor|isUsingCoord\(\)|isUsingFactor\(\))(?: && )?)+\) \{{"
        rf"|(?:{_ID}|{p}\.[xy]) = (?:-?Std\.int\([\w.* +]+\)|-{_ID});"
        rf"|{p}\.[xy] = {_ID};"
    )
    return all(allowed.fullmatch(row.strip()) for row in rows)


def _stores(lines, at, sprite, point):
    """The line after the offset is stored in the tile, however the decompiler spelled the stores."""
    tiles, offsets = {f"{sprite}.rawTile"}, {}
    for axis in "xy":
        offsets[axis] = {f"{point}.{axis}"}
    wanted = list("xy")
    while at < len(lines) and wanted:
        row = lines[at].strip()
        at += 1
        axis = wanted[0]
        if re.fullmatch(rf"var {_ID}: (?:h2d\.Tile|Int);", row):
            continue
        if m := re.fullmatch(rf"(?:var ({_ID}): h2d\.Tile = |({_ID}) = ){re.escape(sprite)}\.rawTile;", row):
            tiles.add(m[1] or m[2])
        elif m := re.fullmatch(rf"({_ID}) = {re.escape(point)}\.([xy]);", row):
            offsets[m[2]].add(m[1])
        elif (
            (m := re.fullmatch(rf"({_PATH})\.d{axis} = ({_PATH});", row))
            and m[1] in tiles
            and m[2] in offsets[axis]
        ):
            wanted.pop(0)
        else:
            return None
    return None if wanted else at


def _dead(lines, at, rows):
    """Whether no temporary assigned in `rows` but declared outside is read from `at` on."""
    text = "\n".join(rows)
    outer = set(re.findall(rf"^ *({_ID}) = ", text, re.M)) - set(re.findall(rf"\bvar ({_ID})\b", text))
    for name in outer:
        word = _word(name)
        for row in lines[at:]:
            if word.search(_mask(row)):
                written = re.fullmatch(rf" *(?:var {name}: [^=;]+|{name} = )(.*);", row)
                if not written or word.search(_mask(written[1])):
                    return False
                break
    return True


def _tiles(lines):
    """Replace each written-out draw tile with `sprite.syncTile()`."""
    at = 0
    while at < len(lines):
        head = _TILE.fullmatch(lines[at])
        at += 1
        if not head:
            continue
        start, sprite, indent = at - 1, head["s"], head["i"]
        end = _close(lines, start)
        if end is None:
            continue
        alias = _alias(lines, start, sprite)
        names = re.escape(sprite) + (rf"|{alias}" if alias else "")
        stored = None
        for row in lines[end + 1 : end + 4]:
            if m := re.fullmatch(
                rf"{indent}{_PATH}\.d[xy] = ({_ID})\.[xy];|{indent}{_ID} = ({_ID})\.[xy];", row
            ):
                stored = m[1] or m[2]
                break
        if stored is None:
            continue
        body = lines[start + 1 : end]
        if f"{indent}}} else {{" not in body or not _tile_body(body, f"(?:{names})", stored):
            continue
        after = _stores(lines, end + 1, sprite, stored)
        if after is None or not _dead(lines, after, lines[start + 1 : after]):
            continue
        lines[start:after] = [f"{indent}{sprite}.syncTile();"]
        at = start + 1
        declared = f"{indent}var {stored}: h2d.col.IPoint;"
        for row in range(start - 1, -1, -1):
            if lines[row] == declared:
                if not any(_word(stored).search(_mask(other)) for other in lines[row + 1 :]):
                    del lines[row]
                    at -= 1
                break
    return lines


def _ratios(lines):
    """Replace the four stores of a pivot ratio with `pivot.setCenterRatio(x, y)`."""
    at = 0
    while at < len(lines):
        head = _RATIO.fullmatch(lines[at])
        at += 1
        if not head:
            continue
        start, indent, name, pivot = at - 1, head["i"], head["p"], head["from"]
        rows = lines[start + 1 : start + 5]
        stores = [
            rf"{indent}{name}\.centerFactorX = (?P<v>.+);",
            rf"{indent}{name}\.centerFactorY = (?P<v>.+);",
            rf"{indent}{name}\.usingFactor = true;",
            rf"{indent}{name}\.isUndefined = false;",
        ]
        found = [re.fullmatch(pattern, row) for pattern, row in zip(stores, rows)]
        ratios = [match for match in found if match]
        if len(rows) != 4 or len(ratios) != 4:
            continue
        x, y = ratios[0]["v"], ratios[1]["v"]
        word = _word(name)
        rest = lines[start + 5 :]
        if any(word.search(_mask(value)) for value in (x, y)) or any(word.search(_mask(row)) for row in rest):
            continue
        lines[start : start + 5] = [f"{indent}{pivot}.setCenterRatio({x}, {y});"]
    return lines


def _exists(match):
    frame = "" if match["f"] == "0" else f", {match['f']}"
    return f"{match['l']}.exists({match['g']}{frame})"


def fold(src):
    if ".frameData != null) {" in src:
        src = "\n".join(_tiles(src.split("\n")))
    if ".centerFactorX = " in src:
        src = "\n".join(_ratios(src.split("\n")))
    if ".isUndefined && " in src:
        src = _TEST.sub(lambda m: f"{m['p']}.isUsing{'Coord' if m['not'] else 'Factor'}()", src)
    if ".groups.exists(" in src:
        src = _HAS.sub(_exists, src)
        src = _LACKS.sub(lambda m: "!" + _exists(m), src)
        src = _HAS_FIRST.sub(_exists, src)
    return src


def recover(src, orig, rebuilt, pseudo):
    """Propose sprite calls while the rebuilt method still differs."""
    if not orig or not rebuilt or orig == rebuilt:
        return src
    return fold(src)
