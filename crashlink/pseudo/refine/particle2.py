"""Recover scoped numeric locals and inlined particle color arithmetic.

Run on Haxe source after the first paired recovery pass. Only keep proposals
whose rebuilt functions pass the external bytecode comparison.
"""

import re
from collections import Counter, defaultdict

_COLOR_START = re.compile(
    r"^Float\. (r\d+)\. 1\.0\nInt\. (r\d+)\. (\d+)\nInt\. (r\d+)\. 16\n"
    r"UShr\. (r\d+)\. \2\. \4\nToUFloat\. (r\d+)\. \5\n"
    r"Int\. (r\d+)\. 16\nUShr\. (r\d+)\. r\d+\. \7\nToUFloat\. (r\d+)\. \8\n"
    r"Sub\. (r\d+)\. \9\. \6\nMul\. (r\d+)\. \10\. \1\nAdd\. r\d+\. \6\. \11$",
    re.MULTILINE,
)
_UNPACK = re.compile(r"( +)((?:var )?(\w+)(?:: Float)? = )(\w+)( >>> 16| >>> 8 & 255| & 255);")


def _colors(s, orig, built):
    """Reconstruct a nonfolded scalar weight and the two unsigned inputs."""
    budget = (orig.count("ToUFloat.") - built.count("ToUFloat.")) // 6
    if budget < 1 or " >>> 16;" not in s:
        return s
    limit = Counter(m[3] for m in _COLOR_START.finditer(orig))
    lines = s.split("\n")
    for i, line in enumerate(lines):
        start = _UNPACK.fullmatch(line)
        if not start or limit[start[4]] <= 0 or i + 11 >= len(lines):
            continue
        pad, base = start[1], start[4]
        mix = f"rtBlendWeight{i}"
        if mix in s:
            continue
        staged = {}
        other = receiver = None
        for ch, offset, op in zip("rgb", (0, 4, 8), (" >>> 16", " >>> 8 & 255", " & 255")):
            j = i + offset
            left, right = map(_UNPACK.fullmatch, lines[j : j + 2])
            if not left or not right or left[4] != base or (other and right[4] != other):
                break
            if left[5] != op or right[5] != op or left[1] != pad or right[1] != pad:
                break
            other = right[4]
            x, y = left[3], right[3]
            expr = f"{x} + ({y} - {x}) * 1.0"
            result = re.fullmatch(
                pad + r"((?:var )?(\w+)(?:: Float)? = )" + re.escape(expr) + ";",
                lines[j + 2],
            )
            if not result or len({x, y, result[2]}) != 3:
                break
            lhs = re.match(pad + r"(\w+)\." + ch + r" = Std\.int\(\(", lines[j + 3])
            if not lhs or (receiver and lhs[1] != receiver):
                break
            receiver = lhs[1]
            body = lines[j + 3][lhs.end() :]
            if not body.startswith(expr + " > 0.0 ? " + result[2] + " + 0.5 :") or not body.endswith(
                " / 255.0;"
            ):
                break
            for k, item in enumerate((left, right)):
                value = item[4]
                if value.isdecimal():
                    value = f"({value} : UInt)"
                staged[j + k] = f"{pad}{item[2]}(({value}{op}) : UInt);"
            staged[j + 2] = f"{pad}{result[1]}{x} + ({y} - {x}) * {mix};"
            staged[j + 3] = lhs[0] + result[2] + body[len(expr) :]
        else:
            staged[i] = f"{pad}var {mix}: Float = 1.0;\n" + staged[i]
            for j, replacement in staged.items():
                lines[j] = replacement
            limit[base] -= 1
            budget -= 1
            if not budget:
                break
    return "\n".join(lines)


_BOUND = re.compile(
    r"^Int\. (r\d+)\. 0\nMov\. (r\d+)\. r\d+\nLabel\nJSGte\. \1\. \2\. \d+\nIncr\. \1$",
    re.MULTILINE,
)
_RANGE = re.compile(
    r"^( +)(?:var )?(\w+)(?:: Int)? = 0;\n\1while \(\2 < (\w+)\) \{\n\1    \2\+\+;",
    re.MULTILINE,
)


def _ranges(s, orig, built):
    """Consecutive loops can reuse a counter name even when their bounds differ."""
    budget = len(_BOUND.findall(orig)) - len(_BOUND.findall(built))
    if budget <= 0:
        return s
    loops = list(_RANGE.finditer(s))
    tokens = Counter(re.findall(r"\w+", s))
    by_name = defaultdict(list)
    for match in loops:
        by_name[match[2]].append(match)
    edits = []
    for name, group in by_name.items():
        decl = re.search(r"^ +var " + name + r": Int;\n", s, re.MULTILINE)
        if tokens[name] != 3 * len(group) + bool(decl):
            continue
        saved = sum(not m[3].isdecimal() for m in group)
        if not 0 < saved <= budget:
            continue
        budget -= saved
        if decl:
            edits.append((decl.start(), decl.end(), ""))
        for m in group:
            edits.append((m.start(), m.end(), f"{m[1]}for ({name} in 0...{m[3]}) {{"))
    for i, j, replacement in sorted(edits, reverse=True):
        s = s[:i] + replacement + s[j:]
    return s


_DECL = re.compile(r" +var (\w+): (Int|Float|HParticle|tool\.FxTileCache(?:\.FxTile)?)( = .*)?;")
_STORE = re.compile(r"( +)(?:var )?(\w+)(?:: [\w.]+)? = (.+);")
_SYMBOL = re.compile(r"(?:(?<!\.)|(?<=\.\.\.))\b[A-Za-z_]\w*\b")


def _localize(s):
    """Split independent straight-line definitions within their lexical blocks.

    Hoisting scratch variables across loops can force Haxe to preserve a
    register and move each expression into it. Do not split loop-carried
    state, branch merges, or definitions whose reads escape their block.
    """
    lines = s.split("\n")
    declarations = {}
    uses = defaultdict(list)
    for i, line in enumerate(lines):
        if m := _DECL.fullmatch(line):
            declarations[m[1]] = (i, m[2], m[3] is None)
        for name in set(_SYMBOL.findall(line)):
            uses[name].append(i)
    subs = defaultdict(dict)
    drops = set()
    for name, (decl, typ, bare) in declarations.items():
        refs = uses[name]
        if refs[0] != decl or len(refs) < 2:
            continue
        groups = []
        for i in refs[int(bare) :]:
            m = _STORE.fullmatch(lines[i])
            if m and m[2] == name:
                if name in _SYMBOL.findall(m[3]):
                    break
                groups.append([i])
            elif not groups:
                break
            else:
                groups[-1].append(i)
        else:
            if not groups or (len(groups) == 1 and not bare):
                continue
            for group in groups:
                start, end = group[0], group[-1]
                pad = lines[start][: len(lines[start]) - len(lines[start].lstrip())]
                if len(group) < 2 or any(
                    not t.startswith(pad)
                    or "->" in t
                    or '"' in t
                    or re.search(r"\b" + name + r" (?:[*/+%-]=|\+\+|--)", t)
                    for t in lines[start : end + 1]
                ):
                    break
            else:
                if bare:
                    drops.add(decl)
                for j, group in enumerate(groups):
                    first = group[0]
                    new = name if j == 0 else f"rtParticleValue{first}"
                    if first != decl:
                        lines[first] = lines[first].replace(name + " = ", f"var {name}: {typ} = ", 1)
                    if j:
                        for k in group:
                            subs[k][name] = new
    for i, names in subs.items():
        lines[i] = _SYMBOL.sub(lambda m, names=names: names.get(m[0], m[0]), lines[i])
    return "\n".join(line for i, line in enumerate(lines) if i not in drops)


_RANDOM = re.compile(
    r"^Float\. (r\d+)\. ([\d.]+)\nCall0\. (r\d+)\. \$Math\.random\n"
    r"(?:Float\. (r\d+)\. ([\d.]+)\nMul\. (r\d+)\. \3\. \4\nAdd\. r\d+\. \1\. \6|Add\. r\d+\. \1\. \3)$",
    re.MULTILINE,
)
_DELAY = re.compile(
    r"^( +)var (\w+): Float = (Math\.random\(\)(?: \* ([\d.]+))?);\n"
    r"(\1(\w+)\.\w+ = (?:\6\.\w+ = )?([\d.]+) \+ )\2;$",
    re.MULTILINE,
)


def _products(s, orig):
    budget = Counter((m[2], m[5]) for m in _RANDOM.finditer(orig))
    counts = Counter(_SYMBOL.findall(s))

    def replace(m):
        key = (m[7], m[4])
        if not budget[key] or counts[m[2]] != 2:
            return m[0]
        budget[key] -= 1
        return m[5] + m[3] + ";"

    return _DELAY.sub(replace, s)


_NULL_BOUND = re.compile(
    r"^Int\. (r\d+)\. 0\nMov\. (r\d+)\. r\d+\nLabel\nSafeCast\. (r\d+)\. \2\n"
    r"JSGte\. \1\. \3\. \d+\n(?:Mov\. r\d+\. \1\n)?Incr\. \1$",
    re.MULTILINE,
)
_CAST_RANGE = re.compile(r"for \((\w+) in 0\.\.\.cast\((\w+), Int\)\)")
_CAST_WHILE = re.compile(
    r"^( +)var (\w+): Int = 0;\n\1while \(\2 < cast\((\w+), Int\)\) \{\n\1    \2\+\+;",
    re.MULTILINE,
)


def _nullable_bounds(s, orig, built):
    """Let the range capture a nullable value before unboxing each iteration."""
    budget = len(_NULL_BOUND.findall(orig)) - len(_NULL_BOUND.findall(built))
    if budget <= 0:
        return s
    nullable = set(re.findall(r"\b(\w+): Null<Int>", s))
    counts = Counter(_SYMBOL.findall(s))

    def bound(m):
        nonlocal budget
        var, limit = m.groups()[-2:]
        short = m.re is _CAST_WHILE
        if budget <= 0 or limit not in nullable or (short and counts[var] != 3):
            return m[0]
        budget -= 1
        return (m[1] if short else "") + f"for ({var} in 0...{limit})" + (" {" if short else "")

    return _CAST_WHILE.sub(bound, _CAST_RANGE.sub(bound, s))


_CLAMP = re.compile(
    r"^ToSFloat\. (r\d+)\. r\d+\nMul\. (r\d+)\. r\d+\. \1\nFloat\. (r\d+)\. 0\.0\n"
    r"JNotLt\. \2\. \3\. 2\nFloat\. (r\d+)\. 0\.0\nJAlways\. 1\nMov\. \4\. \2$",
    re.MULTILINE,
)
_DOUBLE_MUL = re.compile(
    r"^( +)(?:var )?(\w+)(?:: Float)? = (\w+ \* \w+);\n"
    r"\1(?:var )?\w+(?:: Float)? = \(\3 < 0\.0 \? 0\.0 : \2\);$",
    re.MULTILINE,
)


def _clamps(s, orig, built):
    budget = len(_CLAMP.findall(orig)) - len(_CLAMP.findall(built))

    def clamp(m):
        nonlocal budget
        if budget <= 0:
            return m[0]
        budget -= 1
        return m[0].replace("(" + m[3] + " < 0.0", "(" + m[2] + " < 0.0")

    return _DOUBLE_MUL.sub(clamp, s) if budget > 0 else s


_TRIG = re.compile(
    r"^Call1\. (r\d+)\. std\.math_cos\. (r\d+)\n"
    r"(?:Float\. r\d+\. [\d.]+\n)?Mul\. (r\d+)\. \1\. r\d+\n"
    r"Add\. r\d+\. r\d+\. \3\nCall1\. (r\d+)\. std\.math_sin\. \2\n"
    r"(?:Float\. r\d+\. [\d.]+\n)?Mul\. r\d+\. \4\. r\d+$",
    re.MULTILINE,
)
_PAIR = re.compile(
    r"^( +)var (\w+): Float = Math\.cos\((\w+)\);\n"
    r"\1var (\w+): Float = Math\.sin\(\3\);\n"
    r"(\1(?:var )?\w+(?:: HParticle)? = this\.alloc\w+\(\w+, \w+ \+ )"
    r"\2( \* [\w.]+, \w+ \+ )\4( \* [\w.]+, )",
    re.MULTILINE,
)
_SPEED = re.compile(
    r"^Float\. (r\d+)\. ([\d.]+)\nMul\. (r\d+)\. (r\d+)\. \1\n"
    r"Float\. (r\d+)\. ([\d.]+)\nMul\. (r\d+)\. \4\. \5\n"
    r"Call0\. (r\d+)\. \$Math\.random\nSub\. (r\d+)\. \7\. \3\n"
    r"Mul\. (r\d+)\. \8\. \9\nAdd\. r\d+\. \3\. \10$",
    re.MULTILINE,
)
_RANDOM_SPEED = re.compile(
    r"^( +)(var \w+: Float = )((\w+) \* ([\d.]+)) \+ Math\.random\(\) \* \((\4 \* ([\d.]+)) - \3\);$",
    re.MULTILINE,
)


def _coordinates(s, orig, built):
    """Put the x-coordinate computation before sin and stage shared range bounds."""
    budget = len(_TRIG.findall(orig)) - len(_TRIG.findall(built))
    counts = Counter(_SYMBOL.findall(s))

    def inline(m):
        nonlocal budget
        if budget < 1 or counts[m[2]] != 2 or counts[m[4]] != 2:
            return m[0]
        budget -= 1
        return f"{m[5]}Math.cos({m[3]}){m[6]}Math.sin({m[3]}){m[7]}"

    limits = Counter((m[2], m[6]) for m in _SPEED.finditer(orig))

    def bounds(m):
        key = m[5], m[7]
        low, high = f"rtLow{m.start()}", f"rtHigh{m.start()}"
        if not limits[key] or low in counts or high in counts:
            return m[0]
        limits[key] -= 1
        return (
            f"{m[1]}var {low}: Float = {m[3]};\n"
            f"{m[1]}var {high}: Float = {m[6]};\n"
            f"{m[1]}{m[2]}{low} + Math.random() * ({high} - {low});"
        )

    return _RANDOM_SPEED.sub(bounds, _PAIR.sub(inline, s))


def recover(s, a, b, module=""):
    if "HParticle" not in s or not a or a == b or "rtParticleValue" in s:
        return s
    orig, built = "\n".join(a), "\n".join(b)
    s = _colors(s, orig, built)
    s = _nullable_bounds(s, orig, built)
    s = _ranges(s, orig, built)
    s = _clamps(s, orig, built)
    if built.count("Mov.") > orig.count("Mov."):
        s = _localize(s)
    if "Math.random()" in s:
        s = _products(s, orig)
    if "Math.cos(" in s:
        s = _coordinates(s, orig, built)
    return s
