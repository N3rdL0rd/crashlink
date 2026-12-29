"""Fold inlined area queries back into calls on the area.

A rectangle or circle area answers whether it hits an entity, and where its
centre is on each axis. Haxe expands those methods at every call site, and the
decompiler writes the expansion with temporaries, repeated reads and early
returns in many arrangements.

The rule therefore compares behaviour, not text. It runs a sequence of sibling
statements symbolically, records every test in order on every path together with
the value produced, and replaces the statements only when that decision tree is
exactly the tree of one query.

The target project must declare `hits`, `getCenterX` and `getCenterY` as
`inline` on the area class. Rebuild and compare every proposal.
"""

import re
from typing import Any, Iterator

from .input_calls import (
    _declared,
    _live,
    _mask,
    _nodes,
    _Parser,
    _Path,
    _redeclare,
    _Run,
    _successors,
    _term,
    _tree,
    _Unsupported,
)
from .statements import Block, parse, uses

#: Sibling statements one expansion may spread over.
_SPAN = 8
_TERM = r"[A-Za-z_][\w.]*(?:\[[\w.]+\][\w.]*)*"


#: The centre as written when one register held the foot offset and then the
#: mirrored offset: the second value is read for both.
_STALE = re.compile(
    rf"\(\(\((?P<e>{_TERM})\.cx \+ (?P<m>\((?P<a>{_TERM})\.x \* (?P=a)\.relativeTo\.dir\))\) \* 24\.0\) \+ (?P=m)\)"
)


def _repair(term: str) -> str:
    return _STALE.sub(lambda m: f"((({m['e']}.cx + {m['e']}.xr) * 24.0) + {m['m']})", term)


class _ReturnParser(_Parser):
    def statement(self) -> Any:
        if self.peek() != "return":
            return super().statement()
        self.next()
        value = self.expression()
        self.expect(";")
        return ("return", value)


class _Returned(Exception):
    def __init__(self, value: Any):
        self.value = value


class _ReturnRun(_Run):
    def execute(self, statements: list[Any]) -> None:
        for statement in statements:
            if statement[0] == "return":
                raise _Returned(self.value(statement[1]))
            super().execute([statement])


# The queries, written as the helpers evaluate them. `$a` is the area, `$e` the entity.

_ROW = "($a.relativeTo.cy + $a.relativeTo.yr) * 24.0"
_X = (
    "($a.relativeTo == null ? $a.x : ($a.relativeTo.cx + $a.relativeTo.xr) * 24.0 + $a.x * $a.relativeTo.dir)"
)
_Y = (
    "($a.relativeTo == null ? $a.y : $a.relativeTo.affects[0].length > 0 "
    f"? {_ROW} - $a.relativeTo.hei * 0.5 + $a.y : {_ROW} - $a.relativeTo.hei * 0.5 + $a.y)"
)
_FOOT = "(($e.cx + $e.xr) * 24.0)"
_MIDDLE = "(($e.cy + $e.yr) * 24.0 - $e.hei * 0.5)"
_RADIUS = "($a.widPx / 24.0 * 24.0 * 0.5)"


def _box(wide: str, high: str) -> str:
    """The overlap of the area's box with a rectangular entity."""
    return (
        f"{_X} >= {_FOOT} - $e.radius - {wide} && {_X} < {_FOOT} + $e.radius + {wide}"
        f" && {_Y} >= {_MIDDLE} - $e.hei * 0.5 - {high} && {_Y} < {_MIDDLE} + $e.hei * 0.5 + {high}"
    )


_HITS = f"""
if (!($e.life > 0 && !$e.destroyed)) {{ return false; }}
if ($e.useRectHitbox) {{
    if ($a.isCircle) {{ return {_box(f"{_RADIUS} * 0.75", f"{_RADIUS} * 0.75")}; }}
    return {_box("$a.widPx * 0.5", "$a.heiPx * 0.5")};
}}
if ($a.isCircle) {{
    var x = {_X};
    var y = {_Y};
    return (x - {_FOOT}) * (x - {_FOOT}) + (y - {_MIDDLE}) * (y - {_MIDDLE}) <= ({_RADIUS} + $e.radius) * ({_RADIUS} + $e.radius);
}}
return {_FOOT} >= {_X} - $a.widPx * 0.5 - $e.radius * 0.75 && {_FOOT} < {_X} + $a.widPx * 0.5 + $e.radius * 0.75
    && {_MIDDLE} >= {_Y} - $a.heiPx * 0.5 - $e.radius * 0.75 && {_MIDDLE} < {_Y} + $a.heiPx * 0.5 + $e.radius * 0.75;
"""

#: Method, the text a candidate must contain, its result type and its body.
_QUERIES = (
    ("hits", (".useRectHitbox", ".isCircle", ".relativeTo"), "Bool", _HITS),
    ("getCenterX", (".relativeTo", ".dir"), "Float", f"return {_X};"),
    ("getCenterY", (".relativeTo", ".affects"), "Float", f"return {_Y};"),
)


def _parse(text: str) -> list[Any]:
    return _ReturnParser(text).statements()


def _outcomes(statements: list[Any], result: str | None):
    """The decision tree, with the returned value or the value left in `result`."""

    def run(path: _Path) -> tuple[str, str]:
        state = _ReturnRun(path, {})
        try:
            state.execute(statements)
        except _Returned as returned:
            return "return", _term(returned.value)
        return "value", _term(state.env.get(result, result)) if result else ""

    return _tree(run)


def _operands(tree: Any, name: str) -> tuple[str, str] | None:
    """The area and the entity a candidate tests."""
    atoms = "\n".join(dict.fromkeys(atom for trace, _ in tree for atom, _ in trace))
    if name == "hits":
        areas = set(re.findall(rf"^({_TERM})\.isCircle$", atoms, re.M))
        entities = set(re.findall(rf"^({_TERM})\.useRectHitbox$", atoms, re.M))
    else:
        areas = set(re.findall(rf"^eq\((?:null, )?({_TERM})\.relativeTo(?:, null)?\)$", atoms, re.M))
        entities = {""}
    if len(areas) != 1 or len(entities) != 1:
        return None
    return areas.pop(), entities.pop()


def _match(text: str, after: str, name: str, body: str) -> tuple[str | None, str, set[str]] | None:
    """The result variable (None when `text` returns), the call and the locals it writes."""
    try:
        statements = _parse(text)
        written: dict[str, None] = {}
        inner: set[str] = set()
        _declared(statements, written, inner)
        returns = any(node[0] == "return" for node in _nodes(statements))
        results = [local for local in written if _live(after, local)]
        if len(results) != (0 if returns else 1):
            return None
        result = None if returns else results[0]
        tree = frozenset(
            (tuple((_repair(atom), chosen) for atom, chosen in trace), (how, _repair(value)))
            for trace, (how, value) in _outcomes(statements, result)
        )
        operands = _operands(tree, name)
        if not operands:
            return None
        area, entity = operands
        expected = _outcomes(_parse(body.replace("$a", area).replace("$e", entity)), None)
        wanted = "return" if returns else "value"
        if tree != frozenset((trace, (wanted, value)) for trace, (_, value) in expected):
            return None
    except (_Unsupported, IndexError, RecursionError):
        return None
    return result, f"{area}.{name}({entity})", set(written)


def _lists(nodes: list[Any]) -> Iterator[list[Any]]:
    """Every list of sibling statements, each before the lists inside it."""
    yield nodes
    for node in nodes:
        if isinstance(node, Block):
            yield from _lists(node.body)
            for _, body in node.rest:
                yield from _lists(body)


def _place(nodes: list[Any], offsets: dict[int, int], at: int) -> int:
    """Record where each node starts in the rendered source."""
    for node in nodes:
        offsets[id(node)] = at
        if isinstance(node, Block):
            at += len(node.head) + 1
            at = _place(node.body, offsets, at)
            for head, body in node.rest:
                at = _place(body, offsets, at + len(head) + 1)
            if node.close is not None:
                at += len(node.close) + 1
        else:
            at += len(node) + 1
    return at


def _find(src: str, name: str, marks: tuple[str, ...], kind: str, body: str) -> str | None:
    """`src` with the first expansion of one query replaced, or None."""
    masked = _mask(src)
    tree = parse(src)
    offsets: dict[int, int] = {}
    _place(tree, offsets, 0)

    # Innermost first: a repeated test of the entity around an expansion is the caller's own.
    for siblings in reversed(list(_lists(tree))):
        texts = ["\n".join(node.lines()) if isinstance(node, Block) else node for node in siblings]
        # The region ending first and starting last leaves the caller's own
        # temporaries, and so the order of its reads, outside the call.
        for stop in range(1, len(siblings) + 1):
            for start in range(stop - 1, max(stop - _SPAN, 0) - 1, -1):
                text = "\n".join(texts[start:stop])
                if not all(mark in text for mark in marks):
                    continue
                begin = offsets[id(siblings[start])]
                end = begin + len(text)
                found = _match(text, _successors(masked, end), name, body)
                if found:
                    pad = texts[start][: len(texts[start]) - len(texts[start].lstrip())]
                    return _rewrite(src, begin, end, pad, kind, *found)
    return None


def _rewrite(
    src: str, begin: int, end: int, pad: str, kind: str, result: str | None, call: str, written: set[str]
) -> str:
    before, after = src[:begin], src[end:]
    if result is None:
        text = f"{pad}return {call};"
    else:
        region = src[begin:end]
        declared = None
        for declared in re.finditer(rf"^{pad}var {result}: {kind};\n", before, re.M):
            pass
        if declared and not uses(_mask(before[declared.end() :]), result):
            before = before[: declared.start()] + before[declared.end() :]
            text = f"{pad}var {result}: {kind} = {call};"
        elif re.search(rf"^{pad}var {result}\b", region, re.M):
            text = f"{pad}var {result}: {kind} = {call};"
        elif re.search(rf"\bvar {result}\b", region):
            text = f"{pad}var {result}: {kind};\n{pad}{result} = {call};"
        else:
            text = f"{pad}{result} = {call};"
    text = _redeclare(text, written - {result}, src[begin:end], before, after, pad)
    out = before + text + after
    # Temporaries declared ahead of the expansion are dead once nothing else names them.
    for local in written:
        if local != result and uses(_mask(out), local) == 1:
            out = re.sub(rf"^ +var {local}: [\w.<>]+;\n", "", out, flags=re.M)
    return out


def fold(src: str) -> str:
    """Replace every expansion of an area query; the hit test goes first, as it contains both centres."""
    for name, marks, kind, body in _QUERIES:
        while all(mark in src for mark in marks) and (out := _find(src, name, marks, kind, body)):
            src = out
    return src


def recover(src: str, orig: list[str], rebuilt: list[str], pseudo: str) -> str:
    """Propose area queries while the rebuilt method still differs."""
    if ".relativeTo" not in src or not orig or orig == rebuilt:
        return src
    return fold(src)
