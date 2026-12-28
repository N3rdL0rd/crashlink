"""Recover source lifetimes witnessed by paired HashLink reference lowering."""

import re
from collections.abc import Sequence
from functools import lru_cache
from itertools import chain

from .construction import _args, _calls
from .skills import _QUOTED

_TRIVIA = re.compile(_QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/")
_PRIMITIVE = re.compile(r"(?:true|false|-?\d+(?:\.\d+)?)\Z")


def _sites(src, masked, pat):
    sites = []
    for m in re.finditer(pat, masked):
        args, end = _args(src, m.end())
        if end is not None:
            sites.append((end, m.end(), args if args != [""] else []))
    return sorted(sites)


def _record(edits, start, end, args):
    span = (start, end)
    text = ", ".join(args)
    edits[span] = text if edits.get(span, text) == text else None


def _explicit_suffix(args, p, q):
    # After the receiver and supplied arguments, require an entirely omitted
    # suffix in the rebuild and an unbroken run of literals in the original.
    i = 1 + len(args)
    if i >= len(p) or p[1:i] != q[1:i] or any(value != "null" for value in q[i:]):
        return []
    if any(value is not None and value != arg for value, arg in zip(q[1:i], args)):
        return []
    literals = []
    for value in p[i:]:
        if not _PRIMITIVE.fullmatch(value or ""):
            break
        literals.append(value)
    return literals if all(value == "null" for value in p[i + len(literals) :]) else []


def _reference_literals(src, masked, a, b, edits):
    """Restore explicit constructor arguments reconstructed as implicit defaults."""
    for key, before in a.items():
        _, callee, _ = key
        after = b.get(key)
        owner, _, name = callee.rpartition(".")
        if name != "__constructor__" or callee.startswith("super:") or not after or len(before) != len(after):
            continue
        if not any(
            y == "null" and _PRIMITIVE.fullmatch(x or "") for p, q in zip(before, after) for x, y in zip(p, q)
        ):
            continue
        pat = r"\bnew\s+(?:\w+\.)*" + re.escape(owner.rsplit(".", 1)[-1]) + r"\s*\("
        sites = _sites(src, masked, pat)
        if len(sites) != len(before):
            continue
        for (end, start, args), p, q in zip(sites, before, after):
            if new := _explicit_suffix(args, p, q):
                _record(edits, start, end, [*args, *new])


def _virtual_literals(src, masked, a, b, edits, signatures):
    # A slot number cannot name a virtual callee. Only consider calls on
    # explicitly typed parameters and require an unambiguous literal match.
    keys = [
        key
        for key in a
        if key[0] == "CallMethod" and len(a[key]) == 1 and len(b.get(key, ())) == 1 and a[key] != b[key]
    ]
    if not keys or (header := re.search(r"\bfunction\s+\w+\(", masked)) is None:
        return
    params, _ = _args(masked, header.end(), declaration=True)
    candidates = {}
    for param in params:
        if (decl := re.fullmatch(r"(\w+)\s*:\s*([\w.]+)", param)) is None:
            continue
        receiver, owner = decl.groups()
        calls = re.finditer(r"\b" + re.escape(receiver) + r"\.(\w+)\s*\(", masked)
        for call in calls:
            info = signatures.get(f"{owner}.{call[1]}")
            if not info or info[3]:
                continue
            total, defaults, _, _ = info
            args, end = _args(src, call.end())
            if end is None:
                continue
            args = [] if args == [""] else args
            for key in keys:
                if key[2] != total + 1:
                    continue
                new = _explicit_suffix(args, a[key][0], b[key][0])
                if new and all(defaults.get(i) == value for i, value in enumerate(new, len(args))):
                    candidates.setdefault(key, []).append((call.end(), end, [*args, *new]))
    unique = [c[0] for c in candidates.values() if len(c) == 1]
    if len(unique) == 1:
        _record(edits, *unique[0])


def _arg_slots(args, values, defaults):
    """Find a unique pairing, accounting for optional slots skipped by Haxe."""

    @lru_cache(maxsize=None)
    def align(i, j):
        if i == len(values):
            return [()] if j == len(args) else []
        answers = []
        if j < len(args):
            value, arg = values[i], args[j]
            if arg == value or (value is None and arg != "null"):
                answers.extend((i, *tail) for tail in align(i + 1, j + 1))
        if values[i] == "null" and i in defaults and len(answers) < 2:
            answers.extend(align(i + 1, j))
        return answers[:2]

    matches = align(0, 0)
    return matches[0] if len(matches) == 1 else None


def _primitive_type(typ):
    return typ[5:-1] if typ.startswith("Null<") else typ


def _omit_args(args, slots, omitted, types):
    kept = []
    previous = -1
    pending = set()
    type_nulls = False
    for j, arg in zip(slots, args):
        pending.update(_primitive_type(types[i]) for i in range(previous + 1, j))
        previous = j
        typ = types[j]
        if j in omitted:
            pending.add(_primitive_type(typ))
            continue
        if pending and (
            typ == "Dynamic"
            or _primitive_type(typ) in pending
            or (_primitive_type(typ) == "Int" and "Float" in pending)
        ):
            return None
        if arg == "null" and (pending or type_nulls):
            arg = f"(null : {typ})"
            type_nulls = True
        else:
            type_nulls = False
        kept.append(arg)
        pending.clear()
    return kept


def _omitted_defaults(src, masked, a, b, edits, signatures):
    for key, before in a.items():
        op, callee, count = key
        after = b.get(key)
        info = signatures.get(callee)
        if not info or not after or len(before) != len(after) or callee.endswith(".__constructor__"):
            continue
        total, defaults, types, static = info
        skip = int(not static and op != "CallThis")
        if skip + total != count or not any(
            x == "null" and y == defaults.get(i) and _PRIMITIVE.fullmatch(y or "")
            for p, q in zip(before, after)
            for i, (x, y) in enumerate(zip(p[skip:], q[skip:]))
        ):
            continue
        sites = _sites(src, masked, r"\." + re.escape(callee.rsplit(".", 1)[-1]) + r"\s*\(")
        if len(sites) != len(before):
            continue
        for (end, start, args), p, q in zip(sites, before, after):
            values = q[skip:]
            omitted = {
                i
                for i, (x, y) in enumerate(zip(p[skip:], values))
                if x == "null" and y == defaults.get(i) and _PRIMITIVE.fullmatch(y or "")
            }
            if not omitted or (slots := _arg_slots(args, values, defaults)) is None:
                continue
            if (kept := _omit_args(args, slots, omitted, types)) is not None:
                _record(edits, start, end, kept)


def _apply(src, edits):
    limit = len(src)
    for (start, end), text in sorted(edits.items(), reverse=True):
        if text is not None and end <= limit:
            src = src[:start] + text + src[end:]
            limit = start
    return src


_ALIAS_OPS = re.compile(
    r"^Mov\. (r\d+)\. r0\nGetThis\. r\d+\. \d+\nNullCheck\. r\d+\nField\. [^\n]+\n"
    r"Type\. [^\n]+\nInt\. r\d+\. 0\nCall2\. r\d+\. std\.alloc_array\. [^\n]+\n"
    r"(?:(?!Ret\.)[^\n]+\n){1,40}NullCheck\. \1\nField\. r\d+\. \1\. \d+$",
    re.M,
)
_ALIAS_LOOP = re.compile(
    r"^(?P<p> +)(?P<start>var \w+: [\w.]+ = this(?:\.\w+)+;\n"
    r"(?P=p)var (?P<array>\w+): Array<[\w.]+> = \(\[\] : Array<[\w.]+>\);\n"
    r"(?P=p)for \([^\n]+\) \{\n)"
    r"(?P=p)    (?P<decl>var (?P<name>\w+): [\w.]+ = this;)\n"
    r"(?P=p)    (?P=array)\.push\((?P=name)\.",
    re.M,
)
_LOOP_ARITHMETIC = (
    r"^Incr\. r\d+\nGetThis\. r\d+\. \d+\nFloat\. r\d+\. [^\n]+\nSub\. [^\n]+\n"
    r"Int\. [^\n]+\nAdd\. [^\n]+\nInt\. [^\n]+\nMul\. [^\n]+\nToSFloat\. [^\n]+\n"
    r"Add\. (r\d+)\. \1\. r\d+\n"
)
_LOOP_DIRECT = re.compile(_LOOP_ARITHMETIC + r"GetGlobal\. ", re.M)
_LOOP_STAGED = re.compile(_LOOP_ARITHMETIC + r"Mov\. r\d+\. \1\nGetGlobal\. ", re.M)
_ARRAY_LOOP = re.compile(
    r"^(?P<p> +)var (?P<name>\w+): (?P<type>Array<[\w.]+>) = cast (?P<field>\w+(?:\.\w+)+);\n"
    r"(?P=p)for \((?P<index>\w+) in (?P=name)\) \{",
    re.M,
)
_ARRAY_INLINE = re.compile(
    r"^Int\. r\d+\. 0\nField\. (r\d+)\. r\d+\. \d+\nLabel\nNullCheck\. \1\nField\. r\d+\. \1\. 0$",
    re.M,
)
_ARRAY_STAGED = re.compile(
    r"^Field\. (r\d+)\. r\d+\. \d+\nInt\. r\d+\. 0\nLabel\nNullCheck\. \1\nField\. r\d+\. \1\. 0$",
    re.M,
)
_LOOP_FLOAT = re.compile(
    r"^(?P<p> +)var (?P<name>\w+): Float;\n"
    r"(?P<rest>(?:(?P=p)var \w+: [\w.]+;\n)*"
    r"(?P=p)for \(\w+ in \d+\.\.\.\w+\) \{\n)"
    r"(?P=p)    (?P=name) = (?P<expr>this\.[^;\n]+);\n",
    re.M,
)


def _scoped_loops(src, a, b):
    # Moving the alias outside the iterator preserves the original receiver
    # copy. Localizing a separate per-iteration value avoids writing a float
    # register shared with reference arguments outside its original lifetime.
    if _ALIAS_OPS.search(a) and not _ALIAS_OPS.search(b):
        if (m := _unique(_ALIAS_LOOP, src)) and _uses(src, m["name"]) == 2:
            lifted = m["p"] + m["decl"] + "\n" + m["p"] + m["start"]
            src = src[: m.start()] + lifted + src[m.end("decl") + 1 :]
    if _one_more(_ARRAY_INLINE, a, b) and _one_more(_ARRAY_STAGED, b, a):
        if (m := _unique(_ARRAY_LOOP, src)) and _uses(src, m["name"]) == 2:
            loop = f"{m['p']}for ({m['index']} in (cast {m['field']} : {m['type']})) {{"
            src = src[: m.start()] + loop + src[m.end() :]
    if not (_one_more(_LOOP_DIRECT, a, b) and _one_more(_LOOP_STAGED, b, a)):
        return src
    if (m := _unique(_LOOP_FLOAT, src)) is None:
        return src
    name = re.compile(r"\b" + re.escape(m["name"]) + r"\b")
    close = re.search(r"^" + m["p"] + r"}", src[m.end() :], re.M)
    if close is None or name.search(src[: m.start()]) or name.search(src[m.end() + close.end() :]):
        return src
    if name.search(m["rest"]) or name.search(m["expr"]):
        return src
    decl = f"{m['p']}    var {m['name']}: Float = {m['expr']};\n"
    return src[: m.start()] + m["rest"] + decl + src[m.end() :]


_FLOAT_CHAIN = re.compile(
    r"^(?P<p> +)var (?P<name>\w+): Float;\n(?P=p)(?P=name) = (?P<expr>[^;\n]+);\n"
    r"(?P=p)(?P=name) \*= (?P<factor>\w+\.\w+);",
    re.M,
)
_MUL_INPUT = r"^NullCheck\. (r\d+)\nField\. (r\d+)\. \1\. \d+\n"
_MUL_LOCAL = re.compile(_MUL_INPUT + r"Mul\. (r\d+)\. \3\. \2$", re.M)
_MUL_COPY = re.compile(_MUL_INPUT + r"Mul\. (r\d+)\. (?!\3\.)(r\d+)\. \2$", re.M)
_NESTED_ZERO = re.compile(
    r"^(?P<p> +)while \(\w+ > 0\) \{\n(?P=p)    var (?P<name>\w+): Int = 0;\n"
    r"(?P=p)    while \(",
    re.M,
)
_LOOP_BOUND = r"^Label\nInt\. (r\d+)\. 0\nJSGte\. \1\. r\d+\. \d+\n"
_LOOP_EMPTY_INIT = re.compile(_LOOP_BOUND + r"Int\. r\d+\. 0\nLabel\nJSLt\. ", re.M)
_LOOP_NO_INIT = re.compile(_LOOP_BOUND + r"Label\nJSLt\. ", re.M)

_CMP_STAGE = r"^ToSFloat\. (r\d+)\. r\d+\n"
_CMP_DIRECT = re.compile(_CMP_STAGE + r"JNotGte\. r\d+\. \1\. ", re.M)
_CMP_COPY = re.compile(_CMP_STAGE + r"Mov\. (r\d+)\. \1\nJNotGte\. r\d+\. \2\. ", re.M)
_FIELD_TEST = re.compile(
    r"^(?P<p> +)(?P<name>\w+) = (?P<value>\w+\[\w+\]\.\w+);\n"
    r"(?P=p)if \((?P<left>\w+) >= (?P=name)\) \{",
    re.M,
)
_RANDOM_DIRECT = re.compile(
    r"^Sub\. (r\d+)\. \1\. r\d+\nInt\. (r\d+)\. 1\nAdd\. \1\. \1\. \2\nCall1\. \1\. \$Std\.random\. \1$", re.M
)
_RANDOM_STAGED = re.compile(
    r"^Sub\. (r\d+)\. \1\. (r\d+)\nInt\. (r\d+)\. 1\nAdd\. \2\. \1\. \3\nCall1\. \2\. \$Std\.random\. \2$",
    re.M,
)
_RANDOM_INDEX = re.compile(
    r"^(?P<p> +)(?P<name>\w+) = (?P<array>\w+)\[Std\.random\((?P=array)\.length - 1 \+ 1\)\];", re.M
)


def _unique(pattern, src):
    matches = list(pattern.finditer(src))
    return matches[0] if len(matches) == 1 else None


def _uses(src, name):
    return len(re.findall(r"\b" + re.escape(name) + r"\b", src))


def _one_more(pattern, more, fewer, count=1):
    return len(pattern.findall(more)) == len(pattern.findall(fewer)) + count


def _random_comparison(src, a, b):
    if not (
        _one_more(_CMP_COPY, b, a)
        and _one_more(_CMP_DIRECT, a, b)
        and _one_more(_RANDOM_DIRECT, b, a)
        and _one_more(_RANDOM_STAGED, a, b)
    ):
        return src
    compare, index = _unique(_FIELD_TEST, src), _unique(_RANDOM_INDEX, src)
    if compare is None or index is None or compare.end() >= index.start() or _uses(src, "last"):
        return src
    pad, dest = index["p"], index["name"]
    decls = []
    for name, typ in ((dest, "Int"), (compare["name"], "Float")):
        decl = _unique(re.compile(r"^" + pad + r"var " + re.escape(name) + r": " + typ + r";\n", re.M), src)
        if decl is None or decl.end() >= compare.start():
            return src
        decls.append(decl)
    loop = re.search(
        r"^" + pad + r"for \(" + re.escape(dest) + r" in [^\n]+\) \{\n", src[: compare.start()], re.M
    )
    if loop is None or _uses(src[: loop.start()], dest) != 1 or _uses(src, compare["name"]) != 3:
        return src
    close = re.search(r"^" + pad + r"}", src[compare.end() : index.start()], re.M)
    if close is None or _uses(src[compare.end() + close.end() : index.start()], dest):
        return src
    src = (
        src[: index.start()]
        + (
            f"{pad}var last: Int = {index['array']}.length - 1;\n"
            f"{pad}var {dest}: Int = {index['array']}[Std.random(last + 1)];"
        )
        + src[index.end() :]
    )
    src = (
        src[: compare.start()]
        + f"{compare['p']}if ({compare['left']} >= {compare['value']}) {{"
        + src[compare.end() :]
    )
    for decl in sorted(decls, key=lambda m: m.start(), reverse=True):
        src = src[: decl.start()] + src[decl.end() :]
    return src


_CLAMP_ORIG = re.compile(
    r"^Incr\. r\d+\nFloat\. (r\d+)\. ([^\n]+)\nGetThis\. [^\n]+\nNullCheck\. [^\n]+\n"
    r"Field\. [^\n]+\nNullCheck\. [^\n]+\nField\. (r\d+)\. [^\n]+\nSafeCast\. (r\d+)\. \3\n"
    r"Mul\. \1\. \1\. \4\nNullCheck\. [^\n]+\nFloat\. (r\d+)\. 0\.0\nJNotLt\. \1\. \5\. 2$",
    re.M,
)
_CLAMP_COPY = re.compile(
    r"^Field\. r\d+\. (r\d+\. \d+)\nField\. (r\d+)\. \1\nSafeCast\. (r\d+)\. \2\n"
    r"Float\. (r\d+)\. ([^\n]+)\nMul\. \4\. \4\. \3\nNullCheck\. [^\n]+\n"
    r"Float\. (r\d+)\. \5\nMul\. \6\. \6\. \3\nFloat\. (r\d+)\. 0\.0\nJNotLt\. \6\. \7\. 2$",
    re.M,
)
_SCALE_CLAMP = re.compile(
    r"^(?P<p> +)var (?P<raw>\w+): Null<Float>;\n(?P=p)(?P=raw) = (?P<field>\w+\.\w+);\n"
    r"(?P=p)var (?P<value>\w+): Float;\n(?P=p)(?P=value) = cast\((?P=field), Float\);\n"
    r"(?P=p)var (?P<scaled>\w+): Float;\n(?P=p)(?P=scaled) = (?P<factor>\d+\.\d+) \* (?P=value);\n"
    r"(?P=p)(?P<out>\w+\.\w+) = \((?P=factor) \* (?P=value) < 0\.0 \? 0\.0 : (?P=scaled)\);",
    re.M,
)


def _scale_clamp(src, a, b):
    orig, built = _unique(_CLAMP_ORIG, a), _unique(_CLAMP_COPY, b)
    if orig is None or built is None or orig[2] != built[5]:
        return src
    m = _unique(_SCALE_CLAMP, src)
    if m is None or m["factor"] != orig[2] or _uses(src, "rtReferenceScale"):
        return src
    pad = m["p"]
    loop = re.search(r"^" + pad[:-4] + r"for \(\w+ in \w+\) \{\n(?:[^\n]+\n){0,4}\Z", src[: m.start()], re.M)
    if loop is None:
        return src
    head = src.index("\n", loop.start()) + 1
    normalized = (
        m[0]
        .replace(f"cast({m['field']}, Float)", f"cast({m['raw']}, Float)")
        .replace(f"{m['factor']} * {m['value']} < 0.0", f"{m['scaled']} < 0.0")
        .replace(f"{m['factor']} * {m['value']};", f"rtReferenceScale * {m['value']};")
    )
    scale = f"{pad}var rtReferenceScale: Float = {m['factor']};\n"
    return src[:head] + scale + src[head : m.start()] + normalized + src[m.end() :]


def _shorten_lifetimes(src, a, b):
    # The compound store keeps its left input live while the compiler
    # allocates the result. Initializing from the whole expression avoids it.
    if _one_more(_MUL_LOCAL, a, b) and _one_more(_MUL_COPY, b, a):
        if m := _unique(_FLOAT_CHAIN, src):
            if not _uses(m["expr"] + " " + m["factor"], m["name"]):
                full = f"{m['p']}var {m['name']}: Float = ({m['expr']}) * {m['factor']};"
                src = src[: m.start()] + full + src[m.end() :]
    if _one_more(_LOOP_NO_INIT, a, b) and _one_more(_LOOP_EMPTY_INIT, b, a):
        if (m := _unique(_NESTED_ZERO, src)) and _uses(src, m["name"]) == 1:
            line_start = src.index("\n", m.start()) + 1
            src = src[:line_start] + src[src.index("\n", line_start) + 1 :]
    return _scale_clamp(_random_comparison(src, a, b), a, b)


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str = "", signatures=None) -> str:
    """Propose source repairs; callers must recompile to verify each proposal."""
    if (
        not orig
        or not rebuilt
        or orig == rebuilt
        or not any(op.startswith("Ref. ") for op in chain(orig, rebuilt))
    ):
        return src
    a, b = _calls(orig), _calls(rebuilt)
    masked = _TRIVIA.sub(lambda m: " " * len(m[0]), src)
    edits = {}
    _reference_literals(src, masked, a, b, edits)
    if signatures:
        _omitted_defaults(src, masked, a, b, edits, signatures)
        _virtual_literals(src, masked, a, b, edits, signatures)
    a, b = "\n".join(orig), "\n".join(rebuilt)
    return _shorten_lifetimes(_scoped_loops(_apply(src, edits), a, b), a, b)
