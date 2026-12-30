"""Move a displaced global default back in front of boxed scalar defaults."""

import re

from .call_sites import _ID, _PATH

_HEAD = re.compile(
    rf"^(public function {_ID}\()({_ID}): ({_PATH})(, [^\n]+ \{{)\n"
    rf"    if \(\2 == null\) \{{\n        \2 = (\3\.{_ID});\n    }}"
)


def _global(lines, name):
    if len(lines) != 3 or lines[0] != "JNotNull. r1. 2":
        return False
    row = lines[1].split(". ")
    return (
        len(row) == 3
        and row[0] == "GetGlobal"
        and row[2] == f"global[{name}]"
        and lines[2] == f"Mov. r1. {row[1]}"
    )


def _scalars(lines, start):
    """Read the sequence of unbox-or-default diamonds independently of temporary numbers."""
    out = []
    for i in range(start, len(lines) - 3, 4):
        check, literal, jump, unwrap = (line_text.split(". ") for line_text in lines[i : i + 4])
        if (
            len(check) != 3
            or check[0] != "JNotNull"
            or check[2] != "2"
            or check[1] in ("r0", "r1")
            or len(literal) != 3
            or literal[0] not in ("Bool", "Int", "Float")
            or jump != ["JAlways", "1"]
            or unwrap != ["Unref", literal[1], check[1]]
        ):
            break
        out.append((check[1], literal[0], literal[2]))
    return out


def recover(src, orig, rebuilt):
    head = _HEAD.match(src)
    if not head or not _global(orig[:3], head[3]):
        return src
    scalars = _scalars(orig, 3)
    if not scalars or scalars != _scalars(rebuilt, 0):
        return src
    i = 4 * len(scalars)
    if not _global(rebuilt[i : i + 3], head[3]):
        return src
    return f"{head[1]}{head[2]}: {head[3]} = {head[5]}{head[4]}" + src[head.end() :]
