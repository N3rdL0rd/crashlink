"""Recover checked reads and nullable inputs lost while rendering HashLink source."""

import re
from collections import Counter
from collections.abc import Sequence

from .skills import _QUOTED

_ID = r"[A-Za-z_]\w*"
_R = r"r\d+"
_GUARD = re.compile(rf"JNotNull\. ({_R})\. (\d+)")
_RANDOM = re.compile(rf"Call0\. {_R}\. \$Math\.random")
_RANGE = re.compile(rf"^( +)if \(({_ID})\.length == 1\) \{{$", re.M)
_SEED = re.compile(rf"(?:(?:var )?({_ID})(?:: Float)? = )\(null\.seed \* 16807\.0\) % 2147483647\.0;")
_NULL_ARM = re.compile(r"^( +)if \(null == null\) \{$", re.M)
_MODE = "if (!false && !Cdb.NO_RANDOM) {"
_TRIVIA = re.compile(_QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/")


def _names(src):
    used = set(re.findall(_ID, src))

    def fresh(stem):
        name = stem
        i = 2
        while name in used:
            name = f"{stem}{i}"
            i += 1
        used.add(name)
        return name

    return fresh


def _seed_guards(ops):
    """Map Math.random ordinals to the shared null definition and alternate arm."""
    random = [i for i, op in enumerate(ops) if _RANDOM.fullmatch(op)]
    ordinal = {i: j for j, i in enumerate(random)}
    found = {}
    nulls = {}
    modes = {}
    for i, op in enumerate(ops):
        if op.startswith("Null. "):
            nulls[op[6:]] = i
        m = _GUARD.fullmatch(op)
        if not m or m[1] not in nulls:
            continue
        target = i + 1 + int(m[2])
        if target >= len(ops) or target <= i + 2 or not ops[target - 1].startswith("JAlways. "):
            continue
        blank = nulls[m[1]]
        seed = re.compile(
            rf"NullCheck\. {m[1]}\nField\. ({_R})\. {m[1]}\. (\d+)\n"
            rf"Float\. ({_R})\. 16807\.0\nMul\. \1\. \1\. \3\n"
            rf"Float\. \3\. 2147483647\.0\nSMod\. \1\. \1\. \3\nSetField\. {m[1]}\. \2\. \1"
        )
        for arm in (target, target + 9):
            offset = arm - target
            at = i + (2 if offset == 0 else 19)
            if at not in ordinal or at >= target - 1 or not seed.fullmatch("\n".join(ops[arm : arm + 7])):
                continue
            if offset and not (ops[at - 1].startswith("GetMem. ") and ops[at + 1].startswith("Sub. ")):
                continue
            found[ordinal[at]] = (blank, offset != 0)
            if offset and i >= 24:
                flag = re.fullmatch(rf"Bool\. ({_R})\. False", ops[blank + 1])
                if flag and ops[i - 24].startswith(f"JFalse. {flag[1]}. "):
                    modes[blank] = True
    return random, found, modes


def _seeded_ranges(src, orig, rebuilt, fresh):
    if "(null.seed * 16807.0)" not in src:
        return src
    old, guards, modes = _seed_guards(orig)
    new, remaining, _ = _seed_guards(rebuilt)
    sites = [m.start() for m in re.finditer(r"\bMath\.random\(\)", src)]
    if not guards or len(old) != len(new) or len(old) != len(sites):
        return src
    edits = []
    for scope in _RANGE.finditer(src):
        pad, array = scope.groups()
        end = re.search(rf"^{pad}}}$", src[scope.end() :], re.M)
        if not end:
            continue
        start = scope.start()
        stop = scope.end() + end.start()
        body = src[start:stop]
        arms = list(_NULL_ARM.finditer(body))
        indices = [i for i, pos in enumerate(sites) if start <= pos < stop]
        if (
            len(arms) != 2
            or len(indices) != 2
            or any(i not in guards or i in remaining for i in indices)
            or any(not arm.start() <= sites[i] - start for arm, i in zip(arms, indices))
        ):
            continue
        (blank, wide0), (other, wide1) = (guards[i] for i in indices)
        if blank != other or wide0 or not wide1:
            continue
        if len(_SEED.findall(body)) != 2 or body.count("null.seed") != 4:
            continue
        upper = re.compile(rf"^( +)({_ID} = ({_ID}) \+ Math\.random\(\) \* \(){array}\[1\]( - \3\);)$", re.M)
        matches = list(upper.finditer(body))
        if len(matches) != 1 or matches[0].start() < arms[1].end():
            continue
        rng, high = fresh("rangeRng"), fresh("rangeUpper")
        body = upper.sub(lambda m: f"{m[1]}var {high}: Float = {array}[1];\n{m[1]}{m[2]}{high}{m[4]}", body)
        body = _NULL_ARM.sub(rf"\1if ({rng} == null) {{", body).replace("null.seed", f"{rng}.seed")
        anchor = start
        decl = f"{pad}var {rng}: libs.Rand = null;\n"
        if modes.get(blank) and body.count(_MODE) == body.count("if (false) {") == 1:
            mode = fresh("rangeDeterministic")
            body = body.replace(_MODE, f"if (!{mode} && !Cdb.NO_RANDOM) {{").replace(
                "if (false) {", f"if ({mode}) {{"
            )
            parents = re.finditer(
                rf"^( {{1,{max(1, len(pad) - 12)}}})if \({_ID} == null\) \{{$", src[:start], re.M
            )
            for parent in parents:
                anchor, pad = parent.start(), parent[1]
            decl = f"{pad}var {rng}: libs.Rand = null;\n{pad}var {mode}: Bool = false;\n"
        edits.extend(((start, stop, body), (anchor, anchor, decl)))
    for start, stop, body in sorted(edits, reverse=True):
        src = src[:start] + body + src[stop:]
    return src


_PIVOT_IF = re.compile(
    rf"^( +)if \(!((?:this\.)?{_ID})\.pivot\.isUndefined && (!?)\2\.pivot\.usingFactor\)", re.M
)
_PIVOT_LOAD = rf"(?P<load>(?:GetThis\. (?P<self>{_R})|Field\. (?P<local>{_R})\. {_R})\. \d+)"
_PIVOT_PREFIX = (
    _PIVOT_LOAD + rf"\nNullCheck\. (?(self)(?P=self)|(?P=local))\n"
    rf"Field\. (?P<flag>{_R})\. (?(self)(?P=self)|(?P=local))\. 0\nJTrue\. (?P=flag)\. \d+\n"
)
_PIVOT_TAIL = rf"Field\. (?P<factor>{_R})\. (?(self)(?P=self)|(?P=local))\. 1\nJ(?P<skip>True|False)\. (?P=factor)\. \d+"
_PIVOT_SHARED = re.compile(_PIVOT_PREFIX + _PIVOT_TAIL)
_PIVOT_SPLIT = re.compile(
    _PIVOT_PREFIX + r"(?P=load)\nNullCheck\. (?(self)(?P=self)|(?P=local))\n" + _PIVOT_TAIL
)


def _pivot(src, orig, rebuilt, fresh):
    sites = list(_PIVOT_IF.finditer(src))
    if not sites:
        return src
    order = ["True" if m[3] else "False" for m in sites]
    if any(
        [m["skip"] for m in pattern.finditer(ops)] != order
        for pattern, ops in ((_PIVOT_SHARED, orig), (_PIVOT_SPLIT, rebuilt))
    ):
        return src

    def replace(m):
        name = fresh("checkedPivot")
        return f"{m[1]}var {name} = {m[2]}.pivot;\n{m[1]}if (!{name}.isUndefined && {m[3]}{name}.usingFactor)"

    return _PIVOT_IF.sub(replace, src)


_BOUNDS = re.compile(
    rf"(?P<x>{_ID}) (?P<xop><|>=) 0 (?:\|\||&&) (?P=x) (?:>=|<) "
    rf"(?P<map>{_ID}(?:\.{_ID})+)\.wid (?:\|\||&&) (?P<y>{_ID}) (?:<|>=) 0 (?:\|\||&&) "
    rf"(?P=y) (?:>=|<) (?P=map)\.hei"
)
_BOUNDS_TEST = rf"Int\. ({_R})\. 0\nJSLt\. ({_R})\. \1\. \d+\n"
_BOUNDS_SHARED = re.compile(
    _BOUNDS_TEST
    + rf"NullCheck\. (?P<checked>{_R})\n"
    + rf"Field\. ({_R})\. (?P=checked)\. 4\nJSGte\. \2\. \4\. \d+\n"
    + rf"Int\. ({_R})\. 0\nJSLt\. ({_R})\. \5\. \d+\n"
    rf"Field\. ({_R})\. (?P=checked)\. 5\nJS(?:Lt|Gte)\. \6\. \7\. \d+"
)
_BOUNDS_SPLIT = re.compile(
    rf"Int\. (?P<zero>{_R})\. 0\nJSLt\. (?P<x>{_R})\. (?P=zero)\. \d+\n"
    rf"(?P<load>GetThis\. (?P<r>{_R})\. \d+)\nNullCheck\. (?P=r)\n"
    rf"Field\. (?P<w>{_R})\. (?P=r)\. 4\nJSGte\. (?P=x)\. (?P=w)\. \d+\n"
    rf"Int\. (?P<zero2>{_R})\. 0\nJSLt\. (?P<y>{_R})\. (?P=zero2)\. \d+\n"
    rf"(?P=load)\nNullCheck\. (?P=r)\nField\. (?P<h>{_R})\. (?P=r)\. 5\n"
    rf"JS(?:Lt|Gte)\. (?P=y)\. (?P=h)\. \d+"
)


def _bounds(src, orig, rebuilt, fresh):
    sites = list(_BOUNDS.finditer(src))
    if (
        not sites
        or len(_BOUNDS_SHARED.findall(orig)) != len(sites)
        or len(_BOUNDS_SPLIT.findall(rebuilt)) != len(sites)
    ):
        return src
    for m in reversed(sites):
        expr = m[0]
        x, y, bounds = m["x"], m["y"], m["map"]
        if expr not in (
            f"{x} < 0 || {x} >= {bounds}.wid || {y} < 0 || {y} >= {bounds}.hei",
            f"{x} >= 0 && {x} < {bounds}.wid && {y} >= 0 && {y} < {bounds}.hei",
        ):
            continue
        start = src.rfind("\n", 0, m.start()) + 1
        prefix = src[start : m.start()]
        if not re.fullmatch(rf" +(?:if \(|var {_ID}: [\w.]+ = \()", prefix) or not bounds.startswith("this."):
            continue
        pad = prefix[: len(prefix) - len(prefix.lstrip())]
        name = fresh("checkedBounds")
        src = (
            src[:start]
            + f"{pad}var {name} = {bounds};\n"
            + prefix
            + expr.replace(bounds + ".", name + ".")
            + src[m.end() :]
        )
    return src


_CD = re.compile(
    rf"(?m)^( +)({_ID}\._setF\((-?\d+|{_ID}), [^\n]*\bMath\.random\(\)[^\n]*)this\.cd\.baseFps\b"
)
_CD_MASK = re.compile(
    rf"Int\. (?P<key>{_R})\. (?P<tag>\d+)\nInt\. (?P<mask>{_R})\. (?P<bits>\d+)\n"
    rf"And\. (?P<out>{_R})\. {_R}\. (?P=mask)\nOr\. (?P=key)\. (?P=key)\. (?P=out)"
)
_CD_CHECK = re.compile(
    rf"NullCheck\. (?P<scale>{_R})\nField\. (?P<fps>{_R})\. (?P=scale)\. 1\n"
    rf"Mul\. {_R}\. {_R}\. (?P=fps)\nFloat\. {_R}\. 1000\.0\nMul\. {_R}\. {_R}\. {_R}\n"
    rf"Call1\. {_R}\. std\.math_ffloor\. {_R}\nFloat\. {_R}\. 1000\.0\nSDiv\. {_R}\. {_R}\. {_R}\n"
    rf"NullCheck\. (?P<cd>{_R})\nField\. (?P<table>{_R})\. (?P=cd)\. 3\nNullCheck\. (?P=table)\n"
    rf"(?:Int\. (?P<keyreg>{_R})\. (?P<key>\d+)\n)?"
    rf"Call2\. {_R}\. haxe\.ds\.IntMap\.get\. (?P=table)\. (?P<arg>{_R})"
)


def _cooldown_order(ops):
    sites = {}
    for m in _CD_CHECK.finditer(ops):
        prefix = ops[max(0, m.start() - 420) : m.start()]
        before = prefix.splitlines()
        reads = [i for i, line in enumerate(before) if line.startswith(f"GetThis. {m['scale']}. ")]
        random = [i for i, line in enumerate(before) if _RANDOM.fullmatch(line)]
        if not reads or not random or abs(reads[-1] - random[-1]) > 8:
            continue
        if m["keyreg"] == m["arg"]:
            key = (int(m["key"]),)
        elif m["keyreg"] is None:
            masks = [mask for mask in _CD_MASK.finditer(prefix) if mask["key"] == m["arg"]]
            if not masks:
                continue
            key = (int(masks[-1]["tag"]), int(masks[-1]["bits"]))
        else:
            continue
        sites.setdefault(key, []).append(reads[-1] < random[-1])
    return sites


def _cooldown(src, orig, rebuilt, fresh):
    if not _CD.search(src):
        return src
    a, b = _cooldown_order(orig), _cooldown_order(rebuilt)
    candidates = []
    for m in _CD.finditer(src):
        if m[3].lstrip("-").isdigit():
            key = (int(m[3]) & 0xFFFFFFFF,)
        else:
            prev = src[src.rfind("\n", 0, m.start() - 1) + 1 : m.start()]
            masked = re.fullmatch(rf"{m[1]}(?:var )?{m[3]}(?:: Int)? = (-?\d+) \| \({_ID} & (\d+)\);\n", prev)
            if not masked:
                continue
            key = (int(masked[1]) & 0xFFFFFFFF, int(masked[2]))
        candidates.append((m, key))
    counts = Counter(key for _, key in candidates)
    for m, key in reversed(candidates):
        if counts[key] == 1 and a.get(key) == [True] and b.get(key) == [False]:
            scale = fresh("checkedCooldown")
            new = f"{m[1]}var {scale} = this.cd;\n{m[1]}{m[2]}{scale}.baseFps"
            src = src[: m.start()] + new + src[m.end() :]
    return src


_CTOR = re.compile(
    rf"^(?P<pad> +)var (?P<level>{_ID}): pr\.Level = this\._level;\n"
    rf"(?P=pad)var (?P<map>{_ID}): LevelMap;\n"
    r"(?P=pad)if \(this\._level == null\) \{\n"
    r"(?P=pad)    (?P=map) = null;\n(?P=pad)\} else \{\n"
    r"(?P=pad)    (?P=map) = this\._level\.map;\n(?P=pad)\}\n"
    rf"(?P=pad)(?P<alloc>var {_ID}: [\w.]+ = new (?P<class>[\w.]+)\()(?P=level), "
    rf"(?P<x>{_ID}), (?P=map)\.getGroundY\(",
    re.M,
)
_CTOR_INPUT = (
    rf"GetThis\. (?P<level>{_R})\. (?P<slot>\d+)\nGetThis\. (?P<check>{_R})\. (?P=slot)\n"
    rf"JNotNull\. (?P=check)\. 2\nNull\. (?P<map>{_R})\nJAlways\. 3\n"
    rf"GetThis\. (?P<second>{_R})\. (?P=slot)\nNullCheck\. (?P=second)\n"
    rf"Field\. (?P=map)\. (?P=second)\. \d+\n"
)
_CTOR_SUFFIX = (
    rf"NullCheck\. (?P=map)\n(?:GetThis\. {_R}\. \d+\n){{2}}"
    rf"Call3\. {_R}\. level\.LevelMap\.getGroundY\. (?P=map)\. {_R}\. {_R}\n"
    rf"(?:[^\n]+\n){{0,4}}CallN\. {_R}\. (?P<ctor>[\w.$]+\.__constructor__)\. \[(?P=obj), "
)
_CTOR_EARLY = re.compile(r"New\. r(?P<obj>\d+)\n" + _CTOR_INPUT + _CTOR_SUFFIX)
_CTOR_LATE = re.compile(_CTOR_INPUT + r"New\. r(?P<obj>\d+)\n" + _CTOR_SUFFIX)
_MAP_INPUT = (
    rf"GetThis\. (?P<check>{_R})\. (?P<slot>\d+)\nJNotNull\. (?P=check)\. 2\nNull\. r(?P<map>\d+)\n"
    rf"JAlways\. 3\nGetThis\. (?P<second>{_R})\. (?P=slot)\nNullCheck\. (?P=second)\n"
    rf"Field\. r(?P=map)\. (?P=second)\. \d+\n"
)
_MAP_ALLOC = r"New\. r(?P<obj>\d+)\n"
_MAP_CTOR = rf"CallN\. {_R}\. (?P<ctor>[\w.$]+\.__constructor__)\. \[(?P=obj), (?P=map)[,\]]"
_MAP_EARLY = re.compile(_MAP_ALLOC + _MAP_INPUT + _MAP_CTOR)
_MAP_LATE = re.compile(_MAP_INPUT + _MAP_ALLOC + _MAP_CTOR)
_CTOR_MAP = re.compile(
    rf"^( +)var ({_ID}): LevelMap = (\(this\._level == null \? null : this\._level\.map\));\n"
    rf"\1((?:this\.)?{_ID} = new ([\w.]+)\()\2, ",
    re.M,
)


def _constructor(src, orig, rebuilt):
    if not _CTOR.search(src) and not _CTOR_MAP.search(src):
        return src
    a = Counter(
        m["ctor"].replace("$", "").removesuffix(".__constructor__") for m in _CTOR_EARLY.finditer(orig)
    )
    b = Counter(
        m["ctor"].replace("$", "").removesuffix(".__constructor__") for m in _CTOR_LATE.finditer(rebuilt)
    )
    names = Counter(re.findall(rf"(?<!\.)\b{_ID}\b", src))

    def inline(m):
        if a[m["class"]] != 1 or b[m["class"]] != 1 or names[m["level"]] != 2 or names[m["map"]] != 4:
            return m[0]
        return (
            f"{m['pad']}{m['alloc']}this._level, {m['x']}, "
            "(this._level == null ? null : this._level.map).getGroundY("
        )

    src = _CTOR.sub(inline, src)
    early = Counter(m["ctor"].split(".")[-2].lstrip("$") for m in _MAP_EARLY.finditer(orig))
    late = Counter(m["ctor"].split(".")[-2].lstrip("$") for m in _MAP_LATE.finditer(rebuilt))

    def inline_map(m):
        short = m[5].split(".")[-1]
        if early[short] != 1 or late[short] != 1 or names[m[2]] != 2:
            return m[0]
        return f"{m[1]}{m[4]}{m[3]}, "

    return _CTOR_MAP.sub(inline_map, src)


_CALL = re.compile(rf"Call[1-4]\. {_R}\. (?P<fn>[\w.$]+)\. (?P<rx>{_R})(?:\. {_R})*")


def _call_checks(ops, method):
    checks = {}
    distances = []
    for i, op in enumerate(ops):
        if op.startswith("NullCheck. "):
            checks[op[11:]] = i
        call = _CALL.fullmatch(op)
        if call and call["fn"].endswith("." + method):
            rx = call["rx"]
            distances.append(i - checks[rx] if rx in checks else 0)
    return distances


_STRING_ARG = re.compile(
    rf"^( +)var ({_ID}): String;\n\1\2 = (\"\" \+ [^\n]+);\n"
    rf"\1var ({_ID}): String;\n\1\4 = ([^\n]+);\n\1({_ID})\.add\(\2 \+ \4\);",
    re.M,
)
_CAST_ARG = re.compile(
    rf"^( +)var ({_ID}): Int = ([^\n]+);\n\1var ({_ID}): Null<Int> = ([^\n]+);\n"
    rf"\1({_ID})\.({_ID})\(\2, cast\(\4, Int\), ([^\n]+)\);",
    re.M,
)
_VIRTUAL_ARG = re.compile(
    rf"^( +)var ({_ID}): (\{{[^\n]+\}}) = (\([^\n]+\));\n"
    rf"\1var ({_ID}): Bool = ({_ID})\.({_ID})\(\2\.({_ID})\);",
    re.M,
)


def _inline_arguments(src, orig, rebuilt):
    names = None
    for pattern in (_STRING_ARG, _CAST_ARG, _VIRTUAL_ARG):
        matches = list(pattern.finditer(src))
        if not matches:
            continue
        names = names or Counter(re.findall(_ID, src))
        for m in reversed(matches):
            method = "add" if pattern is _STRING_ARG else m[7]
            a, b = _call_checks(orig, method), _call_checks(rebuilt, method)
            token = "." + method + "("
            ordinal = src.count(token, 0, m.start())
            if len(a) != len(b) or src.count(token) != len(a) or not 0 < b[ordinal] <= a[ordinal] - 3:
                continue
            if pattern is _STRING_ARG and names[m[2]] == names[m[4]] == 3:
                new = f"{m[1]}{m[6]}.add({m[3]} + {m[5]});"
            elif pattern is _CAST_ARG and names[m[2]] == names[m[4]] == 2:
                new = f"{m[1]}{m[6]}.{method}({m[3]}, cast({m[5]}, Int), {m[8]});"
            elif pattern is _VIRTUAL_ARG and names[m[2]] == 2:
                new = f"{m[1]}var {m[5]}: Bool = {m[6]}.{method}({m[4]}.{m[8]});"
            else:
                continue
            src = src[: m.start()] + new + src[m.end() :]
    return src


_SUPER = re.compile(rf"\bsuper\.({_ID})\(")
_MOV_SELF = re.compile(rf"^Mov\. ({_R})\. r0$", re.M)
_LEVEL_GUARD = re.compile(r"^( +)if \(this\._level == null\) \{$", re.M)
_LEVEL_READ = re.compile(r"\bthis\._level\b")
_NULL_CALLBACK = re.compile(
    rf"^( +)if \(null == null\) \{{\n\1    ({_ID}) = Math\.random\(\);\n"
    rf"\1\}} else \{{\n\1    \2 = \(null : \(\) -> Dynamic\)\(\);\n\1\}}\n"
    rf"\1((?:{_ID}\.)*{_ID}) = (-?[0-9.]+) \+ \((-?[0-9.]+) - \4\) \* \2;",
    re.M,
)


def _self_alias(src, orig, rebuilt, fresh):
    start = src.find("\n")
    if start < 0:
        return src
    body = src[start + 1 :]
    pad = body[: len(body) - len(body.lstrip(" "))]
    super_names = Counter(m[1] for m in _SUPER.finditer(src))
    for move in _MOV_SELF.finditer(orig):
        reg = move[1]
        if re.search(rf"(?m)^Mov\. {reg}\. (?!r0$)", orig):
            continue
        for m in re.finditer(
            rf"(?m)^NullCheck\. {reg}\n(?:GetGlobal\. {_R}\. global\[String\]\n)?"
            rf"Call2\. {_R}\. (?P<owner>[\w.]+)\.(?P<fn>{_ID})\. {reg}\. {_R}$",
            orig,
        ):
            owner, name = m["owner"], m["fn"]
            if super_names[name] != 1 or not re.search(
                rf"(?m)^Call2\. {_R}\. {re.escape(owner)}\.{name}\. r0\. {_R}$", rebuilt
            ):
                continue
            alias = fresh("checkedSelf")
            src = src.replace(f"super.{name}(", f"{alias}.{name}(")
            return src[: start + 1] + f"{pad}var {alias}: {owner} = this;\n" + src[start + 1 :]

    guards = list(_LEVEL_GUARD.finditer(src))
    if not guards:
        return src
    # The aliases come from inlined entity helpers. The pair must use the same
    # slot through the saved receiver, then through GetThis in the rebuilt code.
    witnesses = []
    for m in re.finditer(
        rf"(?m)^NullCheck\. (?P<self>{_R})\nField\. (?P<level>{_R})\. (?P=self)\. (?P<slot>\d+)\n"
        r"JNotNull\. (?P=level)\. [23]$",
        orig,
    ):
        if m["self"] == "r0" or re.search(rf"(?m)^Mov\. {m['self']}\. r0$", orig[: m.start()]):
            witnesses.append((m["self"], m["slot"]))
    if len(witnesses) != 1:
        return src
    reg, slot = witnesses[0]
    if not re.search(rf"(?m)^GetThis\. ({_R})\. {slot}\nJNotNull\. \1\. [23]$", rebuilt):
        return src
    blocks = []
    for m in guards:
        tail = re.search(rf"^{m[1]}}}$", src[m.end() :], re.M)
        if tail:
            blocks.append((m.start(), m.end() + tail.end()))
    if len(blocks) != len(guards):
        return src
    alias = fresh("checkedSelf")
    if len(blocks) == 2 and blocks[1][1] <= blocks[0][1]:
        # One inline helper reads level twice and then takes coordinates from
        # the same entity. The Field slots for cx/cy follow _level.
        suffix = re.match(
            rf"\n( +)(?:var {_ID}: Int;\n\1)?(?:var )?{_ID}(?:: Int)? = this\.cx;"
            rf"\n\1(?:var {_ID}: Int;\n\1)?(?:var )?{_ID}(?:: Int)? = this\.cy;",
            src[blocks[1][1] :],
        )
        index = int(slot)
        if not suffix or not re.search(
            rf"Field\. {_R}\. {reg}\. {index + 1}\nField\. {_R}\. {reg}\. {index + 2}", orig
        ):
            return src
        lo, hi = blocks[0]
        src = src[:lo] + re.sub(r"\bthis\.(?=_level\b|c[xy]\b)", alias + ".", src[lo:hi]) + src[hi:]
    elif all(re.search(r" = this\._level\.game\.user;", src[lo:hi]) for lo, hi in blocks):
        for lo, hi in reversed(blocks):
            src = src[:lo] + _LEVEL_READ.sub(f"{alias}._level", src[lo:hi]) + src[hi:]
    else:
        return src
    return src[: start + 1] + f"{pad}var {alias} = this;\n" + src[start + 1 :]


def _nullable_callback(src, orig, rebuilt, fresh):
    m = _NULL_CALLBACK.search(src)
    if not m or _NULL_CALLBACK.search(src, m.end()):
        return src
    if not re.search(
        rf"(?m)^Null\. ({_R})\nFloat\. {_R}\. -?[\d.]+\nFloat\. {_R}\. -?[\d.]+\n"
        rf"Sub\. {_R}\. {_R}\. {_R}\nJNotNull\. \1\. 2\nCall0\. {_R}\. \$Math\.random\n"
        rf"JAlways\. 2\nNullCheck\. \1\nCallClosure\. {_R}\. \1\. \[\]",
        orig,
    ) or re.search(
        rf"JNotNull\. ({_R})\. 2\nCall0\. {_R}\. \$Math\.random\nJAlways\. 2\nNullCheck\. \1", rebuilt
    ):
        return src
    pad, name, lhs, low, high = m.groups()
    if len(re.findall(rf"\b{name}\b", src)) != 4:
        return src
    rng, minimum, delta = (fresh(stem) for stem in ("checkedRandom", "randomMin", "randomSpan"))
    rewritten = (
        f"{pad}var {rng}: () -> Float = null;\n{pad}var {minimum}: Float = {low};\n"
        f"{pad}var {delta}: Float = {high} - {minimum};\n"
        f"{pad}{lhs} = {minimum} + {delta} * ({rng} == null ? Math.random() : {rng}());"
    )
    return src[: m.start()] + rewritten + src[m.end() :]


_POOL_SOURCE = re.compile(
    rf"^( +)(var ({_ID}): tool\.FxTileCache = Assets\.fxTile;)\n"
    rf"\1((?:var )?{_ID}(?:: HParticle)? = )this\.pool\.alloc\(({_ID}), "
    rf"(\3\.{_ID}\[Std\.random\(\3\.{_ID}\.length\)\]), "
    rf"({_ID})\.x \+ Math\.random\(\) \* \7\.wid, (\7\.y[^,\n]*), \(null : Null<Bool>\), null, null\);",
    re.M,
)
_POOL_CALL = re.compile(rf"CallN\. {_R}\. libs\.heaps\.ParticlePool\.alloc\. \[(\d+(?:, \d+){{9}})\]")


def _pool_order(ops):
    sites = []
    for i, op in enumerate(ops):
        m = _POOL_CALL.fullmatch(op)
        if not m:
            continue
        args = m[1].split(", ")
        rx = f"r{args[0]}"
        before = ops[max(0, i - 42) : i]
        load = [j for j, line in enumerate(before) if line.startswith(f"GetThis. {rx}. ")]
        check = [j for j, line in enumerate(before) if line == f"NullCheck. {rx}"]
        tile = [j for j, line in enumerate(before) if line.endswith(". global[$Assets]")]
        if not load or not check or not tile:
            sites.append(None)
            continue
        last = load[-1]
        defaults = before[-5:] == [f"Null. r{r}" for r in args[-5:]]
        if tile[-1] < last and check[-1] == last + 1 and not defaults:
            sites.append("split")
        elif last < tile[-1] and defaults:
            if re.fullmatch(rf"Field\. {_R}\. {_R}\. 3", before[check[-1] - 1]):
                sites.append("width")
            elif re.fullmatch(rf"Field\. {_R}\. {_R}\. 4", before[check[-1] - 1]):
                sites.append("height")
            else:
                sites.append(None)
        else:
            sites.append(None)
    return sites


def _emitters(src, orig, rebuilt, fresh):
    matches = list(_POOL_SOURCE.finditer(src))
    if not matches:
        return src
    a, b = _pool_order(orig), _pool_order(rebuilt)
    if len(matches) != len(a) or b != ["split"] * len(a):
        return src
    for m, order in reversed(list(zip(matches, a))):
        pad, asset, _, assign, batch, pick, emitter, y = m.groups()
        if order == "width" and y not in (f"{emitter}.y", f"{emitter}.y + Math.random() * 2.0"):
            continue
        if order == "height" and y != f"{emitter}.y + Math.random() * {emitter}.hei":
            continue
        if order not in ("width", "height"):
            continue
        pool, tile, width = (fresh(stem) for stem in ("checkedPool", "emitterTile", "emitterWidth"))
        lines = [f"var {pool} = this.pool;", asset, f"var {tile} = {pick};"]
        if order == "width":
            lines.append(f"var {width} = {emitter}.wid;")
            x = f"{emitter}.x + Math.random() * {width}"
        else:
            start, offset, height = (fresh(stem) for stem in ("emitterX", "emitterOffset", "emitterHeight"))
            lines.extend(
                (
                    f"var {start} = {emitter}.x;",
                    f"var {width} = {emitter}.wid;",
                    f"var {offset} = Math.random() * {width};",
                    f"var {height} = {emitter}.hei;",
                )
            )
            x, y = f"{start} + {offset}", f"{emitter}.y + Math.random() * {height}"
        # The original call omitted the primitive option. A typed null binds to
        # the next (structural position) argument instead of boxing a Bool.
        lines.append(
            f"{assign}{pool}.alloc({batch}, {tile}, {x}, {y}, (null : {{var __alloc: Int;}}), null);"
        )
        src = src[: m.start()] + "\n".join(pad + line for line in lines) + src[m.end() :]
    return src


_BATCH_LOCAL = re.compile(
    rf"^( +)var {_ID}: Int = 24;\n\1(var {_ID}: HSpriteBatch = )this\.({_ID});$",
    re.M,
)
_BATCH_CHECK = re.compile(
    rf"Int\. {_R}\. 24\nNullCheck\. r0\nField\. {_R}\. r0\. (\d+)\nBool\. {_R}\. False",
)


def _checked_batch(src, orig, rebuilt, fresh):
    m = _BATCH_LOCAL.search(src)
    if not m:
        return src
    a = _BATCH_CHECK.findall(orig)
    if len(a) != 1 or not re.search(
        rf"Int\. {_R}\. 24\nGetThis\. {_R}\. {a[0]}\nBool\. {_R}\. False", rebuilt
    ):
        return src
    alias = fresh("checkedBatchOwner")
    at = src.index("\n", m.start()) + 1
    return src[:at] + f"{m[1]}var {alias} = this;\n{m[1]}{m[2]}{alias}.{m[3]};" + src[m.end() :]


_TILE_CALL = re.compile(rf"CallN\. {_R}\. libs\.heaps\.slib\.SpriteLib\.updTile\. \[(\d+(?:, \d+){{6}})\]")
_TILE_SOURCE = re.compile(
    r"(?m)^( +)(this\.lib\.updTile\(this\.t, this\.groupName, this\.frame), 0\.0, 0\.0, null\);$"
)
_TILE_STORES = re.compile(r"(?m)^( +)(this\.t\.d[xy]) = (-?)(Std\.int\([^\n]+\));$")
_TILE_LATE = re.compile(
    rf"ToInt\. (?P<v>{_R})\. {_R}\nGetThis\. (?P<t>{_R})\. \d+\nNullCheck\. (?P=t)\n"
    rf"(?:Neg\. {_R}\. (?P=v)\n)?SetField\. (?P=t)\. [56]\. {_R}",
)


def _tile_updates(src, orig, rebuilt, a, b, fresh):
    call = _TILE_SOURCE.search(src)
    if not call:
        return src
    updates = list(_TILE_STORES.finditer(src))
    if len(updates) != 4 or len(_TILE_LATE.findall(a)) != 4 or len(_TILE_LATE.findall(b)) != 2:
        return src
    for ops, omitted in ((orig, True), (rebuilt, False)):
        sites = [(i, m[1].split(", ")) for i, line in enumerate(ops) if (m := _TILE_CALL.fullmatch(line))]
        if len(sites) != 1:
            return src
        i, args = sites[0]
        if omitted != (list(ops[i - 3 : i]) == [f"Null. r{r}" for r in args[-3:]]):
            return src
    for m in reversed(updates):
        offset = fresh("tileOffset")
        src = (
            src[: m.start()]
            + f"{m[1]}var {offset}: Int = {m[4]};\n{m[1]}{m[2]} = {m[3]}{offset};"
            + src[m.end() :]
        )
    return _TILE_SOURCE.sub(r"\1\2, (null : TileFlipMode));", src, count=1)


_SKILL_SCALE = re.compile(
    rf'^( +)((?:var )?{_ID}(?:: Float)? = cast\(this\.owner\.getOldSkillInfos\("[^"\n]+"\)'
    rf"\.props\.{_ID}, Float\) \*) this\.cd\.baseFps;",
    re.M,
)
_SKILL_LOOKUP = (
    rf"GetThis\. (?P<owner>{_R})\. \d+\nNullCheck\. (?P=owner)\nGetGlobal\. (?P<key>{_R})\. global\[String\]\n"
    rf"Call2\. (?P<skill>{_R})\. en\.Mob\.getOldSkillInfos\. (?P=owner)\. (?P=key)\n"
    rf"NullCheck\. (?P=skill)\nField\. (?P<props>{_R})\. (?P=skill)\. \d+\nNullCheck\. (?P=props)\n"
    rf"Field\. (?P<prop>{_R})\. (?P=props)\. \d+\nSafeCast\. (?P<ticks>{_R})\. (?P=prop)\n"
)
_SKILL_CD = rf"GetThis\. (?P<cd>{_R})\. (?P<slot>\d+)\n"
_SKILL_FPS = rf"NullCheck\. (?P=cd)\nField\. (?P<fps>{_R})\. (?P=cd)\. 1\nMul\. {_R}\. (?P=ticks)\. (?P=fps)"
_SKILL_EARLY = re.compile(_SKILL_CD + _SKILL_LOOKUP + _SKILL_FPS)
_SKILL_LATE = re.compile(_SKILL_LOOKUP + _SKILL_CD + _SKILL_FPS)


def _skill_scale(src, orig, rebuilt, fresh):
    sites = list(_SKILL_SCALE.finditer(src))
    if not sites:
        return src
    a, b = (
        [m["slot"] for m in pattern.finditer(ops)]
        for pattern, ops in ((_SKILL_EARLY, orig), (_SKILL_LATE, rebuilt))
    )
    if a != b or len(a) != len(sites):
        return src

    def stage(m):
        name = fresh("checkedCooldown")
        return f"{m[1]}var {name} = this.cd;\n{m[1]}{m[2]} {name}.baseFps;"

    return _SKILL_SCALE.sub(stage, src)


_DIRECTION_ASSIGN = re.compile(
    rf"^( +)({_ID}) = \(this\.dir \* -1 >= 0 \? 1 : -1\);\n"
    r"\1if \(this\.onDirChange != null && this\.dir != \2\) \{\n"
    r"\1    this\.onDirChange\(\2\);\n\1\}\n\1this\.dir = \2;",
    re.M,
)
_DIRECTION_VALUE = (
    rf"Int\. (?P<neg>{_R})\. 4294967295\nMul\. (?P<scaled>{_R})\. (?P=direction)\. (?P=neg)\n"
    rf"Int\. (?P<zero>{_R})\. 0\nJSLt\. (?P=scaled)\. (?P=zero)\. 2\n"
    rf"Int\. (?P<result>{_R})\. 1\nJAlways\. 1\nInt\. (?P=result)\. 4294967295\n"
)


def _direction_fields(load, store):
    return re.compile(
        load.format(dst=rf"(?P<direction>{_R})", slot=r"(?P<dslot>\d+)")
        + _DIRECTION_VALUE
        + load.format(dst=rf"(?P<callback>{_R})", slot=r"(?P<cslot>\d+)")
        + r"JNull\. (?P=callback)\. 5\n"
        + load.format(dst=rf"(?P<again>{_R})", slot=r"(?P=dslot)")
        + r"JEq\. (?P=again)\. (?P=result)\. 3\n"
        + load.format(dst=r"(?P=callback)", slot=r"(?P=cslot)")
        + rf"NullCheck\. (?P=callback)\nCallClosure\. {_R}\. (?P=callback)\. \[\d+\]\n"
        + store
    )


_DIRECTION_CHECKED = _direction_fields(
    r"Field\. {dst}\. r0\. {slot}\n",
    r"SetField\. r0\. (?P=dslot)\. (?P=result)",
)
_DIRECTION_THIS = _direction_fields(
    r"GetThis\. {dst}\. {slot}\n",
    r"SetThis\. (?P=dslot)\. (?P=result)",
)


def _checked_direction(src, orig, rebuilt, fresh):
    m = _DIRECTION_ASSIGN.search(src)
    if not m or _DIRECTION_ASSIGN.search(src, m.end()):
        return src
    a, b = list(_DIRECTION_CHECKED.finditer(orig)), list(_DIRECTION_THIS.finditer(rebuilt))
    if (
        len(a) != 1
        or len(b) != 1
        or (a[0]["dslot"], a[0]["cslot"]) != (b[0]["dslot"], b[0]["cslot"])
        or not orig[max(0, a[0].start() - 14) : a[0].start()].endswith("NullCheck. r0\n")
    ):
        return src
    name = fresh("checkedDirectionOwner")
    return (
        src[: m.start()] + f"{m[1]}var {name} = this;\n" + m[0].replace("this.", name + ".") + src[m.end() :]
    )


_DAMP = re.compile(
    rf"^( +)(var ({_ID}): Float = )this\.({_ID})( \* Math\.pow\(([\d.]+), super\.get_tmod\(\)\));\n"
    r"\1this\.\4 = \3;",
    re.M,
)
_DAMP_TAIL = (
    rf"Float\. (?P<factor>{_R})\. (?P<value>[\d.]+)\nCall1\. (?P<t>{_R})\. en\.Mob\.get_tmod\. r0\n"
    rf"Call2\. (?P<pow>{_R})\. std\.math_pow\. (?P=factor)\. (?P=t)\n"
    rf"Mul\. (?P<out>{_R})\. (?P=in)\. (?P=pow)\n"
)
_DAMP_CHECKED = re.compile(
    rf"Field\. (?P<in>{_R})\. r0\. (?P<slot>\d+)\n" + _DAMP_TAIL + r"SetField\. r0\. (?P=slot)\. (?P=out)"
)
_DAMP_SPLIT = re.compile(
    rf"GetThis\. (?P<in>{_R})\. (?P<slot>\d+)\n" + _DAMP_TAIL + r"SetThis\. (?P=slot)\. (?P=out)"
)


def _damp(src, orig, rebuilt, fresh):
    m = _DAMP.search(src)
    if not m or _DAMP.search(src, m.end()):
        return src
    tail = re.search(
        rf"^( +)this\.{m[4]} \*= Math\.pow\({re.escape(m[6])}, super\.get_tmod\(\)\);$", src[m.end() :], re.M
    )
    if not tail:
        return src
    a = [hit["slot"] for hit in _DAMP_CHECKED.finditer(orig) if hit["value"] == m[6]]
    b = [hit["slot"] for hit in _DAMP_SPLIT.finditer(rebuilt) if hit["value"] == m[6]]
    if len(a) != 2 or a[0] != a[1] or b != a[:1]:
        return src
    # Both updates were inlined against the same saved receiver.
    alias = fresh("checkedDampingOwner")
    start = src.find("\n") + 1
    body = src[start:]
    pad = body[: len(body) - len(body.lstrip(" "))]
    top = f"{pad}var {alias} = this;\n"
    rewritten = f"{m[1]}{m[2]}{alias}.{m[4]}{m[5]};\n{m[1]}{alias}.{m[4]} = {m[3]};"
    first, last = m.end() + tail.start(), m.end() + tail.end()
    return (
        src[:start]
        + top
        + src[start : m.start()]
        + rewritten
        + src[m.end() : first]
        + tail[0].replace("this.", alias + ".")
        + src[last:]
    )


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str) -> str:
    """Restore explicit Haxe evaluation boundaries witnessed in both builds."""
    markers = (
        ".pivot.isUndefined",
        ".wid",
        "null.seed",
        ".baseFps",
        ".getGroundY(",
        ".add(",
        "cast(",
        ".id);",
        "super.",
        "this._level",
        "if (null == null)",
        "Assets.fxTile",
        ": HSpriteBatch",
        ".updTile(",
        ".onDirChange",
    )
    if not orig or not rebuilt or orig == rebuilt or not any(marker in src for marker in markers):
        return src
    if any(marker in match[0] for match in _TRIVIA.finditer(src) for marker in markers):
        return src
    fresh = _names(src)
    src = _seeded_ranges(src, orig, rebuilt, fresh)
    a, b = "\n".join(orig), "\n".join(rebuilt)
    src = _pivot(src, a, b, fresh)
    src = _bounds(src, a, b, fresh)
    src = _cooldown(src, a, b, fresh)
    src = _skill_scale(src, a, b, fresh)
    src = _constructor(src, a, b)
    src = _self_alias(src, a, b, fresh)
    src = _nullable_callback(src, a, b, fresh)
    src = _emitters(src, orig, rebuilt, fresh)
    src = _checked_batch(src, a, b, fresh)
    src = _tile_updates(src, orig, rebuilt, a, b, fresh)
    src = _checked_direction(src, a, b, fresh)
    src = _damp(src, a, b, fresh)
    return _inline_arguments(src, orig, rebuilt)
