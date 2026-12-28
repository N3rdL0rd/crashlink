"""Recover operand lifetimes lost while rendering HashLink loops and joins."""

import re
from collections.abc import Sequence

from .locations import _BRACE, _method_end

_ID = r"[A-Za-z_]\w*"
_R = r"r\d+"
_REG = re.compile(r"\br\d+\b")
_RANDOM = re.compile(r"(?<![\w.])Math\.random\(\)")
_RANDOM_OP = re.compile(rf"Call0\. ({_R})\. \$Math\.random")
_LOAD_THIS = re.compile(rf"GetThis\. ({_R})\. (\d+)")
_BINOP = {"Add", "Sub", "Mul", "SDiv"}
_EXPR_OP = _BINOP | {"Float", "Int", "ToSFloat", "ToUFloat"}
_BACKEDGE = re.compile(r"JAlways\. (-\d+)")
_LOOP = re.compile(r"^(?P<i> +)(?:for|while) \([^\n{}]+\) \{\n", re.M)
_ASSIGN = re.compile(rf"^(?P<i> +)(?P<name>{_ID}) (?P<op>[+*-]?=) (?P<rhs>[^\n;{{}}]+);$", re.M)
_RANDOM_FIELD = re.compile(
    rf"^(?P<i> +)var {_ID}: Float = Math\.random\(\) \* (?P<field>this\.{_ID});$", re.M
)
_WIN_GET = r"hxd\.Window\.getInstance\(\)\.get_(?P<axis>width|height)\(\)"
_WIDTH = re.compile(
    rf"^(?P<i> +)var (?P<name>{_ID}): Int = (?P<field>{_ID}(?:\.{_ID})+);\n"
    r"(?P=i)if \((?P=name) > 0\) \{\n"
    r"(?P=i)    (?P=name) = (?P=field);\n"
    rf"(?P=i)\}} else \{{\n(?P=i)    (?P=name) = (?P<get>{_WIN_GET});\n(?P=i)\}}$",
    re.M,
)
_WINDOW_JOIN = re.compile(
    rf"^GetGlobal\. (?P<g>{_R})\. (?P<global>global\[[\w.$]+\])\n"
    rf"Field\. (?P<test>{_R})\. (?P=g)\. (?P<field>\d+)\n"
    rf"Int\. (?P<zero>{_R})\. 0\nJSGte\. (?P=zero)\. (?P=test)\. 3\n"
    rf"GetGlobal\. (?P<g2>{_R})\. (?P=global)\nField\. (?P<value>{_R})\. (?P=g2)\. (?P=field)\n"
    rf"JAlways\. 3\nCall0\. (?P<win>{_R})\. hxd\.\$Window\.getInstance\nNullCheck\. (?P=win)\n"
    r"Call1\. (?P=value)\. hxd\.Window\.get_(?P<axis>width|height)\. (?P=win)$",
    re.M,
)
_LENGTH = re.compile(
    rf"^(?P<i> +)var (?P<zero>{_ID}): Int = 0;\n"
    rf"(?P=i)if \({_ID} == null \|\| (?P=zero) < 0 \|\| ![^;\n]+? \|\| "
    rf"(?P<bound>!\((?P=zero) < (?P<size>\([^;\n]+? : {_ID}\)(?:\.{_ID})*\.length)\))\) \{{\n"
    rf"(?P=i)    throw [^\n]+;\n(?P=i)\}}$",
    re.M,
)
_LENGTH_CHECK = re.compile(
    rf"^Int\. (?P<zero>{_R})\. 0\nJNull\. (?P<key>{_R})\. \d+\n"
    rf"Int\. (?P<const>{_R})\. 0\nJSLt\. (?P=zero)\. (?P=const)\. \d+\n"
    rf"(?:[^\n]+\n){{1,5}}Call2\. (?P<has>{_R})\. haxe\.ds\.StringMap\.exists\. {_R}\. (?P=key)\n"
    r"JFalse\. (?P=has)\. \d+\n"
    rf"(?:[^\n]+\n){{1,4}}Call2\. (?P<item>{_R})\. haxe\.ds\.StringMap\.get\. {_R}\. (?P=key)\n"
    rf"UnsafeCast\. (?P<typed>{_R})\. (?P=item)\nNullCheck\. (?P=typed)\n"
    rf"Field\. (?P<array>{_R})\. (?P=typed)\. (?P<field>\d+)\nNullCheck\. (?P=array)\n"
    rf"Field\. (?P<length>{_R})\. (?P=array)\. 0\nJSLt\. (?P=zero)\. (?P=length)\. \d+$",
    re.M,
)
_MAP = r"(?:IntMap|StringMap|EnumValueMap)"
_MAP_JOIN = re.compile(
    rf"^(?P<i> +)if \((?P<count>{_ID}) == 0\) \{{\n(?P=i)    (?P<name>{_ID}) = null;\n"
    rf"(?P=i)\}} else \{{\n(?P=i)    (?P=name) = (?P<alloc>new haxe\.ds\.(?P<kind>{_MAP})<[^;\n]+>\(\));\n"
    rf"(?P<body>(?P=i)    while \(--{_ID} > 0\) \{{\n[\s\S]*?\n(?P=i)    \}})\n"
    rf"(?P=i)\}}\n(?P=i)(?P<field>this\.{_ID}) = (?P=name);$",
    re.M,
)
_MAP_ALLOC = re.compile(rf"Call1\. {_R}\. haxe\.ds\.\$(?P<kind>{_MAP})\.__constructor__\. (?P<reg>{_R})")
_SCALE_ARG = re.compile(rf" +\((?P<value>{_ID}) [\d<>& |]+?\) \* (?P<factor>-?\d+\.\d+),?")
_CTOR_LINE = re.compile(
    rf"^(?P<i> +)this\.{_ID}\[{_ID}\] = new (?P<type>{_ID}(?:\.{_ID})+)\(\n"
    r"(?P<args>(?: +[^\n;]+\n){4})(?P=i)\);$",
    re.M,
)
_CTOR_OP = re.compile(
    rf"CallN\. {_R}\. (?P<owner>[\w.$]+)\.__constructor__\. \[(?P<args>\d+(?:, \d+){{4}})\]"
)
_GUARD = re.compile(
    rf"^(?P<i> +)if \((?P<tests>!\({_ID}\.{_ID}[^\n()]+\)(?: && !\({_ID}\.{_ID}[^\n()]+\))+)\) \{{\n"
    rf"(?P<body>(?P=i)    {_ID}\.push\({_ID}\);)\n(?P=i)\}}$",
    re.M,
)
_COUNT = re.compile(
    rf"^(?P<i> +)if \((?P<valid>{_ID})\) \{{\n"
    r"(?P<body>(?:[^\n]*\n)+?)"
    rf"(?P=i)\}}\n(?P<decr>(?P=i)(?P<count>{_ID})--;\n)"
    rf"(?P=i)if \((?P=count) <= 0\) \{{\n(?P=i)    break;\n(?P=i)\}}$",
    re.M,
)
_RANGE_ALIAS = re.compile(
    rf"^(?P<i> +)var (?P<bound>{_ID}): Int;\n(?P=i)(?P=bound) = (?P<value>(?P<receiver>{_ID})\.{_ID});\n"
    rf"(?P=i)for \((?P<idx>{_ID}) in 0\.\.\.(?P=bound)\) \{{\n",
    re.M,
)
_NOISE = re.compile(
    rf"^(?P<i> +)var (?P<seed>{_ID}): Int;\n(?P=i)(?P=seed) = (?P<seed_expr>{_ID}(?:\.{_ID})+);\n"
    rf"(?P=i)var (?P<x>{_ID}): Float;\n(?P=i)(?P=x) = (?P<idx_x>{_ID}) \* (?P<scale>{_ID});\n"
    rf"(?P=i)var (?P<y>{_ID}): Float;\n(?P=i)(?P=y) = (?P<idx_y>{_ID});\n"
    rf"(?P=i)(?P=y) \*= (?P=scale);\n"
    rf"(?P=i)var (?P<noise>{_ID}): Float;\n"
    rf"(?P=i)(?P=noise) = (?P<recv>{_ID})\.perlin\((?P=seed), (?P=x), (?P=y), (?P<depth>\d+)\);\n"
    rf"(?P=i)var (?P<out>{_ID}): Float;\n"
    rf"(?P=i)(?P=out) = \((?P=noise) \+ (?P<offset>\d+\.\d+)\) \* (?P<factor>\d+\.\d+);\n"
    rf"(?P=i)if \((?P=out) < ",
    re.M,
)
_PERLIN_CALL = re.compile(rf"CallN\. {_R}\. hxd\.Perlin\.perlin\. \[(\d+)(?:, \d+){{6}}\]")
_BOUND_FIELD = rf"NullCheck\. (?P<recv>{_R})\nField\. (?P<bound>{_R})\. (?P=recv)\. (?P<field>\d+)\n"
_BOUND_INLINE = re.compile(
    rf"^Int\. (?P<ctr>{_R})\. 0\n" + _BOUND_FIELD + r"Label\nJSGte\. (?P=ctr)\. (?P=bound)\. \d+$",
    re.M,
)
_BOUND_ALIAS = re.compile(
    "^" + _BOUND_FIELD + rf"Int\. (?P<ctr>{_R})\. 0\nMov\. (?P<copy>{_R})\. (?P=bound)\n"
    r"Label\nJSGte\. (?P=ctr)\. (?P=copy)\. \d+$",
    re.M,
)


def _mask(src):
    # Preserve offsets and line boundaries while ignoring literals and comments.
    return _BRACE.sub(lambda m: m[0] if m[0] in "{}" else re.sub(r"[^\n]", " ", m[0]), src)


def _apply(src, edits):
    ordered = sorted(edits, reverse=True)
    if any(right[0] < left[1] for right, left in zip(ordered, ordered[1:])):
        return src
    for start, end, text in ordered:
        src = src[:start] + text + src[end:]
    return src


def _one(sites):
    first = next(sites, None)
    return first if next(sites, None) is None else None


def _ref_regs(ops):
    return {op.rsplit(". ", 1)[1] for op in ops if op.startswith("Ref. ")}


def _window_join(masked, orig, rebuilt, edits):
    a, b = (list(_WINDOW_JOIN.finditer(ops)) for ops in (orig, rebuilt))
    if len(a) != len(b):
        return
    if any(x[key] != y[key] for x, y in zip(a, b) for key in ("global", "field", "axis")):
        return
    changed = _one(x for x, y in zip(a, b) if x["test"] == x["value"] and y["test"] != y["value"])
    m = _one(_WIDTH.finditer(masked))
    if not changed or not m or m["axis"] != changed["axis"]:
        return
    i, name, field = m["i"], m["name"], m["field"]
    expr = f"{field} > 0 ? {field} : {m['get']}"
    edits.append((m.start(), m.end(), f"{i}var {name}: Int;\n{i}{name} = {expr};"))


def _length_bounds(src, masked, orig, rebuilt, refs, edits):
    a, b = (list(_LENGTH_CHECK.finditer(ops)) for ops in (orig, rebuilt))
    if not a or len(a) != len(b) or any(x["field"] != y["field"] for x, y in zip(a, b)):
        return
    if not any(x["length"] in refs[0] and y["length"] not in refs[1] for x, y in zip(a, b)):
        return
    sites = list(_LENGTH.finditer(masked))
    if len(sites) != len(a):
        return
    for m in sites:
        size = src[slice(*m.span("size"))]
        edits.append((*m.span("bound"), f"{size} <= {m['zero']}"))


def _random_field(src, masked, a, b, ai, bi, m, edits):
    if ai == 0 or ai + 1 >= len(a) or bi + 2 >= len(b):
        return
    load_a, load_b = _LOAD_THIS.fullmatch(a[ai - 1]), _LOAD_THIS.fullmatch(b[bi + 1])
    if not load_a or not load_b or load_a[2] != load_b[2]:
        return
    for ops, at, mul, load in ((a, ai, ai + 1, load_a), (b, bi, bi + 2, load_b)):
        rand = ops[at].split(". ", 2)[1]
        result = ops[mul].split(". ")
        if len(result) != 4 or rand == load[1] or result[0] != "Mul" or result[2:] != [rand, load[1]]:
            return
    name = "rtRandomInput"
    if re.search(rf"\b{name}\b", masked):
        return
    i = m["i"]
    head = src[m.start() : m.start("field")]
    edits.append((*m.span(), f"{i}var {name}: Float = {m['field']};\n{head}{name};"))


def _fingerprint(ops):
    regs = {}
    return tuple(_REG.sub(lambda m: str(regs.setdefault(m[0], len(regs))), op) for op in ops), regs


def _loop_indices(ops):
    return [(i + 1 + int(m[1]), i) for i, op in enumerate(ops) if (m := _BACKEDGE.fullmatch(op))]


def _expression_op(op):
    return op.partition(". ")[0] in _EXPR_OP or op.startswith("Call1. ") and ". $Std.random. " in op


def _unwritten_input(a, b, ai, bi):
    """Find the rebuilt expression's extra write to one of its inputs."""
    end = bi + 1
    while end < min(len(b), bi + 17) and _expression_op(b[end]):
        end += 1
    if not bi + 1 < end < len(b) - 1:
        return False
    copy = b[end].split(". ")
    last = b[end - 1].split(". ")
    if copy[0] != "Mov" or last[0] not in _BINOP or copy[2] != last[1] or copy[1] == copy[2]:
        return False
    random_values = {b[bi].split(". ", 2)[1]}
    for row in b[bi + 1 : end]:
        _, dst, *args = row.split(". ")
        if any(arg in random_values for arg in args):
            random_values.add(dst)
        else:
            random_values.discard(dst)
    if last[1] not in random_values:
        return False
    ae = ai + end - bi
    if ae >= len(a) or a[ae].partition(". ")[0] != b[end + 1].partition(". ")[0] or a[ae].startswith("Mov. "):
        return False
    before, after = a[ai:ae], b[bi:end]
    af, _ = _fingerprint(before)
    bf, br = _fingerprint(after)
    if af != bf:
        return False
    # The input may be read to the left of Math.random() in the same expression.
    for back in range(1, 9):
        if ai < back or bi < back or not (_expression_op(a[ai - back]) and _expression_op(b[bi - back])):
            break
        af, _ = _fingerprint(a[ai - back : ae])
        bf, br1 = _fingerprint(b[bi - back : end])
        if af != bf:
            break
        br = br1
        after = b[bi - back : end]
    reg = copy[1]
    if reg not in br or not any(reg in op.split(". ")[2:] for op in after if _expression_op(op)):
        return False
    return not any(op.split(". ")[1] == reg for op in after)


def _enclosing_loop(masked, position, indent):
    loop = None
    for candidate in _LOOP.finditer(masked, 0, position):
        if candidate["i"] + "    " == indent:
            loop = candidate
    return loop


def _loop_input(src, masked, m, edits):
    name = m["name"]
    token = re.compile(rf"(?<![\w.]){re.escape(name)}\b")
    # Only rewrite a direct statement in a loop, with no earlier loop use of
    # that input or any shadowing, callback capture, or other write in its body.
    loop = _enclosing_loop(masked, m.start(), m["i"])
    if not loop or token.search(masked, loop.start(), m.start()):
        return
    end = _method_end(masked, loop.end(), len(masked))
    if end is None or end <= m.end():
        return
    tail = masked[m.end() : end]
    uses = list(token.finditer(tail))
    if not uses or re.search(r"\bfunction\b|->", tail):
        return
    for hit in uses:
        if re.match(r"\s*(?:[+*/%-]?=(?!=)|\+\+|--|:)", tail[hit.end() :]) or re.search(
            r"(?:\bvar +|\+\+|--)$", tail[: hit.start()]
        ):
            return
    if not re.search(rf"\b{re.escape(name)}: Float\b", masked[: loop.start()]):
        return
    local = "rtLoopInput"
    if re.search(rf"\b{local}\b", masked):
        return
    rhs = src[slice(*m.span("rhs"))]
    if m["op"] != "=":
        rhs = f"{name} {m['op'][0]} ({rhs})"
    elif not token.search(m["rhs"]):
        return
    edits.append((m.start(), m.end(), f"{m['i']}var {local}: Float = {rhs};"))
    edits.extend((m.end() + u.start(), m.end() + u.end(), local) for u in uses)


def _random_edits(src, masked, orig, rebuilt, edits):
    sites = list(_RANDOM.finditer(masked))
    a, b = ([i for i, op in enumerate(ops) if _RANDOM_OP.fullmatch(op)] for ops in (orig, rebuilt))
    if not sites or len(sites) != len(a) or len(a) != len(b):
        return
    pairs = {m.start(): (ai, bi) for m, ai, bi in zip(sites, a, b)}
    if m := _one(_RANDOM_FIELD.finditer(masked)):
        ai, bi = pairs[masked.index("Math.random()", m.start(), m.end())]
        _random_field(src, masked, orig, rebuilt, ai, bi, m, edits)
    loops_a, loops_b = (_loop_indices(ops) for ops in (orig, rebuilt))
    candidates = []
    for m in _ASSIGN.finditer(masked):
        rand = _one(_RANDOM.finditer(masked, *m.span("rhs")))
        if not rand:
            continue
        ai, bi = pairs[rand.start()]
        if any(lo <= ai < hi for lo, hi in loops_a) and any(lo <= bi < hi for lo, hi in loops_b):
            if _unwritten_input(orig, rebuilt, ai, bi):
                candidates.append(m)
    if len(candidates) == 1:
        _loop_input(src, masked, candidates[0], edits)


def _map_joins(ops):
    for i, op in enumerate(ops):
        if not op.startswith("JNotEq. ") or i < 1 or i + 5 >= len(ops):
            continue
        compare = op.split(". ")
        if ops[i - 1] != f"Int. {compare[2]}. 0" or compare[3] not in ("2", "3"):
            continue
        n = ops[i + 1].split(". ")
        if n[0] != "Null":
            continue
        j = i + int(compare[3])
        jump = ops[j].split(". ")
        if jump[0] != "JAlways":
            continue
        end = j + 1 + int(jump[1])
        if not j + 2 < end < len(ops):
            continue
        store = ops[end].split(". ")
        alloc = _MAP_ALLOC.fullmatch(ops[j + 2])
        if store[0] != "SetThis" or not alloc or ops[j + 1] != f"New. {alloc['reg']}":
            continue
        direct = store[2] == n[1]
        if not (
            direct and compare[3] == "2" or compare[3] == "3" and ops[i + 2] == f"Mov. {store[2]}. {n[1]}"
        ):
            continue
        yield (alloc["kind"], store[1]), direct


def _map_edits(src, masked, orig, rebuilt, edits):
    sites = list(_MAP_JOIN.finditer(masked))
    if not sites:
        return
    a, b = (list(_map_joins(ops)) for ops in (orig, rebuilt))
    if not len(sites) == len(a) == len(b):
        return
    if any(k != j or m["kind"] != k[0] for m, (k, _), (j, _) in zip(sites, a, b)):
        return
    for m, (_, direct), (_, copied) in zip(sites, a, b):
        if not direct or copied:
            continue
        name = m["name"]
        token = re.compile(rf"\b{re.escape(name)}\b")
        decl = _one(
            re.finditer(rf"^ +var {re.escape(name)}: (?P<type>[^;\n]+);\n", masked[: m.start()], re.M)
        )
        if (
            not decl
            or sum(1 for _ in token.finditer(masked)) != sum(1 for _ in token.finditer(masked, *m.span())) + 1
        ):
            continue
        i, count, field = m["i"], m["count"], m["field"]
        body = src[slice(*m.span("body"))]
        text = f"{i}{field} = if ({count} == 0) null else {{\n{i}    var {name}: {decl['type']} = {m['alloc']};\n"
        edits.extend([(*decl.span(), ""), (*m.span(), f"{text}{body}\n{i}    {name};\n{i}}};")])


def _ctor_scales(ops, inline):
    for i, op in enumerate(ops):
        if not (call := _CTOR_OP.fullmatch(op)):
            continue
        receiver, *refs = [f"r{n}" for n in call["args"].split(", ")]
        start = i - 1
        while start >= 0 and ops[start] != f"New. {receiver}":
            if not _expression_op(ops[start]) and not ops[start].startswith(
                ("Ref. ", "SShr. ", "UShr. ", "And. ")
            ):
                break
            start -= 1
        if start < (2 if inline else 3) or ops[start] != f"New. {receiver}":
            continue
        factors = []
        for j in range(start + 3, i):
            parts = ops[j].split(". ")
            if parts[0] != "Ref" or parts[1] not in refs:
                continue
            mul = ops[j - 1].split(". ")
            if mul[:3] != ["Mul", parts[2], parts[2]]:
                break
            factors.append((parts[1], mul[3], j - 2))
        if [ref for ref, _, _ in factors] != refs:
            continue
        if inline:
            literals = []
            for _, factor, j in factors:
                op = ops[j].split(". ")
                if op[:2] != ["Float", factor]:
                    break
                literals.append(op[2])
            if len(literals) == 4 and len(set(literals)) == 1:
                yield call["owner"], literals[0]
        else:
            op = ops[start - 3].split(". ")
            if op[0] != "Float" or not all(factor == op[1] for _, factor, _ in factors):
                continue
            load = _LOAD_THIS.fullmatch(ops[start - 2])
            if load and ops[start - 1] == f"NullCheck. {load[1]}":
                if not any(row.split(". ")[1] == op[1] for row in ops[start:i]):
                    yield call["owner"], op[2]


def _scale_edits(masked, orig, rebuilt, edits):
    sources = []
    for m in _CTOR_LINE.finditer(masked):
        start, end = m.span("args")
        args = [arg for line in masked[start:end].splitlines() if (arg := _SCALE_ARG.fullmatch(line))]
        if len(args) != 4:
            continue
        first = args[0]
        if any(a["value"] != first["value"] or a["factor"] != first["factor"] for a in args):
            continue
        owner, _, cls = m["type"].rpartition(".")
        sources.append((m, args, (f"{owner}.${cls}", first["factor"])))
    a, b = list(_ctor_scales(orig, False)), list(_ctor_scales(rebuilt, True))
    if not a or a != b or a != [key for _, _, key in sources]:
        return
    for m, args, (_, factor) in sources:
        name = f"rtCtorScale{m.start()}"
        if re.search(rf"\b{name}\b", masked):
            return
        edits.append((m.start(), m.start(), f"{m['i']}var {name}: Float = {factor};\n"))
        at = m.start("args")
        for arg in args:
            begin, end = arg.span("factor")
            edits.append((at + begin, at + end, name))
            at += len(arg[0]) + 1


def _guarded_decrements(ops):
    for i, op in enumerate(ops):
        if not op.startswith("JFalse. "):
            continue
        dest = i + 1 + int(op.rsplit(". ", 1)[1])
        if not i + 2 < dest < len(ops):
            continue
        after = ops[dest].startswith("Decr. ")
        j = dest if after else dest - 1
        if j + 2 >= len(ops) or not ops[j].startswith("Decr. ") or not ops[j + 1].startswith("Int. "):
            continue
        count = ops[j].split(". ")[1]
        zero = ops[j + 1].split(". ")[1]
        if ops[j + 1] == f"Int. {zero}. 0" and ops[j + 2] == f"JSLt. {zero}. {count}. 1":
            yield after


def _early_continue(ops):
    return any(
        op.startswith("JNotGte. ") and op.endswith(". 1") and ops[i + 1].startswith("JAlways. -")
        for i, op in enumerate(ops[:-1])
    )


def _count_edits(masked, orig, rebuilt, edits):
    if list(_guarded_decrements(orig)) != [False] or list(_guarded_decrements(rebuilt)) != [True]:
        return
    if not _early_continue(orig) or _early_continue(rebuilt):
        return
    m, guard = _one(_COUNT.finditer(masked)), _one(_GUARD.finditer(masked))
    if not m or not guard or guard.end() > m.start():
        return
    guard_loop = _enclosing_loop(masked, guard.start(), guard["i"])
    guard_end = _method_end(masked, guard_loop.end(), len(masked)) if guard_loop else None
    if guard_end is None or guard_end < guard.end() or masked[guard.end() : guard_end].strip():
        return
    i, name = m["i"], m["valid"]
    init = _one(re.finditer(rf"^{i}{re.escape(name)} = true;$", masked[: m.start()], re.M))
    decl = _one(re.finditer(rf"^ +var {re.escape(name)}: Bool;\n", masked, re.M))
    if not init or not decl:
        return
    loop = _enclosing_loop(masked, init.start(), i)
    token = re.compile(rf"(?<![\w.]){re.escape(name)}\b")
    if not loop or decl.end() > loop.start() or token.search(masked, decl.end(), init.start()):
        return
    end = _method_end(masked, loop.end(), len(masked))
    if end is None or m.end() >= end or token.search(masked, end):
        return
    before = m.end("body")
    tests = " || ".join(term[2:-1] for term in guard["tests"].split(" && "))
    pad = guard["i"]
    push = guard["body"].lstrip()
    edits.extend(
        [
            (*guard.span(), f"{pad}if ({tests}) {{\n{pad}    continue;\n{pad}}}\n{pad}{push}"),
            (*decl.span(), ""),
            (*init.span(), f"{i}var {name}: Bool = true;"),
            (before, before, f"{i}    {m['count']}--;\n"),
            (*m.span("decr"), ""),
        ]
    )


def _noise_window(ops):
    at = _one((i, m[1]) for i, op in enumerate(ops) if (m := _PERLIN_CALL.fullmatch(op)))
    if not at:
        return None
    end, reg = at
    check = f"NullCheck. r{reg}"
    start = next((i for i in range(end - 1, max(-1, end - 16), -1) if ops[i] == check), None)
    if start is None:
        return None
    return start, sum(op.startswith("Mul. ") for op in ops[start:end])


def _noise_edits(masked, orig, rebuilt, edits):
    a, b = _noise_window(orig), _noise_window(rebuilt)
    if not a or not b or (a[1], b[1]) != (2, 0):
        return
    a_bounds = [m["field"] for m in _BOUND_INLINE.finditer("\n".join(orig[: a[0]]))]
    b_bounds = [m["field"] for m in _BOUND_ALIAS.finditer("\n".join(rebuilt[: b[0]]))]
    if len(a_bounds) != 2 or a_bounds != b_bounds:
        return
    m = _one(_NOISE.finditer(masked))
    if not m:
        return
    ranges = list(_RANGE_ALIAS.finditer(masked, 0, m.start()))
    if (
        len(ranges) != 2
        or ranges[0]["receiver"] != ranges[1]["receiver"]
        or ranges[0].end() != ranges[1].start()
        or ranges[1].end() != m.start()
        or [r["idx"] for r in ranges] != [m["idx_x"], m["idx_y"]]
    ):
        return
    names = [m[key] for key in ("seed", "x", "y", "noise", "out")] + [r["bound"] for r in ranges]
    if len(names) != len(set(names)) or set(names) & {m["recv"], m["scale"], m["idx_x"], m["idx_y"]}:
        return
    for name in names:
        token = re.compile(rf"(?<![\w.]){re.escape(name)}\b")
        if token.search(masked, 0, ranges[0].start()) or token.search(masked, m.end()):
            return
    for r in ranges:
        text = f"{r['i']}for ({r['idx']} in 0...{r['value']}) {{\n"
        edits.append((*r.span(), text))
    i, noise, scale = m["i"], m["noise"], m["scale"]
    args = f"{m['seed_expr']}, {m['idx_x']} * {scale}, {m['idx_y']} * {scale}, {m['depth']}"
    text = f"{i}var {noise}: Float = ({m['recv']}.perlin({args}) + {m['offset']}) * {m['factor']};"
    edits.append((*m.span(), f"{text}\n{i}if ({noise} < "))


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str = "") -> str:
    """Propose paired lifetime repairs for recompile-and-compare verification."""
    if not orig or not rebuilt or orig == rebuilt:
        return src
    random = "Math.random()" in src
    window = "hxd.Window.getInstance()" in src
    bounds = ".length))" in src
    maps = "while (--" in src
    vectors = " * " in src and "] = new " in src
    decrement = "--;\n" in src and " && !(" in src
    noise = ".perlin(" in src
    if not (random or window or bounds or maps or vectors or decrement or noise):
        return src
    masked = _mask(src)
    edits = []
    if random:
        _random_edits(src, masked, orig, rebuilt, edits)
    if window or bounds:
        a, b = "\n".join(orig), "\n".join(rebuilt)
        if window:
            _window_join(masked, a, b, edits)
        if bounds:
            _length_bounds(src, masked, a, b, (_ref_regs(orig), _ref_regs(rebuilt)), edits)
    if maps:
        _map_edits(src, masked, orig, rebuilt, edits)
    if vectors:
        _scale_edits(masked, orig, rebuilt, edits)
    if decrement:
        _count_edits(masked, orig, rebuilt, edits)
    if noise:
        _noise_edits(masked, orig, rebuilt, edits)
    return _apply(src, edits)
