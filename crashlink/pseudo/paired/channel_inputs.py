"""Recover operand conversions and arithmetic staging for packed colors."""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

_ID = r"[A-Za-z_]\w*"
_INT = r"-?\d+"
_FLOAT = r"-?\d+\.\d+"
_VALUE = rf"(?:{_ID}|{_INT})"
_WEIGHT = rf"(?:{_ID}|{_FLOAT})"
_RGB = (" >>> 16", " >>> 8 & 255", " & 255")
_BITS = ((("UShr", "16"),), (("UShr", "8"), ("And", "255")), (("And", "255"),))
_ASSIGN = re.compile(rf"(?:var )?({_ID})(?:: Float)? = (.+);")
_DECLARE = re.compile(rf"var {_ID}: Float;")
_INTERPOLATE = re.compile(rf"(?:({_ID}) \+ )?\((.+) - ({_ID})\) \* ({_WEIGHT})")
_WRITE = re.compile(rf"((?:{_ID}\.)+)([rgb]) = Std\.int\(\((.+) > 0\.0 \? (.+)\)\) / 255\.0;")


@dataclass(frozen=True)
class _Mix:
    left: str | None
    right: str | None
    weight: str | None


@dataclass(frozen=True)
class _Part:
    inputs: tuple[str, str, str]
    result: str
    receiver: str | None
    stop: int
    edits: list[tuple[int, str]]
    weight_line: int


def _at(ops, i, name, register):
    if i >= 0 and len(op := ops[i]) == 3 and op[:2] == [name, register]:
        return op[2]
    return None


def _read_bits(ops, i, register, bits):
    for name, immediate in reversed(bits):
        if i < 1 or len(op := ops[i]) != 4 or op[:2] != [name, register]:
            return None
        if _at(ops, i - 1, "Int", op[3]) != immediate:
            return None
        register = op[2]
        i -= 2
    return i, register


def _read_channel(ops, i, result, bits):
    register = _at(ops, i, "ToUFloat", result)
    if register is None or (read := _read_bits(ops, i - 1, register, bits)) is None:
        return None
    end, color = read
    literal = _at(ops, end, "Int", color)
    return end - (literal is not None), color, literal


def _mix_ops(ops):
    parts = []
    for i in range(2, len(ops)):
        add, mul = ops[i], ops[i - 1]
        if add[0] != "Add" or mul[0] != "Mul" or add[3] != mul[1]:
            continue
        weight = mul[3]
        sub_at = i - 2
        inline_weight = _at(ops, sub_at, "Float", weight)
        sub_at -= inline_weight is not None
        if sub_at < 0 or (sub := ops[sub_at])[0] != "Sub" or sub[1] != mul[2] or sub[3] != add[2]:
            continue
        for ch, bits in enumerate(_BITS):
            rhs = _read_channel(ops, sub_at - 1, sub[2], bits)
            if rhs is None:
                continue
            left = _read_channel(ops, rhs[0], sub[3], bits)
            if left is None:
                continue
            start, a, a_literal = left
            _, b, b_literal = rhs
            parts.append((ch, a_literal or a, b_literal or b, inline_weight or weight, start, i))
            break
    for red, green, blue in zip(parts, parts[1:], parts[2:]):
        if [red[0], green[0], blue[0]] != [0, 1, 2] or not red[1:4] == green[1:4] == blue[1:4]:
            continue
        # Round/store instructions can separate the three channel calculations.
        if blue[-1] - red[-1] >= 90:
            continue
        _, a, b, weight, start, _ = red
        hoisted = _at(ops, start, "Float", weight)
        if hoisted and any(
            len(op) >= 2 and op[1] == weight and not op[0].startswith(("J", "NullCheck", "Set"))
            for op in ops[start + 1 : blue[-1] - 1]
        ):
            continue
        constant = hoisted or (weight if re.fullmatch(_FLOAT, weight) else None)
        yield _Mix(_source_int(a), _source_int(b), constant), bool(hoisted)


def _source_int(value):
    # The resolved constant pool prints signed source literals as unsigned words.
    return str(int(value) & 0xFFFFFFFF) if re.fullmatch(_INT, value) else None


def _unwrap(expr):
    while expr.startswith("(") and expr.endswith(")"):
        depth = 0
        for i, c in enumerate(expr):
            depth += (c == "(") - (c == ")")
            if depth == 0:
                break
        if i != len(expr) - 1:
            break
        expr = expr[1:-1]
    return expr


def _extract(expr, channel):
    expr = _unwrap(_unwrap(expr).removesuffix(" : UInt"))
    suffix = _RGB[channel]
    if not expr.endswith(suffix):
        return None
    value = _unwrap(expr[: -len(suffix)]).removesuffix(" : UInt")
    return value if re.fullmatch(_VALUE, value) else None


def _unsigned(value, channel):
    # Typing the literal before the bit operations also prevents constant folding.
    base = f"({value} : UInt)" if _source_int(value) is not None else value
    return f"(({base}{_RGB[channel]}) : UInt)"


def _with_rhs(assign, expression):
    return assign[0][: assign.start(2)] + expression + ";"


def _source_part(rows, start, channel):
    indent = rows[start][1]

    def assignment(i):
        if i < len(rows) and rows[i][1] == indent:
            return _ASSIGN.fullmatch(rows[i][2])
        return None

    a, b = assignment(start), assignment(start + 1)
    if not a or not b or (left := _extract(a[2], channel)) is None:
        return None
    separate = _extract(b[2], channel)
    calc_at = start + 1 + (separate is not None)
    calc = assignment(calc_at)
    mix = _INTERPOLATE.fullmatch(calc[2]) if calc else None
    if mix is None or mix[3] != a[1] or mix[1] not in (None, a[1]):
        return None
    if separate is not None:
        if mix[2] != b[1] or mix[1] is None:
            return None
        right, rhs = separate, b[1]
    else:
        right = _extract(mix[2], channel)
        if right is None:
            return None
        rhs = _unsigned(right, channel)
    expr = (f"{a[1]} + " if mix[1] else "") + f"({rhs} - {a[1]}) * {mix[4]}"
    edits = [(start, _with_rhs(a, _unsigned(left, channel)))]
    if separate is not None:
        edits.append((start + 1, _with_rhs(b, _unsigned(right, channel))))
    edits.append((calc_at, _with_rhs(calc, expr)))
    i = calc_at + 1
    result, repeated = calc.groups()
    if not mix[1]:
        addition = assignment(i)
        if addition is None or addition[2] != f"{a[1]} + {result}":
            return None
        result, repeated = addition.groups()
        i += 1
    receiver = None
    if i < len(rows) and rows[i][1] == indent and (write := _WRITE.fullmatch(rows[i][2])):
        rounding = f"{result} + 0.5 : ({result} < 0.0 ? {result} - 0.5 : 0.0)"
        if write[2] != "rgb"[channel] or write[3] not in (result, repeated) or write[4] != rounding:
            return None
        receiver = write[1]
        if write[3] != result:
            edits.append((i, write[0].replace(f"(({repeated} > 0.0 ?", f"(({result} > 0.0 ?", 1)))
        i += 1
    return _Part((left, right, mix[4]), result, receiver, i, edits, calc_at)


def _source_mixes(src):
    rows = []
    for i, line in enumerate(src.split("\n")):
        stmt = line.lstrip()
        if not _DECLARE.fullmatch(stmt):
            rows.append((i, line[: len(line) - len(stmt)], stmt))
    i = 0
    while i < len(rows):
        start = i
        parts = []
        for ch in range(3):
            if i == len(rows) or rows[i][1] != rows[start][1] or (part := _source_part(rows, i, ch)) is None:
                break
            if parts and (part.inputs, part.receiver) != (parts[0].inputs, parts[0].receiver):
                break
            parts.append(part)
            i = part.stop
        if len(parts) != 3:
            i = start + 1
            continue
        if parts[0].receiver is None:
            tail = "\n".join(row[2] for row in rows[i : i + 8])
            if not all(f"Std.int(({p.result} > 0.0 ? {p.result} + 0.5" in tail for p in parts):
                continue
        a, b, weight = parts[0].inputs
        yield (
            _Mix(_source_int(a), _source_int(b), weight if re.fullmatch(_FLOAT, weight) else None),
            rows[start][0],
            [(rows[j][0], rows[j][1] + stmt) for p in parts for j, stmt in p.edits],
            [rows[p.weight_line][0] for p in parts],
        )


def _fresh(prefix, taken, start):
    while (name := f"rtChannel{prefix}{start}") in taken:
        start += 1
    taken.add(name)
    return name


def _recover_mixes(src, orig, rebuilt):
    original = Counter(_mix_ops(orig))
    missing = original - Counter(_mix_ops(rebuilt))
    if not missing:
        return src
    candidates = list(_source_mixes(src))
    available = Counter(key for key, *_ in candidates)
    lines = src.split("\n")
    taken = set(re.findall(_ID, src))
    for key, line, edits, weight_lines in candidates:
        inline, hoisted = original[key, False], original[key, True]
        if (inline and hoisted) or inline + hoisted != available[key] or not missing[key, bool(hoisted)]:
            continue
        for where, text in edits:
            lines[where] = text
        if hoisted:
            name = _fresh("Weight", taken, line)
            tail = f" * {key.weight};"
            for where in weight_lines:
                lines[where] = lines[where].removesuffix(tail) + f" * {name};"
            indent = lines[line][: len(lines[line]) - len(lines[line].lstrip())]
            lines[line] = f"{indent}var {name}: Float = {key.weight};\n" + lines[line]
    return "\n".join(lines)


_CLAMP = re.compile(
    rf"^(?P<p> +)if \((?P<x>{_ID}) < 0\.0\) {{\n"
    rf"(?P=p)    (?P<y>{_ID}) = 0\.0;\n"
    r"(?P=p)} else {\n"
    r"(?P=p)    if \((?P=x) > 1\.0\) {\n"
    r"(?P=p)        (?P=y) = 1\.0;\n"
    r"(?P=p)    } else {\n"
    r"(?P=p)        (?P=y) = (?P=x);\n"
    r"(?P=p)    }\n(?P=p)}\n"
    r"(?=(?:[^\n]*\n)?[^\n]*Std\.int\((?P=y) \* 255\.0 \+ 0\.499\))",
    re.M,
)
_CLAMP_OP = re.compile(
    r"^Float\. (r\d+)\. 0\.0\nFloat\. (r\d+)\. 1\.0\nJNotLt\. (r\d+)\. \1\. 2\n"
    r"Mov\. (r\d+)\. \1\nJAlways\. 4\nJNotLt\. \2\. \3\. 2\nMov\. \4\. \2\n"
    r"JAlways\. 1\nMov\. \4\. \3\nFloat\. (r\d+)\. 255\.0\nMul\. (r\d+)\. \4\. \5\n"
    r"Float\. (r\d+)\. 0\.499\nAdd\. r\d+\. \6\. \7",
    re.M,
)
_SCALE = "0.00392156862745098"
_SCALE_LITERAL = re.escape(_SCALE)
_SCALE_SRC = re.compile(
    rf"^(?P<p> +)var (?P<r>{_ID}): Float = (?P<red>\((?P<rgb>{_ID}) >> 16 & 255\)) \* {_SCALE_LITERAL};\n"
    rf"(?P=p)var (?P<g>{_ID}): Float = (?P<green>\((?P=rgb) >> 8 & 255\)) \* {_SCALE_LITERAL};\n"
    rf"(?P=p)var (?P<b>{_ID}): Float = (?P<blue>\((?P=rgb) & 255\)) \* {_SCALE_LITERAL};\n"
    rf"(?P=p)var (?P<a>{_ID}): Float = (?P<alpha>\((?P=rgb) >>> 24\)) \* {_SCALE_LITERAL};",
    re.M,
)
_SCALE_BITS = ((("SShr", "16"), ("And", "255")), (("SShr", "8"), ("And", "255")), _BITS[2], (("UShr", "24"),))


def _scale_ops(ops):
    for start, op in enumerate(ops):
        if len(op) != 3 or op[0] != "Float" or op[2] != _SCALE:
            continue
        i = start
        color = None
        channels = []
        for bits in _SCALE_BITS:
            i += len(bits) * 2 + 2
            if i >= len(ops) or (mul := ops[i])[0] != "Mul" or mul[1] != mul[2] or mul[3] != op[1]:
                break
            signed = _at(ops, i - 1, "ToSFloat", mul[1])
            read = _read_bits(ops, i - 2, signed, bits) if signed is not None else None
            if read is None or (color is not None and color != read[1]):
                break
            color = read[1]
            channels.append(mul[1])
        else:
            factors = []
            for channel in channels[:3]:
                if i + 3 >= len(ops):
                    break
                literal, mul, move = ops[i + 1 : i + 4]
                if len(literal) != 3 or literal[0] != "Float" or mul[0] != "Mul":
                    break
                if mul[2:] != [channel, literal[1]] or move != ["Mov", channel, mul[1]]:
                    break
                factors.append(literal[2])
                i += 3
            yield tuple(factors)


def _recover_scales(src, orig, rebuilt, taken):
    original = list(_scale_ops(orig))
    if not original or len(original) <= sum(1 for _ in _scale_ops(rebuilt)):
        return src
    sites = list(_SCALE_SRC.finditer(src))
    if len(original) != len(sites) or len(set(original)) != 1:
        return src
    for site, factors in reversed(list(zip(sites, original))):
        pad = site["p"]
        factor = _fresh("Scale", taken, site.start())
        names = [site[ch] for ch in "rgba"]
        exprs = [site[ch] for ch in ("red", "green", "blue", "alpha")]
        lines = [f"{pad}var {factor}: Float = {_SCALE};"]
        lines.extend(f"{pad}var {n}: Float = {expr} * {factor};" for n, expr in zip(names, exprs))
        end = site.end()
        aliases = {}
        if len(factors) == 3:
            product = "".join(
                rf"\n{pad}var ({_ID}): Float = {n} \* {re.escape(f)};" for n, f in zip(names, factors)
            )
            if match := re.match(product, src[end:]):
                after = end + match.end()
                clamps = Counter(m["x"] for m in _CLAMP.finditer(src, after))
                if all(
                    clamps[alias] == 1
                    and len(re.findall(rf"\b{alias}\b", src)) == 4
                    and len(re.findall(rf"\b{name}\b", src)) == 2
                    for alias, name in zip(match.groups(), names)
                ):
                    aliases = dict(zip(match.groups(), names))
                    lines.extend(f"{pad}{n} *= {f};" for n, f in zip(names, factors))
                    end = after
        src = src[: site.start()] + "\n".join(lines) + src[end:]
        for old, new in aliases.items():
            src = re.sub(rf"\b{old}\b", new, src)
    return src


def _recover_clamps(src, orig, rebuilt, taken):
    count = len(_CLAMP_OP.findall(orig))
    if count <= len(_CLAMP_OP.findall(rebuilt)) or count != len(_CLAMP.findall(src)):
        return src

    def stage(match):
        pad = match["p"]
        lo = _fresh("Min", taken, match.start())
        hi = _fresh("Max", taken, match.start())
        return f"{pad}var {lo}: Float = 0.0;\n{pad}var {hi}: Float = 1.0;\n" + match[0].replace(
            "0.0", lo
        ).replace("1.0", hi)

    return _CLAMP.sub(stage, src)


_NORMALIZED_BITS = ((("UShr", "16"), ("And", "255")), _BITS[1], _BITS[2])
_NORMALIZED_SRC = re.compile(
    rf"^(?P<p> +)(?P<r>(?:var )?{_ID}(?:: Float)? = )\((?P<rgb>{_ID}) >>> 16 & 255\) / \(cast 255\);\n"
    rf"(?P=p)(?P<g>(?:var )?{_ID}(?:: Float)? = )\((?P=rgb) >>> 8 & 255\) / \(cast 255\);\n"
    rf"(?P=p)(?P<b>(?:var )?{_ID}(?:: Float)? = )\((?P=rgb) & 255\) / \(cast 255\);",
    re.M,
)


def _normalized_groups(ops):
    found = 0
    for first in range(7, len(ops) - 14):
        color = None
        for i, bits in zip((first, first + 8, first + 14), _NORMALIZED_BITS):
            div = ops[i]
            if div[0] != "SDiv" or (denom := _at(ops, i - 1, "ToUFloat", div[3])) is None:
                break
            if _at(ops, i - 2, "Int", denom) != "255":
                break
            read = _read_channel(ops, i - 3, div[2], bits)
            if read is None or read[2] is not None or (color is not None and color != read[1]):
                break
            color = read[1]
        else:
            found += 1
    return found


def _recover_normalized(src, orig, rebuilt):
    count = _normalized_groups(orig)
    if count <= _normalized_groups(rebuilt) or count != len(_NORMALIZED_SRC.findall(src)):
        return src

    def typed(match):
        return "\n".join(
            f"{match['p']}{match[c]}(({match['rgb']}{expr}) : UInt) / (255 : UInt);"
            for c, expr in zip("rgb", (" >>> 16 & 255", *_RGB[1:]))
        )

    return _NORMALIZED_SRC.sub(typed, src)


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str) -> str:
    """Propose equivalent source that retains the original color operations on recompilation."""
    unsigned = ">>> 16" in src and any(op.startswith("ToUFloat.") for op in orig)
    normalize = unsigned and " / (cast 255);" in src
    clamps = " + 0.499)" in src
    scales = f" * {_SCALE};" in src
    if not rebuilt or orig == rebuilt or not (unsigned or clamps or scales):
        return src
    original = [op.split(". ") for op in orig] if unsigned or scales else []
    compiled = [op.split(". ") for op in rebuilt] if unsigned or scales else []
    if unsigned:
        src = _recover_mixes(src, original, compiled)
    if scales or clamps:
        taken = set(re.findall(_ID, src))
        if scales:
            src = _recover_scales(src, original, compiled, taken)
        if clamps:
            src = _recover_clamps(src, "\n".join(orig), "\n".join(rebuilt), taken)
    if normalize:
        src = _recover_normalized(src, original, compiled)
    return src
