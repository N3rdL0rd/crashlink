"""Fold hand-expanded entity and level geometry back into the inline calls.

The expanded bodies reach the decompiler in many shapes: one boolean expression,
nested ``if`` statements with temporaries, negated arms or a joined local. The
shapes are therefore not matched as text. Each candidate is parsed and evaluated
over its atomic tests, and it is folded only when its truth table is the one of
the helper.

``isOnGround`` is ``_level != null && map != null && (supported ? true :
slopes && map.isSlope(cx, cy))``. The original proves it: the shared ``true``
block follows the slope test, which an expanded ``supported || slope`` never
produces.

Conditions that the source tests in front of an ``if`` tree stay in front of the
call.

Distances are matched the same way, by the value that a statement computes:

* ``distCase`` and ``distCaseSqr`` measure in cells, from the point half a height
  above the feet; ``distPx`` and ``distPxSqr`` measure in pixels between
  ``(getFootX(), getCenterY())``. All four give 99999.0 for a missing entity.
* ``dirTo`` is ``e == null ? dir : (getFootX() > e.getFootX() ? -1 : 1)``.

The target project must declare these ``Entity`` methods and ``LevelMap.isSlope``
as ``inline``. Rebuild and compare every proposal.
"""

import itertools
import re

_CLOSURE = re.compile(r"\bfunction\s*\(|(?:\)|\b\w+) -> ")
_TOKEN = re.compile(
    r"""(?P<space>\s+|//[^\n]*|/\*[\s\S]*?\*/)
    |(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
    |(?P<number>\d+\.\d+(?:[eE]-?\d+)?|0x[0-9a-fA-F]+|\d+)
    |(?P<name>[A-Za-z_]\w*)
    |(?P<op>>>>=|>>>|<<=|>>=|\.\.\.|->|==|!=|<=|>=|&&|\|\||<<|>>|\+\+|--|\+=|-=|\*=|/=|\|=|&=|[-+*/%<>=!&|^~?:.,;(){}\[\]@#$])""",
    re.X,
)
# Binary operators from loosest to tightest binding.
_LEVELS = (("||",), ("&&",), ("==", "!=", "<", "<=", ">", ">="), ("&", "|", "^"), ("+", "-"), ("*", "/", "%"))


class _Unsupported(Exception):
    pass


def _tokens(src):
    out = []
    at = 0
    while at < len(src):
        m = _TOKEN.match(src, at)
        if not m:
            raise _Unsupported("character")
        if m.lastgroup != "space":
            out.append((m[0], m.start(), m.end()))
        at = m.end()
    return out


class _Node:
    """A parsed expression or statement and its token range."""

    __slots__ = ("kind", "value", "kids", "start", "end")

    def __init__(self, kind, value, kids, start, end):
        self.kind, self.value, self.kids, self.start, self.end = kind, value, kids, start, end


class _Parser:
    """The part of Haxe that pure condition code is written in."""

    def __init__(self, tokens):
        self.tokens = tokens

    def text(self, i):
        return self.tokens[i][0] if i < len(self.tokens) else ""

    def expect(self, i, text):
        if self.text(i) != text:
            raise _Unsupported(text)
        return i + 1

    def statement(self, i):
        word = self.text(i)
        if word == "{":
            return self.block(i)
        if word == "if":
            cond = self.expression(self.expect(i + 1, "("))
            yes = self.statement(self.expect(cond.end, ")"))
            no, end = None, yes.end
            if self.text(end) == "else":
                no = self.statement(end + 1)
                end = no.end
            return _Node("if", None, (cond, yes, no), i, end)
        if word == "var":
            name, j = self.text(i + 1), i + 2
            if self.text(j) == ":":
                j = self.type(j + 1)
            value = None
            if self.text(j) == "=":
                value = self.expression(j + 1)
                j = value.end
            return _Node("var", name, (value,), i, self.expect(j, ";"))
        target = self.expression(i)
        j = target.end
        op = self.text(j)
        if op in ("=", "+=", "-=", "*=") and target.kind == "name":
            value = self.expression(j + 1)
            if op != "=":
                value = _Node("binary", op[0], (target, value), i, value.end)
            return _Node("set", target.value, (value,), i, self.expect(value.end, ";"))
        return _Node("expression", None, (target,), i, self.expect(j, ";"))

    def block(self, i):
        j, body = self.expect(i, "{"), []
        while self.text(j) != "}":
            body.append(self.statement(j))
            j = body[-1].end
        return _Node("block", None, tuple(body), i, j + 1)

    def type(self, i):
        """Skip a type annotation: a path with optional parameters."""
        depth = 0
        while i < len(self.tokens):
            word = self.text(i)
            if depth == 0 and word in ("=", ";", ")", ","):
                return i
            depth += (
                word.count("<") - (word.count(">") if word != "->" else 0) + word.count("{") - word.count("}")
            )
            i += 1
        raise _Unsupported("type")

    def expression(self, i):
        cond = self.binary(i, 0)
        if self.text(cond.end) != "?":
            return cond
        yes = self.expression(cond.end + 1)
        no = self.expression(self.expect(yes.end, ":"))
        return _Node("ternary", None, (cond, yes, no), i, no.end)

    def binary(self, i, level):
        if level == len(_LEVELS):
            return self.unary(i)
        left = self.binary(i, level + 1)
        while self.text(left.end) in _LEVELS[level]:
            op = self.text(left.end)
            right = self.binary(left.end + 1, level + 1)
            left = _Node("binary", op, (left, right), i, right.end)
        return left

    def unary(self, i):
        word = self.text(i)
        if word in ("!", "-"):
            operand = self.unary(i + 1)
            return _Node("unary", word, (operand,), i, operand.end)
        return self.postfix(i)

    def postfix(self, i):
        node = self.primary(i)
        while True:
            j = node.end
            if self.text(j) == ".":
                node = _Node("field", self.text(j + 1), (node,), i, j + 2)
            elif self.text(j) == "[":
                index = self.expression(j + 1)
                node = _Node("index", None, (node, index), i, self.expect(index.end, "]"))
            elif self.text(j) == "(":
                arguments, j = [], j + 1
                while self.text(j) != ")":
                    arguments.append(self.expression(j))
                    j = arguments[-1].end
                    if self.text(j) != ")":
                        j = self.expect(j, ",")
                node = _Node("call", None, (node, *arguments), i, j + 1)
            else:
                return node

    def primary(self, i):
        word = self.text(i)
        if word == "(":
            if self.text(i + 1) == "{":
                body = self.value_block(i + 1)
                return _Node("paren", None, (body,), i, self.expect(body.end, ")"))
            inner = self.expression(i + 1)
            j = inner.end
            if self.text(j) == ":":
                j = self.type(j + 1)
            return _Node("paren", None, (inner,), i, self.expect(j, ")"))
        if word == "{":
            return self.value_block(i)
        if re.match(r"[\"'\d]", word):
            return _Node("literal", word, (), i, i + 1)
        if not re.match(r"[A-Za-z_]", word) or word in ("new", "function", "switch", "for", "while", "cast"):
            raise _Unsupported(word)
        return _Node("name", word, (), i, i + 1)

    def value_block(self, i):
        """``{ statements; value; }``."""
        j, body = self.expect(i, "{"), []
        while self.text(j) != "}":
            body.append(self.statement(j))
            j = body[-1].end
        if not body or body[-1].kind != "expression":
            raise _Unsupported("value")
        return _Node("value", None, (body[-1].kids[0], *body[:-1]), i, j + 1)


# --- Evaluation ----------------------------------------------------------------------------
# A value is ("atom", text), ("const", bool), ("not", v), ("and", a, b), ("or", a, b),
# ("if", c, a, b) or ("unset",). Only atoms and conditionals of atoms have a text.

_UNSET = ("unset",)
_TRUE, _FALSE = ("const", True), ("const", False)


def _text(value):
    if value[0] == "atom":
        return value[1]
    if value[0] == "const":
        return "true" if value[1] else "false"
    if value[0] == "if":
        cond, yes, no = value[1:]
        a, b = _text(yes), _text(no)
        c = _text(cond)
        # ``o._level == null ? null : o._level.map`` reads the map of the level.
        if a == "null" and c == f"{b.rsplit('.', 1)[0]} == null":
            return b
        if b == "null" and c == f"{a.rsplit('.', 1)[0]} != null":
            return a
        return f"({c} ? {a} : {b})"
    if value[0] == "not":
        return f"!({_text(value[1])})"
    if value[0] in ("and", "or"):
        return f"({_text(value[1])} {'&&' if value[0] == 'and' else '||'} {_text(value[2])})"
    raise _Unsupported("unset")


def _atom(text):
    if text in ("true", "false"):
        return _TRUE if text == "true" else _FALSE
    return ("atom", text)


def _value(node, env):
    kind = node.kind
    if kind in ("literal", "name"):
        return env.get(node.value) or _atom(node.value) if kind == "name" else _atom(node.value)
    if kind == "paren":
        return _value(node.kids[0], env)
    if kind == "value":
        inner = dict(env)
        for statement in node.kids[1:]:
            _run(statement, inner)
        return _value(node.kids[0], inner)
    if kind == "ternary":
        cond, yes, no = (_value(k, env) for k in node.kids)
        return ("if", cond, yes, no)
    if kind == "unary":
        operand = _value(node.kids[0], env)
        return ("not", operand) if node.value == "!" else _atom(f"-{_text(operand)}")
    if kind == "field":
        return _atom(f"{_text(_value(node.kids[0], env))}.{node.value}")
    if kind == "index":
        array, at = (_text(_value(k, env)) for k in node.kids)
        return _atom(f"{array}[{at}]")
    if kind == "call":
        callee = _text(_value(node.kids[0], env))
        return _atom(f"{callee}({', '.join(_text(_value(k, env)) for k in node.kids[1:])})")
    left, right = (_value(k, env) for k in node.kids)
    if node.value in ("&&", "||"):
        return ("and" if node.value == "&&" else "or", left, right)
    level = next(k for k, ops in enumerate(_LEVELS) if node.value in ops)
    a, b = _operand(left, level), _operand(right, level + 1)
    if node.value == "!=":
        return ("not", _atom(f"{a} == {b}"))
    # ``a < b`` and ``!(a >= b)`` agree on the integers of a bounds test.
    return ("atom", f"{a} {node.value} {b}", level)


def _operand(value, level):
    """The text of ``value``, parenthesized when it binds looser than ``level``."""
    text = _text(value)
    return f"({text})" if value[0] == "atom" and len(value) == 3 and value[2] < level else text


def _choose(cond, yes, no):
    """``cond ? yes : no`` without the tests that ``cond`` has already decided."""
    while yes[0] == "if" and yes[1] == cond:
        yes = yes[2]
    while no[0] == "if" and no[1] == cond:
        no = no[3]
    return ("if", cond, yes, no)


def _run(statement, env):
    kind = statement.kind
    if kind == "var":
        env[statement.value] = _value(statement.kids[0], env) if statement.kids[0] else _UNSET
    elif kind == "set":
        if statement.value not in env:
            env[statement.value] = _UNSET
        env[statement.value] = _value(statement.kids[0], env)
    elif kind == "block":
        for child in statement.kids:
            _run(child, env)
    elif kind == "if":
        cond = _value(statement.kids[0], env)
        yes, no = dict(env), dict(env)
        _run(statement.kids[1], yes)
        if statement.kids[2]:
            _run(statement.kids[2], no)
        for name in yes.keys() | no.keys():
            a, b = yes.get(name, _UNSET), no.get(name, _UNSET)
            env[name] = a if a == b else _choose(cond, a, b)
    else:
        raise _Unsupported(kind)


def _atoms(value, out):
    if value[0] == "atom":
        out.setdefault(value[1])
    else:
        for child in value[1:]:
            if isinstance(child, tuple):
                _atoms(child, out)
    return out


def _truth(value, row):
    kind = value[0]
    if kind == "atom":
        return row[value[1]]
    if kind == "const":
        return value[1]
    if kind == "not":
        inner = _truth(value[1], row)
        return None if inner is None else not inner
    if kind == "and":
        first = _truth(value[1], row)
        return first and _truth(value[2], row)
    if kind == "or":
        first = _truth(value[1], row)
        return True if first else None if first is None else _truth(value[2], row)
    if kind == "if":
        cond = _truth(value[1], row)
        return None if cond is None else _truth(value[2 if cond else 3], row)
    return None


def _same(value, names, expected):
    """Whether ``value`` equals ``expected(row)`` on every assignment of ``names``.

    ``expected`` returns ``None`` for a row that the helper never reaches, such as
    a missing level behind a source that dropped the null test.
    """
    found = _atoms(value, {})
    if set(found) - set(names):
        return False
    for bits in itertools.product((False, True), repeat=len(names)):
        row = dict(zip(names, bits))
        want = expected(row)
        if want is not None and _truth(value, row) is not want:
            return False
    return True


def _ground(value):
    """The entity whose ground support ``value`` tests, whether it is negated and
    the conditions that the source tests in front of it."""
    atoms = _atoms(value, {})
    if len(atoms) > 16:
        return None
    for atom in atoms:
        m = re.fullmatch(r"(\S+)\.yr >= (\S+)\.getGroundYr\((\S+)\.cx, \3\.cy, \3\.xr, \3\.yr\)", atom)
        if m and m[1] == m[3] and m[2] == f"{m[1]}._level.map":
            break
    else:
        return None
    o, level = m[1], m[2]
    cell = f"{level}.collisions[{o}.cx + {o}.cy * {level}.wid] & 512 == 0"
    names = [
        f"{o}._level == null",
        f"{level} == null",
        f"{level}.hasColl({o}.cx, {o}.cy + 1)",
        atom,
        f"{o}.dy == 0.0",
        f"{o}.ignoreSlopes",
        f"Math.abs({o}.dy) < 0.1",
        f"{o}.cx >= 0",
        f"{o}.cx < {level}.wid",
        f"{o}.cy >= 0",
        f"{o}.cy < {level}.hei",
        cell,
    ]
    if cell not in atoms or names[2] not in atoms:
        return None
    # Conditions of the surrounding test are kept in front of the call.
    first = next(k for k, a in enumerate(atoms) if a in names)
    extras = [a for a in atoms if a not in names]
    if (
        len(extras) > 3
        or extras != list(atoms)[: len(extras)]
        and any(list(atoms).index(a) > first for a in extras)
    ):
        return None
    guarded = names[0] in atoms or names[1] in atoms

    def expected(negated):
        def test(row):
            no_level, no_map, solid, above, still, flat, slow, *inside, empty = (row[n] for n in names)
            if no_level or no_map:
                return (negated and all(row[a] for a in extras)) if guarded else None
            found = (solid and above and still) or (not flat and slow and all(inside) and not empty)
            return found != negated and all(row[a] for a in extras)

        return test

    for negated in (False,) if extras else (False, True):
        if _same(value, [*extras, *names], expected(negated)):
            return o, negated, extras
    return None


# --- Rewriting -----------------------------------------------------------------------------


def _operands(node, op):
    """The operands of an associative chain, looking through redundant parentheses."""
    inner = node
    while inner.kind == "paren":
        inner = inner.kids[0]
    if inner.kind == "binary" and inner.value == op:
        return _operands(inner.kids[0], op) + _operands(inner.kids[1], op)
    return [node]


class _Source:
    def __init__(self, src):
        self.src = src
        self.tokens = _tokens(src)
        self.parser = _Parser(self.tokens)

    def span(self, start, end):
        return self.tokens[start][1], self.tokens[end - 1][2]


def _ground_of(value):
    """``_ground``, or nothing for a temporary that one path leaves unset."""
    return _ground(value) if _written(value) else None


def _call(found):
    o, negated, extras = found
    return " && ".join([*extras, f"{'!' if negated else ''}{o}.isOnGround()"])


# --- Distances and direction ---------------------------------------------------------------

_MISSING = "99999.0"
_FOOT = "0.020833333333333332"


def _offset(o, axis):
    return f"{o}.c{axis} + {o}.{axis}r"


def _squared(a, b):
    dx = f"{_offset(a, 'x')} - ({_offset(b, 'x')})"
    dy = f"{_offset(a, 'y')} - {_FOOT} * {a}.hei - ({_offset(b, 'y')} - {_FOOT} * {b}.hei)"
    return f"({b} == null ? {_MISSING} : ({dx}) * ({dx}) + ({dy}) * ({dy}))"


def _pixels(a, b):
    dx = f"({_offset(a, 'x')}) * 24.0 - ({_offset(b, 'x')}) * 24.0"
    cy, its = (f"({_offset(o, 'y')}) * 24.0 - {o}.hei * 0.5" for o in (a, b))
    dy = f"{cy} - ({its})"
    return f"({dx}) * ({dx}) + ({dy}) * ({dy})"


def _geometry(text):
    """The inline ``Entity`` call whose expansion reads ``text``."""
    m = re.match(r"\((\S+) == null \? ", text)
    if not m:
        return None
    b = m[1]
    other = re.escape(b)
    if a := re.search(r"\(\(([\w.]+)\.cx \+ \1\.xr\) \* 24\.0 - ", text):
        squared = _pixels(a[1], b)
        if text == f"({b} == null ? {_MISSING} : {squared})":
            return f"{a[1]}.distPxSqr({b})"
        if text == f"({b} == null ? {_MISSING} : Math.sqrt({squared}))":
            return f"{a[1]}.distPx({b})"
    if a := re.search(
        rf"\? {re.escape(_MISSING)} : \(*(?:Math\.sqrt\(.*?)?([\w.]+)\.cx \+ \1\.xr - \({other}\.cx", text
    ):
        squared = _squared(a[1], b)
        if text == squared:
            return f"{a[1]}.distCaseSqr({b})"
        if text == f"({b} == null ? {_MISSING} : Math.sqrt({squared}))":
            return f"{a[1]}.distCase({b})"
    if a := re.search(r"\? ([\w.]+)\.dir : ", text):
        mine, its = (f"({_offset(o, 'x')}) * 24.0" for o in (a[1], b))
        # ``its < mine`` loads the positions the other way round: another helper.
        if text == f"({b} == null ? {a[1]}.dir : ({mine} > {its} ? -1 : 1))":
            return f"{a[1]}.dirTo({b})"
    return None


def _written(value):
    """The text of ``value``, or nothing for a temporary that one path leaves unset."""
    try:
        return _text(value)
    except _Unsupported:
        return ""


def _constants(src):
    """Locals that only ever name the foot offset or ``this``."""
    foot = re.findall(rf"^ *var (\w+): Float = {re.escape(_FOOT)};$", src, re.M)
    selves = re.findall(r"^ *var (\w+)(?:: [\w.]+)? = this;$", src, re.M)
    return {n: _atom(_FOOT) for n in foot} | {n: _atom("this") for n in selves}


def _dead(source, names, node):
    """Whether no statement after ``node`` can read what it left in ``names``."""
    after = source.span(node.start, node.end)[1]
    for name in names:
        m = re.compile(rf"(?<![\w.]){name}\b").search(source.src, after)
        if m and not re.match(r"\s*=(?!=)", source.src[m.end() :]):
            line = source.src[source.src.rfind("\n", 0, m.start()) + 1 : m.start()]
            if not re.fullmatch(r"\s*var ", line):
                return False
    return True


def _value_edit(source, i):
    """Fold the statement at token ``i`` that computes a distance or a direction."""
    try:
        node = source.parser.statement(i)
        env = _constants(source.src)
        seeded = set(env)
        _run(node, env)
        temps = _declared(node, set()) if node.kind != "var" else set()
        assigned = [n for n in env if n not in temps and n not in seeded]
        found = {}
        for name in assigned:
            if env[name][0] == "if" and (call := _geometry(_written(env[name]))):
                found[name] = call
    except (_Unsupported, IndexError, RecursionError):
        return None
    # A full distance leaves its squared part behind in a temporary.
    rank = sorted(found, key=lambda n: found[n].split("(")[0].endswith("Sqr"))
    for name in rank:
        if _dead(source, [n for n in assigned if n != name and _used_outside(source, n, node)], node):
            start, end = source.span(node.start, node.end)
            declared = (
                f"var {name}: {'Int' if '.dirTo(' in found[name] else 'Float'}"
                if node.kind == "var"
                else name
            )
            return start, end, f"{declared} = {found[name]};"
    return None


def _ternary_edit(source, i):
    """Fold the parenthesized expression at token ``i``."""
    try:
        node = source.parser.expression(i)
        call = _geometry(_text(_value(node, _constants(source.src))))
    except (_Unsupported, IndexError, RecursionError, StopIteration):
        return None
    if not call:
        return None
    start, end = source.span(node.start, node.end)
    # The parentheses of ``f(a)`` belong to the call of ``f``.
    called = (
        i
        and re.match(r"[\w)\]]", source.tokens[i - 1][0][-1])
        and source.tokens[i - 1][0] not in ("return", "if")
    )
    return start, end, f"({call})" if called else call


def _distance(src, site):
    """One rewrite around the distance or direction marker at offset ``site``."""
    source = _Source(src)
    tokens = source.tokens
    index = next((k for k, t in enumerate(tokens) if t[1] >= site), None)
    if index is None:
        return None
    for k in range(index):
        if tokens[k][0] == "if" and tokens[k - 1][0] != "else":
            try:
                end = source.parser.statement(k).end
            except (_Unsupported, IndexError, RecursionError):
                continue
            if end > index and (edit := _value_edit(source, k)):
                return edit
    for k in range(index):
        if tokens[k][0] == "(" and (edit := _ternary_edit(source, k)) and edit[1] > site:
            return edit
    return None


def fold_distances(src):
    """Fold expanded ``distCase``, ``distCaseSqr`` and ``dirTo`` bodies into the calls."""
    out, skipped = src, 0
    marker = re.compile(r"99999\.0(?!\d)|== null \? this\.dir :|= this\.dir;")
    while True:
        sites = [m.start() for m in marker.finditer(out)]
        if skipped >= len(sites):
            break
        try:
            edit = _distance(out, sites[skipped])
        except _Unsupported:
            return src
        if not edit:
            skipped += 1
            continue
        start, end, text = edit
        out = out[:start] + text + out[end:]
    if out == src:
        return src
    return _drop_unused(out, src)


def _balanced(removed, call):
    """``call`` with the unmatched parentheses of the text it replaces.

    The run may start or end inside a parenthesized group of the same conjunction.
    """
    opened = closed = 0
    for text, _, _ in _tokens(removed):
        if text == "(":
            opened += 1
        elif text == ")":
            if opened:
                opened -= 1
            else:
                closed += 1
    return "(" * opened + call + ")" * closed


def _expression_edit(source, i):
    """Fold the conjuncts of the expression starting at token ``i`` that test ground support."""
    try:
        node = source.parser.expression(i)
    except (_Unsupported, IndexError, RecursionError):
        return None
    pending = [node]
    while pending:
        node = pending.pop(0)
        parts = _operands(node, "&&")
        # The longest run first, so that the null tests in front belong to the call.
        for size in range(len(parts), 0, -1):
            for first in range(len(parts) - size + 1):
                run = parts[first : first + size]
                try:
                    value = _value(run[0], {})
                    for part in run[1:]:
                        value = ("and", value, _value(part, {}))
                    found = _ground(value)
                except _Unsupported:
                    continue
                if found:
                    start, _ = source.span(run[0].start, run[0].end)
                    _, end = source.span(run[-1].start, run[-1].end)
                    return start, end, _balanced(source.src[start:end], _call(found))
        for part in parts:
            pending.extend(k for k in part.kids if isinstance(k, _Node) and k.kind != "value")
    return None


def _used_outside(source, name, statement):
    """Whether ``name`` is read or written beside its bare declaration."""
    start, end = source.span(statement.start, statement.end)
    rest = source.src[:start] + source.src[end:]
    rest = re.sub(rf"^ *var {name}: [\w.]+;$", "", rest, flags=re.M)
    return re.search(rf"(?<![\w.]){name}\b", rest) is not None


def _declared(node, out):
    """Names that ``node`` declares, which its own braces keep from the rest."""
    if node.kind == "var":
        out.add(node.value)
    for child in node.kids:
        if isinstance(child, _Node):
            _declared(child, out)
    return out


def _statement_edit(source, i):
    """Fold an ``if`` tree whose only effect outside it is one ground-support flag."""
    try:
        node = source.parser.statement(i)
        env = {}
        _run(node, env)
        temps = _declared(node, set())
        assigned = [name for name in env if name not in temps]
        results = [(name, f) for name in assigned if (f := _ground_of(env[name]))]
    except (_Unsupported, IndexError, RecursionError):
        return None
    if len(results) != 1:
        return None
    name, found = results[0]
    if not _dead(source, [n for n in assigned if n != name and _used_outside(source, n, node)], node):
        return None
    start, end = source.span(node.start, node.end)
    return start, end, f"{name} = {_call(found)};"


def _edit(src, site):
    """One rewrite around the ground query at offset ``site``."""
    source = _Source(src)
    tokens = source.tokens
    index = next((k for k, t in enumerate(tokens) if t[1] >= site), None)
    if index is None:
        return None
    # Enclosing conditions, outermost first: an ``if`` tree, then an expression.
    opened = []
    for k in range(index):
        text = tokens[k][0]
        if text in ("(", "{", "["):
            opened.append(k)
        elif text in (")", "}", "]") and opened:
            opened.pop()
    enclosing = []
    for k in range(index):
        if tokens[k][0] == "if" and tokens[k - 1][0] != "else":
            enclosing.append(k)
    for k in enclosing:
        try:
            end = source.parser.statement(k).end
        except (_Unsupported, IndexError, RecursionError):
            continue
        if end > index and (edit := _statement_edit(source, k)):
            return edit
    starts = []
    for k in range(index - 1, -1, -1):
        text = tokens[k][0]
        if text in ("=", "return") or (text == "(" and k and tokens[k - 1][0] == "if"):
            starts.append(k + 1)
            if len(starts) == 6:
                break
    for k in reversed(starts):
        edit = _expression_edit(source, k)
        if edit:
            return edit
    return None


def _drop_unused(src, before):
    """Remove declarations that the rewrite left without any use."""
    for name in set(re.findall(rf"^ *var (\w+): Float = {re.escape(_FOOT)};$", src, re.M)):
        if len(re.findall(rf"(?<![\w.]){name}\b", src)) == 1:
            src = re.sub(rf"^ *var {name}: Float = {re.escape(_FOOT)};\n", "", src, flags=re.M)
    for name in set(re.findall(r"^ *var (\w+): [\w.]+;$", src, re.M)):
        pattern = rf"(?<![\w.]){name}\b"
        if len(re.findall(pattern, src)) == 1 and len(re.findall(pattern, before)) > 1:
            src = re.sub(rf"^ *var {name}: [\w.]+;\n", "", src, flags=re.M)
    return src


def fold_ground(src):
    """Fold every expanded ground-support test into ``isOnGround``."""
    out, skipped = src, 0
    while True:
        sites = [m.start() for m in re.finditer(r"\.getGroundYr\(", out)]
        if skipped >= len(sites):
            break
        try:
            edit = _edit(out, sites[skipped])
        except _Unsupported:
            return src
        if not edit:
            skipped += 1
            continue
        start, end, text = edit
        out = out[:start] + text + out[end:]
    if out == src:
        return src
    out = re.sub(r"(?<![\w.)\]])\(([\w.]+\.isOnGround\(\))\)", r"\1", out)
    return _drop_unused(out, src)


def fold(src):
    """Fold every expanded geometry body of the family."""
    return fold_distances(fold_ground(src))


def recover(src, orig, rebuilt, pseudo):
    """Propose geometry calls while the rebuilt method still differs."""
    if not orig or not rebuilt or orig == rebuilt:
        return src
    src = fold_distances(src)
    if "getGroundYr(" not in src:
        return src
    # A closure's opcodes are not listed here, so it keeps the shape as its evidence.
    if not any("LevelMap.getGroundYr" in op for op in orig) and not _CLOSURE.search(src):
        return src
    return fold_ground(src)
