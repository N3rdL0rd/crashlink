"""Fold a hand-expanded line-of-sight test back into ``Entity.sightCheck``.

The expanded body is large: a test for a door standing in a wall, the four cell
coordinates of both entities, and a Bresenham walk that is compiled twice, once
with a spot test and once with a method closure as the ray predicate. Decompiled
sources spell it with many variations of the conditions and temporaries, so the
region is located by its ends and accepted only when it consists of nothing but
the calls the helper makes.

The same walk between two arbitrary cells, where a missing map counts as open,
is folded into ``Entity.sightCheckCells``.

The target project must declare ``Entity.sightCheck(e, ignoreOneWay, spotType)``
and ``Entity.sightCheckCells(x0, y0, x1, y1, ignoreOneWay, spotType)`` as
``inline``, walking through an inline ``Bresenham.checkThinLine``. Rebuild and
compare every proposal.
"""

import re

from .skills import _QUOTED
from .statements import Block, parse, render, uses

_ID = r"[A-Za-z_]\w*"
_DOOR = re.compile(rf"Std\.is\((?P<e>{_ID}), en\.inter\.Door\)")
_RECEIVER = re.compile(rf"(?P<r>{_ID}(?:\.{_ID})*)\.sightCheckCase\(")
_LITERAL = r"(?:true|false|null|\d+)"
_DECLARATION = re.compile(rf"^ *var (?P<n>{_ID})(?:: [^=;]+)?;$")
_PREAMBLE = re.compile(
    rf"^ *(?:var (?P<d>{_ID})(?:: [^=;]+)?;"
    rf"|(?:var )?(?P<l>{_ID})(?:: (?:Bool|Int|Null<Int>))? *= *{_LITERAL};"
    rf"|(?:var )?(?P<a>{_ID})(?:: (?:{_ID}\.)*{_ID})? = (?:this|{_ID});)$"
)
_CALL = re.compile(rf"(?<![\w.])(?P<free>{_ID})\(|\.(?P<member>{_ID})\(")
_ASSIGN = re.compile(rf"^ *(?P<n>{_ID}) = ", re.M)
_DECLARED = re.compile(rf"(?<![\w.])var (?P<n>{_ID})\b")
_MEMBERS = {"is", "int", "floor", "hasColl", "sightCheckCase"}
_KEYWORDS = {"if", "for", "while", "switch", "return", "cast"}


def _text(node):
    return "\n".join(node.lines()) if isinstance(node, Block) else node


def _bodies(nodes):
    """Every statement list of the tree, outermost first."""
    yield nodes
    for node in nodes:
        if isinstance(node, Block):
            yield from _bodies(node.body)
            for _, body in node.rest:
                yield from _bodies(body)


def _anchors(tree):
    """The innermost statements that test for the door, as list and index."""
    for body in _bodies(tree):
        for i, node in enumerate(body):
            head = node.head if isinstance(node, Block) else node
            if _DOOR.search(head):
                yield body, i


def _assigned_literal(name, before):
    found = re.findall(rf"(?<![\w.]){name}(?:: [\w<>]+)? *= *([^=;\n][^;\n]*);", before)
    if not found:
        return name
    return found[-1].strip() if re.fullmatch(_LITERAL, found[-1].strip()) else name


def _arguments(region, before):
    """``ignoreOneWay`` and ``spotType`` of the expansion, as source text."""
    pick = re.search(rf"(?<![\w.])({_ID})\)? \?\s*[\w.]*\bisPositionEmptyWithoutOneWay\b", region)
    if not pick:
        pick = re.search(rf"if \(({_ID})\) \{{\s*\n[^\n]*\bisPositionEmptyWithoutOneWay\b", region)
    strict = re.search(r"\bisPositionEmptyWithoutOneWay\b", region)
    plain = re.search(r"\bisPositionEmpty\b", region)
    if pick:
        ignore = _assigned_literal(pick[1], before + region)
    elif strict and not plain:
        ignore = "true"
    elif plain and not strict:
        ignore = "false"
    else:
        return None
    spot = "null"
    if "fastSpots" in region and "cast(null, Int)" not in region:
        tested = re.findall(rf"if \(\(?({_ID}) != null\)? ?\) \{{", region)
        names = [n for n in dict.fromkeys(tested) if re.search(rf"cast\({n}, Int\)|= {n};", region)]
        if len(names) != 1:
            return None
        spot = _assigned_literal(names[0], before + region)
    return ignore, spot


def _is_helper_body(region):
    """Nothing but the walk: any other call would be lost."""
    if region.count("sightCheckCase(") < 2 or len(re.findall(r"\bfor \(", region)) < 2:
        return False
    if "Math.floor(" not in region or "break;" not in region:
        return False
    closures = set(
        re.findall(rf"\b({_ID})(?:: \(\(Int, ?Int\) -> Bool\)| = [^;\n]*\bisPositionEmpty)", region)
    )
    for m in _CALL.finditer(_QUOTED.sub('""', region)):
        if m["member"]:
            if m["member"] not in _MEMBERS:
                return False
        elif (
            m["free"] not in _KEYWORDS
            and m["free"] not in closures
            and not re.match(r"var\d+$|__\w+$", m["free"])
        ):
            return False
    return True


def _resolve(name, text):
    seen = set()
    while name not in seen:
        seen.add(name)
        if name in ("this", "super"):
            return "this"
        alias = re.findall(rf"(?<![\w.]){name}(?:: [\w.<>]+)? = (this|{_ID});", text)
        if not alias:
            break
        name = alias[-1]
    return name


def _receiver(region, before):
    found = {_resolve(m["r"], before + region) for m in _RECEIVER.finditer(region)}
    return found.pop() if len(found) == 1 else None


def _answer(body):
    """``return`` or the variable a branch leaves its answer in."""
    if not body:
        return None
    last = body[-1]
    if isinstance(last, Block):
        return _answer(last.body)
    if re.match(r" *return\b", last):
        return "return"
    m = re.match(rf" *(?:var )?(?P<n>{_ID})(?:: Bool)? = ", last)
    return m["n"] if m else None


def _returns(body):
    """Whether the list cannot fall through."""
    if not body:
        return False
    last = body[-1]
    if not isinstance(last, Block):
        return bool(re.match(r" *(?:return\b|throw\b)", last))
    return bool(last.rest) and _returns(last.body) and all(_returns(b) for _, b in last.rest)


def _fold_one(src, body, at, tree):
    test_at = next((j for j in range(at, len(body)) if "sightCheckCase(" in _text(body[j])), None)
    if test_at is None:
        return None
    test = body[test_at]
    tail = not re.search(r"\bfor \(", _text(test))
    if tail and not _returns(body):
        return None
    end = len(body) if tail else test_at + 1
    core = render(body[at:end])
    if not _is_helper_body(core):
        return None
    result = "return" if tail else _answer(test.body) if isinstance(test, Block) else None
    if result is None:
        return None
    if result == "return" and not tail and not _returns([test]):
        return None
    if result != "return" and not re.search(
        rf"(?<![\w.]){result} = ", render(test.rest[-1][1] if test.rest else [])
    ):
        return None

    start = at
    while start and not isinstance(body[start - 1], Block) and _PREAMBLE.match(body[start - 1]):
        start -= 1
    whole = render(tree)
    offset = whole.find(render(body[start:end]))
    if offset < 0:
        return None
    before, after = whole[:offset], whole[offset + len(render(body[start:end])) :]
    door = _DOOR.search(core)
    if door is None:
        return None
    target = door["e"]
    receiver = _receiver(core, before + render(body[start:at]) + "\n")
    if receiver is None:
        return None
    arguments = _arguments(core, before + render(body[start:at]) + "\n")
    if arguments is None:
        return None
    # Statements the expansion does not depend on stay in front of the call.
    kept = []
    for line, m in ((n, _PREAMBLE.match(n)) for n in body[start:at] if isinstance(n, str)):
        name = m.group(m.lastgroup or 0) if m else ""
        others = re.sub(rf"(?m)^ *var {name}(?:: [^=;]+)?;$", "", before + after)
        dead = name not in (target, receiver) and (uses(core, name) or not uses(others, name))
        if not dead or _read_first(after, name):
            kept.append(line)
    region = render(body[at:end])
    declared = set(_DECLARED.findall(region))
    assigned = set(_ASSIGN.findall(region))
    for name in (declared | assigned) - {result, target, receiver}:
        if _read_first(after, name):
            return None

    ignore, spot = arguments
    args = [target]
    if spot != "null":
        args += [ignore, spot]
    elif ignore != "false":
        args.append(ignore)
    call = f"{receiver}.sightCheck({', '.join(args)})"
    head = body[at].head if isinstance(body[at], Block) else body[at]
    indent = head[: len(head) - len(head.lstrip())]
    if result == "return":
        line = f"{indent}return {call};"
    else:
        line = f"{indent}{_assignment(tree, body, start, result, region, indent)}{call};"
    body[start:end] = [*kept, line]
    return _tidy(render(tree), declared | assigned, core, {target, receiver})


def _declares(body, at, name):
    """Whether a statement of this list before `at` declares `name`."""
    declaration = re.compile(rf" *var {name}\b")
    return any(not isinstance(n, Block) and declaration.match(n) for n in body[:at])


def _path(nodes, target, at):
    """The statement lists from `nodes` down to `target`, each with its position."""
    if nodes is target:
        return [(nodes, at)]
    for i, node in enumerate(nodes):
        if isinstance(node, Block):
            for body in (node.body, *(b for _, b in node.rest)):
                path = _path(body, target, at)
                if path:
                    return [(nodes, i), *path]
    return None


def _assignment(tree, body, at, result, region, indent):
    """``r = `` or ``var r: Bool = `` for the line that replaces an expansion."""
    visible = any(_declares(nodes, i, result) for nodes, i in _path(tree, body, at) or ())
    local = re.search(rf"(?m)^{indent}var {result}(?!\w)", region) and not visible
    return f"{'var ' if local else ''}{result}{': Bool' if local else ''} = "


def _read_first(after, name):
    """Whether the first use of `name` in the following text reads it."""
    m = re.search(rf"(?<![\w.]){name}(?!\w)", after)
    if not m:
        return False
    line = after.rfind("\n", 0, m.start()) + 1
    head = after[line : m.start()]
    tail = after[m.end() :]
    if re.search(r"\bvar $|\bfor \($", head):
        return False
    return not (not head.strip() and re.match(r" = ", tail))


def _ignore_one_way(region, before):
    """The flag guarding the one-way platform test, or its constant value."""
    found = set(re.findall(rf"(?<![\w.])({_ID}) && \([^\n]*& 8 != 0", region))
    found |= set(
        re.findall(
            rf"if \(({_ID})\) \{{\n(?:[^\n{{}}]*\n|[^\n]*_level[^\n]*\{{\n[^\n]*\n[^\n]*\n[^\n]*\n[^\n]*\n)*?[^\n]*& 8 != 0",
            region,
        )
    )
    if len(found) > 1:
        return None
    if found:
        return _assigned_literal(found.pop(), before + region)
    # Without a flag the platform test either always runs or was left out.
    if re.search(r"\bif \(false\)|\bfalse && ", region):
        return "false"
    return "true" if "& 8 != 0" in region else "false"


def _walk_at(body, t):
    """``if (blocked) { r = false; } else { walk; r = valid; }`` at ``body[t]``."""
    test = body[t]
    if not isinstance(test, Block) or len(test.rest) != 1 or len(test.body) != 1:
        return None
    other = test.rest[0][1]
    refused = re.fullmatch(rf" *(?P<r>{_ID}) = false;", _text(test.body[0]))
    if not refused or _answer(other) != refused["r"]:
        return None
    walk = render(other)
    if len(re.findall(r"\bfor \(", walk)) != 2 or "Math.floor(" not in walk or "break;" not in walk:
        return None
    return refused["r"]


def _null_guard(node):
    return isinstance(node, Block) and bool(re.match(r" *if \(.* == null\)\)? \{$", node.head))


def _fold_cells(body, t, tree):
    """Fold the walk between two arbitrary cells, where a missing map is open."""
    result = _walk_at(body, t)
    if result is None:
        return None
    guard = next(
        (i for i in range(t - 1, -1, -1) if _null_guard(body[i]) and "= true;" in _text(body[i].body[0])),
        None,
    )
    if guard is None:
        return None
    # The map the guard tests was fetched just before it.
    start = guard
    tested = re.match(rf" *if \(({_ID}) == null\)", body[guard].head)
    if tested:
        while start and re.search(rf"(?<![\w.]){tested[1]}\b", _text(body[start - 1])):
            start -= 1
    region = render(body[start : t + 1])
    for m in _CALL.finditer(_QUOTED.sub('""', region)):
        if m["member"] and m["member"] not in _MEMBERS or m["free"] and m["free"] not in _KEYWORDS:
            return None
    probes = render(body[start:t])
    cells = list(
        dict.fromkeys(
            re.findall(rf"\b({_ID}) >= 0 && \1 < {_ID}\.wid && ({_ID}) >= 0 && \2 < {_ID}\.hei", probes)
        )
    )
    # The one-way test also looks at the neighbouring rows.
    cells = [c for c in cells if not re.search(rf"\b{c[1]}(?:: Int)? = {_ID} [-+] 1;", probes)]
    if len(cells) != 2:
        return None
    whole = render(tree)
    offset = whole.find(region)
    if offset < 0:
        return None
    before, after = whole[:offset], whole[offset + len(region) :]
    owners = {
        _resolve(n, before + region)
        for n in re.findall(rf"(?<![\w.])({_ID})(?: : Entity\))?\._level\b", region)
    }
    if len(owners) != 1:
        return None
    receiver = owners.pop()
    ignore = _ignore_one_way(region, before)
    spot = "null"
    if "fastSpots" in region and "cast(null, Int)" not in region:
        tested_spots = set(re.findall(rf"if \(({_ID}) != null\) \{{", region))
        if len(tested_spots) != 1:
            return None
        spot = _assigned_literal(tested_spots.pop(), before + region)
    if ignore is None:
        return None
    declared = set(_DECLARED.findall(region))
    assigned = set(_ASSIGN.findall(region))
    for name in (declared | assigned) - {result}:
        if _read_first(after, name):
            return None
    args = [n for cell in cells for n in cell]
    if spot != "null":
        args += [ignore, spot]
    elif ignore != "false":
        args.append(ignore)
    head = body[t].head
    indent = head[: len(head) - len(head.lstrip())]
    assignment = _assignment(tree, body, start, result, region, indent)
    line = f"{indent}{assignment}{receiver}.sightCheckCells({', '.join(args)});"
    body[start : t + 1] = [line]
    return _tidy(render(tree), declared | assigned, region, {receiver, *args})


def _tidy(out, scratch, expansion, keep):
    """Drop the constants and declarations that only served the expansion."""
    for name in set(re.findall(rf"(?<![\w.]){_ID}(?!\w)", expansion)) - keep:
        store = rf"(?m)^ *(?:var )?{name}(?:: (?:Bool|Int|Null<Int>))? *= *{_LITERAL};\n"
        found = re.findall(store, out)
        if found and uses(out, name) == len(found) + len(
            re.findall(rf"(?m)^ *var {name}(?:: [^=;]+)?;\n", out)
        ):
            out = re.sub(store, "", out)
    for name in scratch:
        pattern = rf"(?m)^ *var {name}(?:: [^=;]+)?;\n"
        if uses(out, name) == len(re.findall(pattern, out)):
            out = re.sub(pattern, "", out)
    return out


def _unguard(tree):
    """Lift the door test out of ``if (c) { ... } else { return x; }`` around it.

    The walk then follows in the same list, which is where the expansion ends.
    """
    for body in _bodies(tree):
        for i, node in enumerate(body):
            if not isinstance(node, Block) or len(node.rest) != 1 or not _DOOR.search(_text(node)):
                continue
            head = re.fullmatch(r"( *)if \((.*)\) \{", node.head)
            other = node.rest[0][1]
            if (
                not head
                or node.rest[0][0].strip() != "} else {"
                or len(other) != 1
                or isinstance(other[0], Block)
            ):
                continue
            if "sightCheckCase(" in _text(node) or not other[0].strip().startswith("return"):
                continue
            indent, condition = head[1], head[2]
            guard = Block(f"{indent}if (!({condition})) {{")
            guard.body = other
            guard.close = f"{indent}}}"
            body[i : i + 1] = [
                guard,
                *("\n".join(_text(n) for n in node.body).replace("\n    ", "\n")[4:]).split("\n"),
            ]
            return render(tree)
    return None


def fold(src):
    """Replace every complete expansion by its call."""
    while True:
        tree = parse(src)
        for body, i in _anchors(tree):
            out = _fold_one(src, body, i, tree)
            if out is not None:
                break
        else:
            out = next(
                filter(None, (_fold_cells(b, i, tree) for b in _bodies(tree) for i in range(len(b)))), None
            )
            if out is None:
                break
        src = out
    lifted = src
    while (next_ := _unguard(parse(lifted))) is not None:
        lifted = next_
    if lifted != src:
        folded = fold(lifted)
        if folded.count(".sightCheck(") > src.count(".sightCheck("):
            return folded
    return src


def recover(src: str, orig: list[str], rebuilt: list[str], pseudo: str) -> str:
    """Propose sight calls while the method still differs."""
    if "fastSpots" not in src and "sightCheckCase(" not in src or "Math.floor(" not in src or not orig:
        return src
    # The expansion may sit in a closure, whose opcodes are not part of these.
    if orig == rebuilt and "function(" not in src and "-> {" not in src:
        return src
    return fold(src)
