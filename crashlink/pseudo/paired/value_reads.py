"""Restore how often, and in which order, HashLink source read a value.

Each rule pairs a source shape with a difference between the two opcode lists:
a swap that lost its temporary, a scaled register reused as a coordinate, a
constant, receiver or field read once instead of twice (and the reverse), and
operands evaluated in the wrong order. Every rewrite is a proposal. Rebuild
and compare it.
"""

import re
from collections.abc import Callable, Sequence

_ID = r"[A-Za-z_]\w*"
_R = r"r\d+"
_PATH = rf"{_ID}(?:\.{_ID})*"

Fresh = Callable[[str], str]


def _names(src: str) -> Fresh:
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


def _indent(line):
    return line[: len(line) - len(line.lstrip(" "))]


def _starts_statement(lines, i):
    if lines[i].lstrip().startswith(("}", "case ", "default", ".", "?", ":", "&&", "||")):
        return False
    before = next((row.rstrip() for row in reversed(lines[:i]) if row.strip()), "{")
    return before.endswith((";", "{", "}", ":"))


# --- Swaps -----------------------------------------------------------------

_BROKEN_SWAP = re.compile(rf"^( +)({_ID}) = ({_ID});\n\1\3 = \2;$", re.M)
_SWAP = re.compile(rf"^( +)(?:var )?({_ID})(?:: [\w.]+)? = ({_ID});\n\1\3 = ({_ID});\n\1\4 = \2;$", re.M)
_ROTATION = re.compile(
    rf"^Mov\. (?P<t>{_R})\. (?P<a>{_R})\nMov\. (?P=a)\. (?P<b>{_R})\nMov\. (?P=b)\. (?P=t)$", re.M
)


def _swaps(src, orig, rebuilt, pseudo, fresh):
    broken = [m for m in _BROKEN_SWAP.finditer(src) if m[2] != m[3]]
    if not broken:
        return src
    missing = len(_ROTATION.findall(orig)) - len(_ROTATION.findall(rebuilt))
    # Swaps inside closures are invisible in the outer opcodes; a fresh
    # rendering of the method still shows their temporaries.
    rendered = sum(m[2] != m[3] != m[4] for m in _SWAP.finditer(pseudo))
    if missing < len(broken) and rendered < len(broken) + len(_SWAP.findall(src)):
        return src
    for m in reversed(broken):
        pad, a, b = m.groups()
        temp = fresh("swapValue")
        src = (
            src[: m.start()] + f"{pad}var {temp} = {a};\n{pad}{a} = {b};\n{pad}{b} = {temp};" + src[m.end() :]
        )
    return src


# --- Scaled registers reused as coordinates --------------------------------

_POSITION = re.compile(
    rf"ToSFloat\. (?P<cell>{_R})\. {_R}\n(?:NullCheck\. {_R}\n)?(?:Field|GetThis)\. (?P<ratio>{_R})\. [^\n]+\n"
    rf"Add\. (?P=cell)\. (?P=cell)\. (?P=ratio)$",
    re.M,
)
_STALE = re.compile(rf"\(({_PATH})\.c([xy]) \+ ({_ID})\)")


def _stale_coordinates(src, orig, rebuilt):
    if not _STALE.search(src) or len(_POSITION.findall(orig)) <= len(_POSITION.findall(rebuilt)):
        return src

    def repair(m):
        owner, axis, name = m.groups()
        last = None
        for last in re.finditer(
            rf"^ +(?:var )?{name}(?:: Float)? ([-+*/]?)= ([^;\n]+);$", src[: m.start()], re.M
        ):
            pass
        # Neither a distance in pixels nor an extent is a cell ratio.
        if not last or not (
            (last[1] == "*" and last[2] == "24.0")
            or (not last[1] and re.fullmatch(rf"{re.escape(owner)}\.(?:hei|radius) \* \d+\.\d+", last[2]))
        ):
            return m[0]
        return f"({owner}.c{axis} + {owner}.{axis}r)"

    return _STALE.sub(repair, src)


# --- Body-centre constant and its difference -------------------------------

_FOOT = "0.020833333333333332"
_FOOT_USE = re.compile(rf"(?<![\w.]){re.escape(_FOOT)}(?= \* )")
_SQUARE = re.compile(rf"\(({_ID}) - ({_ID})\) \* \(\1 - \2\)")


def _foot_offset(src, orig, rebuilt, fresh):
    if not _FOOT_USE.search(src):
        return src
    surplus = rebuilt.count(". " + _FOOT) - orig.count(". " + _FOOT)
    if surplus <= 0 or ". " + _FOOT not in orig:
        return src
    lines = src.split("\n")
    sites = [i for i, line in enumerate(lines) for _ in _FOOT_USE.finditer(line)]
    groups = []
    for i in sites:
        if groups:
            first = groups[-1][0]
            pad = len(_indent(lines[first]))
            if i - first <= 12 and all(
                len(_indent(row)) >= pad for row in lines[first : i + 1] if row.strip()
            ):
                groups[-1].append(i)
                continue
        groups.append([i])
    groups = [group for group in groups if len(group) > 1 and _starts_statement(lines, group[0])]
    if not groups or sum(len(group) - 1 for group in groups) > surplus:
        return src
    for group in reversed(groups):
        first, last = group[0], group[-1]
        pad = _indent(lines[first])
        name = fresh("footOffset")
        for i in set(group):
            lines[i] = _FOOT_USE.sub(name, lines[i])
        for i in range(last, min(last + 8, len(lines))):
            if m := _SQUARE.search(lines[i]):
                if _starts_statement(lines, i) and not re.search(rf"\bvar (?:{m[1]}|{m[2]})\b", lines[i]):
                    delta = fresh("deltaY")
                    lines[i] = _SQUARE.sub(f"{delta} * {delta}", lines[i])
                    lines.insert(i, f"{_indent(lines[i])}var {delta}: Float = {m[1]} - {m[2]};")
                break
        lines.insert(first, f"{pad}var {name}: Float = {_FOOT};")
    return "\n".join(lines)


# --- Facing tests ----------------------------------------------------------

_FACING = re.compile(
    rf"\(\((?P<a>{_ID})\.cx \+ (?P=a)\.xr(?: : Float)?\) \* 24\.0 < "
    rf"\((?P<b>{_ID})\.cx \+ (?P=b)\.xr(?: : Float)?\) \* 24\.0(?= \? -1 : 1)"
)
_FACING_OPS = re.compile(
    rf"Float\. (?P<k>{_R})\. 24\.0\nMul\. (?P<first>{_R})\. (?P=first)\. (?P=k)\n(?:[^\n]+\n){{1,6}}?"
    rf"Float\. (?P<l>{_R})\. 24\.0\nMul\. (?P<second>{_R})\. (?P=second)\. (?P=l)\n"
    rf"JNotLt\. (?P<x>{_R})\. (?P<y>{_R})\. "
)


def _facing(src, orig, rebuilt):
    sites = list(_FACING.finditer(src))
    if not sites:
        return src
    old, new = (list(_FACING_OPS.finditer(ops)) for ops in (orig, rebuilt))
    if not len(sites) == len(old) == len(new):
        return src
    # `a > b` evaluates a first and lowers to JNotLt(b, a).
    for m, a, b in reversed(list(zip(sites, old, new))):
        if (a["x"], a["y"]) == (a["second"], a["first"]) and (b["x"], b["y"]) == (b["first"], b["second"]):
            left, right = m[0][1:].split(" < ")
            src = src[: m.start()] + f"({right} > {left}" + src[m.end() :]
    return src


# --- Cooldown frame rate read before the arguments -------------------------

_COOLDOWN = re.compile(
    rf"^(?P<pad> +)(?P<head>(?:var {_ID}(?:: \w+)? = )?)(?P<recv>this\.cd|{_ID})\."
    rf"(?P<call>_(?:set|hasSet)\w*\((?P<key>-?\d+), )(?P<args>[^\n]*?)\b(?P<fps>(?:this|self)\.cd)\.baseFps"
    rf"(?P<tail>[^\n]*;)$",
    re.M,
)


def _rate_reads(ops):
    """Per cooldown key, whether each `cd.baseFps` receiver preceded the arguments."""
    sites = {}
    for i, op in enumerate(ops):
        m = re.fullmatch(rf"Field\. {_R}\. ({_R})\. 2", op)
        if not m or ops[i - 1] != f"NullCheck. {m[1]}" or not ops[i + 1].startswith("Mul. "):
            continue
        key = next(
            (int(x.rsplit(" ", 1)[1]) for x in ops[i : i + 14] if re.fullmatch(rf"Int\. {_R}\. \d{{6,}}", x)),
            None,
        )
        load = next(
            (
                j
                for j in range(i - 2, max(-1, i - 40), -1)
                if ops[j].startswith((f"GetThis. {m[1]}. ", f"Field. {m[1]}. "))
            ),
            None,
        )
        if key is None or load is None:
            continue
        early = any(x.startswith("Float. ") or x.endswith("$Math.random") for x in ops[load + 1 : i - 1])
        sites.setdefault(key, []).append(early)
    return sites


def _cooldown(src, orig, rebuilt, fresh):
    sites = list(_COOLDOWN.finditer(src))
    if not sites:
        return src
    old, new = _rate_reads(orig), _rate_reads(rebuilt)
    by_key = {}
    for m in sites:
        by_key.setdefault(int(m["key"]) & 0xFFFFFFFF, []).append(m)
    chosen = []
    for key, found in by_key.items():
        a, b = old.get(key, []), new.get(key, [])
        if len(a) == len(b) == len(found):
            chosen.extend(m for m, x, y in zip(found, a, b) if x and not y)
        elif a and b and all(a) and not any(b):
            chosen.extend(found)
    for m in sorted(chosen, key=lambda m: m.start(), reverse=True):
        pad, recv = m["pad"], m["recv"]
        local = recv != "this.cd"
        if local and not re.search(rf"^ +(?:var )?{recv}(?:: [\w.]+)? = this\.cd;$", src[: m.start()], re.M):
            continue
        lines = []
        if not local:
            recv = fresh("cooldownOwner")
            lines.append(f"{pad}var {recv} = this.cd;")
        rate = fresh("cooldownRate")
        lines.append(f"{pad}var {rate} = {m['fps']};")
        lines.append(f"{pad}{m['head']}{recv}.{m['call']}{m['args']}{rate}.baseFps{m['tail']}")
        src = src[: m.start()] + "\n".join(lines) + src[m.end() :]
    return src


# --- Pivot components re-read from the sprite ------------------------------

_PIVOT_ALIAS = re.compile(rf"^( +)var ({_ID})(?:: (?:[\w.]+\.)?SpritePivot)? = ({_PATH})\.pivot;\n", re.M)
_PIVOT_PART = r"(?:coordX|coordY|centerFactorX|centerFactorY)"
_FRESH_READ = re.compile(
    rf"(?:GetThis|Field)\. (?P<p>{_R})\. [^\n]+\nNullCheck\. (?P=p)\nField\. {_R}\. (?P=p)\. \d+$", re.M
)


def _pivot_components(src, orig, rebuilt):
    if not _PIVOT_ALIAS.search(src):
        return src
    budget = len(_FRESH_READ.findall(orig)) - len(_FRESH_READ.findall(rebuilt))
    edits = []
    for m in _PIVOT_ALIAS.finditer(src):
        pad, name, owner = m.groups()
        # The alias lives until its block closes.
        end = re.compile(rf"^ {{0,{len(pad) - 1}}}\}}", re.M).search(src, m.end())
        stop = end.start() if end else len(src)
        body = src[m.end() : stop]
        uses = list(re.finditer(rf"(?<![\w.]){name}\b", body))
        reads = list(re.finditer(rf"(?<![\w.]){name}(?=\.{_PIVOT_PART}\b(?! *[-+*/]?=[^=]))", body))
        if len(uses) < 2 or len(uses) != len(reads) or len(uses) - 1 > budget:
            continue
        budget -= len(uses) - 1
        body = re.sub(rf"(?<![\w.]){name}\b", f"{owner}.pivot", body)
        edits.append((m.start(), stop, body))
    for start, stop, body in reversed(edits):
        src = src[:start] + body + src[stop:]
    return src


# --- Array element read before the factor it is scaled by --------------------------

_BASE = re.compile(
    rf"^(?P<pad> +)(?P<head>(?:var )?{_ID}(?:: Float)? = )(?P<elem>{_ID}\[0\]) \* (?P<factor>{_ID});$", re.M
)
_RANDOM = re.compile(rf"Call0\. {_R}\. \$Math\.random")
_ELEMENT = ("GetMem. ", "GetArray. ", "hl.types.ArrayDyn.getDyn. ")


def _reads_before_random(ops):
    """For each Math.random call, whether an element was just read ahead of it."""
    return [
        any(mark in x for x in ops[max(0, i - 6) : i] for mark in _ELEMENT)
        for i, op in enumerate(ops)
        if _RANDOM.fullmatch(op)
    ]


def _elements(src, orig, rebuilt, fresh):
    if not _BASE.search(src):
        return src
    calls = [m.start() for m in re.finditer(r"\bMath\.random\(\)", src)]
    old, new = _reads_before_random(orig), _reads_before_random(rebuilt)
    if not len(calls) == len(old) == len(new):
        return src
    edits = []
    for m in _BASE.finditer(src):
        declared = None
        for declared in re.finditer(rf"^( +)var {m['factor']}: Float;$", src[: m.start()], re.M):
            pass
        array = m["elem"].removesuffix("[0]")
        # The hoisted read must still see the array the arithmetic reads.
        if not declared or re.search(
            rf"\bvar {array}\b|(?<![\w.]){array} = ", src[declared.start() : m.start()]
        ):
            continue
        inside = [i for i, pos in enumerate(calls) if declared.end() < pos < m.start()]
        if not inside or not old[inside[0]] or new[inside[0]]:
            continue
        name = fresh("rangeBase")
        edits.append((declared.start(), declared.start(), f"{declared[1]}var {name}: Float = {m['elem']};\n"))
        edits.append((m.start(), m.end(), f"{m['pad']}{m['head']}{name} * {m['factor']};"))
    for start, stop, text in sorted(edits, reverse=True):
        src = src[:start] + text + src[stop:]
    return src


# --- Deterministic arm of an inlined random range --------------------------

_RANDOM_ARM = re.compile(r"^( +)if \(!false && !((?:[\w.]+\.)?Cdb\.NO_RANDOM)\) \{$", re.M)
_FLAG_TEST = re.compile(
    rf"JTrue\. {_R}\. 3\nGetGlobal\. {_R}\. global\[\$Cdb\]\nField\. {_R}\. {_R}\. \d+\nJFalse\. "
)


def _deterministic_arms(src, orig, rebuilt, fresh):
    sites = list(_RANDOM_ARM.finditer(src))
    if not sites or len(_FLAG_TEST.findall(orig)) - len(_FLAG_TEST.findall(rebuilt)) != len(sites):
        return src
    for m in reversed(sites):
        pad = m[1]
        otherwise = re.compile(rf"^{pad}\}} else \{{$", re.M).search(src, m.end())
        if not otherwise:
            continue
        close = re.compile(rf"^{pad}\}}$", re.M).search(src, otherwise.end())
        if not close:
            continue
        random = src[m.end() : otherwise.start()]
        fixed = src[otherwise.end() : close.start()]
        name = fresh("deterministic")
        src = (
            src[: m.start()]
            + f"{pad}var {name}: Bool = false;\n{pad}if ({name} || {m[2]}) {{{fixed}{pad}}} else {{{random}"
            + src[close.start() :]
        )
    return src


# --- Literal frame number of an inlined sprite lookup ----------------------

_FRAME_TEST = re.compile(
    r"^(?P<pad> +)if \((?P<head>[^\n]*?)(?<![\w.])0 < 0(?P<mid> \|\| [^\n]*?\.frames\.length) <= 0\)", re.M
)
_FRAME_OPS = re.compile(
    rf"Int\. (?P<frame>{_R})\. 0\n(?:JNull\. [^\n]+\n)?Int\. (?P<zero>{_R})\. 0\nJSLt\. (?P=frame)\. (?P=zero)\. "
)


def _frames(src, orig, rebuilt, fresh):
    sites = list(_FRAME_TEST.finditer(src))
    if not sites or len(_FRAME_OPS.findall(orig)) - len(_FRAME_OPS.findall(rebuilt)) != len(sites):
        return src
    for m in reversed(sites):
        name = fresh("spriteFrame")
        text = f"{m['pad']}var {name}: Int = 0;\n{m['pad']}if ({m['head']}{name} < 0{m['mid']} <= {name})"
        src = src[: m.start()] + text + src[m.end() :]
    return src


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str) -> str:
    """Restore read counts and evaluation order witnessed by the two builds."""
    if not orig or not rebuilt or orig == rebuilt:
        return src
    fresh = _names(src)
    a, b = "\n".join(orig), "\n".join(rebuilt)
    src = _swaps(src, a, b, pseudo, fresh)
    src = _stale_coordinates(src, a, b)
    src = _facing(src, a, b)
    src = _pivot_components(src, a, b)
    src = _cooldown(src, orig, rebuilt, fresh)
    src = _elements(src, orig, rebuilt, fresh)
    src = _deterministic_arms(src, a, b, fresh)
    src = _frames(src, a, b, fresh)
    return _foot_offset(src, a, b, fresh)
