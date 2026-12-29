"""Recover the conditions and lengths of inlined sight probes."""

import re

_ID = r"[A-Za-z_]\w*"

# A probe lookup or the choice of position test, guarded by a constant argument.
_GUARD = re.compile(
    rf"\bif \(false\) \{{(?=\n *(?:if \({_ID}\._level == null\) \{{\n"
    rf"|(?:var )?{_ID}(?:: LevelMap)? = \({_ID}\._level == null "
    rf"|{_ID} = {_ID}\.isPositionEmptyWithoutOneWay;))"
)
_SELECTOR = re.compile(
    rf"\(false \? (?={_ID}\.isPositionEmptyWithoutOneWay : )"
    rf"|\bif \(false\) \{{(?=\n *{_ID} = {_ID}\.isPositionEmptyWithoutOneWay;)"
)
_FUNCTION = re.compile(r"\bfunction\b|\) -> \{$")
_OPTIONAL_GUARD = re.compile(
    rf"^(?P<i> *)if \((?P<v>{_ID}) != null\) \{{\n(?P<body>(?:(?P=i) [^\n]*\n)+)", re.M
)


def _probe_flags(src):
    """Keep the constant of each inlined probe in a local, so both position tests survive."""
    selectors = list(_SELECTOR.finditer(src))
    if not selectors:
        return src
    edits = {}
    at = 0
    for index, selector in enumerate(selectors):
        flag = f"probeFlag{index}"
        # The map lookups preceding a selector belong to the same expansion.
        end = len(src) if index == len(selectors) - 1 else selector.end()
        for m in _GUARD.finditer(src, at, end):
            edits[m.start()] = (m.end(), f"if ({flag}) {{")
        text = f"if ({flag}) {{" if selector[0].startswith("if") else f"({flag} ? "
        edits[selector.start()] = (selector.end(), text)
        at = selector.end()
    out, last = [], 0
    for start, (end, text) in sorted(edits.items()):
        out += [src[last:start], text]
        last = end
    body = "".join(out) + src[last:]
    body = _OPTIONAL_GUARD.sub(lambda m: m[0].replace("cast(null, Int)", f"cast({m['v']}, Int)"), body)
    for index in range(len(selectors)):
        body = _declare(body, f"probeFlag{index}")
    return body


def _function(lines, i):
    """The line opening the innermost method or closure around line ``i``."""
    depth = len(lines[i]) - len(lines[i].lstrip())
    for k in range(i - 1, 0, -1):
        text = lines[k].lstrip()
        indent = len(lines[k]) - len(text)
        if text and indent < depth and text.endswith("{"):
            if _FUNCTION.search(text):
                return k
            depth = indent
    return 0


def _declare(src, flag):
    """Declare ``flag`` at the top of the method, or of the closure that alone uses it."""
    lines = src.split("\n")
    uses = re.compile(rf"\b{flag}\b")
    homes = {_function(lines, i) for i, line in enumerate(lines) if uses.search(line)}
    # A flag declared outside a closure would be captured by it.
    at = homes.pop() if len(homes) == 1 else 0
    pad = " " * (len(lines[at]) - len(lines[at].lstrip()) + 4)
    lines.insert(at + 1, f"{pad}var {flag}: Bool = false;")
    return "\n".join(lines)


def _inside(x, y, level):
    return rf"{x} >= 0 && {x} < {level}\.wid && {y} >= 0 && {y} < {level}\.hei"


def _bounds(x, y, level):
    """A bounds test that names its operands."""
    return rf"(?P<{x}>{_ID}) >= 0 && (?P={x}) < (?P<{level}>{_ID})\.wid && (?P<{y}>{_ID}) >= 0 && (?P={y}) < (?P={level})\.hei"


# Patterns below run over the source with indentation removed.
_UNUSED_WIDTH = r"(?:(?:var wid\d*: Int;\n)?(?:var )?wid\d*(?:: Int)? = (?P=map)\.wid;\n)?"
_CELL = r"(?P=map)\.collisions\[(?P=x) \+ (?P=y) \* (?P=map)\.wid\]"
_ONE_WAY = (
    rf"if \((?P<flag>{_ID})\) \{{\n"
    rf"(?:if \((?P<owner>{_ID})\._level == null\) \{{\n(?P<level>{_ID}) = null;\n"
    r"\} else \{\n(?P=level) = (?P=owner)\._level\.map;\n\}"
    rf"|(?:var )?(?P<level2>{_ID})(?:: LevelMap)? = \((?P<owner2>{_ID})\._level == null \? null : "
    r"(?P=owner2)\._level\.map\);)\n"
    rf"if \((?P=x) >= 0 && (?P=x) < (?P<probe>{_ID})\.wid && (?P=y) >= 0 && (?P=y) < (?P=probe)\.hei\) \{{\n"
    # The cell is read through the locals of an array access, or in the test itself.
    rf"(?:(?:var )?(?P<cells>{_ID})(?:: Array<Int>)? = (?P=probe)\.collisions;\n"
    rf"(?:var )?(?P<width>{_ID})(?:: Int)? = (?P=probe)\.wid;\n"
    rf"(?:var )?(?P<at>{_ID})(?:: Int)? = (?P=x) \+ (?P=y) \* (?P=width);\n"
    rf"(?:(?:var )?(?P<cell>{_ID})(?:: Int)? = (?P=cells)\[(?P=at)\];\n"
    rf"|if \(\((?:(?P=at)|(?P=x) \+ (?P=y) \* (?P=width)) : UInt\) >= \((?P=cells)\.length : UInt\)\) \{{\n"
    rf"(?P<cell2>{_ID}) = 0;\n\}} else \{{\n(?P=cell2) = (?P=cells)\[(?P=at)\];\n\}}\n)"
    r"if \((?(cell)(?P=cell)|(?P=cell2)) & 8 != 0\) \{\n"
    r"|if \((?P=probe)\.collisions\[(?P=x) \+ (?P=y) \* (?P=probe)\.wid\] & 8 != 0\) \{\n)"
    r"if \((?P=probe)\.hasColl\((?P=x), (?P=y) \+ 1\)\) \{\n"
    r"(?P=v) = (?P<block>\(\{ var probeY: Int = (?P=y) - 1; )?"
    rf"(?(block){_inside('(?P=x)', 'probeY', '(?P=probe)')} && "
    r"(?P=probe)\.collisions\[(?P=x) \+ probeY \* (?P=probe)\.wid\] & 512 != 0; \}\)"
    rf"|{_inside('(?P=x)', '(?P=y) - 1', '(?P=probe)')} && "
    r"(?P=probe)\.collisions\[(?P=x) \+ \((?P=y) - 1\) \* (?P=probe)\.wid\] & 512 != 0);\n"
    + r"\} else \{\n(?P=v) = true;\n\}\n"
    + r"\} else \{\n(?P=v) = false;\n\}\n" * 3
)
_SIGHT_TREE = re.compile(
    rf"^if \({_bounds('x', 'y', 'map')}\) \{{\n"
    # The solid and mask halves of the test may still be nested, or already be joined.
    rf"(?:(?P<call>if \((?P=map)\.hasColl\((?P=x), (?P=y)\) && {_CELL} & 4 == 0\) \{{\n)"
    rf"|(?:var {_ID}: Bool;\n)?"
    rf"if \({_inside('(?P=x)', '(?P=y)', '(?P=map)')}\) \{{\n{_UNUSED_WIDTH}"
    rf"(?:var )?(?P<solid>{_ID})(?:: Bool)? = {_CELL} & 1 != 0;\n\}} else \{{\n(?P=solid) = true;\n\}}\n"
    rf"(?:(?P<joined>if \(\((?P=solid)\) && \({_CELL} & 4 == 0\)\) \{{\n)"
    rf"|if \((?P=solid)\) \{{\n{_UNUSED_WIDTH}if \({_CELL} & 4 == 0\) \{{\n))"
    # The one-way test appears in this arm and again when the probe is outside the map.
    rf"(?P<arm>(?=(?:[^\n]*\n)*?(?P<v>{_ID}) = false;\n){_ONE_WAY})"
    r"\} else \{\n(?P=v) = true;\n\}\n"
    r"(?(call)|(?(joined)|\} else \{\n(?P=v) = true;\n\}\n))"
    r"\} else \{\n(?P=arm)\}$",
    re.M,
)


def _expression(m):
    x, y, level = m["x"], m["y"], m["map"]
    owner = m["owner"] or m["owner2"]

    def inside(row, name):
        return f"{x} >= 0 && {x} < {name}.wid && {row} >= 0 && {row} < {name}.hei"

    return (
        f"{m['v']} = ({inside(y, level)}) && "
        f"(!({level}.hasColl({x}, {y}) && {level}.collisions[{x} + {y} * {level}.wid] & 4 == 0)) || "
        f"({m['flag']} && ({{ var probeMap: LevelMap = ({owner}._level == null ? null : {owner}._level.map); "
        f"{inside(y, 'probeMap')} && (probeMap.collisions[{x} + {y} * probeMap.wid] & 8 != 0 && "
        f"(!(probeMap.hasColl({x}, {y} + 1)) || ({{ var probeY: Int = {y} - 1; {inside('probeY', 'probeMap')} "
        f"&& probeMap.collisions[{x} + probeY * probeMap.wid] & 512 != 0; }}))); }}));"
    )


def _sight_trees(src):
    """Rejoin a sight test expanded into a tree with a repeated one-way arm."""
    lines = src.split("\n")
    flat = "\n".join(line.strip() for line in lines)
    matches = list(_SIGHT_TREE.finditer(flat))
    if not matches:
        return src
    dead = set()
    for m in reversed(matches):
        first = flat.count("\n", 0, m.start())
        last = flat.count("\n", 0, m.end())
        pad = lines[first][: len(lines[first]) - len(lines[first].lstrip())]
        lines[first : last + 1] = [pad + _expression(m)]
        dead.update(
            m[k] for k in ("solid", "level", "level2", "cells", "width", "at", "cell", "cell2") if m[k]
        )
    out = "\n".join(lines)
    for name in sorted(dead):
        # Only a declaration nothing refers to any more may go.
        if len(re.findall(rf"(?<![\w.]){name}\b", out)) == 1:
            out = re.sub(rf"^ *var {name}: [^=;\n]+;\n", "", out, flags=re.M)
    return out


# The length of a sight line, rounded after its integer magnitude is taken.
_MAGNITUDE = re.compile(rf"\bMath\.floor\(\(\((?P<v>{_ID}) < 0 \? -(?P=v) : (?P=v)\)\)\)")


def _integer_magnitudes(src):
    """Take the magnitude of an integer before converting it to the rounded type."""

    def convert(m):
        if not re.search(rf"\bvar {m['v']}: Int\b", src):
            return m[0]
        return f"Math.floor(cast(({m['v']} < 0 ? -{m['v']} : {m['v']}), Int))"

    return _MAGNITUDE.sub(convert, src)


def _count(ops, *names):
    return sum(1 for op in ops if op.startswith(names))


def _bound_picks(ops):
    return sum(
        1 for op in ops if op.startswith("InstanceClosure. ") and ".isPositionEmptyWithoutOneWay." in op
    )


def recover(src, orig, rebuilt, pseudo):
    """Recover sight probe conditions witnessed by the two opcode listings."""
    if not orig or not rebuilt or orig == rebuilt:
        return src
    # A literal argument removes the branch, and with it the second position test.
    folded = _bound_picks(orig) > _bound_picks(rebuilt)
    if folded:
        src = _probe_flags(src)
    # A repeated arm repeats the bounds tests of the probes inside it. Probes that were
    # folded away could not be counted, so a restored flag is enough there.
    if folded or _count(rebuilt, "JSLt. ", "JSGte. ") > _count(orig, "JSLt. ", "JSGte. "):
        src = _sight_trees(src)
    # A floating ternary converts in both arms, so the rebuilt body converts more often.
    # A probe that was folded away could not be counted.
    if folded or (_count(rebuilt, "ToSFloat. ") > _count(orig, "ToSFloat. ") and ".hasColl(" in src):
        src = _integer_magnitudes(src)
    return src
