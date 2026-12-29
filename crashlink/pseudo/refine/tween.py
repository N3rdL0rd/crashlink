"""Recognize generated getter/setter temporaries before adapter lowering."""

import re

from ..paired.construction import _args
from ..paired.skills import _QUOTED

_PAIR = re.compile(
    r"^( +)(?:var )?(\w+)(?:: \(Void -> Dynamic\))? = \(\) -> ([^{};\n]+);\n"
    r"\1(?:(?P<inline>var )|if \(\2 == null\) \{\n\1    )(?P<read>\w+)"
    r"(?(inline): \(Void -> Float\) = \(\2 == null \? null : \(\) -> cast\(\2\(\), Float\)\);"
    r"| = null;\n\1} else \{\n\1    (?P=read) = \(\) -> cast\(\2\(\), Float\);\n\1})\n"
    r"\1(?:var )?(?P<setter>\w+)(?:: \(\(Dynamic\) -> Void\))? = (?:\((\w+)\) -> ([^{};\n]+)|"
    r"(function\(\w+: Dynamic\) \{\n(?:[^{}\n]*\n){1,12} *}));\n"
    r"\1(?P<write>\w+) = (?P=setter);\n\1((?:(?:var )?[\w.]+(?:: [\w.]+)? = |return )?)"
    r"([\w.]+)\((\w+, )?(?P=read), (?P=write), (.*)\);$",
    re.MULTILINE,
)


_CALL = re.compile(
    r"\b(?:(?P<owner>[\w.]+)\.(?P<name>create_|terminate_)|Tweenie\.(?P<inline>inlineL357|inlineL288))\("
)
_ADAPTER = re.compile(r"\(*(\w+)\)* == null \? null : \(\) -> cast\(\(*(\w+)\)*\(\), Float\)")
_LAMBDA = re.compile(r"\((?P<arg>\w*)(?:: \w+)?\) -> (?P<body>[^{].*)", re.S)
_FUNCTION = re.compile(r"function\((?P<arg>\w*)(?:: \w+)?\)(?:: \w+)? (?P<body>\{.*\})", re.S)


def _blank(src):
    return _QUOTED.sub(lambda m: " " * len(m[0]), src)


def _strip(expr):
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        depth = 0
        for i, c in enumerate(expr):
            depth += (c in "([{") - (c in ")]}")
            if not depth:
                break
        if i != len(expr) - 1:
            break
        expr = expr[1:-1].strip()
    return expr


def _statement_end(masked, at):
    """Offset after the semicolon closing the statement that contains `at`."""
    depth = 0
    for i in range(at, len(masked)):
        c = masked[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth < 0:
                return None
        elif c == ";" and not depth:
            return i + 1
    return None


def _assignments(src, masked, name):
    """Every `name = value;` statement, as (start, end, value)."""
    out = []
    for m in re.finditer(rf"^[ \t]*(?:var )?{name}(?:: [^=;\n]+)? = ", masked, re.M):
        end = _statement_end(masked, m.end())
        if end:
            out.append((m.start(), end, src[m.end() : end - 1].strip()))
    return out


def _closure(src, masked, expr, at):
    """The closure literal behind a call argument, and the temporaries it passed through."""
    names = []
    for _ in range(6):
        expr = _strip(expr)
        m = _ADAPTER.fullmatch(expr)
        if m:
            if m[1] != m[2]:
                return None, names
            expr = m[1]
        if not re.fullmatch(r"\w+", expr):
            return (expr if _LAMBDA.fullmatch(expr) or _FUNCTION.fullmatch(expr) else None), names
        names.append(expr)
        prior = [x for x in _assignments(src, masked, expr) if x[1] <= at]
        while prior and prior[-1][2] == "null":
            prior.pop()
        if not prior:
            return None, names
        at, _, value = prior[-1]
        adapter = re.fullmatch(r"\(\) -> cast\((\w+)\(\), Float\)", value)
        expr = adapter[1] if adapter else value
    return None, names


def _getter(closure):
    m = _LAMBDA.fullmatch(closure)
    if m:
        return None if m["arg"] else f"function(): Dynamic {{ return {m['body'].strip()}; }}"
    m = _FUNCTION.fullmatch(closure)
    return f"function(): Dynamic {m['body']}" if m and not m["arg"] else None


def _setter(closure):
    m = _LAMBDA.fullmatch(closure)
    if m:
        return f"function({m['arg']}: Dynamic): Void {{ {m['body'].strip()}; }}" if m["arg"] else None
    m = _FUNCTION.fullmatch(closure)
    return f"function({m['arg']}: Dynamic): Void {m['body']}" if m and m["arg"] else None


def _block(masked, at):
    """Bounds of the innermost braces around `at`."""
    depth = 0
    lo = 0
    for i in range(at - 1, -1, -1):
        if masked[i] == "}":
            depth += 1
        elif masked[i] == "{":
            if not depth:
                lo = i + 1
                break
            depth -= 1
    depth = 0
    for i in range(at, len(masked)):
        if masked[i] == "{":
            depth += 1
        elif masked[i] == "}":
            if not depth:
                return lo, i
            depth -= 1
    return lo, len(masked)


def _is_closure(value, names):
    value = _strip(value)
    return bool(value in names or any(p.fullmatch(value) for p in (_ADAPTER, _LAMBDA, _FUNCTION)))


def _split_adapter(name):
    return re.compile(
        rf"^([ \t]*)if \((?P<getter>\w+) == null\) \{{\n\s*{name} = null;\n\1\}} else \{{\n"
        rf"\s*{name} = \(\) -> cast\((?P=getter)\(\), Float\);\n\1\}}\n",
        re.M,
    )


def _read_after(src, masked, name, lo, hi):
    """Whether a value assigned to `name` in src[lo:hi] can still be read after `hi`."""
    start, stop = _block(masked, lo)
    # A name declared further out can be read after this block.
    if not re.search(rf"\bvar {name}\b", masked[start:hi]) and start:
        stop = _block(masked, start - 1)[1]
    following = min((x[0] for x in _assignments(src, masked, name) if x[0] >= hi), default=stop)
    straight = masked.count("}", hi, following) <= masked.count("{", hi, following)
    return bool(re.search(rf"(?<![\w.]){name}\b", masked[hi : min(following, stop) if straight else stop]))


def _read_next(src, masked, name, at):
    """Whether the first mention of `name` after `at`, in the same block, reads it."""
    stop = _block(masked, at)[1]
    following = min((x[0] for x in _assignments(src, masked, name) if x[0] >= at), default=stop)
    return bool(re.search(rf"(?<![\w.]){name}\b(?!: )", masked[at : min(following, stop)]))


def _drop_unread(src, names):
    """Remove closure temporaries that nothing in their declaring block reads any more."""
    changed = True
    while changed:
        changed = False
        masked = _blank(src)
        for name in names:
            token = re.compile(rf"(?<![\w.]){name}\b")
            spans = [(m.start(), m.end()) for m in _split_adapter(name).finditer(src)]
            inside = [(lo, hi) for lo, hi in spans]
            for lo, hi, value in _assignments(src, masked, name):
                if _is_closure(value, names) and not any(a <= lo < b for a, b in inside):
                    spans.append((lo, hi + (src[hi : hi + 1] == "\n")))
            for lo, hi in spans:
                declared = re.match(rf"([ \t]*var {name}: [^=;\n]+) = ", src[lo:hi])
                if _read_after(src, masked, name, lo, hi):
                    continue
                stop = _block(masked, lo)[1]
                keep = declared[1] + ";\n" if declared and token.search(masked, hi, stop) else ""
                src = src[:lo] + keep + src[hi:]
                changed = True
                break
            if changed:
                break
            for m in re.finditer(rf"^[ \t]*var {name}: [^=;\n]*;\n", masked, re.M):
                if not token.search(masked, m.end(), _block(masked, m.start())[1]):
                    src = src[: m.start()] + src[m.end() :]
                    changed = True
                    break
            if changed:
                break
    return src


def fold_adapters(src):
    """Pass tween closures inline and typed as the caller wrote them.

    The source gave `Dynamic` closures to `Float` parameters, so the compiler wrapped each one
    in a null-checked adapter. Writing the adapter out by hand wraps the closure twice.
    """
    at = len(src)
    used = set()
    while True:
        masked = _blank(src)
        sites = [m for m in _CALL.finditer(masked) if m.start() < at]
        if not sites:
            break
        m = sites[-1]
        at = m.start()
        args, end = _args(src, m.end())
        skip = 1 if m["inline"] else 0
        if len(args) < skip + 2:
            continue
        (read, reads), (write, writes) = (_closure(src, masked, x, at) for x in args[skip : skip + 2])
        if read is None or write is None:
            continue
        getter, setter = _getter(read), _setter(write)
        if not getter or not setter:
            continue
        rest = args[skip + 2 :]
        call = f"{m['owner']}.{m['name']}"
        if m["inline"] == "inlineL357":
            if len(rest) != 3:
                continue
            call, rest = f"{args[0]}.create_", [*rest[:2], "null", rest[2]]
        elif m["inline"]:
            call, rest = f"{args[0]}.terminate_", ["false"]
        names = {*reads, *writes}
        # Another reader would keep the hand-written adapter alive beside the new closure.
        moved = " ".join([getter, setter, *rest])
        if any(re.search(rf"(?<![\w.]){x}\b", moved) or _read_next(src, masked, x, end + 1) for x in names):
            continue
        used |= names
        src = src[: m.start()] + f"{call}({', '.join([getter, setter, *rest])})" + src[end + 1 :]
    return _drop_unread(src, sorted(used)) if used else src


def recover(s, a, b):
    if "Void -> Dynamic" not in s or "Tweenie." not in "\n".join(a):
        return s
    if sum(x.startswith("InstanceClosure.") for x in b) <= sum(x.startswith("InstanceClosure.") for x in a):
        return s

    def lift(m):
        pad, g, val, _, r, setter, arg, rhs, block, dest, prefix, call, owner, tail = m.groups()
        # Receiver is a plain, already-evaluated local. All adapter
        # temporaries must be private to the adjacent statements.
        if len({g, r, setter, dest}) != 4:
            return m[0]
        if call.endswith(".inlineL357") and owner:
            items = tail.split(", ")
            if len(items) != 3:
                return m[0]
            call = owner[:-2] + ".create_"
            tail = ", ".join(items[:2] + ["null", items[2]])
        elif owner or not call.endswith((".create_", ".terminate_")):
            return m[0]
        if block is None:
            block = f"function({arg}:Dynamic) {{ {rhs}; }}"
        rest = s[m.end() :]
        for name in (g, r, setter, dest):
            token = re.compile(r"\b" + name + r"\b")
            if any(token.search(expr) for expr in (val, block, prefix, call, tail)):
                return m[0]
            next_use = token.search(rest)
            if next_use and not (
                rest[: next_use.start()].endswith("var ") or rest[next_use.end() :].startswith(" = ")
            ):
                return m[0]
        return f"{pad}{prefix}{call}(function():Dynamic {{ return {val}; }}, {block}, {tail});"

    return fold_adapters(_PAIR.sub(lift, s))
