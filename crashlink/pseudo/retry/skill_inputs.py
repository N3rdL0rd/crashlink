"""Recover skill registration callbacks from paired closure disassembly.

These are source proposals, not an equivalence criterion. Recompile and compare
the parent together with its anonymous children before accepting one.
"""

import re
import textwrap

from ..paired import construction

_TOKEN = construction._token
_STRING = r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'"""
_USE = re.compile(r"(__anon_\d+)\((?=__ClosureCtx_\d+\.Ctx\()")
_CTX = re.compile(r"(__ClosureCtx_\d+)\.Ctx\((.*)\)", re.S)
_ARROW = re.compile(r"\(((?:\w+: [^()\n]*?(?:, )?)*)\) -> $")
_FUNCTION = re.compile(r"function\(((?:\w+: [^()\n]*?(?:, )?)*)\)(?:: [\w.]+)? \{ (?:return )?$")


def _block(source, start):
    """Return the offset of the brace closing a block opened just before start."""
    depth = 1
    for m in _TOKEN.finditer(source, start):
        if m[0] == "{":
            depth += 1
        elif m[0] == "}":
            depth -= 1
            if not depth:
                return m.start()
    return None


def _definition(module, name):
    head = re.search(r"^    (?:public )?static function " + name + r"\(", module, re.M)
    if not head:
        return None
    params, end = construction._args(module, head.end(), True)
    if end is None:
        return None
    ret = re.compile(r"\)\s*:\s*(.+?) \{\n").match(module, end)
    if not ret:
        return None
    stop = _block(module, ret.end())
    if stop is None:
        return None
    return params, ret[1], module[ret.end() : module.rfind("\n", 0, stop) + 1]


def _replace_names(body, names: dict[str, str]):
    """Rename bare identifiers, leaving members, labels and string text alone."""
    if not names:
        return body
    pattern = re.compile(
        "(" + _STRING + r")|(?<![\w.])(" + "|".join(map(re.escape, names)) + r")\b(?!\s*:(?!\s*[A-Za-z_(]))"
    )
    return pattern.sub(lambda m: m[0] if m[1] else names[m[2]], body)


def _declared(body):
    # Structural type annotations also spell their fields ``var x``; only statements declare locals.
    names = set(re.findall(r"^ *var (\w+)\b", body, re.M))
    names.update(re.findall(r"\bfor \((\w+) in ", body))
    for formals in re.findall(r"\bfunction\(([^\n]*?)\)(?:: [\w.]+)? \{", body):
        names.update(re.findall(r"(?:^|, )\??(\w+)\b", formals))
    for formals in re.findall(r"\(([^()\n]*)\) -> \{", body):
        names.update(re.findall(r"(?:^|, )(\w+)\b", formals))
    return names


def _inline(module, name, ctx, captures, forwarded):
    """Build the function literal equivalent to one lifted helper call."""
    found = _definition(module, name)
    if not found:
        return None
    params, ret, body = found
    if len(params) != len(forwarded) + 1:
        return None
    env, _, env_type = params[0].partition(": ")
    if env_type != ctx:
        return None
    projected = []
    projection = re.compile(
        r"\(switch \(" + env + r"\) \{ case " + ctx + r"\.Ctx\(([_a-z, ]+)\): __param; \}\)"
    )

    def hold(m):
        slots = m[1].split(", ")
        if len(slots) != len(captures) or slots.count("__param") != 1:
            return m[0]
        projected.append(captures[slots.index("__param")])
        return "\x00" + str(len(projected) - 1) + "\x00"

    body = projection.sub(hold, body)
    if ctx in body or re.search(r"(?<![\w.])" + env + r"\b", body):
        return None
    formals, renames = [], {}
    for param, (formal, type_) in zip(params[1:], forwarded):
        old, _, helper_type = param.partition(": ")
        renames[old] = formal
        formals.append(f"{formal}: {type_ or helper_type}")
    taken = set(captures) | {formal for formal, _ in forwarded}
    for local in sorted(_declared(body) & taken):
        renames.setdefault(local, local + "_")
    body = _replace_names(body, renames)
    body = re.sub("\x00(\\d+)\x00", lambda m: projected[int(m[1])], body)
    head = f"function({', '.join(formals)}): {ret}"
    return head + " {\n" + textwrap.indent(textwrap.dedent(body), "    ") + "}"


def lift(source, module):
    """Replace forwarding lambdas over lifted helpers with the helper body."""
    skipped = 0
    while True:
        uses = list(_USE.finditer(source))
        if len(uses) <= skipped:
            return source
        use = uses[skipped]
        args, end = construction._args(source, use.end())
        ctx = _CTX.fullmatch(args[0]) if args else None
        if not ctx:
            skipped += 1
            continue
        captures, _ = construction._args(ctx[2] + ")", 0)
        line = source.rfind("\n", 0, use.start()) + 1
        prefix = source[line : use.start()]
        head = _ARROW.search(prefix) or _FUNCTION.search(prefix)
        if not head or not all(
            re.fullmatch(r"this|[A-Za-z_]\w*", c) and c not in ("true", "false", "null") for c in captures
        ):
            skipped += 1
            continue
        formals = [tuple(f.split(": ", 1)) for f in construction._args(head[1] + ")", 0, True)[0] if f]
        if [f[0] for f in formals] != args[1:]:
            skipped += 1
            continue
        stop = end + 1
        if head.re is _FUNCTION:
            tail = re.compile(r"; \}").match(source, stop)
            if not tail:
                skipped += 1
                continue
            stop = tail.end()
        literal = _inline(module, use[1], ctx[1], captures, formals)
        if literal is None:
            skipped += 1
            continue
        pad = prefix[: len(prefix) - len(prefix.lstrip(" "))]
        literal = literal.replace("\n", "\n" + pad)
        source = source[: line + head.start()] + literal + source[stop:]


def _forwards(node):
    """A compiled lambda which only rebuilds the environment of a lifted helper."""
    ops = node.get("ops", ())
    return (
        len(ops) >= 3
        and ops[-1].startswith("Ret. ")
        and ops[-2].startswith("Call")
        and ".__anon_" in ops[-2]
        and ops[-3].startswith("MakeEnum. ")
    )


def _nodes(node):
    yield node
    for child in node.get("children", {}).values():
        yield from _nodes(child)


_CELL = re.compile(
    r"^( +)var (\w+): Array<Dynamic>(?:;\n +\2)? = (\w+);\n +\2\[0\] = ([^;\n]+);$",
    re.M,
)


_BOXED = re.compile(r"^( +)var (\w+)(?:: Array<Dynamic>)? = \[(false|true|-?\d+(?:\.\d+)?)\];$", re.M)


def _cells(source):
    """Return hand-written capture cells to the locals the compiler boxes itself."""

    def direct(m):
        if len(re.findall(r"(?<![\w.])" + m[2] + r"\b", m.string)) > 3:
            return m[0]
        return f"{m[1]}{m[3]}[0] = {m[4]};"

    source = _CELL.sub(direct, source)
    for decl in list(_BOXED.finditer(source))[::-1]:
        pad, name, value = decl.groups()
        token = r"(?<![\w.])" + name + r"\b"
        rest = source[decl.end() :]
        if len(re.findall(token, source)) != 1 + len(re.findall(token, rest)) or re.search(
            token + r"(?!\[0\])", rest
        ):
            continue
        source = source[: decl.start()] + f"{pad}var {name} = {value};" + re.sub(token + r"\[0\]", name, rest)
    return source


# ``tool.Cooldown._setF``/``_hasSetF``/``_unsetK`` are inline. Writing their
# expansion by hand allocates registers differently from calling them.
_FRAMES = re.compile(r"^( +)(?:var )?(\w+)(?:: Float)? = Math\.ffloor\((.+) \* 1000\.0\) / 1000\.0;$")
_GET = re.compile(r"^ +(?:var )?(\w+)(?:: tool\.Cooldown\.CdInst)? = (.+)\.fastCheck\.get\((-?\d+)\);$")
_GUARD = re.compile(
    r"if \((?:(\w+) == null \|\| !\((\w+) < \1\.frames\)(?P<always> \|\| !false)?|!\((\w+) != null && (\w+) < \4\.frames && false\))\) \{"
)
_SKIP = re.compile(r"if \((\w+) != null && (\w+) < \1\.frames && false\) \{")


def _store_body(frames, inst, clock, key, fresh):
    return f"""if ({frames} <= 0.0 && {inst} != null) {{
if ({inst} != null) {{
{clock}.cdList.remove({inst});
{inst}.frames = 0.0;
{clock}.fastCheck.remove({inst}.k);
}}
}} else {{
if ({inst} != null) {{
{inst}.frames = {frames};
}} else {{
{fresh} = new tool.Cooldown.CdInst({key}, {frames});
{clock}.fastCheck.set({key}, {fresh});
{clock}.cdList.push({fresh});
}}
}}"""


def _flat(lines):
    return "\n".join(line.strip() for line in lines)


def _close(lines, start):
    """Index of the line closing the block opened on lines[start]."""
    pad = lines[start][: len(lines[start]) - len(lines[start].lstrip(" "))]
    for i in range(start + 1, len(lines)):
        if lines[i].startswith(pad + "}") and not lines[i].startswith(pad + "} else"):
            return i
    return None


def _expansion(lines, i):
    """Match an expanded ``_setF`` at lines[i]; return (end, pad, receiver, key, value)."""
    head = _FRAMES.match(lines[i])
    if not head:
        return None
    pad, frames, value = head.groups()
    j = i + 1
    if j < len(lines) and re.fullmatch(r" +(?:var )?\w+ = .+\.fastCheck;", lines[j]):
        j += 1
    got = j < len(lines) and _GET.match(lines[j])
    if not got or j + 1 >= len(lines):
        return None
    inst, clock, key = got.groups()
    opener = lines[j + 1].strip()
    guard, skip = _GUARD.fullmatch(opener), _SKIP.fullmatch(opener)
    if guard:
        if (guard[1] or guard[4], guard[2] or guard[5]) != (inst, frames):
            return None
        end = _close(lines, j + 1)
        if end is None:
            return None
        body = _flat(lines[j + 2 : end])
    elif skip and skip.groups() == (inst, frames) and lines[j + 2].strip() == "continue;":
        start = j + 4
        if not lines[start].lstrip().startswith("if ("):
            return None
        end = _close(lines, start)
        if end is None or not lines[end + 1].strip() == "}":
            return None
        body = _flat(lines[start : end + 1])
    else:
        return None
    longer = bool(guard and guard[1] and not guard["always"])
    fresh = re.search(r"(\w+) = new tool\.Cooldown\.CdInst", body)
    if not fresh:
        return None
    declared = re.sub(r"\bvar (\w+): tool\.Cooldown\.CdInst = ", r"\1 = ", body)
    if declared != _store_body(frames, inst, clock, key, fresh[1]):
        return None
    return end, pad, clock, key, value, "true" if longer else "false"


# A frame count rounded in place keeps the same expression in three statements.
_SPLIT = re.compile(
    r"^( +)(var )?(\w+)(: Float)? = (.+) \* 1000\.0;\n\1\3 = Math\.ffloor\(\3\);\n\1\3 /= 1000\.0;$", re.M
)
_JOINED = re.compile(
    r"^( +)(?:var )?(\w+)(?:: Float)? = Math\.ffloor\((.+) \* 1000\.0\);\n\1(var )?(\w+)(: Float)? = \2 / 1000\.0;$",
    re.M,
)


def _declarations(lines, first, last, pad):
    """Keep the declarations of removed temporaries which later code still names."""
    removed = "\n".join(lines[first:last])
    rest = []
    for line in lines[last:]:
        if line.strip() and len(line) - len(line.lstrip(" ")) < len(pad):
            break
        rest.append(line)
    rest = "\n".join(rest)
    return [
        f"{pad}var {name}: {type_};"
        for name, type_ in re.findall(r"^ +var (\w+): (Float|tool\.Cooldown\.CdInst) = ", removed, re.M)
        if re.search(r"(?<![\w.])" + name + r"\b", rest)
    ]


def _cooldowns(source):
    joined = _SPLIT.sub(
        lambda m: f"{m[1]}{m[2] or ''}{m[3]}{m[4] or ''} = Math.ffloor({m[5]} * 1000.0) / 1000.0;", source
    )
    joined = _JOINED.sub(
        lambda m: f"{m[1]}{m[4] or ''}{m[5]}{m[6] or ''} = Math.ffloor({m[3]} * 1000.0) / 1000.0;", joined
    )
    lines = joined.split("\n")
    aliases = set()
    i = 0
    while i < len(lines):
        found = _expansion(lines, i)
        if found:
            end, pad, clock, key, value, longer = found
            method, first, last = "_setF", i, end + 1
            # An existence check around the store is the rest of ``_hasSetF``.
            outer = i >= 3 and re.fullmatch(
                r" +if \(" + re.escape(clock) + r"\.fastCheck\.exists\(" + key + r"\)\) \{", lines[i - 3]
            )
            result = outer and re.fullmatch(r" +(\w+) = true;", lines[i - 2])
            if (
                result
                and lines[i - 1].strip() == "} else {"
                and lines[end + 1].strip() == result[1] + " = false;"
                and lines[end + 2].strip() == "}"
            ):
                pad = lines[i - 3][: len(lines[i - 3]) - len(lines[i - 3].lstrip(" "))]
                method, first, last = "_hasSetF", i - 3, end + 3
            store = f"{clock}.{method}({key}, {value}, {longer});"
            if method == "_hasSetF" and result:
                store = f"{result[1]} = {store}"
            kept = _declarations(lines, first, last, pad)
            lines[first:last] = [*kept, pad + store]
            aliases.add((clock, value))
            i = first + 1
            continue
        got = _GET.match(lines[i])
        if got and i + 1 < len(lines) and lines[i + 1].strip() == f"if ({got[1]} != null) {{":
            inst, clock, key = got.groups()
            end = _close(lines, i + 1)
            if end is not None and _flat(lines[i + 2 : end]) == (
                f"{clock}.cdList.remove({inst});\n{inst}.frames = 0.0;\n{clock}.fastCheck.remove({inst}.k);"
            ):
                pad = lines[i][: len(lines[i]) - len(lines[i].lstrip(" "))]
                lines[i : end + 1] = [f"{pad}{clock}._unsetK({key});"]
                aliases.add((clock, ""))
        i += 1
    if not aliases:
        return source
    source = "\n".join(lines)
    for clock, value in aliases:
        for name, is_receiver in ((clock, True), (value, False)):
            source = _fold_alias(source, name, is_receiver)
    return _unused_locals(source, ("tool.Cooldown.CdInst",))


# ``setS`` scales by the receiving clock itself; spelling that out as ``_setF``
# loads the clock a second time.
_SCALED = re.compile(
    r"(?<![\w.])([\w.]+)\._(setF|hasSetF)\((-?\w+), ([^;\n]+?) \* ([\w.]+)\.baseFps, (true|false)\)"
)


_UNSCALED = re.compile(r"(?<![\w.])([\w.]+)\._(setS|hasSetS)\((-?\d+), ")


def _clock_units(ops):
    """Map each stored cooldown key to whether one clock load served the whole call."""
    units = {}
    keys = {}
    clock = fps = None
    for i, op in enumerate(ops):
        t = op.split(". ")
        if t[0] == "Int" and len(t) == 3:
            keys[t[1]] = int(t[2]) - (int(t[2]) >= 2**31) * 2**32
        elif t[0] == "Field" and len(t) == 4 and t[3] == "1" and i + 2 < len(ops):
            if "std.math_ffloor" in " ".join(ops[i + 1 : i + 5]):
                fps = t[2]
        elif t[0] == "Field" and len(t) == 4 and t[3] == "3":
            clock = t[2]
        elif t[0] == "Call2" and t[2] == "haxe.ds.IntMap.get" and fps and t[4] in keys:
            units.setdefault(keys[t[4]], set()).add(fps == clock)
            fps = None
    return units


def _seconds(source, original):
    units = _clock_units(original.get("ops", []))
    for node, _ in _pairs(original, original):
        for key, seen in _clock_units(node["ops"]).items():
            units.setdefault(key, set()).update(seen)

    def scaled(m):
        clock, method, key, value, other, longer = m.groups()
        if not key.lstrip("-").isdigit() or units.get(int(key)) != {True}:
            return m[0]
        if clock != other:
            alias = re.compile(r"(?<![\w.])" + clock + r"(?:: tool\.Cooldown)? = " + re.escape(other) + r";")
            if not alias.search(source):
                return m[0]
            clock = other
        return f"{clock}._{method[:-1]}S({key}, {value}, {longer})"

    # The reverse: the original loaded the clock again for the scale factor.
    def framed(m):
        clock, method, key = m.groups()
        if units.get(int(key)) != {False}:
            return m[0]
        args, end = construction._args(m.string, m.end())
        if len(args) != 2:
            return m[0]
        value = args[0] if _atomic(args[0]) or _wrapped(args[0]) else f"({args[0]})"
        return f"{clock}._{method[:-1]}F({key}, {value} * {clock}.baseFps, "

    result = _SCALED.sub(scaled, source)
    for m in list(_UNSCALED.finditer(result))[::-1]:
        args, end = construction._args(result, m.end())
        text = framed(m)
        if len(args) == 2 and text != m[0]:
            result = result[: m.start()] + text + args[1] + result[end:]
    return _dead_clocks(result)


_CLOCK = re.compile(r"^ +var (\w+): tool\.Cooldown(?: = [\w.]+\.cd)?;\n", re.M)


def _dead_clocks(source):
    """Remove clock aliases nothing reads; each would still load the field."""
    for decl in list(_CLOCK.finditer(source))[::-1]:
        name = decl[1]
        if "= " in decl[0]:
            if _uses(source[decl.start() :].split("\n"), 0, name) == 1:
                source = source[: decl.start()] + source[decl.end() :]
            continue
        store = re.compile(r"^ +" + name + r" = [\w.]+\.cd;\n", re.M).search(source, decl.end())
        if store and _uses(source[decl.start() :].split("\n"), 0, name) == 2:
            source = source[: decl.start()] + source[decl.end() : store.start()] + source[store.end() :]
    return source


def _casts(source, original, trial):
    """Drop an untyped cast which converts an already checked array element twice."""

    def doubled(node):
        ops = [op.split(". ") for op in node.get("ops", ())]
        return sum(a[0] == b[0] == "SafeCast" and b[2:] == a[1:2] for a, b in zip(ops, ops[1:]))

    if not any(doubled(b) > doubled(a) for a, b in _pairs(original, trial)):
        return source
    return re.sub(r"(?<=[(,] )cast (?=[\w.]+\[\w+\][,)])|(?<=\()cast (?=[\w.]+\[\w+\][,)])", "", source)


_MAGNITUDE = re.compile(r"^( +(?:var )?\w+(?:: Float)? = )\((\w+) < 0\.0 \? -\2 : \2\);$", re.M)


def _magnitudes(source, original, trial):
    """Call ``abs`` where the original negates into the inline call's result register."""

    def copied(node):
        ops = [op.split(". ") for op in node.get("ops", ())]
        return sum(
            a[0] == "Neg" and a[1] != a[2] and b == ["JAlways", "1"] and c == ["Mov", *a[1:]]
            for a, b, c in zip(ops, ops[1:], ops[2:])
        )

    if not any(copied(a) > copied(b) for a, b in _pairs(original, trial)):
        return source
    return _MAGNITUDE.sub(r"\1hxd.Math.abs(\2);", source)


def _early_results(original):
    """Methods whose result the original computes before loading a later string."""
    early = set()
    for node, _ in _pairs(original, original):
        pending = None
        for op in node["ops"]:
            t = op.split(". ")
            if t[0].startswith("Call"):
                pending = t[2].rsplit(".", 1)[-1] if len(t) > 2 else None
            elif pending and t[0] == "GetGlobal" and t[-1] == "global[String]":
                early.add(pending)
    return early


_BOUND = re.compile(r"^( +for \(\w+ in 0\.\.\.)cast\((\w+), Int\)\) \{$", re.M)


def _bounds(source):
    """Let a nullable local convert once, as the loop bound, not at each test."""
    return _BOUND.sub(
        lambda m: m[1] + m[2] + ") {" if re.search(r"\bvar " + m[2] + r": Null<Int>", source) else m[0],
        source,
    )


def _fold_alias(source, name, receiver):
    """Drop a single-use local which the inline call materialized for itself."""
    if not re.fullmatch(r"\w+", name):
        return source
    token = r"(?<![\w.])" + name + r"\b"
    for decl in list(
        re.finditer(r"^ +var " + name + r": (?:tool\.Cooldown|Float) = ([\w.]+);\n", source, re.M)
    )[::-1]:
        use = re.compile(token).search(source, decl.end())
        if not use or _uses(source[decl.start() :].split("\n"), 0, name) != 2:
            continue
        line = source.rfind("\n", 0, use.start()) + 1
        text = source[line : source.find("\n", line)]
        if ("._setF(" if receiver else "._") not in text:
            continue
        source = source[: decl.start()] + source[decl.end() : use.start()] + decl[1] + source[use.end() :]
    return source


def _unused_locals(source, types: tuple[str, ...]):
    for decl in list(
        re.finditer(r"^ +var (\w+): (?:" + "|".join(map(re.escape, types)) + r");\n", source, re.M)
    )[::-1]:
        scope = source[decl.end() :]
        indent = len(decl[0]) - len(decl[0].lstrip(" "))
        stop = re.search(r"^ {0," + str(max(indent - 4, 0)) + r"}\}", scope, re.M)
        if not re.search(r"(?<![\w.])" + decl[1] + r"\b", scope[: stop.start()] if stop else scope):
            source = source[: decl.start()] + source[decl.end() :]
    return source


_INIT = re.compile(r"^( *)var (\w+)(?:: ([^=;]+?(?:-> [^=;]+?)*))? = (.+);$")
_LATE = re.compile(r"^( *)(\w+) = (.+);$")
_ADAPTED = re.compile(
    r"^( +)var (\w+): (\(Void -> [\w.]+\)) = (function\(\): [\w.]+ \{\n(?:.*\n)*?\1?[ \t]*\});\n"
    r"\1var (\w+): \(Void -> Void\);\n\1\5 = \2;\n\1([\w.]+) = \5;$",
    re.M,
)


def _atomic(expr):
    """Whether an expression can be substituted without parentheses."""
    depth = 0
    for i, char in enumerate(expr):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif not depth and char == " ":
            return expr.startswith("new ")
    return True


def _wrapped(expr):
    """Whether one pair of parentheses already encloses the whole expression."""
    if not expr.startswith("("):
        return False
    depth = 0
    for i, char in enumerate(expr):
        depth += (char == "(") - (char == ")")
        if not depth:
            return i == len(expr) - 1
    return False


def _substitute(line, name, expr):
    use = re.search(r"(?<![\w.])" + name + r"\b", line)
    if not use:
        return None
    before, after = line[: use.start()], line[use.end() :]
    # An array iterable is evaluated once, after the index is initialized.
    if re.fullmatch(r" *for \(\w+ in ", before) and after == ") {":
        return before + expr + after
    # A loop condition is evaluated repeatedly and a lambda body later.
    if before.lstrip().startswith(("while ", "for ")) or "->" in before or "function" in before:
        return None
    # ``name:`` is a structure field label, not a read of the local.
    if re.match(r"\s*=[^=]", after) or after.startswith(("++", "--", ":")):
        return None
    delimited = re.search(r"[(\[,=] *$|^ *return $", before) and re.match(r" *[)\],;]", after)
    delimited = delimited or _wrapped(expr)
    return before + (expr if delimited or _atomic(expr) else f"({expr})") + after


def _uses(lines, start, name, inside=None):
    """Count mentions of a local from its declaration to the end of its block.

    Lifted lambda bodies are not consistently indented, so the braces decide.
    Return zero if the line ``inside`` is not part of that block.
    """
    text = "\n".join(lines[start:])
    depth = 0
    for m in _TOKEN.finditer(text):
        if m[0] == "{":
            depth += 1
        elif m[0] == "}":
            depth -= 1
            if depth < 0:
                text = text[: m.start()]
                break
    if inside is not None and text.count("\n") < inside - start:
        return 0
    return len(re.findall(r"(?<![\w.])" + name + r"\b", text))


def _temporaries(source, early=frozenset()):
    """Fold single-use locals into the statement which immediately reads them."""
    lines = source.split("\n")
    i = len(lines) - 2
    while i >= 0:
        init = _INIT.match(lines[i])
        late = None if init else _LATE.match(lines[i])
        if init:
            pad, name, type_, expr = init.groups()
            decl, uses = None, 2
        elif late:
            pad, name, expr = late.groups()
            found = [
                j for j in range(i - 1, -1, -1) if re.fullmatch(r" *var " + name + r": [^=]+;", lines[j])
            ]
            decl, uses = (found[0] if found else None), 3
            type_ = lines[decl].partition(": ")[2][:-1] if found else None
        else:
            i -= 1
            continue
        target = lines[i + 1]
        if (
            (init or decl is not None)
            and _uses(lines, i if init else decl, name, i + 1) == uses
            and target.startswith(pad)
            and not target.startswith(pad + " ")
            and not expr.endswith("{")
            # Inlining would move this call after the strings loaded ahead of it.
            and not (
                (call := re.search(r"\.(\w+)\(\)$", expr))
                and call[1] in early
                and '"' in target.partition(name)[0]
            )
        ):
            # The local's declared type may convert or box the value.
            if type_ and (type_ == "Float" or type_.startswith("Null<")) and not expr.endswith(f", {type_})"):
                expr = f"({expr} : {type_})"
            merged = _substitute(target, name, expr)
            if merged is not None:
                lines[i : i + 2] = [merged]
                if decl is not None:
                    del lines[decl]
                    i -= 1
                i = min(i, len(lines) - 2)
                continue
        i -= 1
    return "\n".join(lines)


_FORK = re.compile(
    r"^( +)if \(([^\n]+)\) \{\n\1    (\w+) = ([^\n;]+);\n\1\} else \{\n\1    \3 = ([^\n;]+);\n\1\}\n(\1[^ \n][^\n]*)$",
    re.M,
)
_RETURNED = re.compile(r"^( +)([\w.]+) = (true|false|null|-?\d+(?:\.\d+)?);\n\1return \3;$", re.M)


def _selects(source):
    """Put a two-way assignment back into the expression which consumes it."""
    for m in _FORK.finditer(source):
        pad, test, name, yes, no, target = m.groups()
        token = r"(?<![\w.])" + name + r"\b"
        decls = list(re.finditer(r"^ +var " + name + r": [^=\n]+;\n", source[: m.start()], re.M))
        if not decls or len(re.findall(token, target)) != 1 or target.lstrip().startswith("var " + name):
            continue
        decl = decls[-1]
        tail = source[decl.start() :]
        if _uses(tail.split("\n"), 0, name, tail[: m.start() - decl.start()].count("\n")) != 4:
            continue
        merged = _substitute(target, name, f"({test} ? {yes} : {no})")
        if merged is not None:
            return source[: decl.start()] + source[decl.end() : m.start()] + merged + source[m.end() :]
    return source


def _folded(source, early=frozenset()):
    while True:
        result = _selects(_temporaries(source, early))
        if result == source:
            return _RETURNED.sub(lambda m: f"{m[1]}return {m[2]} = {m[3]};", result)
        source = result


# A facing test reads the owner first. Written with the target on the left, the
# compiler loads the two positions in the opposite order.
_FACING = re.compile(
    r"\(\((?P<t>(?!this\b)\w+)\.cx \+ (?P=t)\.xr\) \* 24\.0 < \((?P<own>this\.cx \+ this\.xr(?: : Float)?)\) \* 24\.0 \?"
)


def _facing(source, original, trial):
    """Swap a mirrored facing comparison when a paired closure loads it in reverse."""
    if not any(
        a["ops"] != b.get("ops") and sum(op.startswith("JNotLt. ") for op in a["ops"])
        for a, b in _pairs(original, trial)
    ):
        return source
    return _FACING.sub(lambda m: f"(({m['own']}) * 24.0 > ({m['t']}.cx + {m['t']}.xr) * 24.0 ?", source)


def _pairs(node, built):
    for offset, child in node.get("children", {}).items():
        other = built.get("children", {}).get(offset)
        if other and "ops" in other:
            yield child, other
            yield from _pairs(child, other)


def _adapters(source):
    """Store a function literal directly where its return value is discarded."""
    return _ADAPTED.sub(lambda m: f"{m[1]}{m[6]} = {m[4]};", source)


def recover(src: str, original: dict, trial: dict, module: str = "", signatures=None) -> str:
    """Propose callback corrections for one skill registration method.

    ``trial`` must be the snapshot of ``src`` itself for the argument rules.
    ``module`` supplies lifted helpers and ``signatures`` the output of
    ``construction.index`` for omitted arguments.
    """
    if not original.get("children") or not trial.get("children"):
        return src
    if module and any(map(_forwards, _nodes(trial))):
        src = lift(src, module)
    elif signatures:
        rows = list(_pairs(original, trial))
        a, b = ([op for pair in rows for op in pair[side]["ops"]] for side in (0, 1))
        src = construction.recover(src, a, b, "", signatures)
    src = _magnitudes(_bounds(_seconds(_cooldowns(_cells(src)), original)), original, trial)
    src = _folded(_adapters(src), _early_results(original))
    return _casts(_facing(src, original, trial), original, trial)
