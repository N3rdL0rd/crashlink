"""Restore HashLink evaluation boundaries in generated Haxe layout expressions."""

import re
from collections import Counter
from collections.abc import Sequence

_ID = r"[A-Za-z_]\w*"
_R = r"r\d+"
_FLOAT = r"-?\d+\.\d+"
_FUN = r"[\w.$]+"
_PAD = r"(?P<pad> +)"

_DIMENSION = r"[\w.]+\.CUSTOM_STAGE_(?:WIDTH|HEIGHT)"
_WINDOW_GET = r"hxd\.Window\.getInstance\(\)\.get_(?:width|height)\(\)"
_TERNARY = rf"\((?P<field>{_DIMENSION}) > 0 \? (?P=field) : (?P<fallback>{_WINDOW_GET})\)"
_RECT = re.compile(rf"(?m)^{_PAD}(?P<receiver>{_ID}(?:\.{_ID})*)\.drawRect\((?P<args>[^;\n]+)\);")
_RECT_DIMENSION = re.compile(rf"(?m)^{_PAD}var (?P<name>{_ID}): Int = (?P<expr>{_TERNARY});$")
_RECT_BRANCH = re.compile(
    rf"(?m)^{_PAD}(?P<name>{_ID}) = (?P<field>{_DIMENSION});\n"
    r"(?P=pad)if \((?P=name) > 0\) \{\n(?P=pad)    (?P=name) = (?P=field);\n"
    rf"(?P=pad)\}} else \{{\n(?P=pad)    (?P=name) = (?P<fallback>{_WINDOW_GET});\n(?P=pad)\}}$"
)
_RECT_ALIAS = re.compile(rf"(?m)^{_PAD}(?:var )?(?P<name>{_ID})(?:: Float)? = (?P<expr>{_ID});$")
_RECT_DELTA = re.compile(rf"(?m)^{_PAD}(?P<name>{_ID}) (?P<op>[+-])= (?P<expr>{_ID});$")
_RECT_DECLARE = re.compile(rf"(?m)^{_PAD}var (?P<name>{_ID}): (?:Int|Float);\n")
_RECT_CALL = re.compile(rf"CallN\. {_R}\. h2d\.Graphics\.drawRect\. \[(\d+), (?:\d+, ){{3}}\d+\]")
_DIM_CALL = re.compile(rf"Call1\. {_R}\. hxd\.Window\.get_(width|height)\. {_R}")
_RECT_REG_LOAD = re.compile(rf"(?:GetThis|Field|Mov)\. ({_R})\. [^\n]+")
_LOCAL_REF = re.compile(rf"(?<![\w.]){_ID}\b(?!\.)")

_LOOP = re.compile(
    rf"(?m)^{_PAD}while \(true\) \{{\n"
    rf"(?:(?P=pad)    var (?P<bottom_decl>{_ID}): Float;\n)?"
    rf"(?P=pad)    (?P<bottom_inline>var )?(?P<bottom>{_ID})(?:: Float)? = (?P<vertical>[^;\n]+);\n"
    r"(?P=pad)    if \(!\((?P<cursor>[^;\n]+) < (?P=bottom)\)\) \{\n(?P=pad)        break;\n(?P=pad)    \}\n"
    rf"(?:(?P=pad)    var (?P<box_decl>{_ID}): Float;\n)?"
    rf"(?P=pad)    (?P<box_inline>var )?(?P<box>{_ID})(?:: Float)? = (?P<horizontal>[^;\n]+);\n"
    rf"(?P=pad)    var (?P<extent>{_ID}): Int = (?P<viewport>{_TERNARY});\n"
    rf"(?:(?P=pad)    var (?P<limit_decl>{_ID}): Float;\n)?"
    rf"(?P=pad)    (?P<limit_inline>var )?(?P<limit>{_ID})(?:: Float)? = (?P=extent);\n"
    rf"(?P=pad)    (?P=limit) \*= (?P<factor>{_FLOAT});\n"
    r"(?P=pad)    if \(!\((?P=box) < (?P=limit)\)\) \{\n(?P=pad)        break;\n(?P=pad)    \}\n"
)
_LOOP_TEST = re.compile(rf"(JNotLt|JSLt)\. {_R}\. {_R}\. (-?\d+)")
_JUMP = re.compile(r"JAlways\. (-?\d+)")
_TRUE = re.compile(rf"Bool\. ({_R})\. True")
_FALSE_JUMP = re.compile(rf"JFalse\. ({_R})\. (-?\d+)")

_SCALE_SIZE = re.compile(
    rf"(?m)^{_PAD}var (?P<temp>{_ID}): Float = this\.get_pixelScale\(\);\n"
    rf"(?P=pad)(?P<setter>{_ID}\.set_(?P<axis>width|height))\(Std\.int\("
    rf"(?P<num>{_ID}|\({_ID} [+-] {_ID}\)) / (?P=temp)(?P<offset> [+-] {_FLOAT})?\)\);"
)
_SIZE_CALL = rf"Call2\. {_R}\. {_FUN}\.set_(?P<axis>width|height)\. {{rx}}\. {{value}}"
_DIVISION = rf"SDiv\. (?P<scaled>{_R})\. {_R}\. (?P=scale)\n"
_OFFSET = rf"(?:Float\. {_R}\. {_FLOAT}\n(?:Add|Sub)\. (?P=scaled)\. (?P=scaled)\. {_R}\n)?"
_ROUND = rf"ToInt\. (?P<value>{_R})\. (?P=scaled)\n"
_SCALE_CLOSURE = rf"CallClosure\. (?P<scale>{_R})\. {_R}\. \[\]\n"
_LATE_SIZE = re.compile(
    _SCALE_CLOSURE
    + _DIVISION
    + _OFFSET
    + rf"NullCheck\. (?P<rx>{_R})\n"
    + _ROUND
    + _SIZE_CALL.format(rx="(?P=rx)", value="(?P=value)")
)
_EARLY_SIZE = re.compile(
    _SCALE_CLOSURE
    + rf"NullCheck\. (?P<rx>{_R})\n(?:[A-Za-z]+\. [^\n]+\n){{0,2}}?"
    + _DIVISION
    + _OFFSET
    + _ROUND
    + _SIZE_CALL.format(rx="(?P=rx)", value="(?P=value)")
)

_KEY = re.compile(
    rf"(?m)^{_PAD}(?P<lhs>(?P<decl>var )?(?P<var>{_ID})(?(decl): Null<Float>) = )"
    r'(?P<get>\(cast (?:[\w.]+\.)?Data\.gui\.byId\.get\()(?P<key>"(?:[^"\\\n]|\\.)*")'
    r"(?P<cast>\) [^\n]+\.v0;)\n(?P=pad)if \((?P=var) == null\) \{\n"
    r'(?P=pad)    throw (?P<message>"(?:[^"\\\n]|\\.)*" \+ )(?P=key);'
)
_STRING = rf"GetGlobal\. (?P<key>{_R})\. global\[String\]\n"
_LOOKUP_PREFIX = rf"GetGlobal\. {_R}\. global\[\$Data\]\n(?:Field\. [^\n]+\nNullCheck\. {_R}\n){{2}}"
_LOOKUP = rf"Call2\. {_R}\. haxe\.ds\.StringMap\.get\. {_R}\. (?P=key)\n"
_CHECK_KEY = rf"ToVirtual\. {_R}\. {_R}\nNullCheck\. {_R}\nField\. {_R}\. {_R}\. \d+\nJNotNull\. {_R}\.[ ]"
_STRING_MESSAGE = rf"GetGlobal\. (?P<msg>{_R})\. global\[String\]\n"
_THROW_KEY = re.compile(
    _STRING
    + _LOOKUP_PREFIX
    + _LOOKUP
    + _CHECK_KEY
    + r"3\n"
    + _STRING_MESSAGE
    + rf"Call2\. (?P<error>{_R})\. \$String\.__add__\. (?P=msg)\. (?P=key)\nThrow\. (?P=error)"
)
_SPLIT_KEY = re.compile(
    _LOOKUP_PREFIX
    + _STRING
    + _LOOKUP
    + _CHECK_KEY
    + r"4\n"
    + _STRING_MESSAGE
    + rf"GetGlobal\. (?P<again>{_R})\. global\[String\]\n"
    + rf"Call2\. (?P<error>{_R})\. \$String\.__add__\. (?P=msg)\. (?P=again)\nThrow\. (?P=error)"
)

_WIDTH = re.compile(
    rf"(?m)^{_PAD}(?P<target>{_ID})\.maxWidthWanted = "
    rf"this\.(?P<getter>get_{_ID})\(\) \* (?P<factor>{_FLOAT});"
)
_WIDTH_LOAD = rf"GetThis\. (?P<rx>{_R})\. \d+\n"
_WIDTH_EXPR = (
    rf"Call1\. (?P<int>{_R})\. {_FUN}\.(?P<getter>get_{_ID})\. r0\n"
    rf"ToSFloat\. (?P<float>{_R})\. (?P=int)\nFloat\. (?P<factorreg>{_R})\. (?P<factor>{_FLOAT})\n"
    rf"Mul\. (?P<result>{_R})\. (?P=float)\. (?P=factorreg)\n"
)
_WIDTH_CHECK = r"NullCheck\. (?P=rx)\n"
_WIDTH_WRITE = r"SetField\. (?P=rx)\. \d+\. (?P=result)"
_LATE_WIDTH = re.compile(_WIDTH_LOAD + _WIDTH_EXPR + _WIDTH_CHECK + _WIDTH_WRITE)
_EARLY_WIDTH = re.compile(_WIDTH_LOAD + _WIDTH_CHECK + _WIDTH_EXPR + _WIDTH_WRITE)

_SCALE_SEQUENCE = re.compile(
    rf"(?m)^{_PAD}{_ID}(?:\.{_ID})*\.scale(?P<axis>[XY]) = (?P<value>{_ID});\n"
    rf"(?:(?P=pad){_ID}(?:\.{_ID})*\.scale(?P=axis) = (?P=value);\n){{2,}}"
)
_WRITE = re.compile(rf"SetField\. ({_R})\. (\d+)\. ({_R})")
_LOAD = re.compile(rf"GetThis\. ({_R})\. \d+")

_BAR = re.compile(
    rf"(?m)^{_PAD}var (?P<x>{_ID}): Int = (?P<width>{_ID});\n"
    rf"(?P=pad)var (?P<y>{_ID}): Int = (?P<height>{_ID});\n"
    rf"(?P=pad)(?P<rx>{_ID})\.padX = Std\.int\((?P=rx)\.get_pixelScale\(\) \* {_FLOAT}\);\n"
    rf"(?P=pad)(?P=rx)\.padY = Std\.int\((?P=rx)\.get_pixelScale\(\) \* {_FLOAT}\);\n"
    r"(?P=pad)(?P=rx)\.setInnerSize\((?P=x) - (?P=rx)\.padX \* 2, (?P=y) - (?P=rx)\.padY \* 2\);"
)
_BAR_LOAD = rf"GetThis\. (?P<rx>{_R})\. \d+\n"
_BAR_START = rf"NullCheck\. (?P=rx)\nCall1\. {_R}\. (?P<owner>{_FUN})\.get_pixelScale\. (?P=rx)\n"
_BAR_PAD = rf"Float\. {_R}\. {_FLOAT}\nMul\. [^\n]+\nToInt\. {_R}\. {_R}\nSetField\. (?P=rx)\. "
_BAR_SUBTRACT = rf"Int\. {_R}\. 2\nMul\. [^\n]+\nSub\. [^\n]+\n"
_BAR_END = (
    _BAR_PAD
    + rf"(?P<xpad>\d+)\. {_R}\nCall1\. {_R}\. (?P=owner)\.get_pixelScale\. (?P=rx)\n"
    + _BAR_PAD
    + rf"(?P<ypad>\d+)\. {_R}\nField\. {_R}\. (?P=rx)\. (?P=xpad)\n"
    + _BAR_SUBTRACT
    + rf"Field\. {_R}\. (?P=rx)\. (?P=ypad)\n"
    + _BAR_SUBTRACT
    + rf"Call3\. {_R}\. (?P=owner)\.setInnerSize\. (?P=rx)\. {_R}\. {_R}"
)
_BAR_INT = re.compile(_BAR_LOAD + rf"(?:ToInt\. {_R}\. {_R}\n){{2}}" + _BAR_START + _BAR_END)
_BAR_ERASED = re.compile(_BAR_LOAD + _BAR_START + _BAR_END)


def _shared_sites(src, pattern, original, rebuilt, orig, recomp, key):
    sites = list(pattern.finditer(src))
    if not sites:
        return []
    counts = Counter(key(m) for m in sites)
    before = Counter(key(m) for m in original.finditer(orig))
    after = Counter(key(m) for m in rebuilt.finditer(recomp))
    return [m for m in sites if counts[key(m)] == before[key(m)] == after[key(m)]]


def _chain_lengths(ops: Sequence[str], staged: bool) -> Counter[int]:
    lengths: Counter[int] = Counter()
    i = 0
    while i < len(ops):
        if not (first := _WRITE.fullmatch(ops[i])):
            i += 1
            continue
        writes = [first[1]]
        j = i + 1
        step = 1 if staged else 2
        while j + step <= len(ops):
            current = _WRITE.fullmatch(ops[j + step - 1])
            if not current or current.groups()[1:] != first.groups()[1:]:
                break
            if not staged and ops[j] != f"NullCheck. {current[1]}":
                break
            writes.append(current[1])
            j += step
        if len(writes) >= 3 and len(set(writes)) == len(writes):
            load_step = 2 if staged else 1
            start = i - load_step * len(writes) - (not staged)
            if start >= 0 and (staged or ops[i - 1] == f"NullCheck. {writes[0]}"):
                for k, reg in enumerate(reversed(writes)):
                    pos = start + load_step * k
                    load = _LOAD.fullmatch(ops[pos])
                    if not load or load[1] != reg or (staged and ops[pos + 1] != f"NullCheck. {reg}"):
                        break
                else:
                    lengths[len(writes)] += 1
        i = j
    return lengths


def _rect_checks(ops: Sequence[str]) -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    sites = []
    for i, line in enumerate(ops):
        if not (call := _RECT_CALL.fullmatch(line)):
            continue
        rx = f"r{call[1]}"
        before: list[str] = []
        after: list[str] = []
        checks = 0
        for j in range(i - 1, -1, -1):
            op = ops[j]
            if _RECT_CALL.fullmatch(op):
                break
            if (load := _RECT_REG_LOAD.fullmatch(op)) and load[1] == rx:
                break
            if op == f"NullCheck. {rx}":
                checks += 1
            elif dim := _DIM_CALL.fullmatch(op):
                (before if checks else after).append(dim[1])
        if checks == 1:
            sites.append((tuple(reversed(before)), tuple(reversed(after))))
        else:
            sites.append(((), ()))
    return sites


def _rect_edits(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> list[tuple[int, int, str]]:
    calls = list(_RECT.finditer(src))
    if not calls:
        return []
    original, recompiled = _rect_checks(orig), _rect_checks(rebuilt)
    if not len(calls) == len(original) == len(recompiled):
        return []
    previous = {
        m.end(): (pattern, m)
        for pattern in (_RECT_ALIAS, _RECT_DELTA, _RECT_DIMENSION, _RECT_BRANCH)
        for m in pattern.finditer(src)
    }
    candidates = []
    for call, old, new in zip(calls, original, recompiled):
        if old[0] or not old[1] or new[0] != old[1] or new[1]:
            continue
        args = call["args"].split(", ")
        if len(args) != 4 or any(not re.fullmatch(rf"{_ID}|-?\d+(?:\.\d+)?", arg) for arg in args):
            continue
        start, moved = call.start(), set()
        dimensions: list[tuple[int, str]] = []
        while entry := previous.get(start - 1):
            pattern, m = entry
            if m["pad"] != call["pad"]:
                break
            name = m["name"]
            uses = [(i, t) for i, arg in enumerate(args) for t in _LOCAL_REF.finditer(arg) if t[0] == name]
            if len(uses) != 1:
                break
            i, ref = uses[0]
            # Keep the width/height selection in I32. Without the type hint Haxe
            # promotes both arms separately in this Float argument position.
            if pattern is _RECT_DELTA:
                value = f"({name} {m['op']} {m['expr']})"
            elif pattern is _RECT_BRANCH:
                value = f"(({m['field']} > 0 ? {m['field']} : {m['fallback']}) : Int)"
            elif pattern is _RECT_DIMENSION:
                value = f"({m['expr']} : Int)"
            else:
                value = m["expr"]
            if pattern in (_RECT_BRANCH, _RECT_DIMENSION):
                dimensions.append((i, "height" if m["fallback"].endswith("get_height()") else "width"))
            args[i] = args[i][: ref.start()] + value + args[i][ref.end() :]
            start = m.start()
            declaration_start = src.rfind("\n", 0, start - 1) + 1
            declaration = _RECT_DECLARE.fullmatch(src[declaration_start:start])
            if declaration is not None and declaration["name"] == name and declaration["pad"] == m["pad"]:
                start = declaration_start
            moved.add(name)
        dimensions.reverse()
        if [i for i, _ in dimensions] != sorted(i for i, _ in dimensions):
            continue
        if tuple(axis for _, axis in dimensions) != old[1]:
            continue
        text = f"{call['pad']}{call['receiver']}.drawRect({', '.join(args)});"
        candidates.append((start, call.end(), text, moved))

    # Rebuilt registers can have several assignments inside one lexical scope.
    # Only erase such an assignment if every surviving use is also accounted for.
    while candidates:
        remaining = src
        for start, end, text, _ in reversed(candidates):
            remaining = remaining[:start] + text + remaining[end:]
        surviving = set(re.findall(_ID, _RECT_DECLARE.sub("", remaining)))
        safe = [item for item in candidates if item[3].isdisjoint(surviving)]
        if len(safe) == len(candidates):
            break
        candidates = safe
    moved = set().union(*(item[3] for item in candidates))
    declarations = [
        (m.start(), m.end(), "")
        for m in _RECT_DECLARE.finditer(src)
        if m["name"] in moved and not any(start <= m.start() < end for start, end, _, _ in candidates)
    ]
    return [(start, end, text) for start, end, text, _ in candidates] + declarations


def _layout_loop_forms(ops: Sequence[str]) -> list[str]:
    """Recognize two forward exits to the same target as a loop backedge."""
    forms = []
    for label, op in enumerate(ops):
        if op != "Label":
            continue
        start = label + 1
        direct, split_guards = [], []
        for j in range(start, len(ops)):
            if ops[j] == "Label":
                break
            if cmp := _LOOP_TEST.fullmatch(ops[j]):
                if cmp[1] == "JNotLt":
                    direct.append(j + 1 + int(cmp[2]))
                elif cmp[2] == "1" and j + 1 < len(ops) and (jump := _JUMP.fullmatch(ops[j + 1])):
                    split_guards.append(j + 2 + int(jump[1]))
            if not (jump := _JUMP.fullmatch(ops[j])) or j + 1 + int(jump[1]) != label or j < start + 2:
                continue
            end = j + 1
            if direct == [end, end]:
                forms.append("direct")
            elif split_guards == [end, end]:
                init, branch = _TRUE.fullmatch(ops[start]), _FALSE_JUMP.fullmatch(ops[start + 1])
                if init and branch and init[1] == branch[1] and start + 2 + int(branch[2]) == end:
                    forms.append("split")
            break
    return forms


def _loop_edits(src: str, orig: Sequence[str], rebuilt: Sequence[str]) -> list[tuple[int, int, str]]:
    sites = list(_LOOP.finditer(src))
    if not sites:
        return []
    before, after = _layout_loop_forms(orig), _layout_loop_forms(rebuilt)
    if not len(sites) == len(before) == len(after):
        return []
    edits = []
    for m, left, right in zip(sites, before, after):
        if (left, right) != ("direct", "split"):
            continue
        bindings = ("bottom", "box", "limit")
        if any(
            (m[f"{name}_decl"] != m[name]) if not m[f"{name}_inline"] else bool(m[f"{name}_decl"])
            for name in bindings
        ):
            continue
        names = {m[name] for name in (*bindings, "extent")}
        live = set(re.findall(_ID, src[m.end() :]))
        values = tuple(m[key] for key in ("vertical", "cursor", "horizontal"))
        if any(re.search(r"[?]|&&|\|\|", value) for value in values):
            continue
        expressions = " ".join((*values, m["viewport"]))
        if names & (live | set(re.findall(_ID, expressions))):
            continue
        p = m["pad"]
        text = (
            f"{p}while ({m['vertical']} > {m['cursor']} && "
            f"{m['horizontal']} < ({m['viewport']} : Int) * {m['factor']}) {{\n"
        )
        edits.append((m.start(), m.end(), text))
    return edits


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str = "") -> str:
    """Propose layout edits witnessed in both versions of the bytecode."""
    if not orig or not rebuilt or orig == rebuilt:
        return src
    original, recompiled = "\n".join(orig), "\n".join(rebuilt)
    edits = _rect_edits(src, orig, rebuilt) + _loop_edits(src, orig, rebuilt)
    names = set(re.findall(_ID, src))

    def fresh(base: str) -> str:
        name = base
        i = 1
        while name in names:
            i += 1
            name = f"{base}{i}"
        names.add(name)
        return name

    for m in _shared_sites(
        src, _SCALE_SIZE, _LATE_SIZE, _EARLY_SIZE, original, recompiled, lambda m: m["axis"]
    ):
        # Delay the receiver check to the truncation, not the computation of the quotient.
        if len(re.findall(rf"\b{m['temp']}\b", src)) != 2:
            continue
        p, temp = m["pad"], m["temp"]
        scaled = f"{m['num']} / this.get_pixelScale(){m['offset'] or ''}"
        edits.append(
            (m.start(), m.end(), f"{p}var {temp}: Float = {scaled};\n{p}{m['setter']}(Std.int({temp}));")
        )

    lookups = _shared_sites(src, _KEY, _THROW_KEY, _SPLIT_KEY, original, recompiled, lambda _: None)
    shared = None
    if len(lookups) > 1 and len({m["key"] for m in _THROW_KEY.finditer(original)}) == 1:
        # Independent declarations can allocate different registers in sibling branches.
        header = re.match(r"^( *)(?:\w+ +)*function \w+\([^\n]*\{\n", src)
        if header:
            shared = fresh("layoutKey")
            edits.append((header.end(), header.end(), f"{header[1]}    var {shared}: String;\n"))
    for m in lookups:
        # The original keeps the lookup key live through the exceptional edge.
        p, key, var = m["pad"], shared or fresh("layoutKey"), m["var"]
        binding = key if shared else f"var {key}: String"
        text = (
            f"{p}{binding} = {m['key']};\n{p}{m['lhs']}{m['get']}{key}{m['cast']}\n"
            f"{p}if ({var} == null) {{\n{p}    throw {m['message']}{key};"
        )
        edits.append((m.start(), m.end(), text))

    def width_key(m):
        return m["getter"], m["factor"]

    for m in _shared_sites(src, _WIDTH, _LATE_WIDTH, _EARLY_WIDTH, original, recompiled, width_key):
        p, name = m["pad"], fresh("layoutWidth")
        text = (
            f"{p}var {name}: Float = this.{m['getter']}() * {m['factor']};\n"
            f"{p}{m['target']}.maxWidthWanted = {name};"
        )
        edits.append((m.start(), m.end(), text))

    chains = [(m, m[0].splitlines()) for m in _SCALE_SEQUENCE.finditer(src)]
    if chains:
        counts = Counter(len(lines) for _, lines in chains)
        before, after = _chain_lengths(orig, staged=True), _chain_lengths(rebuilt, staged=False)
        for m, lines in chains:
            if counts[len(lines)] == before[len(lines)] == after[len(lines)]:
                # Evaluating a chained assignment checks left-hand receivers in
                # source order and stores in reverse order.
                targets = [line.strip().split(" = ", 1)[0] for line in reversed(lines)]
                text = m["pad"] + " = ".join([*targets, m["value"]]) + ";\n"
                edits.append((m.start(), m.end(), text))

    for m in _shared_sites(src, _BAR, _BAR_INT, _BAR_ERASED, original, recompiled, lambda _: None):
        text = m[0]
        for group in ("height", "width"):
            start, end = m.span(group)
            lo, hi = start - m.start(), end - m.start()
            text = text[:lo] + f"untyped $int({text[lo:hi]})" + text[hi:]
        edits.append((m.start(), m.end(), text))

    for start, end, text in sorted(edits, reverse=True):
        src = src[:start] + text + src[end:]
    return src
