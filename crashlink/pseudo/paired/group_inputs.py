"""Restore receiver snapshots lost when rendering grouped graphics writes."""

import re
from collections.abc import Sequence

from . import shared
from .skills import _QUOTED


_ID = r"[A-Za-z_]\w*"
_TRIVIA = re.compile(_QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/")
_WRITE = re.compile(
    rf"^(?P<pad> +)var (?P<sprite>{_ID}): (?:libs\.heaps\.slib\.)?HSprite"
    rf"(?: = this\.(?P<inline>{_ID});|;\n(?P=pad)(?P=sprite) = this\.(?P<split>{_ID});)\n"
    r"(?P=pad)(?P=sprite)\.posChanged = true;\n"
    rf"(?P=pad)var (?P<old>{_ID}): Float;\n"
    r"(?P=pad)(?P=old) = (?P=sprite)\.(?P<field>rotation|x|y|scaleX|scaleY);\n"
    rf"(?P=pad)var (?P<rhs>{_ID}): Float;\n"
    rf"(?P=pad)(?P=rhs) = this\.(?P<source>{_ID})\.(?P=field) \+ (?P<amount>-?\d+\.\d+);\n"
    r"(?P=pad)(?P=sprite)\.(?P=field) = (?P=old) \+ (?P=rhs);$",
    re.M,
)
_PREFIX = (
    r"^GetThis\. (?P<sprite>r\d+)\. (?P<slot>\d+)\nNullCheck\. (?P=sprite)\n"
    r"Bool\. (?P<true>r\d+)\. True\nSetField\. (?P=sprite)\. (?P<dirty>\d+)\. (?P=true)\n"
)
_ARITHMETIC = (
    r"Field\. (?P<old>r\d+)\. (?P=sprite)\. (?P<field>\d+)\n"
    r"GetThis\. (?P<current>r\d+)\. (?P=slot)\nNullCheck\. (?P=current)\n"
    r"Field\. (?P<rhs>r\d+)\. (?P=current)\. (?P=field)\n"
    r"Float\. (?P<amount>r\d+)\. (?P<value>-?\d+\.\d+)\n"
    r"Add\. (?P<next>r\d+)\. (?P=rhs)\. (?P=amount)\n"
    r"Add\. (?P<result>r\d+)\. (?P=old)\. (?P=next)\n"
)
_CAPTURE = re.compile(
    _PREFIX
    + r"Mov\. (?P<alias>r\d+)\. (?P=sprite)\n"
    + _ARITHMETIC
    + r"SetField\. (?P=alias)\. (?P=field)\. (?P=result)$",
    re.M,
)
_DIRECT = re.compile(
    _PREFIX + _ARITHMETIC + r"SetField\. (?P=sprite)\. (?P=field)\. (?P=result)$",
    re.M,
)


def _fresh(used, stem):
    name = stem
    index = 2
    while name in used:
        name = f"{stem}{index}"
        index += 1
    used.add(name)
    return name


def _key(match):
    return match.group("slot", "dirty", "field", "value")


def _restore_sprite(src, masked, original, rebuilt):
    # A copied receiver and a fresh read of the same sprite are distinct. The
    # final field belongs to the inherited scene object rather than the sprite.
    captured = list(_CAPTURE.finditer(original))
    direct = list(_DIRECT.finditer(rebuilt))
    sites = list(_WRITE.finditer(masked))
    if len(captured) != 1 or len(direct) != 1 or len(sites) != 1 or _key(captured[0]) != _key(direct[0]):
        return src
    site = sites[0]
    p, sprite, old, rhs = site.group("pad", "sprite", "old", "rhs")
    field, source, amount = site.group("field", "source", "amount")
    if source != (site["inline"] or site["split"]) or amount != captured[0]["value"]:
        return src
    if any(re.search(rf"\b{re.escape(name)}\b", masked[site.end() :]) for name in (sprite, old, rhs)):
        return src
    alias = _fresh(set(re.findall(_ID, masked)), "spriteReceiver")
    pos = src.index("\n" + p + f"var {old}: Float;", site.start(), site.end()) + 1
    return (
        src[:pos]
        + (
            f"{p}var {alias}: h2d.Object<Dynamic> = {sprite};\n"
            f"{p}var {old}: Float = {sprite}.{field};\n"
            f"{p}{sprite} = this.{source};\n"
            f"{p}var {rhs}: Float = {sprite}.{field} + {amount};\n"
            f"{p}{alias}.{field} = {old} + {rhs};"
        )
        + src[site.end() :]
    )


def _wrap(name):
    return (
        rf"(?P=pad)while \(\b(?P={name}) < -3\.141592653589793\) \{{\n"
        rf"(?P=pad)    (?P={name}) \+= 6\.283185307179586;\n(?P=pad)\}}\n"
        rf"(?P=pad)while \(\b(?P={name}) > 3\.141592653589793\) \{{\n"
        rf"(?P=pad)    (?P={name}) -= 6\.283185307179586;\n(?P=pad)\}}\n"
    )


_ROTARY = re.compile(
    rf"^(?P<pad> +)var (?P<old>{_ID}): Float = this\.(?P<rate>{_ID});\n"
    rf"(?P=pad)var (?P<angle>{_ID}): Float = this\.(?P<sprite>{_ID})\.rotation;\n"
    rf"(?P=pad)var (?P<zero>{_ID}): Float = 0\.0;\n"
    + _wrap("zero")
    + rf"(?P=pad)var (?P<current>{_ID}): Float = (?P=angle);\n"
    + _wrap("current")
    + rf"(?P=pad)var (?P<delta>{_ID}): Float = (?P=zero) - (?P=current);\n"
    + _wrap("delta")
    + r"(?P=pad)this\.(?P=rate) = (?P=old) \+ (?P=delta) \* (?P<scale>\d+\.\d+) \* super\.get_tmod\(\);$",
    re.M,
)
_ROTARY_START = r"Label\nFloat\. r\d+\. -3\.141592653589793\n"
_SPRITE_READ = (
    r"GetThis\. (?P<sprite>r\d+)\. (?P<sprite_slot>\d+)\n"
    r"NullCheck\. (?P=sprite)\nField\. r\d+\. (?P=sprite)\. (?P<rotation_slot>\d+)\n"
)
_ROTARY_END = (
    r"(?:[^\n]+\n){0,64}?Float\. r\d+\. (?P<scale>\d+\.\d+)\nMul\. r\d+\. r\d+\. r\d+\n"
    r"Call1\. r\d+\. [\w.]+\.get_tmod\. r0\nMul\. r\d+\. r\d+\. r\d+\n"
    r"Add\. (?P<result>r\d+)\. (?P=old)\. r\d+\n"
)
_ROTARY_INHERITED = re.compile(
    r"^Mov\. (?P<owner>r\d+)\. r0\nNullCheck\. r0\nField\. (?P<old>r\d+)\. r0\. (?P<slot>\d+)\n"
    r"Float\. (?P<zero>r\d+)\. 0\.0\n"
    + _SPRITE_READ
    + r"Mov\. r\d+\. (?P=zero)\n"
    + _ROTARY_START
    + _ROTARY_END
    + r"SetField\. (?P=owner)\. (?P=slot)\. (?P=result)$",
    re.M,
)
_ROTARY_DIRECT = re.compile(
    r"^GetThis\. (?P<old>r\d+)\. (?P<slot>\d+)\n"
    + _SPRITE_READ
    + r"Float\. r\d+\. 0\.0\n"
    + _ROTARY_START
    + _ROTARY_END
    + r"SetThis\. (?P=slot)\. (?P=result)$",
    re.M,
)


def _compact_ground_prefix(src, original, rebuilt, site):
    # A discarded register can be reused inside the probe after its earlier
    # value dies. Keep its preceding declaration and eliminate only the
    # temporary writes from the probe itself.
    if not (shared._GROUND_TRUE.search(original) and shared._GROUND_SPLIT.search(rebuilt)):
        return src[:site]
    candidates = []
    for match in shared._LEVEL.finditer(src, endpos=site):
        parsed = shared._ground_block(match[0], match[2])
        if parsed is None:
            continue
        names, body = parsed
        if not names.intersection(re.findall(r"(?<!\.)\b\w+\b", src[match.end() :])):
            candidates.append((match, body))
    if len(candidates) != 1:
        return src[:site]
    match, body = candidates[0]
    return (
        src[: match.start()]
        + "\n".join(match[1] + line for line in body.splitlines())
        + src[match.end() : site]
    )


def _restore_rotary(src, masked, original, rebuilt):
    left = list(_ROTARY_INHERITED.finditer(original))
    right = list(_ROTARY_DIRECT.finditer(rebuilt))
    sites = list(_ROTARY.finditer(masked))
    if len(left) != 1 or len(right) != 1 or len(sites) != 1:
        return src
    keys = ("slot", "sprite_slot", "rotation_slot", "scale")
    site = sites[0]
    if left[0].group(*keys) != right[0].group(*keys) or left[0]["scale"] != site["scale"]:
        return src
    pad, rate, zero, current = site.group("pad", "rate", "zero", "current")
    used = set(re.findall(_ID, masked))
    owner, initial = _fresh(used, "rotationOwner"), _fresh(used, "initialAngle")
    first, second, third, *body = src[site.start() : site.end()].splitlines()
    body = [
        line.replace(f"{pad}var {current}:", f"{pad}{initial} = {zero};\n{pad}var {current}:").replace(
            f" = {zero} - {current};", f" = {initial} - {current};"
        )
        for line in body
    ]
    body[-1] = body[-1].replace(f"this.{rate} =", f"{owner}.{rate} =", 1)
    replacement = "\n".join(
        [
            f"{pad}var {owner} = this;",
            first.replace(f"this.{rate}", f"{owner}.{rate}", 1),
            f"{pad}var {initial}: Float = 0.0;",
            second,
            third.replace("0.0", initial),
            *body,
        ]
    )
    prefix = _compact_ground_prefix(src, original, rebuilt, site.start())
    return prefix + replacement + src[site.end() :]


_COOLDOWN_HEAD = re.compile(
    rf"^(?P<pad> +)var (?P<value>{_ID}): Float = (?P<cast>cast\([\w.]+, Float\));\n"
    rf"(?P=pad)if \((?P=value) >= (?P<bound>{_ID}) && (?P<tail>[^\n]+) \{{$",
    re.M,
)
_COOLDOWN_TEST = re.compile(
    rf"if \((?P<get>{_ID}) == null \|\| !\((?P<value>{_ID}) < (?P=get)\.frames\) \|\| !false\) \{{"
)
_COOLDOWN_OPS = (
    r"^NullCheck\. (?P<get>r\d+)\nField\. (?P<frames>r\d+)\. (?P=get)\. \d+\n"
    r"JNotLt\. (?P<value>r\d+)\. (?P=frames)\. 2\nBool\. (?P<test>r\d+)\. "
)
_COOLDOWN_ORIG = re.compile(_COOLDOWN_OPS + r"False\nJTrue\. (?P=test)\. \d+$", re.M)
_COOLDOWN_BUILT = re.compile(_COOLDOWN_OPS + r"True\nJFalse\. (?P=test)\. \d+$", re.M)


def _restore_cooldown(src, original, rebuilt):
    left = list(_COOLDOWN_ORIG.finditer(original))
    if len(left) != 1 or len(list(_COOLDOWN_BUILT.finditer(rebuilt))) != 1:
        return src
    if not re.search(
        rf"Ref\. (r\d+)\. {left[0]['value']}\n[^\n]+\nRef\. r\d+\. r\d+\n"
        r"CallN\. r\d+\. [\w.]+\.getGroundYr\. ",
        original[left[0].end() :],
    ):
        return src
    text = _compact_ground_prefix(src, original, rebuilt, len(src))
    anchors = list(_COOLDOWN_HEAD.finditer(text))
    tests = list(_COOLDOWN_TEST.finditer(text))
    if len(anchors) != 1 or len(tests) != 1:
        return src
    head, test = anchors[0], tests[0]
    pad, value, expr, bound, tail = head.group("pad", "value", "cast", "bound", "tail")
    if value != test["value"] or head.end() >= test.start():
        return src
    reassigned = re.search(rf"^( +){value} = Math\.ffloor\(", text[head.end() : test.start()], re.M)
    if reassigned is None:
        return src
    at = head.end() + reassigned.start()
    value_at = head.end() + reassigned.end()
    initializer = text[value_at : test.start()].split("\n", 1)[0]
    scope = re.search(rf"^{re.escape(reassigned[1])}\}}", text[test.end() :], re.M)
    if scope is None or re.search(
        rf"\b{value}\b", text[head.end() : at] + initializer + text[test.end() + scope.end() :]
    ):
        return src
    frame = test["get"]
    return (
        text[: head.start()]
        + f"{pad}if ({expr} >= {bound} && {tail} {{"
        + text[head.end() : at]
        + f"{reassigned[1]}var {value}: Float = Math.ffloor("
        + text[value_at : test.start()]
        + f"if (!({frame} != null && {value} < {frame}.frames && false)) {{"
        + text[test.end() :]
    )


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str) -> str:
    sprite = ".posChanged = true;" in src
    rotary = "3.141592653589793" in src and "super.get_tmod()" in src
    cooldown = ".frames) || !false" in src and ".getGroundYr(" in src
    if not sprite and not rotary and not cooldown:
        return src
    masked = _TRIVIA.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), src)
    a, b = "\n".join(orig), "\n".join(rebuilt)
    if sprite:
        changed = _restore_sprite(src, masked, a, b)
        if changed != src:
            return changed
    if rotary:
        changed = _restore_rotary(src, masked, a, b)
        if changed != src:
            return changed
    if cooldown and masked.count(".frames) || !false") == src.count(".frames) || !false"):
        return _restore_cooldown(src, a, b)
    return src
