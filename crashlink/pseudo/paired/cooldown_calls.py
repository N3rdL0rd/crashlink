"""Fold inlined cooldown setters back into calls on the cooldown object.

A cooldown setter rounds its frame count to thousandths, looks the slot up and
then removes, updates or creates the instance. Haxe expands that at every call
site, and the expanded source fixes where the frame count, the receiver and the
`onlyIfLonger` test are evaluated. Calling the method restores the order.

The target project must declare `_setF`, `_setS`, `_hasSetF`, `_hasSetS`,
`_setCd` and `_unsetK` as `inline`. Every rewrite is a proposal: rebuild and
compare it.
"""

import collections
import re

from .statements import Block, parse, render, uses


_ID = r"[A-Za-z_]\w*"
_PATH = rf"{_ID}(?:\.{_ID})*"
_NOISE = re.compile(
    rf"^(?:var {_ID}: [^=\n]*(?:\{{.*\}}[^=\n]*)?;|(?:var {_ID}: [^=\n]+ = |{_ID} = )(?:cast )?{_PATH}\.(?:fastCheck|cdList);)$"
)
_FLOOR = re.compile(
    rf"^(?:var (?P<v>{_ID}): Float = |(?P<w>{_ID}) = )"
    rf"\(?(?:\()?Math\.ffloor\((?P<e>.+) \* 1000\.0\)(?: : Float\))?\)?(?P<div> / 1000\.0)?;$"
)
_LOOKUP = re.compile(
    rf"^(?:var (?P<g>{_ID}): [^=]+ = |(?P<h>{_ID}) = )"
    rf"(?:cast )?(?P<r>{_PATH})\.(?:fastCheck\.get|_getCdObject)\((?P<k>[^;]+)\);$"
)


def _indent(line):
    return line[: len(line) - len(line.lstrip())]


def _code(nodes):
    """The statements under `nodes`, one stripped line each, without declarations."""
    out = []
    for node in nodes:
        for line in node.lines() if isinstance(node, Block) else [node]:
            line = line.strip()
            if line and not _NOISE.match(line):
                out.append(line)
    return out


def _body(nodes):
    """The statements under `nodes` with register copies written back in place."""
    copies, out = {}, []
    lines = [line for node in nodes for line in (node.lines() if isinstance(node, Block) else (node,))]
    for line in lines:
        line = line.strip()
        if not line or re.match(rf"^var {_ID}: [^=\n]*(?:\{{.*\}}[^=\n]*)?;$", line):
            continue
        if m := re.match(
            rf"^(?:var ({_ID}): [^=]+ = |({_ID}) = )(?:cast )?"
            rf"({_PATH}\.(?:fastCheck|cdList)|{_ID}\.k|shared\d+|true|1000\.0|-?\d+);$",
            line,
        ):
            copies[m[1] or m[2]] = m[3]
            continue
        if assigned := re.match(rf"^(?:var )?({_ID})(?:: [^=]+)? = ", line):
            copies.pop(assigned[1], None)
        for name, value in copies.items():
            line = re.sub(rf"(?<![\w.]){name}(?!\w)", value, line)
        # A register that receives a discarded result, or a field that already holds the key.
        if re.match(rf"^{_ID}\.k = shared\d+;$", line):
            continue
        out.append(re.sub(rf"^{_PATH} = (?={_PATH}\.(?:remove|set|push)\()", "", line))
    return out


def _next(nodes, at):
    """Index of the first statement at or after `at` that is not a declaration."""
    while (
        at < len(nodes)
        and isinstance(nodes[at], str)
        and (not nodes[at].strip() or _NOISE.match(nodes[at].strip()))
    ):
        at += 1
    return at


def _previous(nodes, at):
    while (
        at >= 0 and isinstance(nodes[at], str) and (not nodes[at].strip() or _NOISE.match(nodes[at].strip()))
    ):
        at -= 1
    return at


def _outer(text):
    """Drop parentheses that enclose the whole expression."""
    while text.startswith("(") and text.endswith(")"):
        depth = 0
        for i, c in enumerate(text):
            depth += (c == "(") - (c == ")")
            if depth == 0 and i < len(text) - 1:
                return text
        text = text[1:-1]
    return text


def _balanced(text):
    depth = 0
    for c in text:
        depth += (c == "(") - (c == ")")
        if depth < 0:
            return False
    return depth == 0


def _floor(nodes, at, key):
    """The rounding statements that end just before the lookup of `key` at `at`."""
    i = _previous(nodes, at - 1)
    # The key and the rounded value may be copied between the division and the lookup.
    while i >= 0 and isinstance(nodes[i], str):
        copy = re.match(rf"^(?:var ({_ID}): [\w.]+ = |({_ID}) = )([\w.]+|-?\d+);$", nodes[i].strip())
        if not copy:
            break
        if (copy[1] or copy[2]) == key:
            key = copy[3]
        i = _previous(nodes, i - 1)
    if i < 0 or not isinstance(nodes[i], str):
        return None
    line = nodes[i].strip()
    halved = re.match(
        rf"^(?:(?P<a>{_ID}) /= 1000\.0|(?:var (?P<b>{_ID}): Float = |(?P<c>{_ID}) = )(?P<s>{_ID}) / 1000\.0);$",
        line,
    )
    result = None
    if halved:
        result = halved["a"] or halved["b"] or halved["c"]
        source = halved["a"] or halved["s"]
        i = _previous(nodes, i - 1)
        while i >= 0 and isinstance(nodes[i], str) and re.match(rf"^\s*{_ID} = 1000\.0;$", nodes[i]):
            i = _previous(nodes, i - 1)
        if i < 0 or not isinstance(nodes[i], str):
            return None
        line = nodes[i].strip()
    m = _FLOOR.match(line)
    if not m:
        # `v = e * 1000.0; v = Math.ffloor(v);` in one register.
        rounded = re.match(rf"^({_ID}) = Math\.ffloor\(\1\);$", line)
        if not rounded or not halved or rounded[1] != source:
            return None
        i = _previous(nodes, i - 1)
        scaled = i >= 0 and isinstance(nodes[i], str)
        scaled = scaled and re.match(
            rf"^(?:var {source}: Float = |{source} = )(.+) \* 1000\.0;$", nodes[i].strip()
        )
        if not scaled or not _balanced(scaled[1]):
            return None
        return i, result, _outer(scaled[1]), key
    if not _balanced(m["e"]) or bool(halved) == bool(m["div"]):
        return None
    name = m["v"] or m["w"]
    if halved and name != source:
        return None
    return i, result or name, _outer(m["e"]), key


def _guard(head, value, slot):
    """`(onlyIfLonger, returns_early)` for the test that precedes the update."""
    m = re.match(r"^if \((.*)\) \{$", head.strip())
    if not m:
        return None
    condition = m[1]
    v, g = re.escape(value), slot
    less = rf"\(?(?:{v} < {g}\.frames|{g}\.frames > {v})\)?"
    if passed := re.match(
        rf"^\(?{g} == null\)? \|\| (?:!\({less}\)|\(?{v} >= {g}\.frames\)?)(?P<t> \|\| !(?P<f>false|true))?$",
        condition,
    ):
        return (passed["f"] or "true"), False
    stopped = rf"\(?{g} != null\)? && {less}(?: && (?P<f>false|true))?"
    if early := re.match(rf"^{stopped}$", condition):
        return (early["f"] or "true"), True
    if passed := re.match(rf"^!\({stopped}\)$", condition):
        return (passed["f"] or "true"), False
    return None


def _update(value, slot, receiver, key):
    """The removal or insertion that follows the guard."""
    v, g, r = re.escape(value), slot, receiver
    remove = (
        rf"if \({g} != null\) \{{\n{r}\.cdList\.remove\({g}\);\n(?:{v} = 0\.0;\n)?{g}\.frames = (?:0\.0|{v});\n"
        rf"(?P<cb>{g}\.cb = null;\n)?{r}\.fastCheck\.remove\({g}\.k\);\n\}}\n"
    )
    insert = (
        rf"(?:{r}\.fastCheck\.set\({key}, true\);\n)?"
        rf"if \({g} != null\) \{{\n{g}\.frames = {v};\n\}} else \{{\n"
        rf"(?:(?:var )?(?P<ci>{_ID})(?:: [\w.]+)? = new (?:tool\.Cooldown\.)?CdInst\({key}, {v}\);\n"
        rf"(?:{r}\.fastCheck\.set\({key}, (?P=ci)\);\n)?{r}\.cdList\.push\((?P=ci)\);\n"
        rf"|{r}\.cdList\.push\(new (?:tool\.Cooldown\.)?CdInst\({key}, {v}\)\);\n)\}}\n"
    )
    return rf"if \({v} <= 0\.0(?: && {g} != null)?\) \{{\n{remove}\}} else \{{\n{insert}\}}\n"


def _callback(value, receiver, key, src):
    """The `onComplete` binding, which the original only keeps for a null callback."""

    def match(code):
        if not code:
            return True
        lines = list(code)
        if re.match(rf"^var {_ID}: .*= null;$", lines[0]):
            lines.pop(0)
        head = re.match(rf"^if \((?P<n>{_ID}) != null\) \{{$", lines[0]) if lines else None
        if not head:
            return False
        name = head["n"]
        if name != "null" and not re.search(rf"\b{name}(?:\s*:[^=;\n]+)? = null;", src):
            return False
        text = "\n".join(lines[1:]) + "\n"
        lookup = rf"(?:var (?P<i>{_ID}): [\w.]+ = |(?P<j>{_ID}) = ){receiver}\._getCdObject\({key}\);\n"
        return bool(
            re.fullmatch(
                rf"if \({_ID} <= 0\.0\) \{{\n[^\n]*\(\);\n\}} else \{{\n{lookup}"
                rf"if \((?:(?P=i)|(?P=j)) == null\) \{{\n(?:[^\n{{}}]+\n)*?throw [^\n]+\n\}}\n"
                rf"(?:(?P=i)|(?P=j))\.cb = [\w.]+;\n\}}\n\}}\n",
                text,
            )
        )

    return match


def _aliases(nodes, receiver):
    """Every spelling of the receiver that a local in this list copies."""
    names = {receiver}
    for node in nodes:
        if isinstance(node, str) and (
            m := re.match(rf"^\s*(?:var )?({_ID})(?:: [\w.]+)? = ({_PATH});$", node)
        ):
            if m[2] in names:
                names.add(m[1])
            elif m[1] == receiver:
                names.add(m[2])
    return "(?:" + "|".join(map(re.escape, sorted(names, key=len, reverse=True))) + ")"


def _setter(nodes, at, src):
    """Match an expanded setter whose lookup is at `at`: `(start, end, call parts)`."""
    look = _LOOKUP.match(nodes[at].strip())
    if not look:
        return None
    floor = _floor(nodes, at, look["k"])
    if not floor:
        return None
    start, value, frames, key = floor
    receiver = look["r"]
    slots = [look["g"] or look["h"]]
    i = _next(nodes, at + 1)
    while i < len(nodes) and isinstance(nodes[i], str):
        copy = re.match(rf"^(?:var ({_ID}): [\w.]+ = |({_ID}) = )(?:cast )?({_ID});$", nodes[i].strip())
        if not copy or copy[3] != slots[-1]:
            return None
        slots.append(copy[1] or copy[2])
        i = _next(nodes, i + 1)
    if i >= len(nodes):
        return None
    slot = "(?:" + "|".join(slots) + ")"
    alias = _aliases(nodes[:at], receiver)
    keys = {key, look["k"]}
    if re.fullmatch(_ID, key):
        keys.update(re.findall(rf"\b{key}(?:: Int)? = (-?\d+);", src))
    if re.fullmatch(r"-?\d+", key):
        keys.update(re.findall(rf"\b({_ID})(?:: Int)? = {key};", src))
    slot_key = "(?:" + "|".join(map(re.escape, sorted(keys, key=len, reverse=True))) + ")"
    block = nodes[i]
    guard = _guard(block.head, value, slot)
    end = i + 1
    if guard:
        longer, early = guard
        if not early:
            if block.rest:
                return None
            body = block.body
        elif block.rest:
            if _code(block.body) not in ([], ["continue;"], ["return;"]) or len(block.rest) != 1:
                return None
            if block.rest[0][0].strip() != "} else {":
                return None
            body = block.rest[0][1]
        else:
            # An early exit: the update is everything that follows the test.
            if _code(block.body) not in (["continue;"], ["return;"]):
                return None
            body, end = nodes[i + 1 :], len(nodes)
    else:
        # A constant `false` test may have been removed altogether.
        longer, body = "false", [block]
    text = "\n".join(_body(body)) + "\n"
    update = re.match(_update(value, slot, alias, slot_key), text)
    if not update:
        return None
    rest = text[update.end() :].split("\n")[:-1]
    library = bool(update["cb"]) or "_getCdObject" in nodes[at]
    if not _callback(value, alias, slot_key, src)(rest) or (rest and not library):
        return None
    return start, end, (receiver, key, frames, longer, library)


def _used_outside(src, expansion, name):
    return uses(src, name) > uses(expansion, name)


def _declarations(removed, src, indent):
    """Declarations among `removed` that the remaining source still needs."""
    expansion = render(removed)
    kept = {}
    for text in expansion.split("\n"):
        declared = re.match(rf"^\s*var ({_ID})(?P<t>: [^=]+?)(?: = .*)?;$", text)
        if declared and _used_outside(src, expansion, declared[1]):
            kept[declared[1]] = f"{indent}var {declared[1]}{declared['t']};"
    return list(kept.values())


def _replace(nodes, start, end, line, src):
    """Splice `line` over `nodes[start:end]`, keeping declarations read elsewhere."""
    kept = _declarations(nodes[start:end], src, _indent(line))
    nodes[start:end] = [*kept, line]
    return start + len(kept)


def _setters(nodes, root):
    for node in nodes:
        if isinstance(node, Block):
            _setters(node.body, root)
            for _, body in node.rest:
                _setters(body, root)
    at = 0
    src = None
    while at < len(nodes):
        if not isinstance(nodes[at], str) or not _LOOKUP.match(nodes[at].strip()):
            at += 1
            continue
        src = src or render(root)
        if found := _setter(nodes, at, src):
            start, end, (receiver, key, frames, longer, library) = found
            indent = _indent(nodes[start])
            if library:
                call = f"{receiver}._setCd({key}, {frames}, {longer}, null);"
            elif (seconds := _seconds(frames, receiver)) is not None:
                call = f"{receiver}._setS({key}, {seconds}, {longer});"
            else:
                call = f"{receiver}._setF({key}, {frames}, {longer});"
            at = _replace(nodes, start, end, indent + call, src)
            src = None
        at += 1


def _seconds(frames, receiver):
    """`t` when the frame count is `t * <receiver>.baseFps` read off the receiver local."""
    if "." in receiver or not frames.endswith(f" * {receiver}.baseFps"):
        return None
    value = frames[: -len(f" * {receiver}.baseFps")]
    return _outer(value) if _balanced(value) else None


def _unset_loop(node):
    """`(receiver, key)` of a loop that removes the first cooldown with that key."""
    head = re.match(rf"^for \((?P<x>{_ID}) in (?P<r>{_PATH})\.cdList\) \{{$", node.head.strip())
    if not head or node.rest:
        return None
    x, receiver = head["x"], head["r"]
    text = "\n".join(_body(node.body)) + "\n"
    m = re.fullmatch(
        rf"if \({x}\.k == (?P<k>[\w.]+|-\d+)\) \{{\n{receiver}\.cdList\.remove\({x}\);\n{x}\.frames = 0\.0;\n"
        rf"{x}\.cb = null;\n{receiver}\.fastCheck\.remove\({x}\.k\);\nbreak;\n\}}\n",
        text,
    )
    return m and (receiver, m["k"])


def _unset(nodes, root):
    """The two expansions of `r._unsetK(k)`: a direct lookup, or a scan of the list."""
    for node in nodes:
        if isinstance(node, Block):
            _unset(node.body, root)
            for _, body in node.rest:
                _unset(body, root)
    at = 0
    while at < len(nodes):
        if isinstance(nodes[at], Block) and (found := _unset_loop(nodes[at])):
            indent = _indent(nodes[at].head)
            nodes[at] = f"{indent}{found[0]}._unsetK({found[1]});"
        look = isinstance(nodes[at], str) and _LOOKUP.match(nodes[at].strip())
        # A list with callbacks is scanned; its keyed lookup belongs to another helper.
        if look and "_getCdObject" not in nodes[at]:
            slot = look["g"] or look["h"]
            i = _next(nodes, at + 1)
            if i < len(nodes) and isinstance(nodes[i], Block) and not nodes[i].rest:
                alias = _aliases(nodes[:at], look["r"])
                text = "\n".join(_code([nodes[i]])) + "\n"
                pattern = (
                    rf"if \({slot} != null\) \{{\n{alias}\.cdList\.remove\({slot}\);\n{slot}\.frames = 0\.0;\n"
                    rf"(?:{slot}\.cb = null;\n)?{alias}\.fastCheck\.remove\({slot}\.k\);\n\}}\n"
                )
                src = render(root)
                after = len(render(_until(root, nodes, i + 1)))
                if re.fullmatch(pattern, text) and _dead_after(src, after, slot):
                    indent = _indent(nodes[at])
                    at = _replace(nodes, at, i + 1, f"{indent}{look['r']}._unsetK({look['k']});", src)
        at += 1


_CALL = re.compile(
    rf"^\s*(?P<r>{_PATH})\.(?P<m>_setF|_setS|_setCd)\((?P<k>[^,]+), (?P<a>.+?), (?P<b>false|true)(?:, null)?\);$"
)


def _has_call(call):
    method = "_hasSetS" if call["m"] == "_setS" else "_hasSetF"
    return f"{call['r']}.{method}({call['k']}, {call['a']}, {call['b']})"


def _leading(body):
    """The setter call that opens `body`, with its position."""
    at = _next(body, 0)
    if at < len(body) and isinstance(body[at], str) and (call := _CALL.match(body[at])):
        return at, call
    return None


def _has_set(nodes, root):
    """`exists` followed by a setter in the other branch is one `_hasSet` call."""
    for node in nodes:
        if isinstance(node, Block):
            _has_set(node.body, root)
            for _, body in node.rest:
                _has_set(body, root)
    at = 0
    while at < len(nodes):
        node = nodes[at]
        at += 1
        if not isinstance(node, Block):
            continue
        if stored := _stored_test(nodes, at - 1, root):
            at = stored
            node = nodes[at - 1]
        test = re.match(
            rf"^if \((?P<n>!?)(?P<r>{_PATH})\.fastCheck\.exists\((?P<k>[^()]+)\)\) \{{$", node.head.strip()
        )
        if not test:
            continue
        receiver, key = test["r"], test["k"]
        indent = _indent(node.head)
        copied = re.findall(rf"(?<![\w.]){re.escape(key)} = (shared\d+);", render(root))
        keys = {key, *copied}

        def same(call, receiver=receiver, keys=keys):
            return call and call[1]["r"] == receiver and call[1]["k"] in keys

        other = node.rest[0][1] if len(node.rest) == 1 and node.rest[0][0].strip() == "} else {" else None
        if node.rest and other is None:
            continue
        if test["n"]:
            call = _leading(node.body)
            # A path receiver is loaded again by a handwritten `if (!has) set`.
            if same(call) and "." not in receiver:
                node.head = f"{indent}if (!{_has_call(call[1])}) {{"
                node.body[: call[0] + 1] = _declarations(
                    node.body[: call[0] + 1], render(root), indent + "    "
                )
            continue
        if other is not None:
            call = _leading(other)
            if not same(call):
                continue
            then, remaining = _code(node.body), _code(other[call[0] + 1 :])
            true = len(then) == 1 and re.fullmatch(rf"({_ID}) = true;", then[0])
            if true and remaining == [f"{true[1]} = false;"]:
                start = at - 1
                line = f"{indent}{true[1]} = {_has_call(call[1])};"
                i = _previous(nodes, start - 1)
                declared = [
                    j for j in range(i + 1, start) if re.match(rf"^\s*var {true[1]}: Bool;$", str(nodes[j]))
                ]
                if declared:
                    del nodes[declared[0]]
                    start -= 1
                    line = f"{indent}var {true[1]}: Bool = {_has_call(call[1])};"
                at = _replace(nodes, start, start + 1, line, render(root)) + 1
                continue
            node.head = f"{indent}if ({_has_call(call[1])}) {{"
            other[: call[0] + 1] = _declarations(other[: call[0] + 1], render(root), indent + "    ")
            if not other:
                node.rest = []
            continue
        if _code(node.body) in (["continue;"], ["return;"]) and "." not in receiver:
            i = _next(nodes, at)
            call = i < len(nodes) and isinstance(nodes[i], str) and _CALL.match(nodes[i])
            if call and call["r"] == receiver and call["k"] == key:
                node.head = f"{indent}if ({_has_call(call)}) {{"
                del nodes[i]


def _stored_test(nodes, at, root):
    """Write `x = r.fastCheck.exists(k); if (x)` as one test; returns the new position."""
    test = re.match(rf"^(\s*)if \((!?)({_ID})\) \{{$", nodes[at].head)
    if not test:
        return None
    name = test[3]
    i = _previous(nodes, at - 1)
    while i >= 0 and isinstance(nodes[i], str) and re.match(rf"^\s*var {_ID}: Bool;$", nodes[i]):
        i = _previous(nodes, i - 1)
    if i < 0 or not isinstance(nodes[i], str):
        return None
    look = re.match(rf"^\s*(?:var {name}: Bool = |{name} = )({_PATH})\.exists\(([^()]+)\);$", nodes[i])
    if not look:
        return None
    owner = look[1]
    if not owner.endswith(".fastCheck"):
        copy = re.findall(rf"(?<![\w.]){owner} = ({_PATH})\.fastCheck;", render(root))
        if len(copy) != 1:
            return None
        owner = copy[0] + ".fastCheck"
    src = render(root)
    if not _dead_after(src, len(render(_until(root, nodes, at))) + len(nodes[at].head) + 1, name):
        return None
    nodes[at].head = f"{test[1]}if ({test[2]}{owner}.exists({look[2]})) {{"
    kept = _declarations(nodes[i : i + 1], src, test[1])
    nodes[i : i + 1] = kept
    return at + len(kept)


_NEW_CALL = re.compile(rf"(?P<r>{_PATH})\.(?:_setF|_setS|_setCd|_hasSetF|_hasSetS|_unsetK)\(")


def _temporaries(nodes, root, written):
    """Pass the receiver and the frame count in place, as the inline call wrote them.

    Only calls absent from `written`, the source's own lines, are touched.
    """
    for node in nodes:
        if isinstance(node, Block):
            _temporaries(node.body, root, written)
            for _, body in node.rest:
                _temporaries(body, root, written)
    at = 0
    while at < len(nodes):
        node = nodes[at]
        text = node.head if isinstance(node, Block) else node
        if _NEW_CALL.search(text) and text.strip() not in written:
            at = _substitute(nodes, at, root)
        at += 1


def _definition(nodes, at, name):
    """The last plain assignment of `name` before `at`, across unrelated temporaries only."""
    for i in range(at - 1, max(at - 8, -1), -1):
        node = nodes[i]
        if not isinstance(node, str):
            return None
        if m := re.match(rf"^\s*(?:var {name}(?:: [\w.<>]+)? = |{name} = )(?P<value>.+);$", node):
            return i, m["value"]
        if uses(node, name) and not re.match(rf"^\s*var {name}: [\w.]+;$", node):
            return None
        if not re.match(
            rf"^\s*(?:var {_ID}(?:: [\w.]+)?;|(?:var )?{_ID}(?:: [\w.]+)? = [\w.]+;|$)", node
        ) and not re.match(rf"^\s*(?:var )?{_ID}(?:: Float)? = [^;]*\.baseFps[^;]*;$", node):
            return None
    return None


def _dead_after(src, position, name):
    """Whether every read of `name` after `position` follows a new assignment."""
    rest = src[position:]
    m = re.search(rf"(?<![\w.]){name}(?!\w)", rest)
    if not m:
        return True
    line_start = rest.rfind("\n", 0, m.start()) + 1
    line = rest[line_start : rest.find("\n", m.start()) % (len(rest) + 1)]
    return bool(re.match(rf"^\s*(?:var {name}\b[^=]*(?:;$|= )|{name} = (?!.*(?<![\w.]){name}(?!\w)))", line))


def _substitute(nodes, at, root):
    """Inline the single-use locals that the call at `nodes[at]` reads."""
    first = nodes[at].head if isinstance(nodes[at], Block) else nodes[at]
    opening = _NEW_CALL.search(first)
    assert opening
    held = opening["r"]
    loaded = _definition(nodes, at, held) if re.fullmatch(_ID, held) else None
    # Where the receiver was loaded; only later computations may move past it.
    after = loaded[0] if loaded else len(nodes)
    for _ in range(4):
        node = nodes[at]
        text = node.head if isinstance(node, Block) else node
        call = _NEW_CALL.search(text)
        assert call
        arguments = text[call.end() :]
        # A receiver that the arguments read as well stays in its local.
        names = [call["r"]] if re.fullmatch(_ID, call["r"]) and uses(text, call["r"]) == 1 else []
        names += [
            n
            for n in re.findall(rf"(?<![\w.]){_ID}(?![\w(])", arguments)
            if n not in ("this", "true", "false", "null", "cast")
        ]
        for name in dict.fromkeys(names):
            found = _definition(nodes, at, name)
            if not found:
                continue
            i, value = found
            receiver = name == call["r"]
            computes = bool(re.search(r"\w\(", value))
            if not receiver and computes and i < after:
                continue
            if receiver and not re.fullmatch(_PATH, value):
                continue
            if not receiver and ("Math.random" in value or "new " in value) and uses(text, name) > 1:
                continue
            if not receiver and uses(text, name) != 1:
                continue
            # The local was read before anything else the arguments compute.
            earlier = (
                arguments[: m.start()] if (m := re.search(rf"(?<![\w.]){name}(?!\w)", arguments)) else ""
            )
            if not receiver and (re.search(r"\w\(|[A-Za-z_]\w*\.[A-Za-z_]", earlier) or "cast" in earlier):
                continue
            src = render(root)
            position = len(render(_until(root, nodes, at))) + len(render([node]))
            if not _dead_after(src, position, name):
                continue
            # Nothing between the definition and the call may read the local.
            if any(
                uses(str(n), name)
                for n in nodes[i + 1 : at]
                if not re.match(rf"^\s*var {name}: [\w.]+;$", str(n))
            ):
                continue
            wrapped = value if re.fullmatch(r"[\w.]+|-?[\d.]+", value) or receiver else f"({value})"
            if not receiver and re.search(rf"[(,] ?{name}(?=[,)])", text):
                wrapped = value
            new = re.sub(rf"(?<![\w.]){name}(?!\w)", lambda _: wrapped, text)
            if isinstance(node, Block):
                node.head = new
            else:
                nodes[at] = new
            del nodes[i]
            at -= 1
            after -= i < after
            for j in range(i - 1, -1, -1):
                if re.match(rf"^\s*var {name}: [\w.]+;$", str(nodes[j])) and not uses(render(root), name) > 1:
                    del nodes[j]
                    at -= 1
                    after -= j < after
                    break
            break
        else:
            return at
    return at


def _until(root, target, at):
    """The part of `root` that precedes `target[at]`, for locating it in the text."""
    if root is target:
        return root[:at]
    for i, node in enumerate(root):
        if not isinstance(node, Block):
            continue
        inner = [(node.head, node.body), *node.rest]
        for k, (_, body) in enumerate(inner):
            found = _until(body, target, at)
            if found is not None:
                before = [line for head, b in inner[:k] for line in (head, render(b))]
                return [*root[:i], *before, inner[k][0], *found]
    return None


def _rescope(nodes, name, kind, live=False):
    """Declare `name` at the assignments that reach its reads, block by block.

    Returns False when a read is not preceded by an assignment in its own block
    or an enclosing one, in which case the single declaration has to stay.
    """
    inherited = live
    for i, node in enumerate(nodes):
        # Every switch arm is a scope of its own, whatever lines it spans.
        text = node.head if isinstance(node, Block) else node
        if re.match(r"^\s*(?:case\b.*|default):", text):
            if uses(text, name):
                return False
            live = inherited
        if isinstance(node, Block):
            for head in (node.head, *(head for head, _ in node.rest), node.close or ""):
                if not live and uses(head, name):
                    return False
            for body in (node.body, *(body for _, body in node.rest)):
                if not _rescope(body, name, kind, live):
                    return False
        elif not live and uses(node, name):
            assigned = re.match(rf"^(\s*){name} = (.*);$", node)
            if not assigned or uses(assigned[2], name):
                return False
            nodes[i] = f"{assigned[1]}var {name}{kind} = {assigned[2]};"
            live = True
    return True


def _narrow(src, names):
    """Give the registers that the expansions shared their own short lifetimes."""
    for name in names:
        declarations = re.findall(rf"^ *var {name}(: [^=\n]+);\n", src, re.M)
        if len(declarations) != 1 or len(re.findall(rf"\bvar {name}\b", src)) != 1:
            continue
        root = parse(re.sub(rf"^ *var {name}: [^=\n]+;\n", "", src, count=1, flags=re.M))
        if _rescope(root, name, declarations[0]):
            src = render(root)
    return src


def _constants(src):
    """Write a shared `1000.0` register back into the expansions that divide by it."""
    for name in re.findall(rf"\bvar ({_ID}): Float = 1000\.0;\n", src):
        if len(re.findall(rf"(?<![\w.]){name} = ", src)):
            continue
        src = re.sub(rf"\n *var {name}: Float = 1000\.0;(?=\n)", "", src)
        src = re.sub(rf"(?<![\w.]){name}(?!\w)", "1000.0", src)
    return src


def fold(src):
    result = fold_cooldowns(src)
    if result == src:
        return src
    # Locals that lost an assignment were registers reused by the expansion.
    assigned = rf"(?<![\w.])({_ID}) (?:[-+*/]?= )"
    dropped = collections.Counter(re.findall(assigned, src))
    dropped -= collections.Counter(re.findall(assigned, result))
    return _narrow(result, sorted(dropped))


def fold_cooldowns(src):
    if "fastCheck" not in src:
        return src
    original = src
    root = parse(_constants(src))
    _setters(root, root)
    _unset(root, root)
    _has_set(root, root)
    if render(root) == _constants(original):
        return original
    _temporaries(root, root, {line.strip() for line in original.split("\n")})
    return render(root)


def recover(src, orig, rebuilt, pseudo):
    """Propose setter calls while the rebuilt method still differs."""
    if not orig or not rebuilt or orig == rebuilt:
        return src
    return fold(src)
