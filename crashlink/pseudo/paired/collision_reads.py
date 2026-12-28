"""Recover source operands in methods containing collision probes."""

import re

from .skills import _QUOTED


_ID = r"[A-Za-z_]\w*"
_TRIVIA = re.compile(_QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/")
_EDGE = re.compile(
    rf"^(?P<i> +)var (?P<heading>{_ID}): Int = "
    rf"(?P<expr>\((?P<target>{_ID}) == null \? this\.dir : "
    r"\(\(this\.cx \+ this\.xr\) \* 24\.0 > \((?P=target)\.cx \+ (?P=target)\.xr\) \* 24\.0 \? -1 : 1\)\));\n"
    rf"(?P=i)var (?P<edge>{_ID}): Int;\n(?P=i)if \(-(?P=heading) == -1\) \{{\n"
    rf"(?P=i)    (?P=edge) = (?P<platform>{_ID})\.left;\n(?P=i)\}} else \{{\n"
    r"(?P=i)    (?P=edge) = (?P=platform)\.left \+ (?P=platform)\.wid - 1;\n(?P=i)\}\n"
    rf"(?P=i)(?:(?P<compare>{_ID} = {_ID} != )(?P=edge);|(?P<call>{_ID}\.goto\()(?P=edge), this\.cy\);)$",
    re.M,
)
_EDGE_OPS = (
    r"Neg\. (?P<neg>r\d+)\. r\d+\nInt\. (?P<minus>r\d+)\. (?:-1|4294967295)\n"
    r"JNotEq\. (?P=neg)\. (?P=minus)\. {split}\nNullCheck\. (?P<platform>r\d+)\n"
    r"Field\. (?P<edge>r(?P<edge_num>\d+))\. (?P=platform)\. (?P<left>\d+)\n{copy}"
    r"JAlways\. {end}\nNullCheck\. (?P=platform)\nField\. (?P=edge)\. (?P=platform)\. (?P=left)\n"
    r"Field\. (?P<width>r\d+)\. (?P=platform)\. \d+\nAdd\. (?P=edge)\. (?P=edge)\. (?P=width)\n"
    r"Int\. (?P<one>r\d+)\. 1\nSub\. (?P=edge)\. (?P=edge)\. (?P=one)\n"
)
_INLINE_EDGE = _EDGE_OPS.format(split=3, copy="", end=6)
_COMPARE = _INLINE_EDGE + r"JNotEq\. r\d+\. (?P=edge)\. 2\nBool\. r\d+\. False"
_COMPARE_SPLIT = (
    _EDGE_OPS.format(split=4, copy=r"Mov\. (?P<dst>r\d+)\. (?P=edge)\n", end=7)
    + r"Mov\. (?P=dst)\. (?P=edge)\nJNotEq\. r\d+\. (?P=dst)\. 2\nBool\. r\d+\. False"
)
_GOTO = r"GetThis\. r(?P<cy>\d+)\. \d+\nCallMethod\. r\d+\. \d+\. \[(?P=receiver), (?P=edge_num), (?P=cy)\]"
_CALL_EARLY = (
    r"GetThis\. r\d+\. \d+\nNullCheck\. r(?P<receiver>\d+)\nJNotNull\. r\d+\. 2\n(?:[^\n]+\n){1,24}"
    + _INLINE_EDGE
    + _GOTO
)
_CALL_LATE = _INLINE_EDGE + r"NullCheck\. r(?P<receiver>\d+)\n" + _GOTO

_CHANNEL = re.compile(
    rf"^(?P<i> +)var (?P<a>{_ID}): Float;\n"
    r"(?P=i)(?P=a) = (?P<from>\d+)(?P<bits>(?: >>> \d+)?(?: & 255)?);\n"
    rf"(?P=i)var (?P<v>{_ID}): Float;\n"
    r"(?P=i)(?P=v) = (?P=a) \+ \(\((?P<to>\d+)(?P=bits)\) - (?P=a)\) \* 1\.0;\n"
    rf"(?P=i)(?P<receiver>{_ID})\.(?P<channel>[rgb])"
    r" = Std\.int\(\((?P=v) > 0\.0 \? (?P=v) \+ 0\.5 : "
    r"\((?P=v) < 0\.0 \? (?P=v) - 0\.5 : 0\.0\)\)\) / 255\.0;$",
    re.M,
)
_CHANNEL_BITS = (" >>> 16", " >>> 8 & 255", " & 255")


def _channel_read(color, shift, masked):
    ops = rf"Int\. r\d+\. {color}\n"
    if shift:
        ops += rf"Int\. r\d+\. {shift}\nUShr\. r\d+\. r\d+\. r\d+\n"
    if masked:
        ops += r"Int\. r\d+\. 255\nAnd\. r\d+\. r\d+\. r\d+\n"
    return ops + r"ToUFloat\. r\d+\. r\d+\n"


def _color_channels(src, orig, rebuilt):
    channels = list(_CHANNEL.finditer(src))
    if len(channels) != 3 or re.search(r"\bcolorWeight\b", src):
        return src
    first = channels[0]
    if [m["channel"] for m in channels] != list("rgb") or tuple(m["bits"] for m in channels) != _CHANNEL_BITS:
        return src
    if any(m[k] != first[k] for m in channels for k in ("i", "receiver", "from", "to")):
        return src
    if any(src[a.end() : b.start()] != "\n" for a, b in zip(channels, channels[1:])):
        return src
    if any(m.start() < channels[-1].end() and m.end() > first.start() for m in _TRIVIA.finditer(src)):
        return src
    a, b = int(first["from"]), int(first["to"])
    if not (a <= 0xFFFFFF and b <= 0xFFFFFF):
        return src
    for shift in (16, 8, 0):
        original = (
            (r"Float\. r\d+\. 1\.0\n" if shift == 16 else "")
            + _channel_read(a, shift, shift != 16)
            + _channel_read(b, shift, shift != 16)
            + r"Sub\. r\d+\. r\d+\. r\d+\nMul\. r\d+\. r\d+\. r\d+\nAdd\. "
        )
        folded = (
            rf"Float\. r\d+\. {(a >> shift) & 255}\.0\nFloat\. r\d+\. {(b >> shift) & 255}\.0\n"
            r"Sub\. r\d+\. r\d+\. r\d+\nAdd\. "
        )
        if not re.search(original, orig) or not re.search(folded, rebuilt):
            return src
    # Locals prevent Haxe from folding the integral channel extraction and
    # weight. UInt restores the original unsigned conversion before blending.
    for m in reversed(channels):
        i, bits = m["i"], m["bits"]
        factor = f"{i}var colorWeight: Float = 1.0;\n" if m is first else ""
        left = f"{{ var rgb1: UInt = {a}; rgb1{bits}; }}"
        right = f"{{ var rgb2: UInt = {b}; rgb2{bits}; }}"
        lines = (
            f"{factor}{i}var {m['a']}: Float = ({left} : UInt);\n"
            f"{i}var {m['v']}: Float = {m['a']} + (({right} : UInt) - {m['a']}) * colorWeight;\n"
        )
        src = src[: m.start()] + lines + src[m.start() + m[0].rfind("\n") + 1 :]
    return src


def _platform_edges(src, orig, rebuilt):
    sites = list(_EDGE.finditer(src))
    for group, old, new in (("compare", _COMPARE, _COMPARE_SPLIT), ("call", _CALL_EARLY, _CALL_LATE)):
        candidates = [m for m in sites if m[group]]
        if len(candidates) != 1 or not re.search(old, orig) or not re.search(new, rebuilt):
            continue
        site = candidates[0]
        outside = src[: site.start()] + src[site.end() :]
        if any(re.search(rf"\b{site[k]}\b", outside) for k in ("heading", "edge")):
            continue
        if any(m.start() < site.end() and m.end() > site.start() for m in _TRIVIA.finditer(src)):
            continue
        # Inlining the edge into the comparison removes the result local.
        # Inlining it into goto restores the receiver check before
        # evaluating the heading, without moving the target read itself.
        p = site["platform"]
        arg = f"(-{site['expr']} == -1 ? {p}.left : {p}.left + {p}.wid - 1)"
        output = f"{site['compare']}{arg};" if site["compare"] else f"{site['call']}{arg}, this.cy);"
        yield site.start(), site.end(), site["i"] + output


def recover(src, orig, rebuilt, pseudo):
    """Recover source operands after ``shared.recover`` normalizes headings."""
    edge = ".left + " in src and " == -1)" in src
    color = " >>> 16;" in src and " * 1.0;" in src
    if not (edge or color) or not orig or not rebuilt or orig == rebuilt:
        return src
    orig, rebuilt = "\n".join(orig), "\n".join(rebuilt)
    if edge:
        for start, end, text in sorted(_platform_edges(src, orig, rebuilt), reverse=True):
            src = src[:start] + text + src[end:]
    return _color_channels(src, orig, rebuilt) if color else src
