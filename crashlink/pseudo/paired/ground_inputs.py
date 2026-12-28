"""Recover the scoped conditions of inlined collision and ground-support helpers."""

import re

from .skills import _QUOTED

_ID = r"[A-Za-z_]\w*"
_PATH = rf"{_ID}(?:\.{_ID})*(?: [+-] \d+)?"
_IF = re.compile(r"(?:\} else )?if \((?P<cond>.*)\) \{$")


class _Block:
    """A braced statement. Lines are kept verbatim; ``otherwise`` is the ``else`` line, if any."""

    def __init__(self, head, body, close):
        self.head, self.body, self.close = head, body, close
        self.otherwise, self.orelse = None, None

    @property
    def cond(self):
        m = _IF.match(self.head.strip())
        return m["cond"] if m else None


class _Query(str):
    """A rewritten ground query statement that enclosing guards can still absorb."""

    value: str
    owner: str
    expr: str
    guarded: bool

    def __new__(cls, indent, value, owner, expr, guarded=False):
        self = super().__new__(cls, f"{indent}{value} = {expr};")
        self.value, self.owner, self.expr, self.guarded = value, owner, expr, guarded
        return self


def _parse(lines, i):
    """Parse statements up to the next closing brace, returning them and its line number."""
    out = []
    while i < len(lines):
        line = lines[i]
        text = line.strip()
        if text.startswith("}"):
            break
        bare = _QUOTED.sub('""', text)
        if bare.endswith("{") and bare.count("{") > bare.count("}"):
            node, i = _block(lines, i)
            out.append(node)
        else:
            out.append(line)
        i += 1
    return out, i


def _block(lines, i):
    body, end = _parse(lines, i + 1)
    if end >= len(lines):
        raise ValueError("unterminated block")
    # A closer such as ``}, function() {`` continues the same call with another body.
    while (text := lines[end].strip()).endswith("{") and not text.startswith("} else"):
        more, after = _parse(lines, end + 1)
        if after >= len(lines):
            raise ValueError("unterminated block")
        body += [lines[end], *more]
        end = after
    node = _Block(lines[i], body, lines[end])
    if node.cond is not None:
        if text == "} else {":
            node.otherwise = lines[end]
            node.orelse, end = _parse(lines, end + 1)
            if end >= len(lines):
                raise ValueError("unterminated else")
            node.close = lines[end]
        elif text.startswith("} else if ("):
            child, end = _block(lines, end)
            node.orelse, node.close = [child], None
    return node, end


def _render(nodes, out):
    for node in nodes:
        if isinstance(node, str):
            out.append(node)
            continue
        out.append(node.head)
        _render(node.body, out)
        if node.otherwise is not None:
            out.append(node.otherwise)
        if node.orelse is not None:
            _render(node.orelse, out)
        if node.close is not None:
            out.append(node.close)
    return out


def _text(nodes):
    """The statements without indentation, for comparing and searching."""
    return "\n".join(line.strip() for line in _render(nodes, []))


_SUPPORT = re.compile(rf"if \((?P<yr>{_ID}) >= (?P<ground>{_ID}) && (?P<o>{_ID})\.dy == 0\.0\) \{{$")
_SLOPE_TEST = re.compile(rf"collisions\[(?P<x>{_ID}) \+ (?P<y>{_ID}) \* (?P<map>{_ID})\.wid\] & 512 != 0")
_BLOCKED_TEST = (
    rf"(?P<x>{_PATH}) < 0 \|\| (?P=x) >= (?P<map>{_ID})\.wid \|\| (?P<y>{_PATH}) < 0 "
    r"\|\| (?P=y) >= (?P=map)\.hei \|\| (?P=map)\.collisions\[(?P=x) \+ (?P<yy>\((?P=y)\)|(?P=y)) \* (?P=map)\.wid\] "
    r"& (?P<mask>\d+) != 0"
)
_HASCOLL = re.compile(rf"{_ID}\.hasColl\({_PATH}, {_PATH}\)|{_BLOCKED_TEST}")


def _level_map(owner):
    return f"({owner}._level == null ? null : {owner}._level.map)"


def _slope_arm(nodes, value, owner):
    """Whether ``nodes`` expands the slope test of ``owner`` into ``value``."""
    nodes = [n for n in nodes if not isinstance(n, str) or n.strip()]
    if len(nodes) != 1 or not isinstance(nodes[0], _Block):
        return False
    node = nodes[0]
    if node.cond != f"!{owner}.ignoreSlopes && Math.abs({owner}.dy) < 0.1" or node.orelse is None:
        return False
    if _text(node.orelse) != f"{value} = false;":
        return False
    body = _text(node.body)
    m = _SLOPE_TEST.search(body)
    if not m:
        return False
    x, y, level = m["x"], m["y"], m["map"]
    inside = re.escape(f"{x} >= 0 && {x} < {level}.wid && {y} >= 0 && {y} < {level}.hei")
    tested = rf"^{value} = {inside} && |^if \({inside}\) \{{$"
    bound = (
        rf"\b{x} = {owner}\.cx;",
        rf"\b{y} = {owner}\.cy;",
        rf"\b{level}(?:: LevelMap)? = \(?(?:{owner}\._level == null \? null : )?{owner}\._level\.map\)?;",
    )
    return bool(re.search(tested, body, re.M)) and all(re.search(p, body) for p in bound)


def _ground_query(node):
    """Match an expanded ground-support tree and return the query it came from."""
    if node.cond is None or node.orelse is None or not node.body or not _HASCOLL.fullmatch(node.cond):
        return None
    inner = node.body[-1]
    if not isinstance(inner, _Block) or inner.orelse is None or len(inner.body) != 1:
        return None
    support = _SUPPORT.match(inner.head.strip())
    stored = re.fullmatch(rf"({_ID}) = true;", _text(inner.body))
    if not support or not stored:
        return None
    value, owner = stored[1], support["o"]
    if _text(inner.orelse) != _text(node.orelse) or not _slope_arm(node.orelse, value, owner):
        return None
    prefix = _text(node.body[:-1])
    ground = (
        rf"\b{support['ground']}(?:: Float)? = {_ID}\.getGroundYr\("
        rf"{owner}\.cx, {owner}\.cy, {owner}\.xr, {owner}\.yr\);"
    )
    if not re.search(ground, prefix) or not re.search(rf"\b{support['yr']} = {owner}\.yr;", prefix):
        return None
    level = _level_map(owner)
    expr = (
        f"{level}.hasColl({owner}.cx, {owner}.cy + 1) && "
        f"{owner}.yr >= {level}.getGroundYr({owner}.cx, {owner}.cy, {owner}.xr, {owner}.yr) && {owner}.dy == 0.0 || "
        f"!{owner}.ignoreSlopes && Math.abs({owner}.dy) < 0.1 && "
        f"({{ var slopeMap: LevelMap = {level}; var slopeX: Int = {owner}.cx; var slopeY: Int = {owner}.cy; "
        "slopeX >= 0 && slopeX < slopeMap.wid && slopeY >= 0 && slopeY < slopeMap.hei "
        "&& slopeMap.collisions[slopeX + slopeY * slopeMap.wid] & 512 != 0; })"
    )
    indent = node.head[: len(node.head) - len(node.head.lstrip())]
    return _Query(indent, value, owner, expr)


def _temps(nodes):
    """Names declared by the preparation statements of an inline call."""
    return re.findall(rf"\bvar ({_ID})\b", _text(nodes))


def _preparation(nodes, owner):
    """Whether ``nodes`` only binds the receiver and coordinates of a ground query."""
    level = re.escape(_level_map(owner))
    allowed = re.compile(
        rf"|var {_ID}: (?:Int|LevelMap)(?: = {level})?;|{_ID} = {owner}\.cx;|"
        rf"{_ID} = {owner}\.cy(?: \+ 1)?;|{_ID} = {level};"
    )
    return all(isinstance(n, str) and allowed.fullmatch(n.strip()) for n in nodes)


def _guarded(node):
    """Absorb a null guard of the receiver into the query it protects."""
    query = node.body[-1] if node.body else None
    if (
        not isinstance(query, _Query)
        or node.orelse is None
        or _text(node.orelse) != f"{query.value} = false;"
    ):
        return None
    owner, prefix = query.owner, node.body[:-1]
    if not _preparation(prefix, owner):
        return None
    if not query.guarded and re.fullmatch(rf"{_ID} != null", node.cond or ""):
        expr = f"{_level_map(owner)} != null && ({query.expr})"
    elif query.guarded and node.cond == f"{owner}._level != null":
        expr = f"{owner}._level != null && {query.expr}"
    else:
        return None
    indent = node.head[: len(node.head) - len(node.head.lstrip())]
    return _Query(indent, query.value, owner, expr, True)


def _ground(nodes, dead):
    """Replace expanded ground-support trees in place, returning how many were rewritten."""
    found = 0
    for i, node in enumerate(nodes):
        if isinstance(node, str):
            continue
        found += _ground(node.body, dead)
        if node.orelse is not None:
            found += _ground(node.orelse, dead)
        if node.head.strip().startswith("}"):
            continue
        query = _ground_query(node)
        if query:
            dead.update(_temps(node.body[:-1]) + _temps(node.orelse[0].body))
            start = i
            while (
                start
                and isinstance(nodes[start - 1], str)
                and _preparation(nodes[start - 1 : start], query.owner)
            ):
                start -= 1
            dead.update(_temps(nodes[start:i]))
        else:
            query = _guarded(node)
            if query:
                dead.update(_temps(node.body[:-1]))
        if query:
            nodes[i] = query
            found += 1
    return found


_MAP_GETTER = re.compile(
    rf"^(?P<i> +)if \((?P<o>{_ID})\._level == null\) \{{\n"
    rf"(?P=i) +(?P<v>{_ID}) = null;\n(?P=i)\}} else \{{\n"
    r"(?P=i) +(?P=v) = (?P=o)\._level\.map;\n(?P=i)\}$",
    re.M,
)
_BOUNDED_HASCOLL = (
    rf"(?P<x>{_ID}) >= 0 && (?P=x) < (?P<map>{_ID})\.wid && (?P<y>{_ID}) >= 0 && (?P=y) < (?P=map)\.hei"
)
_BOUNDED_READ = r"(?P=map)\.collisions\[(?P=x) \+ (?P=y) \* (?P=map)\.wid\] & 1 != 0"
_EXPANDED_HASCOLL = (
    re.compile(
        rf"^(?P<i> +)var (?P<v>{_ID}): Bool;\n(?P=i)if \({_BOUNDED_HASCOLL}\) \{{\n"
        rf"(?P=i) +(?P=v) = {_BOUNDED_READ};\n(?P=i)\}} else \{{\n(?P=i) +(?P=v) = true;\n(?P=i)\}}\n",
        re.M,
    ),
    re.compile(
        rf"^(?P<i> +)var (?P<v>{_ID}): Bool = \({_BOUNDED_HASCOLL} \? {_BOUNDED_READ} : true\);\n",
        re.M,
    ),
)


def _collapse_hascoll(src):
    """Rejoin a ``hasColl`` result stored in a single-use local with the branch reading it."""
    for pattern in _EXPANDED_HASCOLL:
        for m in reversed(list(pattern.finditer(src))):
            rest = src[m.end() :]
            use = re.search(rf"\bif \({m['v']}\) \{{", rest)
            if use and len(re.findall(rf"\b{m['v']}\b", src)) == len(re.findall(rf"\b{m['v']}\b", m[0])) + 1:
                call = f"if ({m['map']}.hasColl({m['x']}, {m['y']})) {{"
                src = src[: m.start()] + rest[: use.start()] + call + rest[use.end() :]
    return src


def _ground_support(src):
    """Restore ground-support queries rendered as statement trees."""
    joined = _MAP_GETTER.sub(r"\g<i>\g<v> = (\g<o>._level == null ? null : \g<o>._level.map);", src)
    lines = _collapse_hascoll(joined).split("\n")
    try:
        nodes, end = _parse(lines, 0)
    except ValueError:
        return src
    if end != len(lines):
        return src
    dead = set()
    if not _ground(nodes, dead):
        return src
    out = "\n".join(_render(nodes, []))
    # A preparation local survives only when something else still reads it.
    for name in sorted(dead):
        stripped = re.sub(
            rf"^ *(?:var {name}: [^=;\n]+(?: = [^\n]+)?|{name} = [^\n]+);\n", "", out, flags=re.M
        )
        if not re.search(rf"(?<![\w.]){name}\b", stripped):
            out = stripped
    return out


def _negate(cond):
    if cond.startswith("!(") and cond.endswith(")"):
        inner = cond[2:-1]
        if inner.count("(") == inner.count(")") and ") && (" not in inner:
            return inner
    if "&&" not in cond and "||" not in cond:
        for old, new in ((" == ", " != "), (" != ", " == ")):
            if cond.count(old) == 1 and "?" not in cond:
                return cond.replace(old, new)
    return f"!({cond})"


def _merge_arm(node):
    """Join a nested branch whose arm repeats the enclosing ``else`` (or ``then``) arm."""
    if node.cond is None or node.orelse is None:
        return False
    for nested, other, join in ((node.body, node.orelse, "&&"), (node.orelse, node.body, "||")):
        if len(nested) != 1 or not isinstance(nested[0], _Block):
            continue
        inner = nested[0]
        if inner.cond is None or inner.orelse is None:
            continue
        shared = _text(other)
        arms = (_text(inner.body), _text(inner.orelse))
        if not shared or arms.count(shared) != 1:
            continue
        repeated = arms.index(shared)
        keep = inner.orelse if repeated == 0 else inner.body
        second = inner.cond
        # ``&&`` leaves the distinct arm on the true side; ``||`` leaves it on the false side.
        if (join == "&&") == (repeated == 0):
            second = _negate(second)
        cond = f"({node.cond}) {join} ({second})"
        pad = node.head[: len(node.head) - len(node.head.lstrip())]
        node.head = f"{pad}if ({cond}) {{"
        node.otherwise, node.close = f"{pad}}} else {{", f"{pad}}}"
        # Re-indent both arms to the depth they had before the merge.
        keep, other = _indent(keep, pad + "    "), _indent(other, pad + "    ")
        node.body, node.orelse = (keep, other) if join == "&&" else (other, keep)
        return True
    return False


def _indent(nodes, pad):
    lines = _render(nodes, [])
    depth = min((len(line) - len(line.lstrip()) for line in lines if line.strip()), default=0)
    parsed, _ = _parse([pad + line[depth:] if line.strip() else line for line in lines], 0)
    return parsed


def _merge_arms(nodes):
    merged = 0
    for node in nodes:
        if isinstance(node, str) or node.head.strip().startswith("}"):
            continue
        merged += _merge_arms(node.body)
        if node.orelse is not None:
            merged += _merge_arms(node.orelse)
        while _merge_arm(node):
            merged += 1
    return merged


def _duplicated_arms(src):
    """Restore short-circuit conditions whose shared arm was rendered twice."""
    lines = src.split("\n")
    try:
        nodes, end = _parse(lines, 0)
    except ValueError:
        return src
    if end != len(lines) or not _merge_arms(nodes):
        return src
    return "\n".join(_render(nodes, []))


_SPOT_INDEX = re.compile(
    rf"^(?P<i> +)(?=(?:var )?{_ID}(?:: Int)? = [^\n]*\* (?P<map>{_ID})\.wid;\n"
    r"(?:[^\n]*\n){0,3}?[^\n]*>= (?P=map)\.fastSpots\.length\))",
    re.M,
)


def _spot_bits(src):
    """Keep the flag index of an inlined spot test in its own parameter local."""
    for m in reversed(list(_SPOT_INDEX.finditer(src))):
        tail = src[m.start() :]
        word = re.search(r"\(31 < (\d+) \? (\w+)\.high : \2\.low\)", tail)
        if not word or tail[: word.start()].count(".fastSpots.length") != 1:
            continue
        shift = re.compile(rf"1 << {word[1]}\b").search(tail, word.end())
        if not shift or ".fastSpots" in tail[word.end() : shift.start()]:
            continue
        name = f"spotBit{src[: m.start()].count('.fastSpots.length')}"
        tail = (
            tail[: word.start()]
            + f"(31 < {name} ? {word[2]}.high : {word[2]}.low)"
            + tail[word.end() : shift.start()]
            + f"1 << {name}"
            + tail[shift.end() :]
        )
        src = f"{src[: m.start()]}{m['i']}var {name}: Int = {word[1]};\n{tail}"
    return src


_PROBE = re.compile(
    rf"(?<![\w.])(?P<x>{_PATH}) >= 0 && (?P=x) < (?P<map>{_ID})\.wid && (?P<y>{_PATH}) >= 0 "
    r"&& (?P=y) < (?P=map)\.hei && (?P=map)\.collisions\[(?P<ix>\((?P=x)\)|(?P=x)|\w+) \+ "
    r"(?P<iy>\((?P=y)\)|\w+) \* (?P=map)\.wid\] & (?P<mask>\d+) (?P<op>[!=]=) (?P<value>\d+)"
)


def _probe_coordinates(src):
    """Bind the computed coordinates of an expanded map probe before testing its bounds."""

    def bind(m):
        x, y, level = m["x"], m["y"], m["map"]
        if " " not in x and " " not in y:
            return m[0]
        decl = ""
        for arg, name, index in ((x, "probeX", m["ix"]), (y, "probeY", m["iy"])):
            if " " in arg:
                decl += f"var {name}: Int = {arg}; "
            elif index != arg:
                return m[0]
        x = "probeX" if " " in x else x
        y = "probeY" if " " in y else y
        return (
            f"({{ {decl}{x} >= 0 && {x} < {level}.wid && {y} >= 0 && {y} < {level}.hei "
            f"&& {level}.collisions[{x} + {y} * {level}.wid] & {m['mask']} {m['op']} {m['value']}; }})"
        )

    return _PROBE.sub(bind, src)


_COMPOUND = re.compile(
    rf"^(?P<i> +)var (?P<old>{_ID}): (?:Float|Int);\n(?P=i)(?P=old) = this\.(?P<field>{_ID});\n"
    r"(?P<lazy>(?P=i)if \(this\._\w+ == null\) \{\n(?P=i) +this\._\w+ = [^\n]+\n(?P=i)\}\n)"
    r"(?P=i)this\.(?P=field) = (?P=old) (?P<op>[-+*]) (?P<value>[^\n]+);$",
    re.M,
)


def _compound_fields(src):
    """Restore ``this.field op= value`` around a value that needed statements."""

    def join(m):
        i = m["i"]
        if len(re.findall(rf"\b{m['old']}\b", src)) != 3:
            return m[0]
        return f"{i}this.{m['field']} {m['op']}= {{\n{m['lazy']}{i}{m['value']};\n{i}}};"

    return _COMPOUND.sub(join, src)


def _collision_calls(src):
    """Turn expanded bounds tests with computed coordinates back into inline calls."""

    def call(m):
        compound = " " in m["y"]
        if not (compound or " " in m["x"]) or compound != m["yy"].startswith("("):
            return m[0]
        if m["mask"] == "1":
            return f"{m['map']}.hasColl({m['x']}, {m['y']})"
        return f"{m['map']}.hasCollMask({m['x']}, {m['y']}, {m['mask']})"

    return re.sub(rf"(?<![\w.]){_BLOCKED_TEST}", call, src)


def _count(ops, prefix):
    return sum(1 for op in ops if op.startswith(prefix))


_SIGHT_DEFAULT = re.compile(r"(\.sightCheckCase\([^;()]*(?:\([^;()]*\)[^;()]*)*), false, null\)")
# Among explicit nulls, a written boolean stands where the caller omitted the argument.
_NULL_DEFAULT = re.compile(r"\(((?:null, )+)false((?:, null)+)\)")
_COOLDOWN = re.compile(
    rf"^(?P<head>(?P<i> +)var (?P<cd>{_ID}): (?:libs\.)?Cooldown = this\.cd;\n"
    rf"(?P=i)var {_ID}: Float = [^\n]*?)\bthis\.cd\.baseFps\b",
    re.M,
)


_CONSTANT_PICK = re.compile(
    rf"^(?P<i> +)(?P<head>var {_ID}: \(\(Int, Int\) -> Bool\) = )\(false \? "
    rf"(?P<a>(?P<o>{_ID})\.{_ID}) : (?P<b>(?P=o)\.{_ID})\);$",
    re.M,
)


_FOLDED_PARAMETERS = (
    (re.compile(r"\bif \(false\) \{"), "if ({flag}) {{"),
    (re.compile(r"(?<![\w!])null != null\b"), "{limit} != null"),
    (re.compile(r"\bcast\(null, Int\)"), "cast({limit}, Int)"),
)


def _callback_picks(src):
    """Keep the constant parameters of an inlined callback probe in locals."""
    flags = []

    def select(m):
        flags.append(f"pickFlag{len(flags)}")
        return f"{m['i']}{m['head']}({flags[-1]} ? {m['a']} : {m['b']});"

    picked = _CONSTANT_PICK.sub(select, src)
    if not flags:
        return src
    # The selector proves this body had constant arguments, so its other folded
    # tests were parameters too. The caller bound them before the inlined body.
    for pattern, text in _FOLDED_PARAMETERS:
        picked = pattern.sub(text.format(flag=flags[0], limit="pickLimit"), picked)
    head, body = picked.split("\n", 1)
    pad = " " * (len(head) - len(head.lstrip()) + 4)
    locals_ = [f"{pad}var {flag}: Bool = false;" for flag in flags]
    if "pickLimit" in body:
        locals_.append(f"{pad}var pickLimit: Null<Int> = null;")
    return "\n".join([head, *locals_, body])


_REPEATED_TEST = re.compile(
    rf"^(?P<head>(?P<i> +)(?:var )?(?P<v>{_ID})(?:: Bool)? = (?P<test>{_PATH} (?:<|>|<=|>=) {_PATH});\n)"
    r"(?P=i)if \((?P=test)\) \{$",
    re.M,
)


_HEADING = re.compile(
    rf"^(?P<head>(?P<i> +)if \((?P<t>{_ID}) == null\) \{{\n(?P=i) +(?P<v>{_ID}) = {_ID}\.dir;\n(?P=i)\}} else \{{\n"
    r"(?:(?P=i) +[^\n{}]*;\n)*?)(?P<j>(?P=i) +)(?P=v) = \((?P<test>[^\n?]+) \? -1 : 1\);\n(?P=i)\}$",
    re.M,
)


def _heading_arms(src):
    """Assign the heading in each arm, so both join the null-target arm directly."""

    def split(m):
        i, j, v = m["i"], m["j"], m["v"]
        return f"{m['head']}{j}if ({m['test']}) {{\n{j}    {v} = -1;\n{j}}} else {{\n{j}    {v} = 1;\n{j}}}\n{i}}}"

    return _HEADING.sub(split, src)


_HEADING_USE = re.compile(
    rf"^(?P<i> +)var (?P<v>{_ID}): Int;\n(?=(?P=i)if \((?P<t>{_ID}) == null\) \{{\n(?P=i) +(?P=v) = {_ID}\.dir;\n"
    r"[\s\S]*?\n(?P=i)(?P=t)\.bump\()",
    re.M,
)


def _heading_receivers(src):
    """Check the bumped target before its heading is evaluated, as the call argument was."""

    def check(m):
        if f"var {m['v']}Checked:" in src:
            return m[0]
        return f"{m['i']}var {m['v']}Checked: Int = {m['t']}.cx;\n{m[0]}"

    return _HEADING_USE.sub(check, src)


_UNUSED_ARRAY = re.compile(
    rf"^(?P<i> +)var (?P<v>{_ID}): Array<Dynamic>;\n(?P=i)(?P=v) = {_ID}\.{_ID};\n", re.M
)


def _unused_arrays(src):
    """Drop a dead array snapshot, whose element type would force a runtime cast."""

    def drop(m):
        return "" if len(re.findall(rf"\b{m['v']}\b", src)) == 2 else m[0]

    return _UNUSED_ARRAY.sub(drop, src)


_RECEIVER = re.compile(
    rf"^(?P<i> +)var (?P<v>{_ID}): (?P<type>{_ID}) = (?P<value>this\.{_ID}(?:\.{_ID})+);\n"
    rf"(?P<temps>(?:(?P=i)var {_ID}: (?:Float|Int|Null<Float>|Null<Int>) = [^\n]+;\n)+)"
    rf"(?P=i)(?P=v)\.(?P<method>{_ID})\((?P<args>[^\n]*)\);$",
    re.M,
)
_TEMP = re.compile(rf"var ({_ID}): [^=]+ = ([^\n]+);$")


def _split_arguments(args):
    out, depth, start, quote = [], 0, 0, ""
    for i, c in enumerate(args):
        if quote:
            if c == quote and args[i - 1] != "\\":
                quote = ""
        elif c in "\"'":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and not depth:
            out.append(args[start:i].strip())
            start = i + 1
    out.append(args[start:].strip())
    return out


def _uses(name, text):
    """Count reads and writes of the local ``name``, ignoring members called the same."""
    return len(re.findall(rf"(?<![\w.]){name}\b", text))


def _receiver_calls(src):
    """Pass single-use argument locals inline, so the receiver is checked before them."""

    def join(m):
        matches = [_TEMP.match(line.strip()) for line in m["temps"].splitlines()]
        temps = [(t[1], t[2]) for t in matches if t]
        args = _split_arguments(m["args"])
        names = [m["v"], *(name for name, _ in temps)]
        if len(temps) != len(matches) or any(_uses(n, m[0]) != _uses(n, src) for n in names):
            return m[0]
        positions = []
        for name, _ in temps:
            used = [k for k, arg in enumerate(args) if _uses(name, arg)]
            if len(used) != 1 or _uses(name, m[0]) != 2:
                return m[0]
            positions.append(used[0])
        # Declaration order must stay the evaluation order.
        if positions != sorted(set(positions)):
            return m[0]
        for (name, value), k in zip(temps, positions):
            text = value if args[k] == name else f"({value})"
            args[k] = re.sub(rf"(?<![\w.]){name}\b", lambda _: text, args[k])
        return f"{m['i']}{m['value']}.{m['method']}({', '.join(args)});"

    return _RECEIVER.sub(join, src)


def _early_checks(ops):
    """Count receivers checked as soon as they are loaded, before anything uses them."""
    count = 0
    for load, check, after in zip(ops, ops[1:], ops[2:]):
        if load.startswith("Field. ") and check.startswith("NullCheck. "):
            reg = check.split(" ")[1].rstrip(".")
            if load.startswith(f"Field. {reg}.") and not re.search(rf"\b{reg}\b", after):
                count += 1
    return count


def recover(src, orig, rebuilt, pseudo):
    """Recover inlined helper conditions witnessed by the two opcode listings."""
    if not orig or not rebuilt or orig == rebuilt:
        return src
    # A duplicated arm or a recomputed coordinate shows up as extra rebuilt work.
    if _count(rebuilt, "Add. ") + _count(rebuilt, "Sub. ") > _count(orig, "Add. ") + _count(orig, "Sub. "):
        src = _probe_coordinates(_collision_calls(src))
    # An omitted optional passes two nulls; a written default materializes a flag and a reference.
    if _count(rebuilt, "Ref. ") > _count(orig, "Ref. "):
        src = _SIGHT_DEFAULT.sub(r"\1, (null : Null<Int>))", src)
        src = _NULL_DEFAULT.sub(r"(\1(null : Null<Bool>)\2)", src)
    if _count(rebuilt, "GetThis. ") > _count(orig, "GetThis. "):
        src = _COOLDOWN.sub(r"\g<head>\g<cd>.baseFps", src)
    # A constant selector folds into a direct call and loses the bound closure.
    if _count(orig, "InstanceClosure. ") > _count(rebuilt, "InstanceClosure. "):
        src = _callback_picks(src)
    if _count(orig, "Shl. ") > _count(rebuilt, "Shl. "):
        src = _spot_bits(src)
    # Compound assignment checks the receiver register, a plain ``this`` store does not.
    if _count(orig, "NullCheck. r0") > _count(rebuilt, "NullCheck. r0"):
        src = _compound_fields(src)
    # A stored comparison is tested again only when the branch re-evaluates it.
    if _count(orig, "JFalse. ") > _count(rebuilt, "JFalse. "):
        src = _REPEATED_TEST.sub(r"\g<head>\g<i>if (\g<v>) {", src)
    if _count(rebuilt, "SafeCast. ") > _count(orig, "SafeCast. "):
        src = _unused_arrays(src)
    if _early_checks(orig) > _early_checks(rebuilt):
        src = _receiver_calls(src)
    # Arms joining through an extra move leave one more copy than the original.
    if _count(orig, "JAlways. ") > _count(rebuilt, "JAlways. "):
        src = _heading_arms(src)
    if _count(orig, "NullCheck. ") > _count(rebuilt, "NullCheck. "):
        src = _heading_receivers(src)
    if _count(rebuilt, "JSLt. ") > _count(orig, "JSLt. "):
        if ".getGroundYr(" in src:
            src = _ground_support(src)
        if ".collisions[" in src and "else" in src:
            src = _duplicated_arms(src)
    return src
