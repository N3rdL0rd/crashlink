"""Fold inlined input queries back into calls on their access object.

An action query tests a lock, three pad bindings and three key bindings, and an
axis query repeats that for two directions before it may sum the analog sticks.
The same object also answers whether input is locked, whether a keyboard key is
held, and how far along a long press is. Haxe expands each of these at its call
site, and the decompiler shows the expansion in many shapes: nested or flat lock
tests, repeated bodies, temporaries, or only the condition of an `if`.

The rule therefore compares behaviour, not text. It runs a sequence of sibling
statements, or one condition, symbolically, records every test in order on every
path together with the value left behind, and replaces the text only when that
decision tree is exactly the tree of one query.

The target project must declare the queries as `inline`. Rebuild and compare
every proposal.
"""

import itertools
import re
from typing import Any, Callable, Iterator

from .skills import _QUOTED
from .statements import uses

_ID = r"[A-Za-z_]\w*"
_PATH = rf"{_ID}(?:\.{_ID})*"
_PADS = ("padA", "padB", "padC")
_KEYS = ("primary", "secondary", "third")
_MAX_PATHS = 1500
#: Sibling statements one expansion may spread over.
_SPAN = 6
#: Calls that only read, so dropping them with the expansion changes nothing.
_PURE = {
    "get_bindings",
    "defaultInputsForDir",
    "time",
    "fclamp",
    "getMovementSticks",
    "getCameraSticks",
}

Value = bool | str


class _Unsupported(Exception):
    pass


def _mask(src: str) -> str:
    return _QUOTED.sub(lambda m: '"' + "_" * (len(m[0]) - 2) + '"', src)


# Parsing: the subset of Haxe that the decompiler writes for an expansion.

_TOKEN = re.compile(
    r"\s+|//[^\n]*|/\*.*?\*/|(?P<t>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|"
    r"[A-Za-z_]\w*|\.\.\.|>>>=|>>>|<<=|>>=|==|!=|<=|>=|&&|\|\||->|\+=|-=|\*=|/=|\|=|&=|\+\+|--|<<|>>|\S)",
    re.S,
)
_PRECEDENCE = (
    ("||",),
    ("&&",),
    ("==", "!=", "<", ">", "<=", ">="),
    ("|", "&", "^"),
    ("<<", ">>", ">>>"),
    ("+", "-"),
    ("*", "/"),
    ("%",),
)


class _Parser:
    def __init__(self, text: str):
        self.tokens = [m["t"] for m in _TOKEN.finditer(text) if m["t"]]
        self.at = 0

    def peek(self) -> str:
        return self.tokens[self.at] if self.at < len(self.tokens) else ""

    def next(self) -> str:
        token = self.peek()
        self.at += 1
        return token

    def take(self, token: str) -> bool:
        if self.peek() != token:
            return False
        self.at += 1
        return True

    def expect(self, token: str) -> None:
        if not self.take(token):
            raise _Unsupported(f"expected {token}")

    def statements(self) -> list[Any]:
        out = []
        while self.peek():
            out.append(self.statement())
        return out

    def body(self) -> list[Any]:
        if not self.take("{"):
            return [self.statement()]
        out = []
        while not self.take("}"):
            if not self.peek():
                raise _Unsupported("open block")
            out.append(self.statement())
        return out

    def statement(self) -> Any:
        token = self.peek()
        if token == "{":
            return ("block", self.body())
        if token == "while":
            self.next()
            self.expect("(")
            condition = self.expression()
            self.expect(")")
            return _counted(condition, self.body())
        if self.tokens[self.at + 1 : self.at + 2] == ["++"]:
            name = self.next()
            self.next()
            self.expect(";")
            return ("incr", name)
        if token == "if":
            self.next()
            self.expect("(")
            condition = self.expression()
            self.expect(")")
            then = self.body()
            self.take(";")
            other = self.body() if self.take("else") else []
            return ("if", condition, then, other)
        if token == "for":
            self.next()
            self.expect("(")
            name = self.next()
            self.expect("in")
            over = self.expression()
            self.expect(")")
            return ("for", name, over, self.body())
        if token == "var":
            self.next()
            name = self.next()
            if self.take(":"):
                self.type()
            value = self.expression() if self.take("=") else None
            self.expect(";")
            return ("var", name, value)
        if token in ("do", "switch", "try", "return", "break", "continue", "throw"):
            raise _Unsupported(token)
        target = self.expression()
        for operator in ("=", "+=", "-=", "*=", "/="):
            if self.take(operator):
                value = self.expression()
                self.expect(";")
                return ("assign", target, operator, value)
        self.expect(";")
        return ("expr", target)

    def type(self) -> None:
        depth = 0
        while self.peek():
            token = self.peek()
            if depth == 0 and token in ("=", ";", ")"):
                return
            self.next()
            if token in ("<", "{", "("):
                depth += 1
            elif token in (">", "}", ")"):
                depth -= 1
            elif token in (">>", ">>>"):
                depth -= len(token)

    def expression(self) -> Any:
        condition = self.binary(0)
        if not self.take("?"):
            return condition
        yes = self.expression()
        self.expect(":")
        return ("tern", condition, yes, self.expression())

    def binary(self, level: int) -> Any:
        if level == len(_PRECEDENCE):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek() in _PRECEDENCE[level]:
            operator = self.next()
            left = ("bin", operator, left, self.binary(level + 1))
        return left

    def unary(self) -> Any:
        if self.peek() in ("!", "-"):
            return ("un", self.next(), self.unary())
        value = self.primary()
        while True:
            if self.take("."):
                value = ("field", value, self.next())
            elif self.take("["):
                value = ("index", value, self.expression())
                self.expect("]")
            elif self.take("("):
                arguments = []
                while not self.take(")"):
                    arguments.append(self.expression())
                    self.take(",")
                value = ("call", value, arguments)
            else:
                return value

    def primary(self) -> Any:
        token = self.next()
        if token == "(":
            value = self.expression()
            if self.take(":"):
                self.type()
            self.expect(")")
            return value
        if token == "cast":
            if not self.take("("):
                return self.unary()
            value = self.expression()
            if self.take(","):
                self.type()
            self.expect(")")
            return value
        if token in ("true", "false"):
            return ("lit", token == "true")
        if token == "null" or token[:1].isdigit() or token[:1] in "\"'":
            return ("lit", token)
        if re.fullmatch(_ID, token) and token not in ("new", "function", "untyped"):
            return ("name", token)
        raise _Unsupported(token)


def _counted(condition: Any, body: list[Any]) -> Any:
    """`while (i < a.length) { x = a[i]; i++; ... }` as the `for (x in a)` it was."""
    match condition:
        case ("bin", "<", ("name", index), ("field", over, "length")):
            for at, statement in enumerate(body[1:], 1):
                if statement != ("incr", index):
                    continue
                match body[at - 1]:
                    case ("assign", ("name", name), "=", ("index", source, ("name", i))) if (
                        source == over and i == index
                    ):
                        return ("for", name, over, body[: at - 1] + body[at + 1 :])
    raise _Unsupported("while")


# Symbolic execution.


class _Path:
    """One run: the tests met so far and the outcome chosen for each."""

    def __init__(self, forced: tuple[bool, ...], pending: list[tuple[bool, ...]]):
        self.forced, self.pending = forced, pending
        self.seen: dict[str, bool] = {}
        self.trace: list[tuple[str, bool]] = []

    def atom(self, text: str) -> bool:
        if text not in self.seen:
            index = len(self.trace)
            if index < len(self.forced):
                value = self.forced[index]
            else:
                value = False
                self.pending.append((*(v for _, v in self.trace), True))
            self.seen[text] = value
            self.trace.append((text, value))
        return self.seen[text]

    def truth(self, value: Value) -> bool:
        return value if isinstance(value, bool) else self.atom(value)

    def eq(self, left: str, right: str) -> bool:
        return self.atom("eq(%s, %s)" % tuple(sorted((left, right))))

    def lt(self, left: str, right: str) -> bool:
        return self.atom(f"lt({left}, {right})")


Tree = frozenset[tuple[tuple[tuple[str, bool], ...], Any]]


def _tree(run: Callable[[_Path], Any]) -> Tree:
    pending: list[tuple[bool, ...]] = [()]
    leaves = []
    while pending:
        path = _Path(pending.pop(), pending)
        outcome = run(path)
        leaves.append((tuple(path.trace), outcome))
        if len(leaves) > _MAX_PATHS:
            raise _Unsupported("too many paths")
    return frozenset(leaves)


def _term(value: Value) -> str:
    return value if isinstance(value, str) else "true" if value else "false"


def _nodes(tree: Any) -> Iterator[tuple[Any, ...]]:
    """Every tagged node below `tree`."""
    if isinstance(tree, list):
        for child in tree:
            yield from _nodes(child)
    elif isinstance(tree, tuple):
        yield tree
        for child in tree[1:]:
            yield from _nodes(child)


def _read(body: list[Any]) -> list[str]:
    return sorted({node[1] for node in _nodes(body) if node[0] == "name"})


def _added(body: list[Any]) -> list[str]:
    """Names used as the running side of an addition."""
    out: dict[str, None] = {}
    for node in _nodes(body):
        match node:
            case ("assign", ("name", name), "+=", _) | ("bin", "+", ("name", name), _):
                out[name] = None
    return list(out)


class _Run:
    def __init__(self, path: _Path, loops: dict[Any, tuple[str, str, str]]):
        self.path, self.loops = path, loops
        self.env: dict[str, Value] = {}

    def execute(self, statements: list[Any]) -> None:
        for statement in statements:
            kind = statement[0]
            if kind == "if":
                self.execute(statement[2] if self.path.truth(self.value(statement[1])) else statement[3])
            elif kind == "block":
                self.execute(statement[1])
            elif kind == "var":
                if statement[2] is not None:
                    self.env[statement[1]] = self.value(statement[2])
                else:
                    self.env.pop(statement[1], None)
            elif kind == "assign":
                _, target, operator, expression = statement
                if target[0] != "name":
                    raise _Unsupported("store")
                value = self.value(expression)
                if operator != "=":
                    value = f"({_term(self.env.get(target[1], target[1]))} {operator[0]} {_term(value)})"
                self.env[target[1]] = value
            elif kind == "incr":
                self.env[statement[1]] = f"({_term(self.env.get(statement[1], statement[1]))} + 1)"
            elif kind == "for":
                self.loop(*statement[1:])
            else:
                value = statement[1]
                if value[0] != "call" or value[1][0] != "field" or value[1][2] not in _PURE:
                    raise _Unsupported("effect")
                self.value(value)

    def loop(self, name: str, over: Any, body: list[Any]) -> None:
        """A stick loop: check the body separately and record only its sum."""
        sticks = _term(self.value(over))
        key = (id(body), tuple((n, self.env[n]) for n in _read(body) if n in self.env))
        if key not in self.loops:
            self.loops[key] = self.summed(name, body)
        total, gc, zone = self.loops[key]
        self.env[total] = f"sum({sticks}, {zone}, {gc}, {_term(self.env.get(total, total))})"

    def summed(self, name: str, body: list[Any]) -> tuple[str, str, str]:
        """The variable each pass leaves one stick value larger, and what is read."""
        outer = dict(self.env)
        for total in _added(body):

            def one(path: _Path, total: str = total) -> str:
                run = _Run(path, {})
                run.env = {**outer, name: "STICK", total: "SUM"}
                run.execute(body)
                return _term(run.env[total])

            tree = _tree(one)
            if all(leaf.startswith("(SUM + ") for _, leaf in tree) and (stick := _stick_of(tree)):
                return total, *stick
        raise _Unsupported("loop body")

    def value(self, node: Any) -> Value:
        kind = node[0]
        if kind == "lit":
            return node[1]
        if kind == "name":
            return self.env.get(node[1], node[1])
        if kind == "field":
            text = f"{_term(self.value(node[1]))}.{node[2]}"
            return "GamePad.MAPPING" if text.endswith("GamePad.MAPPING") else text
        if kind == "index":
            return f"{_term(self.value(node[1]))}[{_term(self.value(node[2]))}]"
        if kind == "tern":
            return self.value(node[2] if self.path.truth(self.value(node[1])) else node[3])
        if kind == "un":
            if node[1] == "!":
                return not self.path.truth(self.value(node[2]))
            return f"-{_term(self.value(node[2]))}"
        if kind == "call":
            return self.call(node[1], node[2])
        _, operator, a, b = node
        if operator == "&&":
            return self.path.truth(self.value(a)) and self.path.truth(self.value(b))
        if operator == "||":
            return self.path.truth(self.value(a)) or self.path.truth(self.value(b))
        left, right = _term(self.value(a)), _term(self.value(b))
        match operator:
            case "==":
                return self.path.eq(left, right)
            case "!=":
                return not self.path.eq(left, right)
            case "<":
                return self.path.lt(left, right)
            case ">":
                return self.path.lt(right, left)
            case ">=":
                return not self.path.lt(left, right)
            case "<=":
                return not self.path.lt(right, left)
        return f"({left} {operator} {right})"

    def call(self, function: Any, arguments: list[Any]) -> Value:
        if function[0] != "field":
            raise _Unsupported("call")
        owner, name = _term(self.value(function[1])), function[2]
        text = f"{owner}.{name}({', '.join(_term(self.value(a)) for a in arguments)})"
        if name in ("padIsDown", "padIsPressed") or owner == "hxd.Key" and name.startswith("is"):
            return self.path.atom(text)
        # Sticks already read through a call: `gc.<read>(stick, limit)`.
        if name not in _PURE and not (len(arguments) == 2 and self.value(arguments[0]) == "STICK"):
            raise _Unsupported(name)
        return text


# The queries, written as the helpers evaluate them.


def _clamped(o: _Path, zone: str) -> str:
    if o.eq(zone, "null"):
        return "-1.0"
    if o.lt(zone, "0.0"):
        return "0.0"
    return "1.0" if o.lt("1.0", zone) else zone


def _stick_value(o: _Path, gc: str, zone: str) -> str:
    limit = _clamped(o, zone)
    if o.eq(f"{gc}.device", "null"):
        return "(SUM + 0.0)"
    index = "GamePad.MAPPING[STICK]"
    inside = o.lt("-1", index) and o.lt(index, f"{gc}.device.values.length")
    value = f"{gc}.device.values[{index}]" if inside else "0.0"
    dead = f"{gc}.deadZone" if o.lt(limit, "0.0") else limit
    return f"(SUM + {'0.0' if o.lt(f'-{dead}', value) and o.lt(value, dead) else value})"


def _stick_of(tree: Tree) -> tuple[str, str] | None:
    """The pad and dead zone read by a loop body that sums `stickValue`."""
    text = "\n".join(atom for trace, _ in tree for atom, _ in trace)
    compared = re.findall(rf"^eq\((?:null, )?({_PATH})(?:, null)?\)$", text, re.M)
    zones = {name for name in compared if not name.endswith(".device")}
    pads = set(re.findall(rf"^eq\((?:null, )?({_PATH})\.device(?:, null)?\)$", text, re.M))
    if len(zones) == 1:
        zone = zones.pop()
        if len(pads) == 1:
            gc = pads.pop()
            if tree == _tree(lambda o: _stick_value(o, gc, zone)):
                return gc, zone
            return None
        # The read is already a call, and only its limit is still expanded.
        calls = {re.fullmatch(rf"\(SUM \+ ({_PATH})\.{_ID}\(STICK, .*\)\)", leaf) for _, leaf in tree}
        if None in calls or len(owners := {c[1] for c in calls if c}) != 1:
            return None
        for _, leaf in tree:
            if not leaf.endswith((f", {zone}))", ", -1.0))")):
                return None
        return owners.pop(), zone
    return None


def _locked(o: _Path, access: str) -> bool:
    parent = f"{access}.parent"
    return (
        o.atom(f"{access}.manualLock")
        or o.atom(f"{parent}.isLocked")
        or (not o.eq(f"{parent}.exclusiveId", "null") and not o.eq(f"{parent}.exclusiveId", f"{access}.id"))
        or o.lt("Sys.time()", f"{parent}.suspendTimer")
    )


def _pad(o: _Path, parent: str, test: str, key: str) -> bool:
    return o.atom(f"{parent}.padIs{test}({key})")


def _pads(o: _Path, parent: str, test: str, action: str) -> bool:
    return any(_pad(o, parent, test, f"{parent}.get_bindings().{name}[{action}]") for name in _PADS)


def _keys(o: _Path, parent: str, test: str, action: str, mask: str, guard: bool) -> bool:
    for name in _KEYS:
        key = f"{parent}.get_bindings().{name}[{action}]"
        if not o.eq(f"({parent}.mode & {mask})", "0") and not (guard and o.lt(key, "0")):
            if o.atom(f"hxd.Key.is{test}({key})"):
                return True
    return False


def _button(o: _Path, parent: str, test: str, action: str, mask: str, guard: bool, direction: bool) -> bool:
    if _pads(o, parent, test, action) or _keys(o, parent, test, action, mask, guard):
        return True
    return direction and any(
        _pad(o, parent, test, f"{parent}.defaultInputsForDir({action})[{i}]") for i in (0, 1)
    )


def _held(o: _Path, parent: str, action: str, mask: str, guard: bool, pads_first: bool) -> bool:
    if pads_first:
        return _pads(o, parent, "Down", action) or _keys(o, parent, "Down", action, mask, guard)
    return _keys(o, parent, "Down", action, mask, guard) or _pads(o, parent, "Down", action)


def _keyboard(o: _Path, access: str, test: str, key: str, mask: str) -> bool:
    if _locked(o, access) or o.eq(f"({access}.parent.mode & {mask})", "0"):
        return False
    return o.atom(f"hxd.Key.is{test}({key})")


def _long_press(o: _Path, parent: str, action: str) -> str:
    """How far a held button is between a short press and a long one."""
    held = f"{parent}.pressTimers[{action}]"
    if o.lt("0", f"{parent}.framePresses[{action}]") or o.lt(held, "0.0"):
        return "0.0"
    short, long = "tool.Controller.SHORT_PRESS", "tool.Controller.LONG_PRESS"
    ratio = f"(((Sys.time() - {held}) - {short}) / ({long} - {short}))"
    if o.lt(ratio, "0.0"):
        return "0.0"
    return "1.0" if o.lt("1.0", ratio) else ratio


def _press_queries(access: list[str], atoms: str) -> Iterator[tuple[str, str, Callable[[_Path], Any]]]:
    """Queries on the press timers of one action."""
    found = _unique(rf"({_PATH})\.framePresses\[([^\][]+)\]", atoms)
    if len(found) != 1:
        return
    parent, action = found[0]
    if not access:
        yield f"{parent}.getLongPressRatio({action})", "Float", lambda o: _long_press(o, parent, action)
        return
    who = access[0]
    if parent != f"{who}.parent":
        return
    frame = f"{parent}.framePresses[{action}]"
    yield f"{who}.isLongPressed({action})", "Bool", lambda o: not _locked(o, who) and o.eq(frame, "2")
    yield (
        f"{who}.isLongPressing({action})",
        "Bool",
        lambda o: not _locked(o, who) and o.lt("0.0", _long_press(o, parent, action)),
    )
    yield (
        f"{who}.getLongPressRatio({action})",
        "Float",
        lambda o: "0.0" if _locked(o, who) else _long_press(o, parent, action),
    )


def _unique(pattern: str, text: str) -> list[str]:
    return list(dict.fromkeys(re.findall(pattern, text, re.M)))


def _queries(tree: Tree) -> Iterator[tuple[str, str, Callable[[_Path], Any]]]:
    """Queries that could produce `tree`: the call, its result type and its own run."""
    atoms = "\n".join(dict.fromkeys(atom for trace, _ in sorted(tree) for atom, _ in trace))
    access = _unique(rf"^({_PATH})\.manualLock$", atoms)
    actions = _unique(r"\.(?:padA|padB|padC|primary|secondary|third)\[([^\][]+)\]", atoms)
    tests = _unique(r"(?:padIs|hxd\.Key\.is)(Down|Pressed)\(", atoms)
    masks = _unique(rf"\.mode & ({_PATH})\)", atoms)
    guard = re.search(r"^lt\([^\n]*\.(?:primary|secondary|third)\[[^\n]*, 0\)$", atoms, re.M) is not None
    parents = _unique(rf"^({_PATH})\.padIs(?:Down|Pressed)\(", atoms)

    if ".framePresses[" in atoms:
        if len(access) <= 1 and not actions and not tests:
            yield from _press_queries(access, atoms)
        return
    keys = _unique(r"^hxd\.Key\.is(?:Down|Pressed)\(([^()\[\]]+)\)$", atoms)
    if (
        len(access) == 1
        and len(keys) == 1
        and len(tests) == 1
        and len(masks) == 1
        and not actions
        and not parents
    ):
        lock, key, test, mask = access[0], keys[0], tests[0], masks[0]
        yield f"{lock}.isKeyboard{test}({key})", "Bool", lambda o: _keyboard(o, lock, test, key, mask)
        return
    if len(access) == 1 and not actions and not keys:
        lock = access[0]
        yield f"!{lock}.isInputLocked()", "Bool", lambda o: not _locked(o, lock)
        yield f"{lock}.isInputLocked()", "Bool", lambda o: _locked(o, lock)
        return
    if len(masks) != 1 or len(tests) != 1 or len(parents) != 1 or len(access) > 1:
        return
    # Without a lock nothing but the guarded key test marks a query.
    if not access and not guard:
        return
    mask, test, parent = masks[0], tests[0], parents[0]
    who = access[0] if access else None
    if who and parent != f"{who}.parent":
        return
    owner = who or parent

    if len(actions) == 1:
        action = actions[0]
        for direction in (False, True):

            def button(o: _Path, direction: bool = direction) -> bool:
                if who and _locked(o, who):
                    return False
                return _button(o, parent, test, action, mask, guard, direction)

            yield f"{owner}.is{test}{'Dir' if direction else ''}({action})", "Bool", button
        return

    if len(actions) != 2 or not who or test != "Down":
        return
    leaves = "\n".join(str(leaf) for _, leaf in tree)
    scales = _unique(rf"^\(-1\.0 \* ({_PATH})\)$", leaves)
    if len(scales) != 1:
        return
    back, forward, scale = *actions, scales[0]
    analog = _unique(
        rf"^\(sum\((.*), ({_PATH}), {re.escape(who)}\.parent\.gc, 0\.0\) \* {re.escape(scale)}\)$", leaves
    )
    for pads_first, checked in itertools.product((False, True), (True, False)):

        def axis(o: _Path, pads_first: bool = pads_first, checked: bool = checked) -> str:
            if _locked(o, who):
                return "0.0"
            if _held(o, parent, back, mask, guard, pads_first):
                return f"(-1.0 * {scale})"
            if _held(o, parent, forward, mask, guard, pads_first):
                return f"(1.0 * {scale})"
            if not analog:
                return "0.0"
            if checked and o.eq(f"{parent}.gc", "null"):
                return "0.0"
            sticks, zone = analog[0]
            return f"(sum({sticks}, {zone}, {parent}.gc, 0.0) * {scale})"

        if not analog:
            yield f"{who}.digitalAxis({back}, {forward}, {scale})", "Float", axis
        elif len(analog) == 1:
            yield (
                f"{who}.axisValue({back}, {forward}, {analog[0][0]}, {analog[0][1]}, {scale})",
                "Float",
                axis,
            )


# Rewriting.


def _close(masked: str, start: int) -> int | None:
    """The index of the brace closing the block that contains `start`."""
    depth = 0
    for m in re.compile(r"[{}]").finditer(masked, start):
        depth += 1 if m[0] == "{" else -1
        if depth < 0:
            return m.start()
    return None


def _statement_end(masked: str, start: int) -> int | None:
    """Where the statement that begins the line at `start` ends."""
    newline = masked.find("\n", start)
    line = masked[start : len(masked) if newline < 0 else newline].rstrip()
    if not line.endswith("{"):
        return start + len(line) if line.endswith(";") else None
    at = start + len(line)
    while True:
        end = _close(masked, at)
        if end is None:
            return None
        other = re.compile(r"\} else (?:if [^\n]*)?\{").match(masked, end)
        if not other:
            return end + 1
        at = other.end()


def _successors(masked: str, end: int) -> str:
    """The text that can run after `end`, without the sibling branches of its blocks."""
    out, at, depth = [], end, 0
    braces = re.compile(r"[{}]")
    while m := braces.search(masked, at):
        out.append(masked[at : m.end()])
        at = m.end()
        depth += 1 if m[0] == "{" else -1
        if depth < 0:
            depth = 0
            while other := re.compile(r" else (?:if [^\n]*)?\{").match(masked, at):
                close = _close(masked, other.end())
                if close is None:
                    break
                at = close + 1
    out.append(masked[at:])
    return "".join(out)


def _live(after: str, name: str) -> bool:
    first = re.search(rf"(?<![\w.]){name}\b(?P<write> = |: )?", after)
    return first is not None and not first["write"]


def _constant(name: str, before: str) -> str:
    """The literal a local was declared with, so the call can take it directly."""
    if declared := re.findall(rf"\bvar {re.escape(name)}: Int = (-?\d+);", before):
        return declared[-1]
    return name


def _declared(statements: list[Any], names: dict[str, None], inner: set[str]) -> None:
    """Every local the statements write, and those they declare, in order."""
    for statement in statements:
        kind = statement[0]
        if kind == "var":
            names[statement[1]] = None
            inner.add(statement[1])
        elif kind == "assign" and statement[1][0] == "name":
            names[statement[1][1]] = None
        elif kind == "if":
            _declared(statement[2], names, inner)
            _declared(statement[3], names, inner)
        elif kind == "block":
            _declared(statement[1], names, inner)
        elif kind == "for":
            inner.add(statement[1])
            _declared(statement[3], names, inner)


def _query(text: str, after: str, before: str) -> tuple[str, str, str, set[str], list[str]] | None:
    """The call that `text` expands: result, call, type, inner locals and all written."""
    declarations = _aliases(text, before)
    outside = set(re.findall(rf"\bvar ({_ID}) =", declarations))
    text = declarations + text
    try:
        statements = _Parser(text).statements()
    except (_Unsupported, IndexError, RecursionError):
        return None
    written: dict[str, None] = {}
    inner: set[str] = set()
    _declared(statements, written, inner)
    results = [name for name in written if name not in outside and _live(after, name)]
    if len(results) != 1:
        return None
    result = results[0]
    loops: dict[Any, tuple[str, str, str]] = {}

    def run(path: _Path) -> Value:
        state = _Run(path, loops)
        state.execute(statements)
        return state.env.get(result, result)

    try:
        tree = _tree(run)
        for call, kind, expected in _queries(tree):
            if _tree(expected) == tree:
                call = re.sub(rf"(?<=[(, ]){_ID}(?=[,)])", lambda m: _constant(m[0], text + before), call)
                return result, call, kind, inner - outside, list(written)
    except (_Unsupported, RecursionError):
        return None
    return None


_TESTED = re.compile(r"\.padIs(?:Down|Pressed)\(|hxd\.Key\.is")
_START = re.compile(
    r"^(?P<i> +)(?:if \(|var |[\w.]+ = )[^\n]*(?:\.manualLock\b|\.padIs(?:Down|Pressed)\(|\.framePresses\[)",
    re.M,
)


def _unalias(src: str, at: int, name: str, text: str) -> tuple[str, int]:
    """Drop a `.parent` local that only the replaced expansion read."""
    declaration = rf"^ +var {name}(?:: [\w.<>]+)? = {_PATH}\.parent;\n"
    if uses(_mask(src), name) != 1 or not re.search(declaration, src, re.M):
        return src, at
    src = re.sub(declaration, "", src, flags=re.M)
    return src, src.find(text) + len(text)


def _redeclare(text: str, names: set[str], region: str, before: str, after: str, pad: str) -> str:
    """`text`, keeping the declarations of `region` that later code still writes to."""
    masked = _mask(after)
    for name in sorted(names):
        declaration = re.search(rf"\bvar {name}(: [\w.<>]+)?", region)
        if declaration and uses(masked, name) and not re.search(rf"\bvar {name}\b", before):
            text = f"{pad}var {name}{declaration[1] or ''};\n{text}"
    return text


def _rewrite(
    src: str, m: re.Match[str], end: int, found: tuple[str, str, str, set[str], list[str]]
) -> tuple[str, int]:
    result, call, kind, inner, written = found
    pad, before, after, region = m["i"], src[: m.start()], src[end:], src[m.start() : end]
    masked = _mask(src)
    declared = None
    for declared in re.finditer(rf"^{pad}var {re.escape(result)}: {kind};\n", before, re.M):
        pass
    # Joining the declaration is only possible while nothing reads it in between.
    if declared and not uses(masked[declared.end() : m.start()], result):
        before = before[: declared.start()] + before[declared.end() :]
        text = f"{pad}var {result}: {kind} = {call};"
    elif result in inner:
        text = f"{pad}var {result}: {kind} = {call};"
    else:
        text = f"{pad}{result} = {call};"
    text = _redeclare(text, inner - {result}, region, before, after, pad)
    at = len(before) + len(text)
    src = before + text + after
    for name in dict.fromkeys(re.findall(rf"(?<![\w.]){_ID}(?=\.)", region)):
        src, at = _unalias(src, at, name, text)
    for name in written:
        if uses(_mask(src), name) == 1:
            src, removed = re.subn(rf"^ +var {name}: [\w.<>]+;\n", "", src, flags=re.M)
            if removed:
                at = src.find(text) + len(text)
    return src, at


def _ends(masked: str, m: re.Match[str]) -> list[int]:
    """Where the region at `m` may stop: after each of the next sibling statements, longest first."""
    ends: list[int] = []
    at = m.start()
    # An `if` is complete in itself; a lock read into a variable continues below.
    span = 1 if m[0].lstrip().startswith("if ") else _SPAN
    while len(ends) < span:
        end = _statement_end(masked, at)
        if end is None:
            break
        ends.append(end)
        following = re.compile(rf"\n{m['i']}(?=[^ }}\n])").match(masked, end)
        if not following:
            break
        at = end + 1
    return ends[::-1]


def _aliases(text: str, before: str) -> str:
    """Declare in `text` the locals that stand for an access's `parent` beforehand."""
    declarations = []
    for name in dict.fromkeys(re.findall(rf"(?<![\w.]){_ID}(?=\.)", text)):
        if re.search(rf"\bvar {name}\b", text):
            continue
        last = None
        for last in re.finditer(rf"(?<![\w.]){name}(?:: [\w.<>]+)? = ([^;\n]+);", before):
            pass
        if last and re.fullmatch(rf"{_PATH}\.parent", last[1]):
            declarations.append(f"var {name} = {last[1]};\n")
    return "".join(declarations)


def _condition(src: str, m: re.Match[str], end: int) -> tuple[str, int] | None:
    """Fold a query that is only the condition of the `if` at `m`."""
    masked = _mask(src)
    newline = masked.find("\n", m.start())
    line = src[m.start() : newline]
    if not line.startswith(f"{m['i']}if (") or not line.endswith(") {"):
        return None
    start, stop = m.start() + len(m["i"]) + 4, newline - 3
    before = src[: m.start()]
    text = f"_ = {src[start:stop]};"
    found = _query(text, "_;", before)
    if not found or found[2] != "Bool":
        return None
    # A lock test beside unmatched key tests is a query this rule could not read.
    if found[1].endswith("isInputLocked()") and _TESTED.search(src, stop, end):
        return None
    return src[:start] + found[1] + src[stop:], start + len(found[1])


def fold(src: str) -> str:
    at = 0
    while m := _START.search(src, at):
        at = m.end()
        masked = _mask(src)
        ends = _ends(masked, m)
        for end in ends:
            before = src[: m.start()]
            text = src[m.start() : end]
            found = _query(text, _successors(masked, end), before)
            if found:
                src, at = _rewrite(src, m, end, found)
                break
        else:
            if ends and (folded := _condition(src, m, ends[-1])):
                src, at = folded
    return src


def recover(src: str, orig: list[str], rebuilt: list[str], pseudo: str) -> str:
    """Propose input queries while the rebuilt method still differs."""
    marks = (".manualLock", ".padIs", ".framePresses[")
    if not any(mark in src for mark in marks) or not orig or orig == rebuilt:
        return src
    return fold(src)
