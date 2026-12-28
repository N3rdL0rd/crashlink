"""Restore evaluation order and temporary lifetimes inside lifted callbacks."""

import re
from collections import Counter, defaultdict

from ..paired.construction import _args
from .child_values import _callback_spans, _child_pairs


# A checked structural projection was evaluated before allocation and before
# reading a captured argument. Rebuilding it inline can split the projection at
# the lookup, leaving the checked field reads on the other side of allocation.
_PROJECTION = re.compile(
    r"ToVirtual\. (r\d+)\. r\d+\nNullCheck\. \1\nField\. (r\d+)\. \1\. (\d+)\n"
    r"NullCheck\. \2\nField\. (r\d+)\. \2\. (\d+)\nSafeCast\. (r\d+)\. \4"
)
_CTOR = re.compile(r"CallN\. r\d+\. (.+)\. \[(\d+(?:, \d+)*)\]")
_CAPTURE = re.compile(r"EnumField\. (r\d+)\. r\d+\. (\d+\. \d+)")
_NEW = re.compile(r"^( +)var \w+: ([\w.]+) = new \2\(", re.M)


def _constructor_inputs(node, projection_first):
    out = defaultdict(list)
    ops = node["ops"]
    for i, row in enumerate(ops):
        call = _CTOR.fullmatch(row)
        if not call or not call[1].endswith(".__constructor__") or i < 8:
            continue
        registers = ["r" + n for n in call[2].split(", ")]
        # Literal constructor arguments are emitted immediately before the call.
        end = i
        while end > 0 and ops[end - 1].startswith(("Int. ", "Float. ", "Bool. ", "Null. ")):
            end -= 1
        window = ops[end - 8 : end] if end >= 8 else ()
        if not window:
            out[call[1]].append(None)
            continue
        project, new, capture = (
            (window[:6], window[6], window[7]) if projection_first else (window[2:], *window[:2])
        )
        read = _PROJECTION.fullmatch("\n".join(project))
        captured = _CAPTURE.fullmatch(capture)
        if not read or not captured or new != "New. " + registers[0]:
            out[call[1]].append(None)
            continue
        # A jointly witnessed projection and captured read must both feed
        # this constructor, not an unrelated computation.
        if registers.count(read[6]) != 1 or registers.count(captured[1]) != 1:
            out[call[1]].append(None)
            continue
        index = registers.index(read[6])
        if index <= 3 or not 1 < registers.index(captured[1]) < index:
            out[call[1]].append(None)
            continue
        typ = node["regs"][int(read[6][1:])]
        out[call[1]].append((index - 1, captured[2], read[3], read[5], typ))
    return out


def _constructor_witness(old, new):
    a = _constructor_inputs(old, True)
    b = _constructor_inputs(new, False)
    for name, rows in a.items():
        if len(rows) == 1 and rows[0] and b.get(name) == rows and rows[0][-1] == "F64":
            package, _, cls = name.removesuffix(".__constructor__").rpartition(".")
            yield (package + "." if package else "") + cls.lstrip("$"), rows[0][0]


def _fix_constructor(src, match, index):
    args, end = _args(src, match.end())
    if len(args) <= index or not re.fullmatch(r"this(?:\.\w+)+", args[0]):
        return
    if not all(re.fullmatch(r"\w+", arg) for arg in args[1:index]):
        return
    if not args[index].startswith("cast("):
        return
    cast_args, cast_end = _args(args[index], 5)
    if cast_end != len(args[index]) - 1 or len(cast_args) != 2 or cast_args[1] != "Float":
        return
    pad = match[1]
    if re.search(r"\b(?:ctorReceiver|ctorInput)\b", src):
        return
    before = f"{pad}var ctorReceiver = {args[0]};\n{pad}var ctorInput: Float = {args[index]};\n"
    args[0], args[index] = "ctorReceiver", "ctorInput"
    return match.start(), end, before + match[0] + ", ".join(args)


# Reused integer switch scratch slots let the graph share equivalent error
# exits; explicit locals can allocate a different slot for each copy.
_SWITCH_SOURCE = re.compile(
    r"^(?P<pad> +)var (?P<local>\w+): Int = (?P<read>this\.\w+);\n"
    r"(?P=pad)switch \((?P=local)\)(?P<body> \{\n"
    r"[^{}]*?(?P=pad)    default:\n(?P=pad)        (?P<throw>throw [^;\n]+;)\n(?P=pad)\})",
    re.M,
)
_SWITCH = re.compile(r"Switch\. (r\d+)\. \[0, (\d+(?:, \d+)*)\]\. \d+")
_FIELD = re.compile(r"Field\. (r\d+)\. r\d+\. (\d+)")
_SCRATCH = re.compile(r"\br\d+\b")


def _switch_scratch(node):
    out = defaultdict(list)
    ops = node["ops"]
    for i in range(1, len(ops)):
        switch, field = _SWITCH.fullmatch(ops[i]), _FIELD.fullmatch(ops[i - 1])
        if not switch or not field or switch[1] != field[1]:
            continue
        cases = [int(offset) for offset in switch[2].split(", ") if offset != "0"]
        if not cases:
            continue
        body = []
        error_reg = None
        for row in ops[i + 1 : i + 1 + min(cases)]:
            op, _, args = row.partition(". ")
            if op == "Throw":
                if error_reg:
                    out[field[2], tuple(body)].append(error_reg)
                break
            if op.startswith("J") or op in ("Ret", "Switch", "Label"):
                break
            source = _FIELD.fullmatch(row)
            if source and source[2] == field[2]:
                error_reg = source[1]
            body.append(_SCRATCH.sub("r", row))
    return out


def _switch_witness(old, new):
    original = _switch_scratch(old)
    trial = _switch_scratch(new)
    return sum(
        len(regs)
        for key, regs in original.items()
        if len(regs) > 1
        and len(set(regs)) == 1
        and len(trial.get(key, ())) == len(regs)
        and len(set(trial[key])) > 1
    )


def _fix_switches(src, scopes, count):
    groups = defaultdict(list)
    for match in _SWITCH_SOURCE.finditer(src):
        for lo, hi in scopes:
            if lo <= match.start() < match.end() <= hi:
                groups[lo, hi, match["read"], match["throw"]].append(match)
                break
    candidates = [(scope, group) for scope, group in groups.items() if len(group) == count]
    if len(candidates) != 1:
        return
    (lo, hi, _, _), group = candidates[0]
    for match in group:
        # The selector must be consumed only by this switch.
        rest = src[lo : match.start()] + match["body"] + src[match.end() : hi]
        if re.search(r"\b" + match["local"] + r"\b", rest):
            return
    for match in group:
        yield match.start(), match.start("body"), f"{match['pad']}switch ({match['read']})"


# Reevaluate two absolute values in the reference order. Do not move the
# underlying difference expressions (which may contain checked field reads).
_ABS_SOURCE = re.compile(
    r"^(?P<pad> +)var (?P<first>\w+): Int = [^;\n]+ - [^;\n]+;\n"
    r"(?P=pad)var (?P<second>\w+): Int = [^;\n]+ - [^;\n]+;\n"
    r"(?P=pad)if \((?P<b>\((?P=second) < 0 \? -(?P=second) : (?P=second)\)) < "
    r"(?P<a>\((?P=first) < 0 \? -(?P=first) : (?P=first)\))\) \{",
    re.M,
)
_ABS_VALUE = (
    r"Int\. (?P<zero{n}>r\d+)\. 0\nJSGte\. (?P<src{n}>r\d+)\. (?P=zero{n})\. 2\n"
    r"Neg\. (?P<dst{n}>r\d+)\. (?P=src{n})\nJAlways\. 1\nMov\. (?P=dst{n})\. (?P=src{n})\n"
)
_ABS_COMPARE = re.compile(
    r"^Sub\. (?P<first>r\d+)\. r\d+\. r\d+\n(?P<reads>(?:Field\. [^\n]+\n|NullCheck\. r\d+\n)*)"
    r"Sub\. (?P<second>r\d+)\. r\d+\. r\d+\n"
    + _ABS_VALUE.format(n=1)
    + _ABS_VALUE.format(n=2)
    + r"JSGte\. (?P<lhs>r\d+)\. (?P<rhs>r\d+)\. \d+$",
    re.M,
)


def _abs_orders(node):
    for match in _ABS_COMPARE.finditer("\n".join(node["ops"])):
        a, b, c, d = (match[name] for name in ("src1", "src2", "dst1", "dst2"))
        if a == b or c == d or f"Field. {match['first']}. " in match["reads"]:
            continue
        difference = match["first"], match["second"]
        comparison = match["lhs"], match["rhs"]
        if difference == (a, b) and comparison == (d, c):
            yield True
        elif difference == (b, a) and comparison == (c, d):
            yield False


# Both arms of a lookup can use the same structural record and cast
# temporaries. Splitting them prevents sharing the null/record continuation.
_BRANCH_END = re.compile(
    r"ToVirtual\. (?P<result>r\d+)\. r\d+\nJNotNull\. (?P=result)\. 2\n"
    r"Null\. (?P<value>r\d+)\nJAlways\. 3\nNullCheck\. (?P=result)\n"
    r"Field\. (?P<field>r\d+)\. (?P=result)\. \d+\nSafeCast\. (?P=value)\. (?P=field)\n"
    r"Null\. (?P<empty>r\d+)\nCall3\. r\d+\. (?P<callee>[\w.$]+)\. r\d+\. (?P=value)\. (?P=empty)"
)
_ARM = re.compile(
    r"^(?P<pad> +)if \((?P<owner>[\w.]+) == null\) \{\n"
    r"(?P=pad)    (?P<record>\w+) = null;\n(?P=pad)\} else \{\n"
    r'(?P=pad)    (?P=record) = (?P=owner)\.(?P<lookup>[\w.]+)\("(?:\\.|[^"\\])*"\);\n(?P=pad)\}\n'
    r"(?P=pad)if \((?P=record) == null\) \{\n(?P=pad)    (?P<value>\w+) = null;\n"
    r"(?P=pad)\} else \{\n(?P=pad)    (?P=value) = (?P=record)\.(?P<field>\w+);\n(?P=pad)\}\n"
    r"(?P=pad)(?P<result>\w+) = (?P<callee>[\w.]+)\((?P<receiver>\w+), (?P=value), null\);",
    re.M,
)
_CHECKED_RECEIVER = r"NullCheck\. (?P<receiver>r\d+)\nInt\. (?P<intreg>r\d+)\. (?P<int>\d+)\n"
_FLOAT_SELECT = (
    r"Call[12]\. (?P<test>r\d+)\. [\w.$]+\.(?P<name>\w+)\. r\d+(?:\. r\d+)?\n"
    r"JFalse\. (?P=test)\. 2\nFloat\. (?P<floatreg>r\d+)\. (?P<yes>-?[\d.]+)\n"
    r"JAlways\. 1\nFloat\. (?P=floatreg)\. (?P<no>-?[\d.]+)\n"
)
_VIRTUAL_TAIL = r"(?:Null\. r\d+\n)+CallMethod\. r\d+\. (?P<slot>\d+)\. \[(?P<args>\d+(?:, \d+)*)\]"
_SPLIT_FLOAT = re.compile(
    r"^(?P<pad> +)(?P<value>\w+) = \((?P<test>[\w.]+\.(?P<name>\w+)\([^;\n]*\)) \? "
    r"(?P<yes>-?[\d.]+) : (?P<no>-?[\d.]+)\);\n"
    r"(?P=pad)(?P<call>[\w.]+\.\w+\((?P<int>\d+), )(?P=value)\);",
    re.M,
)


def _lookup_calls(node):
    calls = defaultdict(list)
    for match in _BRANCH_END.finditer("\n".join(node["ops"])):
        calls[match["callee"].replace("$", "")].append((match["result"], match["value"]))
    return calls


def _virtual_selects(node, inline):
    setup = _CHECKED_RECEIVER + _FLOAT_SELECT if inline else _FLOAT_SELECT + _CHECKED_RECEIVER
    for match in re.finditer(setup + _VIRTUAL_TAIL, "\n".join(node["ops"])):
        args = ["r" + n for n in match["args"].split(", ")]
        if args[:3] == [match[name] for name in ("receiver", "intreg", "floatreg")]:
            yield tuple(match[name] for name in ("slot", "name", "int", "yes", "no"))


def _branch_witness(old, new):
    a, b = _lookup_calls(old), _lookup_calls(new)
    selections = list(_virtual_selects(old, True))
    if len(selections) != 1 or selections != list(_virtual_selects(new, False)):
        return
    for callee, slots in a.items():
        if len(slots) == 2 and slots[0] == slots[1] and len(b.get(callee, ())) == 2:
            if all(x != y for x, y in zip(*b[callee])):
                yield callee, selections[0][1:]


def _temporary(src, name, scope, uses):
    lo, hi = scope
    pattern = re.compile(r"^ +var " + name + r": ([^=\n]+);\n", re.M)
    matches = list(pattern.finditer(src, lo, hi))
    if len(matches) == 1 and len(re.findall(r"\b" + name + r"\b", src[lo:hi])) == uses + 1:
        return matches[0]
    return None


def _fix_lookup(src, scopes, callee, select):
    pairs = []
    for a in _ARM.finditer(src):
        next_arm = f"\n{a['pad'][:-4]}}} else {{\n"
        if a["callee"] != callee or not src.startswith(next_arm, a.end()):
            continue
        b = _ARM.match(src, a.end() + len(next_arm))
        if b and all(
            a[k] == b[k] for k in ("pad", "owner", "lookup", "field", "callee", "receiver", "result")
        ):
            pairs.append((a, b))
    if len(pairs) != 1:
        return
    a, b = pairs[0]
    scope = next(((lo, hi) for lo, hi in scopes if lo <= a.start() < b.end() <= hi), None)
    if scope is None:
        return
    selectors = [
        m
        for m in _SPLIT_FLOAT.finditer(src, b.end(), scope[1])
        if tuple(m[k] for k in ("name", "int", "yes", "no")) == select
    ]
    if len(selectors) != 1:
        return
    selector = selectors[0]
    pairs = [(a[k], b[k]) for k in ("record", "value")]
    if len({name for pair in pairs for name in pair}) != 4:
        return
    edits = []
    for left, right in pairs:
        a_decl = _temporary(src, left, scope, len(re.findall(r"\b" + left + r"\b", a[0])))
        b_decl = _temporary(src, right, scope, len(re.findall(r"\b" + right + r"\b", b[0])))
        if not a_decl or not b_decl or a_decl[1] != b_decl[1] or max(a_decl.end(), b_decl.end()) > a.start():
            return
        edits.append((b_decl.start(), b_decl.end(), ""))
    decl = _temporary(src, selector["value"], scope, 2)
    if not decl or decl.end() > selector.start():
        return
    names = {right: left for left, right in pairs}
    tokens = re.compile(r'"(?:\\.|[^"\\])*"|(?<!\.)\b(?:' + "|".join(names) + r")\b")
    edits.append((b.start(), b.end(), tokens.sub(lambda m: names.get(m[0], m[0]), b[0])))
    edits.append((decl.start(), decl.end(), ""))
    d = selector.groupdict()
    edits.append((selector.start(), selector.end(), "{pad}{call}{test} ? {yes} : {no});".format(**d)))
    return edits


def recover(src, original, trial):
    """Propose edits for source-shaped inputs supported by paired child code."""
    ctors = Counter()
    branches = Counter()
    switches = reversed_magnitudes = 0
    for old, new in _child_pairs(original, trial):
        if not old["digest"] or not new["digest"] or old["digest"] == new["digest"]:
            continue
        ctors.update(_constructor_witness(old, new))
        branches.update(_branch_witness(old, new))
        switches += _switch_witness(old, new)
        if list(_abs_orders(old)) == [True] and list(_abs_orders(new)) == [False]:
            reversed_magnitudes += 1
    if not (ctors or switches or reversed_magnitudes or branches):
        return src
    scopes = list(_callback_spans(src))

    def inside(match):
        return any(lo <= match.start() and match.end() <= hi for lo, hi in scopes)

    edits = []
    for (cls, index), count in ctors.items():
        names = {cls, cls.rsplit(".", 1)[-1]}
        matches = [m for m in _NEW.finditer(src) if m[2] in names and inside(m)]
        if count == len(matches) == 1:
            edit = _fix_constructor(src, matches[0], index)
            if edit:
                edits.append(edit)
    if switches:
        edits.extend(_fix_switches(src, scopes, switches))
    if reversed_magnitudes:
        matches = [m for m in _ABS_SOURCE.finditer(src) if inside(m)]
        if len(matches) == reversed_magnitudes:
            for m in matches:
                edits.append((m.start("b"), m.end("a"), f"{m['a']} > {m['b']}"))
    for (callee, select), count in branches.items():
        if count == 1:
            branch_edits = _fix_lookup(src, scopes, callee, select)
            if branch_edits:
                edits.extend(branch_edits)
    for start, end, replacement in sorted(edits, reverse=True):
        src = src[:start] + replacement + src[end:]
    return src
