"""Fold inlined CastleDB value rolls back into calls on `Cdb`.

A CastleDB property is a number, a bool, a hex string or a `[min, max]` array,
and the original compiler inlined the conversion at every call site, together
with the draw from an optional seeded generator. The decompiler writes the
expansion with temporaries in many arrangements. Folding it also restores the
`Rand` draws whose seed update is spread over registers.

The target project must declare `Cdb.rollRange`, `Cdb.rollTier`, `Cdb.toFloat`,
`Cdb.averageRange`, `Cdb.averageFloat`, `Rand.int`, `Rand.random` and `Rand.rand` as `inline`. Every rewrite is a
proposal: rebuild and compare it.
"""

import collections
import re

from . import library_calls
from .cooldown_calls import (
    _balanced,
    _code,
    _dead_after,
    _declarations,
    _definition,
    _indent,
    _narrow,
    _replace,
    _until,
)
from .statements import Block, parse, render, uses

_ID = r"[A-Za-z_]\w*"
_PATH = rf"{_ID}(?:\.{_ID})*"


_PICK = re.compile(
    rf"^if \((?:(?P<a>!)(?P<d>{_ID}) && !|(?:(?P<e>{_ID}) \|\| )?(?P<b>!)?)Cdb\.NO_RANDOM\) \{{$"
)


def _passed(src, name, constant, closure):
    """`name` as an argument, or None when it only ever holds `constant`.

    A closure that reads such a local of the enclosing method captures it, so
    there the argument stays.
    """
    if name in (None, constant):
        return None
    values = re.findall(rf"(?<![\w.]){name}(?:\s*:\s*[^=;\n]+)? = ([^;\n]+);", src)
    if not values or set(values) != {constant}:
        return name
    captured = closure is not None and not re.search(rf"\bvar {name}\b", closure)
    return name if captured and re.search(rf"\bvar {name}\b", src) else None


def _range_parts(block, src, closure):
    """`(result, array, rng, deterministic, method)` for an expanded value-or-[min, max] roll."""
    head = re.match(rf"^\s*if \((?P<a>{_PATH})\.length == 1\) \{{$", block.head)
    if not head or not block.rest:
        return None
    array = head["a"]
    a = re.escape(array)
    text = render([block])
    lines = [line.strip() for line in text.split("\n")]
    if "Math.random()" not in text or f"{array}[1]" not in text or "Type.ValueType.TInt" not in text:
        return None
    calls = set(re.findall(r"([\w.]*)\(", text))
    if (
        calls
        - {"", "if", "cast", "Math.random", "Std.int", "Type.typeof"}
        - {c for c in calls if c.endswith((".rand", ".int"))}
    ):
        return None
    inner = [node for node in block.body if isinstance(node, Block)]
    pick = _PICK.match(inner[0].head.strip()) if inner else None
    if not pick:
        return None
    plain = inner[0].rest[0][1] if pick["a"] or pick["b"] else inner[0].body
    target = [m[1] for line in _code(plain) if (m := re.match(rf"^({_PATH}) = {a}\[0\];$", line))]
    if len(target) != 1:
        return None
    result = target[0]
    for name in set(re.findall(rf"^(?:var )?({_ID})(?:: [^=]+)? = ", "\n".join(lines), re.M)):
        if name != result and uses(src, name) > uses(text, name):
            if not _dead_after(src, src.index(text) + len(text), name):
                return None
    tested = set(re.findall(rf"\(({_ID}) == null[) ]", text))
    drawn = set(re.findall(rf"({_ID})(?:\.seed \* 16807\.0|\.rand\(\)|\.int\(\) % 10007 / 10007\.0)", text))
    rng = None
    if "null" not in drawn:
        if len(drawn) != 1 or not tested:
            return None
        rng = next(iter(tested)) if len(tested) == 1 else next(iter(drawn))
    elif closure is not None and len(tested - {"null"}) == 1:
        # The draw was folded to `null`, but the closure still tests the local.
        rng = next(iter(tested - {"null"}))
    return (
        result,
        array,
        _passed(src, rng, "null", closure),
        _passed(src, pick["d"] or pick["e"], "false", closure),
        "rollRange",
    )


_ARM = (
    r"{t} = cast\({v}, Float\);",
    r"{t} = \(cast\({v}, Bool\) == true \? 1\.0 : 0\.0\);",
    r"(?:var )?{id}(?:: Array<Float>)? = (?:cast )*{v};",
    r'{t} = \({id} != String \? 0\.0 : cast\(Std\.parseInt\("0x" \+ \(+{v} == null \? null : Std\.string\({v}\)\)+\.substr\(1, 999\)\), Int\)\);?',
    r"{t} = Cdb\.(?:roll(?:Range|Tier)|averageRange)\([^;]*\);",
    r'{t} = cast\(Std\.parseInt\("0x" \+ \(+{v} == null \? null : Std\.string\({v}\)\)+\.substr\(1, 999\)\), Int\);',
    # The same conversion with its operands left in registers.
    r"(?:var )?{id}(?:: String)? = \(+{v} == null \? null : Std\.string\({v}\)\)+(?:\.substr\(1, 999\))?;",
    r"(?:var )?{id}(?:: String)? = (?:Std\.string\({v}\)|null);",
    r"(?:var )?{id}(?:: Bool)? = cast\({v}, Bool\);",
    r"{t} = \({id} == true \? 1\.0 : 0\.0\);",
    r"(?:var )?{id}(?:: String)? = {id}\.substr\(1, 999\);",
    r'{t} = cast\(Std\.parseInt\("0x" \+ {id}(?:\.substr\(1, 999\))?\), Int\);',
    r"(?:var )?{id}: (?:libs\.)?Rand = null;",
    r"(?:var )?{id}: Bool = false;",
    r"{t} = [01]\.0;",
)


def _value_parts(block, src, closure):
    """`(result, value, rng, deterministic, method)` for an expanded dynamic value conversion."""
    head = re.match(rf"^\s*if \((?P<v>{_PATH}) == null\) \{{$", block.head)
    if not head or len(block.rest) != 1 or block.rest[0][0].strip() != "} else {":
        return None
    value = head["v"]
    zero = _code(block.body)
    other = block.rest[0][1]
    switches = [n for n in other if isinstance(n, Block) and n.head.strip().startswith("switch (")]
    if len(zero) != 1 or len(switches) != 1:
        return None
    m = re.match(rf"^({_PATH}) = 0\.0;$", zero[0])
    text = render(switches)
    if not m or '"0x"' not in text or "case TBool:" not in text:
        return None
    result = m[1]
    roll = re.findall(r"Cdb\.(roll(?:Range|Tier)|averageRange)\(([^()]*)\);", text)
    if len(roll) != 1:
        return None
    patterns = [p.format(t=re.escape(result), v=re.escape(value), id=_ID) for p in _ARM]
    for line in _code(other):
        if re.match(r"^(?:case\b.*:|default:|switch \(.*\{|if \(.*\{|\}.*|break;)$", line):
            continue
        if re.match(rf"^(?:var )?{_ID}(?:: [^=]+)? = Type\.typeof\({re.escape(value)}\);$", line):
            continue
        if not any(re.fullmatch(p, line) for p in patterns):
            return None
    method, passed = roll[0]
    if method == "averageRange":
        return result, value, None, None, "averageFloat"
    arguments = passed.split(", ")[1:]
    return result, value, (arguments + [None])[0], (arguments + [None, None])[1], "toFloat"


def _rolls(nodes, root, parts, closure=None, tiered=False):
    """Replace every block that `parts` recognizes by a call on `Cdb`."""
    for node in nodes:
        if isinstance(node, Block):
            scope = render([node]) if re.search(r"\bfunction\b|->", node.head) else closure
            # An arm of a dynamic value conversion keeps the deterministic flag.
            inside = tiered or (node.head.lstrip().startswith("switch (") and "case TBool:" in render([node]))
            _rolls(node.body, root, parts, scope, inside)
            for _, body in node.rest:
                _rolls(body, root, parts, scope, inside)
    at = 0
    while at < len(nodes):
        head = nodes[at].head if isinstance(nodes[at], Block) else ""
        if re.search(r"(?:== null|\.length == 1)\) \{$", head) and (
            found := parts(nodes[at], render(root), closure)
        ):
            result, value, rng, deterministic, name = found
            arguments = [value]
            if deterministic:
                arguments += [rng or "null", deterministic]
            elif rng:
                arguments.append(rng)
            if name == "rollRange" and (deterministic or tiered):
                name = "rollTier"
            indent = _indent(nodes[at].head)
            at = _replace(
                nodes, at, at + 1, f"{indent}{result} = Cdb.{name}({', '.join(arguments)});", render(root)
            )
        at += 1


def _feed(nodes, root, names):
    """Pass single-use operands in place and drop the flags that are no longer read."""
    for node in nodes:
        if isinstance(node, Block):
            _feed(node.body, root, names)
            for _, body in node.rest:
                _feed(body, root, names)
    at = 0
    while at < len(nodes):
        line = isinstance(nodes[at], str) and re.match(
            rf"^(\s*)({_PATH}) = Cdb\.(rollRange|rollTier|toFloat|averageRange|averageFloat)\(({_ID})(.*)\);$",
            nodes[at],
        )
        if line:
            indent, result, method, value, rest = line.groups()
            found = _definition(nodes, at, value)
            if found and uses(render(root), value) <= 2 and not found[1].startswith("cast"):
                i, source = found
                if _dead_after(
                    render(root), len(render(_until(root, nodes, at))) + len(nodes[at]) + 1, value
                ):
                    nodes[at] = f"{indent}{result} = Cdb.{method}({source}{rest});"
                    del nodes[i]
                    at -= 1
            if re.fullmatch(_ID, result):
                j = at - 1
                while (
                    j >= 0
                    and isinstance(nodes[j], str)
                    and re.match(rf"^\s*var {_ID}(?::[^=]+)?(?: = (?:null|false))?;$", nodes[j])
                ):
                    if re.match(rf"^\s*var {result}: [\w.]+;$", nodes[j]):
                        nodes[at] = f"{indent}var {result}: Float = {nodes[at].split(' = ', 1)[1]}"
                        del nodes[j]
                        at -= 1
                        break
                    j -= 1
        at += 1
    for i in range(len(nodes) - 1, -1, -1):
        flag = isinstance(nodes[i], str) and re.match(
            rf"^\s*var ({_ID})(?::[^=]+)? = (?:null|false);$", nodes[i]
        )
        if flag and flag[1] in names and uses(render(root), flag[1]) == 1:
            del nodes[i]


_LENGTH = re.compile(
    rf"^ *(?P<n>{_ID}) = (?P<a>{_PATH})\.length;\n(?P<i> *)if \((?P=n) == 1\) \{{$", re.MULTILINE
)
_MEAN = re.compile(
    rf"^(?P<i> *)(?:var (?P<t>{_ID}): Float|(?P<r>{_PATH})) = \(*(?P<a>{_ID})\.length == 1 \? (?P=a)\[0\] : "
    rf"\((?P=a)\[0\] \+ (?P=a)\[1\]\) \* 0\.5\)+;(?(t)\n *(?P<u>{_PATH}) = (?P=t);)$",
    re.MULTILINE,
)


def _lengths(src):
    """Read the array length in the test again when a register held it."""
    while m := _LENGTH.search(src):
        if not _dead_after(src, m.end(), m["n"]):
            break
        src = f"{src[: m.start()]}{m['i']}if ({m['a']}.length == 1) {{{src[m.end() :]}"
    return src


def _term(name, values):
    """`name` with the registers that only carry a value replaced by it."""
    while name in values:
        name = values[name]
    return name


def _mean(block, src):
    """`(result, array)` for the written-out deterministic roll: the value or the average."""
    head = re.match(rf"^\s*if \((?P<a>{_ID})\.length == 1\) \{{$", block.head)
    if not head or len(block.rest) != 1 or block.rest[0][0].strip() != "} else {":
        return None
    array = head["a"]
    first = _code(block.body)
    single = len(first) == 1 and re.match(rf"^({_PATH}) = {array}\[0\];$", first[0])
    if not single:
        return None
    result, values, written = single[1], {}, set()
    for line in _code(block.rest[0][1]):
        m = re.match(rf"^(?:var )?({_PATH})(?:: Float)? = (.+);$", line)
        if not m:
            return None
        parts = m[2].split(" ")
        if len(parts) == 3 and parts[1] in ("+", "*"):
            value = f"({_term(parts[0], values)} {parts[1]} {_term(parts[2], values)})"
        else:
            value = _term(m[2], values)
        values[m[1]] = value
        written.add(m[1])
    if values.get(result) != f"(({array}[0] + {array}[1]) * 0.5)":
        return None
    after = src.index(render([block])) + len(render([block]))
    if not all(_dead_after(src, after, name) for name in written - {result}):
        return None
    return result, array


def _means(nodes, root):
    for at, node in enumerate(nodes):
        if not isinstance(node, Block):
            continue
        _means(node.body, root)
        for _, body in node.rest:
            _means(body, root)
        if found := _mean(node, render(root)):
            nodes[at] = f"{_indent(node.head)}{found[0]} = Cdb.averageRange({found[1]});"


def fold_ranges(src):
    """Fold value-or-[min, max] reads into the `Cdb` roll, average and conversion calls."""
    if "Cdb.NO_RANDOM" not in src and ".length == 1" not in src and "Cdb.roll" not in src:
        return src
    root = parse(_lengths(src))
    _rolls(root, root, _range_parts)
    _means(root, root)
    text = _MEAN.sub(lambda m: f"{m['i']}{m['r'] or m['u']} = Cdb.averageRange({m['a']});", render(root))
    root = parse(text)
    _rolls(root, root, _value_parts)
    if render(root) == src:
        return src
    flags = set(re.findall(rf"\b({_ID})(?::[^=\n]+)? = (?:null|false);", src))
    _feed(root, root, flags)
    result = render(root)
    for name in set(re.findall(rf"Cdb\.roll(?:Range|Tier)\([^;\n]*, ({_ID})[,)]", result)):
        result = re.sub(rf"\bvar {name}: [^=;\n]+ = null;", f"var {name}: libs.Rand = null;", result)
    return result


def _enclosed(text, start):
    """The end of the parenthesized expression that opens at `start`."""
    depth = 0
    for i in range(start, len(text)):
        depth += (text[i] == "(") - (text[i] == ")")
        if not depth:
            return i + 1
    return None


def _read(line, name, rng):
    """`line` with the reduction of the drawn value `name` written as one call."""
    m = re.search(rf"\(?\(Std\.int\({name}\) & 1073741823\)(?: : Int\))?", line)
    if not m or uses(line, name) != 1 or not _balanced(m[0]):
        return None
    tail = line[m.end() :]
    if tail.startswith(" % 10007 / 10007.0"):
        return line[: m.start()] + f"{rng}.rand()" + tail[len(" % 10007 / 10007.0") :]
    if not tail.startswith(" % "):
        return line[: m.start()] + f"{rng}.int()" + tail
    if tail[3:4] == "(":
        end = _enclosed(tail, 3)
    else:
        limit = re.match(rf"(?:{_PATH}|\d+)(?![\w.(\[])", tail[3:])
        end = limit and 3 + limit.end()
    return end and line[: m.start()] + f"{rng}.random({tail[3:end]})" + tail[end:]


def _draw(nodes, at):
    """`(end, lines, registers)` replacing a seed update split over registers, or None."""
    text = [
        node.strip() if isinstance(node, str) else node.head.strip() if isinstance(node, Block) else ""
        for node in nodes[at : at + 16]
    ]
    indent = isinstance(nodes[at], str) and _indent(nodes[at])
    head = re.match(
        rf"^(?:var (?P<x>{_ID}): Float = |(?P<y>{_ID}) = )(?P<open>\()?(?P<r>{_PATH})\.seed \* 16807\.0\)?"
        r"(?P<mod> % 2147483647\.0)?;$",
        text[0],
    )
    if not head:
        return None
    name, rng = head["x"] or head["y"], head["r"]
    i = 1
    declared = []

    def skip():
        nonlocal i
        while i < len(text) and re.match(rf"^var {_ID}: [\w.]+;$", text[i]):
            declared.append(text[i])
            i += 1
        return text[i] if i < len(text) else ""

    if not head["mod"]:
        line = skip()
        if line == f"{name} %= 2147483647.0;":
            i += 1
        elif m := re.match(rf"^(?:var )?({_ID})(?:: Float)? = {name} % 2147483647\.0;$", line):
            name, i = m[1], i + 1
        else:
            return None
    if skip() != f"{rng}.seed = {name};":
        return None
    i += 1
    if (line := skip()) and (read := _read(line, name, rng)):
        node = nodes[at + i]
        if isinstance(node, Block):
            node.head = _indent(node.head) + read
            return at + i, [indent + line for line in declared], {name}
        return at + i + 1, [indent + line for line in [*declared, read]], {name}
    # Follow the drawn value through the registers that reduce it to a range.
    registers, state, constants, bound = {name}, "float", {}, None
    end, result, between = i, None, []
    while skip() and isinstance(nodes[at + i], str):
        line = text[i]
        if m := re.match(rf"^(?:var )?({_ID})(?:: Int)? = (1073741823|10007(?:\.0)?);$", line):
            constants[m[1]] = m[2]
            i += 1
            continue
        for register, value in constants.items():
            line = re.sub(rf"(?<=[&%/] ){register};$|(?<=[&%/]= ){register};$", value + ";", line)
        source = "(?:" + "|".join(sorted(registers, key=len, reverse=True)) + ")"
        target = rf"^(?:var )?(?P<t>{_ID})(?:: (?:Int|Float))? = "
        step = None
        if state == "float":
            if m := re.match(rf"{target}Std\.int\({source}\);$", line):
                step = m["t"], "int"
            elif m := re.match(rf"{target}\(?Std\.int\({source}\) & 1073741823\)?;$", line):
                step = m["t"], "bits"
        elif state == "int":
            if m := re.match(rf"{target}{source} & 1073741823;$|^(?P<c>{source}) &= 1073741823;$", line):
                step = m["t"] or m["c"], "bits"
        elif state == "bits":
            limit = r"(?P<n>\(\([^;]*\) : Int\)|[\w.]+)"
            if m := re.match(rf"{target}{source} % {limit};$|^(?P<c>{source}) %= (?P<o>[\w.]+);$", line):
                step, bound = (m["t"] or m["c"], "ranged"), m["n"] or m["o"]
        elif state == "ranged" and bound == "10007":
            if m := re.match(rf"{target}{source} / 10007\.0;$|^(?P<c>{source}) /= 10007\.0;$", line):
                step = m["t"] or m["c"], "unit"
            elif m := re.match(rf"{target}{source};$", line):
                step = m["t"], "ranged"
        if not step:
            # Unrelated arithmetic, such as the range limit, may sit between the steps.
            unrelated = re.match(
                rf"^(?:var )?{_ID}(?:: (?:Int|Float))? = [\w. +*/()\[\]-]+;$|^{_ID}(?:\+\+|--| [-+*]= [\w.]+);$",
                line,
            )
            if (
                state in ("unit", "ranged")
                or not unrelated
                or any(uses(line, r) for r in registers)
                or re.search(r"\w\(", line)
            ):
                break
            between.append(line)
            i += 1
            continue
        register, state = step
        registers.add(register)
        i += 1
        if state in ("ranged", "unit"):
            call = f"{rng}.rand()" if state == "unit" else f"{rng}.random({bound})"
            end, result = i, (register, call, "Float" if state == "unit" else "Int")
            if state == "unit" or bound != "10007":
                break
    if not result:
        return None
    register, call, kind = result
    typed = any(re.match(rf"^var {register}(?:: {kind}\b|: [\w.]+;$)", line) for line in text[:end])
    lines = [indent + line for line in [*declared, *between] if not line.startswith(f"var {register}:")]
    lines.append(f"{indent}{'var ' if typed else ''}{register}{': ' + kind if typed else ''} = {call};")
    return at + end, lines, registers - {register}


def _draws(nodes, root):
    for node in nodes:
        if isinstance(node, Block):
            _draws(node.body, root)
            for _, body in node.rest:
                _draws(body, root)
    at = 0
    while at < len(nodes):
        if isinstance(nodes[at], str) and ".seed * 16807.0" in nodes[at] and (found := _draw(nodes, at)):
            end, lines, temporaries = found
            src = render(root)
            after = len(render(_until(root, nodes, end)))
            if all(_dead_after(src, after, name) for name in temporaries):
                kept = _declarations(nodes[at:end], src, _indent(nodes[at]))
                lines = [
                    line
                    for line in kept
                    if line not in lines and not any(uses(x, line.split()[1][:-1]) for x in lines)
                ] + lines
                # The `seed = r.seed;` read before the multiplication goes with the update.
                previous = (
                    re.match(rf"^\s*(?:var )?({_ID})(?:: Float)? = ({_PATH})\.seed;$", str(nodes[at - 1]))
                    if at
                    else None
                )
                start = at - 1 if previous and _dead_after(src, after, previous[1]) else at
                nodes[start:end] = lines
                at = start + len(lines)
                continue
        at += 1


def fold_draws(src):
    """Fold a seed update that is spread over registers into `random` or `rand`."""
    if ".seed * 16807.0" not in src:
        return src
    root = parse(src)
    _draws(root, root)
    return library_calls.fold(render(root))


def fold(src):
    result = fold_draws(fold_ranges(src))
    if result == src:
        return src
    # Locals that lost an assignment were registers reused by the expansion.
    assigned = rf"(?<![\w.])({_ID}) (?:[-+*/]?= )"
    dropped = collections.Counter(re.findall(assigned, src))
    dropped -= collections.Counter(re.findall(assigned, result))
    return _narrow(result, sorted(dropped))


def recover(src, orig, rebuilt, pseudo):
    """Propose roll and draw calls while the rebuilt method still differs."""
    if not orig or not rebuilt or orig == rebuilt:
        return src
    return fold(src)
