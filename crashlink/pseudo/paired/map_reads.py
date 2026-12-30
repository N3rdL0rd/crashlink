"""Preserve a map iteration's next()/push() order and optional Boolean result."""

import re

from .call_sites import _ID, _mask

_PUSH = re.compile(rf"^( +)({_ID})\.push\(({_ID})\.next\(\)\);$", re.MULTILINE)
_MAP = re.compile(
    rf"^( +)var ({_ID}): haxe\.Constraints\.IMap<Dynamic, Dynamic> = (this\.{_ID});$", re.MULTILINE
)
_GET = re.compile(
    rf"^( +)var ({_ID}): Dynamic;\n\1\2 = ({_ID})\.get\(({_ID})\);\n\1var ({_ID}): Int;\n\1\5 = \(cast\(\2, Bool\) \? 1 : 0\);$",
    re.MULTILINE,
)


def _ordered(lines, first):
    hits = 0
    for i, line in enumerate(lines):
        if ". hl.types.ArrayObj.push. " not in line or i < 2:
            continue
        a, b, call = (x.split(". ") for x in lines[i - 2 : i + 1])
        method, check = (a, b) if first else (b, a)
        if (
            len(call) == 5
            and call[0] == "Call2"
            and check == ["NullCheck", call[3]]
            and len(method) == 4
            and method[:2] == ["CallMethod", call[4]]
            and re.fullmatch(r"\[\d+\]", method[3])
        ):
            hits += 1
    return hits


def _flags(lines, boxed):
    hits = []
    for i, line in enumerate(lines):
        if not line.startswith("CallMethod. ") or i + 3 + boxed >= len(lines):
            continue
        method = line.split(". ")
        if len(method) != 4 or not re.fullmatch(r"\[\d+, \d+\]", method[3]):
            continue
        src = method[1]
        if boxed:
            unpack = lines[i + 1].split(". ")
            if len(unpack) != 3 or unpack[0] != "UnsafeCast" or unpack[2] != src:
                continue
            src = unpack[1]
        cast, test, yes = (x.split(". ") for x in lines[i + 1 + boxed : i + 4 + boxed])
        if (
            len(cast) == 3
            and cast[0] == "SafeCast"
            and cast[2] == src
            and test == ["JFalse", cast[1], "2"]
            and yes[0] == "Int"
            and yes[-1] == "1"
        ):
            hits.append(method[2])
    return hits


def recover(src, orig, rebuilt):
    if "IMap<Dynamic, Dynamic>" not in src or ".next());" not in src or "rtNext" in src:
        return src
    text = _mask(src)
    pushes = list(_PUSH.finditer(text))
    if not pushes or len({m[3] for m in pushes}) != len(pushes):
        return src
    if _ordered(orig, True) != len(pushes) or _ordered(rebuilt, False) != len(pushes):
        return src
    reads = list(_GET.finditer(text))
    if len(reads) != 1:
        return src
    m = reads[0]
    decls = [d for d in _MAP.finditer(text) if d[2] == m[3]]
    if len(decls) != 1:
        return src
    d = decls[0]
    # Only a string iterator whose result goes through a single boolean read.
    if (
        d.start() >= m.start()
        or len(re.findall(r"\b" + m[2] + r"\b", text)) != 3
        or len(re.findall(r"\b" + m[3] + r"\b", text)) != 4
    ):
        return src
    if f"function next(): String; }} = {m[3]}.keys();" not in text[d.end() : m.start()]:
        return src
    slots = _flags(orig, True)
    if len(slots) != 1 or slots != _flags(rebuilt, False):
        return src
    edits = [
        (d, d[0].replace("<Dynamic, Dynamic> = ", "<String, Bool> = cast ")),
        (m, m[0].replace(": Dynamic;", ": Null<Bool>;").replace(f"cast({m[2]}, Bool)", m[2])),
    ]
    for p in pushes:
        edits.append((p, f"{p[1]}var rtNext{p[3]} = {p[3]}.next();\n{p[1]}{p[2]}.push(rtNext{p[3]});"))
    if any(src[match.start() : match.end()] != match[0] for match, _ in edits):
        return src
    for match, replacement in sorted(edits, key=lambda x: x[0].start(), reverse=True):
        src = src[: match.start()] + replacement + src[match.end() :]
    return src
