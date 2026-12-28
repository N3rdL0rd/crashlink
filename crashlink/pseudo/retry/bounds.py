"""Propose range bounds matching the original evaluation order."""

from collections import Counter
import re


_TEMP = re.compile(
    r"^( *)var (\w+): Int = ([A-Za-z_]\w*(?:\.\w+)+);\n"
    r"\1for \((\w+) in 0\.\.\.\2\) \{",
    re.MULTILINE,
)
_HOIST = re.compile(
    r"^( *)var (\w+): Int = 0;\n"
    r"\1while \(\2 < ([A-Za-z_]\w*(?:\.\w+)+)\) \{\n"
    r"\1    var (\w+): Int = \2;\n\1    \2\+\+;",
    re.MULTILINE,
)
_CAPTURE = re.compile(
    r"^Int\. (r\d+)\. 0\nMov\. (r\d+)\. r\d+\nLabel\nJSGte\. \1\. \2\. \d+$",
    re.MULTILINE,
)
_GLOBAL = (
    r"GetGlobal\. (r\d+)\. global\[([\w.$]+)\]\n"
    r"Field\. (r\d+)\. \1\. (\d+)\n"
)
_AFTER = re.compile(r"^Label\n" + _GLOBAL + r"JSGte\. r\d+\. \3\. \d+$", re.MULTILINE)
_BEFORE = re.compile(r"^" + _GLOBAL + r"Label\nJSGte\. r\d+\. \3\. \d+$", re.MULTILINE)


def _keys(pattern, trace):
    return Counter((m[2].replace("$", ""), m[4]) for m in pattern.finditer(trace))


def transform(body: str, orig: list[str], rebuilt: list[str]) -> str:
    """Move one-use bounds to a range. Hoist static loads only with paired evidence."""
    if not (_TEMP.search(body) or _HOIST.search(body)):
        return body
    a, b = "\n".join(orig), "\n".join(rebuilt)
    words = Counter(re.findall(r"\w+", body))
    move = len(_CAPTURE.findall(b)) - len(_CAPTURE.findall(a))
    candidates = [m for m in _TEMP.finditer(body) if words[m[2]] == 2]
    if move >= len(candidates):
        for m in reversed(candidates):
            # Range bounds are evaluated once, before the body runs.
            body = body[: m.start()] + f"{m[1]}for ({m[4]} in 0...{m[3]}) {{" + body[m.end() :]

    needed = _keys(_BEFORE, a) - _keys(_BEFORE, b)
    moved = _keys(_AFTER, b) - _keys(_AFTER, a)
    owners = Counter()
    for (owner, _), count in (needed & moved).items():
        owners[owner] += count
    for m in reversed(list(_HOIST.finditer(body))):
        owner = m[3].rsplit(".", 1)[0]
        if words[m[2]] != 4 or not owners[owner]:
            continue
        owners[owner] -= 1
        body = body[: m.start()] + f"{m[1]}for ({m[4]} in 0...{m[3]}) {{" + body[m.end() :]
    return body
