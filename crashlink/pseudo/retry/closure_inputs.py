"""Restore lexical callbacks and their captured inputs.

Source proposals only: acceptance requires a rebuild and a strict comparison.
"""

from __future__ import annotations

import difflib
import re
import textwrap

from ..paired import (
    arguments,
    checked_reads,
    controller,
    ground_inputs,
    reference_inputs,
    shared,
    void_callbacks,
)
from ..paired.construction import _args
from ..paired.skills import _QUOTED
from ..refine import callbacks, motion, motion2, particle, particle2, tween
from . import child_values

_LITERAL = _QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/"
_DECL = re.compile(
    r"^    public static function (__anon_\d+)\(([^\n]*)\): ([^\n]+) \{\n(.*?)^    }$", re.M | re.S
)
# A generated delegate: a lambda which only forwards to a lifted helper.
_DELEGATE = (
    r"(?<![\w.])(?:function(?=\()|(?=\([^()\n]*\) -> __anon_\d+\())"
    r"\((?P<formals>[^()\n]*)\)(?:(?P<arrow> -> )|: (?P<ret>[^\n]+?) \{ (?:return )?)"
    r"(?P<name>__anon_\d+)\("
)
_BOUND = r"\((?P<bound>__anon_\d+)\)\.bind\("
_VALUE = r"(?<![\w.])(?P<value>__anon_\d+)\b(?!\s*\()"
_SITE = re.compile(f"{_LITERAL}|{_DELEGATE}|{_BOUND}|{_VALUE}")
# An identifier which is not a member access; a range bound follows two dots.
_BARE = r"(?<![\w\x00])(?<![^.]\.)"
_PARAM = re.compile(r"\??([A-Za-z_]\w*)\s*: .+")
_CTX = re.compile(r"(__ClosureCtx_\d+)\.Ctx\(")
_BINDING = re.compile(r"\b(?:var|final)\s+(\w+)|\b(?:for|catch)\s*\(\s*(\w+)")
_LAMBDA = re.compile(r"\bfunction(?:\s+\w+)?\s*\(|\((?=[^()\n]*\)\s*->)")


def _list(source, start, declaration=False):
    items, end = _args(source, start, declaration)
    return ([] if items == [""] else items), end


def _params(text):
    items, end = _list(text + ")", 0, True)
    if end != len(text):
        return None
    params = []
    for part in items:
        if not (m := _PARAM.fullmatch(part)):
            return None
        params.append((m[1], part))
    return params


def _mask(text):
    return re.sub(_LITERAL, lambda m: " " * len(m[0]), text)


def _bindings(body):
    masked = _mask(body)
    names = {m[1] or m[2] for m in _BINDING.finditer(masked)}
    for m in _LAMBDA.finditer(masked):
        items, end = _list(masked, m.end(), True)
        if end is not None:
            names.update(p[1] for item in items if (p := re.match(r"\??(\w+)", item)))
    return names


def _rename(body, names):
    """Replace bare identifiers, leaving literals, members and field labels."""
    if not names:
        return body
    word = "|".join(map(re.escape, sorted(names)))
    token = re.compile(f"(?P<quoted>{_LITERAL})|{_BARE}(?P<word>{word})(?!\\w)")

    interpolation = re.compile(r"(\$\$)|\$\{([^{}]*)\}|\$(\w+)")

    def embedded(m):
        if m[1]:
            return m[0]
        if m[3]:
            return "$" + names.get(m[3], m[3])
        return "${" + _rename(m[2], names) + "}"

    def replace(m):
        if m["quoted"] is not None:
            return interpolation.sub(embedded, m[0]) if m[0].startswith("'") else m[0]
        rest = body[m.end() :]
        before = body[: m.start()].rstrip()
        if before.endswith(("{", ",")) and re.match(r"\s*:(?!:)", rest):
            return m[0]
        return names[m["word"]]

    return token.sub(replace, body)


def _block_end(masked, start):
    """Return the position after the brace block that opens at or after start."""
    depth = 0
    for i in range(start, len(masked)):
        if masked[i] == "{":
            depth += 1
        elif masked[i] == "}":
            depth -= 1
            if not depth:
                return i + 1
    return None


def _unshadow(body, names):
    """Rename nested function parameters that hide one of the helper formals."""
    for m in reversed(list(re.finditer(r"\bfunction(?:\s+\w+)?\s*\(", body))):
        masked = _mask(body)
        items, end = _list(masked, m.end(), True)
        if end is None:
            continue
        hidden = {p[1] for item in items if (p := re.match(r"\??(\w+)", item)) and p[1] in names}
        if not hidden:
            continue
        # The declared result type may itself contain braces.
        head = re.compile(r"\)\s*(?::[^\n]*?)?\{ *(?:\n|[^\n]*\}[^\n]*$)", re.M).search(masked, end)
        stop = _block_end(masked, head.start() + head[0].index("{")) if head else None
        if stop is None:
            continue
        fresh = {name: name + "_in" for name in hidden}
        body = body[: m.start()] + _rename(body[m.start() : stop], fresh) + body[stop:]
    return body


def _instantiate(decl, captures, lambdas, env_type):
    """Substitute a helper body into a lambda without capturing any identifier."""
    _, params, returns, body = decl
    formals = _params(params)
    if formals is None:
        return None
    names = [name for name, _ in formals]
    slots = {}
    if env_type:
        if not formals or formals[0][1] != f"{names[0]}: {env_type}":
            return None
        env, names = names[0], names[1:]
        pattern = re.compile(
            rf"\(switch \({env}\) \{{ case {env_type}\.Ctx\((?P<slots>[_a-z, ]+)\): __param; \}}\)"
        )

        def project(m):
            items = m["slots"].split(", ")
            if len(items) != len(captures) or items.count("__param") != 1:
                return m[0]
            index = items.index("__param")
            slots[index] = captures[index]
            return f"\x00c{index}\x00"

        body = pattern.sub(project, body)
        if re.search(r"(?<![.\w])" + env + r"\b", _mask(body)):
            return None
        values = list(lambdas)
    else:
        values = captures + lambdas
    if len(names) != len(values) or len(set(names)) != len(names):
        return None
    body = _unshadow(body, set(names))
    bound = _bindings(body)
    if bound & set(names) or {"this", "super"} & set(names):
        return None
    if "this" not in captures and re.search(r"(?<![.\w])(?:this|super)\b", _mask(body)):
        return None
    body = _rename(body, {n: f"\x00f{i}\x00" for i, n in enumerate(names)})
    # A local of the helper must not hide a capture or a parameter of the lambda.
    used = {v for v in captures + lambdas if re.fullmatch(r"\w+", v)}
    clashes = {}
    for name in sorted(bound & used):
        suffix = 2
        while re.search(rf"\b{name}_{suffix}\b", body):
            suffix += 1
        clashes[name] = f"{name}_{suffix}"
    body = _rename(body, clashes)
    body = re.sub(r"\x00f(\d+)\x00", lambda m: values[int(m[1])], body)
    body = re.sub(r"\x00c(\d+)\x00", lambda m: slots[int(m[1])], body)
    return returns, body


def _captures(args):
    """Split the explicit environment of a generated delegate."""
    if args and (ctx := _CTX.match(args[0])):
        items, end = _list(args[0], ctx.end())
        if end != len(args[0]) - 1:
            return None
        return items, args[1:], ctx[1]
    return None


def _lambda(src, m, declarations):
    """Return the replacement span and literal for one lifted-helper site."""
    name = m["name"] or m["bound"] or m["value"]
    decl = declarations.get(name)
    if not decl or re.search(r"(?<![\w.])" + name + r"\b", decl[3]):
        return None
    formals = _params(decl[1])
    if formals is None:
        return None
    env_type = None
    start, returns = m.start(), None
    if m["name"]:
        own = _params(m["formals"])
        args, end = _list(src, m.end())
        if own is None or end is None:
            return None
        names = [n for n, _ in own]
        end += 1
        if not m["arrow"]:
            if not src.startswith("; }", end):
                return None
            end += 3
            returns = m["ret"]
        elif not re.match(r"\s*[,;)}\]]", src[end:]):
            return None
        if len(names) > len(args) or (names and args[-len(names) :] != names):
            return None
        head = args[: len(args) - len(names)]
        if split := _captures(args):
            captures, rest, env_type = split
            if rest != names:
                return None
        else:
            captures = head
        lambdas, signature = names, m["formals"]
    elif m["bound"]:
        args, end = _list(src, m.end())
        if end is None:
            return None
        end += 1
        blanks = 0
        while args and args[-1] == "_":
            args.pop()
            blanks += 1
        if split := _captures(args):
            captures, rest, env_type = split
            if rest:
                return None
            open_formals = formals[1:]
        else:
            captures = args
            open_formals = formals[len(args) :]
        if len(open_formals) != blanks or "_" in captures:
            return None
        lambdas, parts = [], []
        for name, part in open_formals:
            fresh = name + "_in" if name in captures else name
            lambdas.append(fresh)
            parts.append(fresh + part[part.index(":") :])
        signature = ", ".join(parts)
    else:
        end, captures = m.end(), []
        lambdas = [n for n, _ in formals]
        signature = ", ".join(part for _, part in formals)
    # The helper signature forced casts that a lexical capture does not need.
    captures = [c.removeprefix("cast ") for c in captures]
    if not all(re.fullmatch(r"\w+", c) for c in captures) or set(captures) & set(lambdas):
        return None
    made = _instantiate(decl, captures, lambdas, env_type)
    if made is None or (returns is not None and returns != made[0]):
        return None
    returns, body = made
    line = src[src.rfind("\n", 0, start) + 1 : start]
    pad = " " * (len(line) - len(line.lstrip(" ")))
    literal = f"function({signature}): {returns} {{\n"
    literal += textwrap.indent(textwrap.dedent(body), pad + "    ") + pad + "}"
    return start, end, literal


_LITERAL_START = re.compile(
    f"{_LITERAL}|(?P<function>\\bfunction(?=\\s*\\())|(?P<arrow>\\((?=(?:\\w+: [^()]*)?\\) ->))"
)


def _arrow_end(masked, start):
    depth = 0
    for i in range(start, len(masked)):
        if masked[i] in "([{":
            depth += 1
        elif masked[i] in ")]}":
            if not depth:
                return i
            depth -= 1
        elif masked[i] in ",;" and not depth:
            return i
    return None


def _body_start(masked, start):
    """Skip a declared result type, which may be an anonymous structure."""
    depth, i = 0, start
    while i < len(masked):
        char = masked[i]
        if char == "{" and not depth and not masked[start:i].rstrip().endswith(":"):
            return i
        if char in "([{<":
            depth += 1
        elif char in ")]}" or (char == ">" and masked[i - 1] != "-"):
            depth -= 1
        i += 1
    return None


def literals(src):
    """Return the outermost function literals as (start, end) spans in order."""
    masked = _mask(src)
    spans, limit = [], 0
    for m in _LITERAL_START.finditer(src):
        if m.start() < limit or not (m["function"] or m["arrow"]):
            continue
        opening = src.index("(", m.start())
        _, close = _list(masked, opening + 1, True)
        if close is None:
            continue
        if m["arrow"]:
            end = _arrow_end(masked, src.index("->", close) + 2)
        else:
            brace = _body_start(masked, close + 1)
            end = _block_end(masked, brace) if brace is not None else None
        if end is None:
            continue
        spans.append((m.start(), end))
        limit = end
    return spans


def _children(node):
    """Order anonymous children by site, folding each type adapter into its closure."""
    found = []
    for _, child in sorted(node.get("children", {}).items(), key=lambda pair: int(pair[0])):
        if child is None:
            continue
        if not child.get("type", "").startswith("fun(fun("):
            found.append(child)
        elif found:
            found[-1] = {**found[-1], "adapted": True}
    return found


def _walk(text, original, trial, rules, is_literal):
    """Rewrite nested literals first, then the body which owns them."""
    skip = 0
    if is_literal:
        skip = text.index("(") + 1
    spans = [(a + skip, b + skip) for a, b in literals(text[skip:])]
    old, new = _children(original), _children(trial)
    if len(spans) == len(old) == len(new):
        for (start, end), a, b in reversed(list(zip(spans, old, new))):
            text = text[:start] + _walk(text[start:end], a, b, rules, True) + text[end:]
    if original.get("ops") == trial.get("ops") and original.get("regs") == trial.get("regs"):
        return text
    for rule in rules:
        text = rule(text, original, trial)
    return text


def _first(node, typ):
    regs = node.get("regs", ())
    return regs.index(typ) if typ in regs else len(regs)


_ARROW_BLOCK = re.compile(r"^\(\) -> \{\n")
_UNTYPED = re.compile(r"^function\(([^()\n]*)\) \{")
_LAST_RETURN = re.compile(r"\n[ \t]*return;(?=\n[ \t]*\}$)")


_ARROW_VALUE = re.compile(r"\(([^()\n]*)\) -> (?!\{)([^\n]+)")


def void_literal(text, original, trial):
    """Declare a statement callback's result.

    An inferred value result costs an adapter closure at the call site, and an
    inferred Void result takes its register after the locals.
    """
    if not original.get("type", "").endswith("->Void"):
        return text
    if not trial.get("type", "").endswith("->Void"):
        if trial.get("adapted") and not original.get("adapted") and (m := _ARROW_VALUE.fullmatch(text)):
            return f"function({m[1]}): Void {{ {m[2]}; }}"
    elif _first(original, "Void") == _first(trial, "Void"):
        return text
    text = _ARROW_BLOCK.sub("function(): Void {\n", text)
    text = _UNTYPED.sub(r"function(\1): Void {", text)
    if text.startswith("function") and re.match(r"function\([^()\n]*\): Void \{", text):
        text = _LAST_RETURN.sub("", text)
    return text


_BOUND_RECEIVER = re.compile(
    r"^(?P<pad>[ \t]+)var (?P<local>\w+): Tweenie = (?P<receiver>[\w.]+);\n"
    r"(?P<between>(?:[ \t]*\n)*)[ \t]*(?:var (?P<result>\w+): Tween = )?(?P=local)(?=\.create_\()",
    re.M,
)


def tween_receiver(text, original, trial):
    """Call the tween owner directly when the result register precedes the owner."""
    tween, owner = "obj:libs.misc.Tween", "obj:libs.misc.Tweenie"
    if not _first(original, tween) < _first(original, owner) or _first(trial, tween) < _first(trial, owner):
        return text

    def replace(m):
        rest = text[m.end() :]
        for name in filter(None, (m["local"], m["result"])):
            if re.search(_BARE + name + r"\b", rest):
                return m[0]
        return m["between"] + m["pad"] + m["receiver"]

    return _BOUND_RECEIVER.sub(replace, text)


def _branches(text):
    """Yield top-level `if` statements of a block as spans with their parts."""
    masked = _mask(text)
    head = re.search(r"\{[ \t]*\n", masked)
    if not head:
        return
    for m in re.finditer(r"^([ \t]*)if \((.*)\) \{\n", text, re.M):
        pad = m[1]
        outer = text[: m.start()]
        if _mask(outer).count("{") - _mask(outer).count("}") != 1:
            continue
        brace = m.end() - 2
        end = _block_end(masked, brace)
        if end is None:
            continue
        other = re.compile(r" else \{\n").match(text, end)
        stop = _block_end(masked, other.end() - 2) if other else end
        if stop is None:
            continue
        first = text[m.end() : text.rfind("\n", 0, end) + 1]
        second = text[other.end() : text.rfind("\n", 0, stop) + 1] if other else None
        yield m.start(), stop, pad, m[2], first, second


_LITERAL_RETURN = re.compile(r"[ \t]*return (true|false|null|-?\d+);\n")


def _literal_tail(node):
    ops = node.get("ops", ())
    if len(ops) < 2 or not ops[-1].startswith("Ret. "):
        return None
    reg = ops[-1].split(". ")[1]
    for kind in ("Bool", "Int", "Null"):
        if ops[-2] == f"{kind}. {reg}" or ops[-2].startswith(f"{kind}. {reg}. "):
            return ops[-2].rsplit(". ", 1)[-1].lower() if kind != "Null" else "null"
    return None


def _negate(condition):
    if condition.startswith("!") and re.fullmatch(r"!(\w+|\([^()]*(?:\([^()]*\))?[^()]*\))", condition):
        inner = condition[1:]
        return inner[1:-1] if inner.startswith("(") else inner
    return f"!{condition}" if re.fullmatch(r"[\w.]+", condition) else f"!({condition})"


def _early_exits(node, literal):
    """Count literal exits which a preceding branch skips over, inside the body."""
    ops = node.get("ops", ())
    count = 0
    for i in range(1, len(ops) - 2):
        kind, _, rest = ops[i].partition(". ")
        value = "null" if kind == "Null" else rest.rpartition(". ")[2].lower()
        if kind in ("Bool", "Int", "Null") and value == literal:
            skipped = ops[i - 1].startswith("J") and ops[i - 1].endswith(". 2")
            count += skipped and ops[i + 1] == "Ret. " + rest.partition(". ")[0]
    return count


def sink_literal_return(text, original, trial):
    """Move an early literal exit behind the branch, as the original lays it out."""
    literal = _literal_tail(original)
    if literal is None or _early_exits(trial, literal) <= _early_exits(original, literal):
        return text
    for start, stop, pad, condition, first, second in _branches(text):
        close = text.rfind("}")
        rest = text[stop + 1 : text.rfind("\n", 0, close) + 1]
        if not rest.strip() or not re.search(r"(?:^|\n)" + pad + r"return [^\n]*;\n$", "\n" + rest):
            continue
        early = _LITERAL_RETURN.fullmatch(first)
        if second is None and early and early[1] == literal:
            condition, body = _negate(condition), ""
        else:
            late = _LITERAL_RETURN.fullmatch(second or "")
            if not late or late[1] != literal:
                continue
            body = first
        moved = body + textwrap.indent(rest, "    ")
        block = f"{pad}if ({condition}) {{\n{moved}{pad}}}\n{pad}return {literal};\n"
        return text[:start] + block + text[text.rfind("\n", 0, close) + 1 :]
    return text


def typed_storage(text, original, trial):
    """Let inference keep the array class when the annotation erased its element."""
    name = "hl.types.ArrayDyn."
    if any(name in op for op in original.get("ops", ())) or not any(
        name in op for op in trial.get("ops", ())
    ):
        return text
    for m in reversed(list(re.finditer(r"^([ \t]*)var (\w+): Array<Dynamic>;\n", text, re.M))):
        local = m[2]
        assigned = list(re.finditer(r"^([ \t]*)" + local + r" = (this\.[\w.]+(?:\[\d+\])?);$", text, re.M))
        if len(assigned) != 1:
            continue
        rest = text[: m.start()] + text[m.end() :]
        use = re.search(r"^([ \t]*)" + local + r" = (this\.[\w.]+(?:\[\d+\])?);$", rest, re.M)
        uses = [u for u in re.finditer(r"(?<![.\w])" + local + r"\b", rest)]
        if not use or len(uses) < 2:
            continue
        # Declare at the assignment when every read stays inside its block.
        block_end = re.compile(r"^" + use[1][:-4] + r"\}", re.M).search(rest, use.end())
        tail = block_end.start() if block_end else len(rest)
        if all(use.start() <= u.start() < tail for u in uses):
            text = rest[: use.start()] + f"{use[1]}var {local} = {use[2]};" + rest[use.end() :]
    return text


_CELL_UPDATE = re.compile(
    r"^(?P<pad>[ \t]+)var (?P<view>\w+): Array<Dynamic> = (?P<cell>\w+);\n"
    r"(?P=pad)var (?P<array>\w+): hl\.NativeArray<Dynamic> = \(@:privateAccess \(cast (?P=view) : "
    r"hl\.types\.ArrayObj<Dynamic>\)\.array\);\n"
    r"(?P=pad)var (?P<old>\w+): Float = cast\((?P=array)\[0\], Float\);\n"
    r"(?P=pad)var (?P<delta>\w+): Float = (?P<value>[^\n]+);\n"
    r"(?P=pad)(?P=array)\[0\] = (?P=old) \+ (?P=delta);\n"
    r"(?P=pad)return (?P=view)\[0\];\n",
    re.M,
)


def captured_update(text, original, trial):
    """A mutated captured local is a typed cell, updated in place."""
    if sum(". std.alloc_array. " in op or "__expand" in op for op in original.get("ops", ())) == 0:
        return text
    return _CELL_UPDATE.sub(r"\g<pad>\g<cell>[0] += \g<value>;\n\g<pad>return \g<cell>[0];\n", text)


def ground_probe(text, original, trial):
    """Refold an inlined ground test even when the parent only renumbers registers."""
    if not child_values._duplicated_probe(original, trial):
        return text
    matches = list(child_values._GUARD.finditer(text))
    if len(matches) != 1:
        return text
    ground = matches[0]["ground"]
    if re.search(r"\bvar " + ground + r": Float = ", text) and "rtGround" not in text:
        # The renderer reused an earlier local for the discarded surface height.
        start, end = matches[0].span()
        inner = _rename(text[start:end], {ground: "rtGround"})
        text = f"{text[:start]}{matches[0]['p']}var rtGround: Float;\n{inner}{text[end:]}"
        matches = list(child_values._GUARD.finditer(text))
    edit = child_values._guard_proposal(text, matches[0], [(0, len(text))])
    return text if edit is None else text[: edit[0]] + edit[2] + text[edit[1] :]


_STAGED_JOIN = re.compile(
    r"^(?P<pad>[ \t]+)if \((?P<cond>[^\n]+)\) \{\n"
    r"(?P<decls>(?:(?P=pad)    var \w+: \w+;\n)*)"
    r"(?P=pad)    (?P<temp>\w+) = (?P<value>[^\n]+);\n"
    r"(?P=pad)    (?P<joined>\w+) = (?P<result>!(?P=temp)|(?P=temp) \|\| [^\n]+);\n"
    r"(?P=pad)\} else \{\n"
    r"(?P=pad)    (?P=joined) = false;\n"
    r"(?P=pad)\}\n",
    re.M,
)


def _staged_joins(node):
    """Both arms computed aside and then copied into the joined local."""
    ops = node.get("ops", ())
    count = 0
    for a, b, c, d in zip(ops, ops[1:], ops[2:], ops[3:]):
        if a.startswith("Mov. ") and b == "JAlways. 2" and c.startswith("Bool. ") and c.endswith("False"):
            count += d == f"Mov. {a.split('. ')[1]}. {c.split('. ')[1]}"
    return count


def staged_local(text, original, trial):
    """A branch-local operand keeps the second operation out of the condition."""
    if _staged_joins(original) <= _staged_joins(trial) or "rtStaged" in text:
        return text

    def replace(m):
        pad, cond, decls, temp, value, joined, result = m.groups()
        if len(re.findall(_BARE + temp + r"\b", text)) != 3:
            return m[0]
        result = _rename(result, {temp: "rtStaged"})
        return (
            f"{pad}if ({cond}) {{\n{decls}{pad}    var rtStaged = {value};\n{pad}    {joined} = {result};\n"
            f"{pad}}} else {{\n{pad}    {joined} = false;\n{pad}}}\n"
        )

    return _STAGED_JOIN.sub(replace, text)


_FALSE_JOIN = re.compile(
    r"^(?P<pad>[ \t]+)if \((?P<first>![^\n&|]+) && (?P<second>![^\n&|]+)\) \{\n"
    r"(?P=pad)    (?P<joined>\w+) = false;\n"
    r"(?P=pad)\} else \{\n"
    r"(?P<decls>(?:(?P=pad)    var [^\n]*;\n)*)"
    r"(?P=pad)    (?P=joined) = (?P<value>[^\n]+);\n"
    r"(?P=pad)\}\n",
    re.M,
)


def _skipping_false(node):
    """A false arm emitted before the arm which computes the joined value."""
    ops = node.get("ops", ())
    return sum(
        ops[i].startswith("JTrue. ")
        and ops[i].endswith(". 2")
        and ops[i + 1].endswith(". False")
        and ops[i + 2].startswith("JAlways. ")
        for i in range(len(ops) - 2)
    )


def disjunction(text, original, trial):
    """`(a || b) && value` computes its right side on the fall-through path."""
    if _skipping_false(trial) <= _skipping_false(original):
        return text

    def replace(m):
        either = f"({_negate(m['first'])} || {_negate(m['second'])})"
        value = m["value"]
        if m["decls"]:
            body = textwrap.dedent(m["decls"]).replace("\n", " ")
            value = f"{{ {body}{value}; }}"
        else:
            value = f"({value})"
        return f"{m['pad']}{m['joined']} = {either} && {value};\n"

    return _FALSE_JOIN.sub(replace, text)


def _materialized(node):
    """Comparisons turned into a value on their true edge."""
    ops = node.get("ops", ())
    return sum(
        ops[i].startswith("JSLte. ")
        and ops[i].endswith(". 2")
        and ops[i + 1].endswith(". False")
        and ops[i + 2] == "JAlways. 1"
        and ops[i + 3].endswith(". True")
        for i in range(len(ops) - 3)
    )


def _last_conjunct(condition):
    """Split `a && b` at its final top-level conjunction."""
    depth, split = 0, None
    for i, char in enumerate(_mask(condition)):
        depth += char in "([{"
        depth -= char in ")]}"
        if not depth and condition.startswith(" && ", i):
            split = i
        elif not depth and condition.startswith(" || ", i):
            return None
    return (condition[:split], condition[split + 4 :]) if split is not None else None


_ASSIGNED_CONJUNCTION = re.compile(
    r"^(?P<pad>[ \t]+)(?P<local>\w+) = (?P<condition>[^\n{]+ && [^\n{]+);\n", re.M
)
_COMPARISON = re.compile(r"[^&|?]+ [<>]=? [^&|?]+")
_TESTED_CONJUNCTION = re.compile(r"^(?P<pad>[ \t]+)if \((?P<condition>[^\n]+ && [^\n]+)\) \{\n", re.M)


def bound_condition(text, original, trial):
    """The comparison was assigned in its own arm, not branched on directly."""
    if _materialized(original) <= _materialized(trial) or "rtCondition" in text:
        return text
    matches = [
        m
        for m in _ASSIGNED_CONJUNCTION.finditer(text)
        if (parts := _last_conjunct(m["condition"])) and _COMPARISON.fullmatch(parts[1])
    ]
    tested = False
    if not matches:
        matches, tested = list(_TESTED_CONJUNCTION.finditer(text)), True
    if len(matches) != 1:
        return text
    m = matches[0]
    pad, condition = m["pad"], m["condition"]
    parts = _last_conjunct(condition)
    if not parts:
        return text
    first, second = parts
    local = "rtCondition" if tested else m["local"]
    bound = f"{pad}if ({first}) {{\n{pad}    {local} = {second};\n{pad}}} else {{\n{pad}    {local} = false;\n{pad}}}\n"
    if tested:
        bound = f"{pad}var {local}: Bool;\n{bound}{pad}if ({local}) {{\n"
    return text[: m.start()] + bound + text[m.end() :]


def _tree(node):
    yield node
    for child in node.get("children", {}).values():
        if child is not None:
            yield from _tree(child)


def _map_push(node, array):
    return any(f"hl.types.{array}.push." in op for item in _tree(node) for op in item.get("ops", ()))


def erased_element(text, original, trial):
    """The map's value keeps the element type used when it was created."""
    if _map_push(original, "ArrayDyn") or not _map_push(trial, "ArrayDyn"):
        return text
    pattern = re.compile(r"\(([\w.]+)\.get\((\w+(?:\.\w+)*)\) : Array<Dynamic>\)\.push\(")
    for m in reversed(list(pattern.finditer(text))):
        owner, key = map(re.escape, m.groups())
        stored = set(re.findall(owner + r"\.set\(" + key + r", \(\[[^\n\]]*\] : Array<([\w.]+)>\)\)", text))
        name = re.escape(m[1].rsplit(".", 1)[-1])
        kinds = set(re.findall(r"(?<![\w])" + name + r"\b[^\n=]*= new haxe\.ds\.(\w+Map)<", text))
        if len(stored) != 1 or len(kinds) != 1:
            continue
        typed = f"haxe.ds.{kinds.pop()}<Array<{stored.pop()}>>"
        text = text[: m.start()] + f"(cast {m[1]} : {typed}).get({m[2]}).push(" + text[m.end() :]
    return text


_INLINE_ENTRY = re.compile(r"^([ \t]+)([\w.]+)\.set\((\w+), (\{ [^\n]* \})\);\n", re.M)


def _late_allocations(node):
    """A literal allocated only after its captured receiver was loaded."""
    ops = node.get("ops", ())
    return sum(
        ops[i].startswith("EnumField. ")
        and ops[i + 1].startswith("NullCheck. ")
        and ops[i + 2].startswith("New. ")
        for i in range(len(ops) - 2)
    )


def bound_entry(text, original, trial):
    """The record was complete before the receiver of the store was read."""
    if _late_allocations(trial) <= _late_allocations(original):
        return text
    matches = list(_INLINE_ENTRY.finditer(text))
    if len(matches) != 1 or "rtEntry" in text:
        return text
    m = matches[0]
    pad, owner, key, value = m.groups()
    bound = f"{pad}var rtEntry = {value};\n{pad}{owner}.set({key}, rtEntry);\n"
    return text[: m.start()] + bound + text[m.end() :]


def established(text, original, trial):
    """Run the rules proven on whole methods against one callback's own trace.

    Their evidence is a pair of instruction lists, so a closure literal with its
    original and rebuilt child is as valid an input as a method.
    """
    before, after = original.get("ops", []), trial.get("ops", [])
    for rule in (motion, motion2, callbacks, particle, particle2):
        text = rule.recover(text, before, after, "")
    for rule in (
        arguments,
        checked_reads,
        controller,
        ground_inputs,
        reference_inputs,
        shared,
        void_callbacks,
    ):
        text = rule.recover(text, before, after, text)
    return tween.recover(text, before, after)


def _zero_defaults(node):
    """A defaulted parameter of an inlined call materialized ahead of its first test."""
    ops = node.get("ops", ())
    return sum(
        ops[i].startswith("Null. ") and ops[i + 1].endswith(". 0") and ops[i + 2].startswith("JNull. ")
        for i in range(len(ops) - 2)
        if ops[i + 1].startswith("Int. ")
    )


def explicit_frame(text, original, trial):
    """A written constant is substituted at each use; a default becomes a local."""
    if not any(_zero_defaults(x) < _zero_defaults(y) for x, y in zip(_tree(original), _tree(trial))):
        return text
    return re.sub(r'(\.set\(null, "[^"\n]*")\)', r"\1, 0)", text)


def cast_first(text, original, trial):
    """The setter's value was converted by its own typed local."""
    before, after = original.get("ops", ()), trial.get("ops", ())
    if not before or not after or not before[0].startswith("SafeCast. ") or after[0].startswith("SafeCast. "):
        return text
    head = re.match(r"function\((\w+): Dynamic\)(?: ?: ?Void)? \{", text)
    if not head or "rtValue" in text:
        return text
    casts = re.findall(r"cast\(" + head[1] + r", (\w+)\)", text)
    if len(casts) != 1:
        return text
    body = text[head.end() :].replace(f"cast({head[1]}, {casts[0]})", "rtValue")
    return f"{head[0]} var rtValue: {casts[0]} = cast({head[1]}, {casts[0]});{body}"


def _counts(node, pattern):
    """Occurrences of an instruction-sequence pattern, one instruction a line."""
    return len(re.findall(pattern, "\n".join(node.get("ops", ())) + "\n", re.M))


_LOOP = re.compile(
    r"^(?P<pad>[ \t]+)while \(true\) \{\n"
    r"(?:(?P=pad)    var (?P<temp>\w+): \w+ = (?P<value>[^\n]+);\n)?"
    r"(?P<exits>(?:(?P=pad)    if \([^\n]+\) \{\n(?P=pad)        break;\n(?P=pad)    \}\n)+)",
    re.M,
)
_INVERSE = {">=": "<", ">": "<=", "<=": ">", "<": ">=", "==": "!=", "!=": "=="}
_MIRROR = {">=": "<=", ">": "<", "<=": ">=", "<": ">", "==": "==", "!=": "!="}


def _stays(condition, temp, value):
    """The condition under which a loop with this exit keeps running."""
    if negated := re.fullmatch(r"!\(([^()]*(?:\([^()]*\))?[^()]*)\)", condition):
        kept = negated[1]
    elif compare := re.fullmatch(r"([^<>=!&|?]+) ([<>=!]=|[<>]) ([^<>=!&|?]+)", condition):
        left, operator, right = compare.groups()
        operator = _INVERSE[operator]
        if right == temp:
            left, operator, right = right, _MIRROR[operator], left
        kept = f"{left} {operator} {right}"
    else:
        kept = _negate(condition)
    return _rename(kept, {temp: f"({value})"}) if temp else kept


def loop_condition(text, original, trial):
    """Leading exits of an endless loop were the loop's own condition."""
    endless = r"^Label\n(?:(?!J).*\n)*?Bool\. r\d+\. True\nJFalse\."
    if _counts(trial, endless) <= _counts(original, endless):
        return text

    def replace(m):
        conditions = re.findall(r"^[ \t]+if \(([^\n]+)\) \{$", m["exits"], re.M)
        temp = m["temp"]
        if temp and len(re.findall(_BARE + temp + r"\b", text)) != 2:
            return m[0]
        kept = [_stays(c, temp, m["value"]) for c in conditions]
        joined = " && ".join(f"({k})" if "||" in k else k for k in kept)
        return f"{m['pad']}while ({joined}) {{\n"

    return _LOOP.sub(replace, text)


def scaled_operand(text, original, trial):
    """The local held the scaled coordinate, not the sum which is scaled later."""
    scaled = r"^Add\..*\nFloat\..*\nMul\..*\n(?:NullCheck|EnumField)\."
    if _counts(original, scaled) <= _counts(trial, scaled):
        return text
    pattern = re.compile(r"^([ \t]+var (\w+): Float = )([\w.]+ \+ [\w.]+);$", re.M)
    for m in reversed(list(pattern.finditer(text))):
        local = m[2]
        uses = list(re.finditer(_BARE + local + r" \* (\d+\.\d+)", text))
        if len(uses) != 1 or len(re.findall(_BARE + local + r"\b", text)) != 2:
            continue
        use = uses[0]
        text = text[: use.start()] + local + text[use.end() :]
        text = text[: m.start()] + f"{m[1]}({m[3]}) * {use[1]};" + text[m.end() :]
    return text


def redundant_cast(text, original, trial):
    """A captured argument already has the parameter's class."""
    cast = r"^SafeCast\."
    casts = list(re.finditer(r"(?<=[(,] )cast (\w+)(?=[,)])", text))
    if len(casts) != 1 or _counts(trial, cast) != _counts(original, cast) + 1:
        return text
    return text[: casts[0].start()] + casts[0][1] + text[casts[0].end() :]


def omitted_optional(text, original, trial):
    """The argument was left null for the callee to default, not written out."""
    before, after = (
        [re.sub(r"\br\d+\b", "r", op) for op in node.get("ops", ())] for node in (original, trial)
    )
    for tag, a, b, c, d in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if (
            tag != "replace"
            or before[a:b] != ["Null. r"]
            or len(after[c:d]) != 2
            or after[c + 1] != "Ref. r. r"
        ):
            continue
        written = re.fullmatch(r"(Float|Int)\. r\. (\d+(?:\.\d+)?)", after[c])
        if not written:
            continue
        literals_found = list(re.finditer(r"(?<=[(,] )" + re.escape(written[2]) + r"(?=[,)])", text))
        if len(literals_found) == 1:
            start, end = literals_found[0].span()
            text = f"{text[:start]}(null : Null<{written[1]}>){text[end:]}"
    return text


_CHILD_RULES = (
    established,
    loop_condition,
    scaled_operand,
    redundant_cast,
    omitted_optional,
    cast_first,
    ground_probe,
    void_literal,
    tween_receiver,
    staged_local,
    disjunction,
    bound_condition,
    sink_literal_return,
    typed_storage,
    captured_update,
    bound_entry,
)


_CELL = re.compile(
    r"^(?P<pad>[ \t]+)var (?P<name>\w+): Array<(?P<type>[^\n]+)> = \[(?:null|\(null : (?P=type)\))\];\n", re.M
)


def scalar_cell(text, original, trial):
    """A hand-written one-element cell is the compiler's boxing of a mutated capture."""
    for m in reversed(list(_CELL.finditer(text))):
        name = m["name"]
        uses = re.findall(r"(?<![.\w])" + name + r"\b(\[0\])?", text[m.end() :])
        if not uses or not all(uses) or original.get("ops") == trial.get("ops"):
            continue
        rest = re.sub(r"(?<![.\w])" + name + r"\[0\]", name, text[m.end() :])
        text = text[: m.start()] + f"{m['pad']}var {name}: {m['type']} = null;\n" + rest
    return text


_LENGTH_BOUND = re.compile(
    r"^(?P<pad>[ \t]+)var (?P<local>\w+): Int = (?P<source>[\w.]+\.length);\n"
    r"(?P=pad)for \((?P<item>\w+) in 0\.\.\.(?P=local)\)",
    re.M,
)


def length_bound(text, original, trial):
    """A range evaluates its start before reading a container length."""

    def lowered(node):
        ops = node.get("ops", ())
        return sum(
            ops[i].startswith("Int. ")
            and ops[i + 1].startswith("NullCheck. ")
            and ops[i + 2].startswith("Field. ")
            for i in range(len(ops) - 2)
        )

    if lowered(original) <= lowered(trial):
        return text

    def replace(m):
        if len(re.findall(_BARE + m["local"] + r"\b", text)) != 2:
            return m[0]
        return f"{m['pad']}for ({m['item']} in 0...{m['source']})"

    return _LENGTH_BOUND.sub(replace, text)


def _outer(text):
    """The method body with its nested functions removed."""
    for start, end in reversed(literals(text[text.index("{") + 1 :])):
        base = text.index("{") + 1
        text = text[: base + start] + text[base + end :]
    return text


_NULL_BINDING = re.compile(
    r"^(?P<pad>[ \t]+)var (?P<name>\w+): [^\n=]+ = null;\n"
    r"(?P=pad)for \((?P<item>\w+) in (?P<source>[^\n]+)\) \{\n"
    r"(?P=pad)    (?P=name) = (?P=item);\n",
    re.M,
)


def loop_binding(text, original, trial):
    """The loop variable itself was bound, not copied into a null local."""

    def nulls(node):
        return sum(op.startswith("Null. ") for op in node.get("ops", ()))

    if nulls(original) >= nulls(trial):
        return text
    for m in reversed(list(_NULL_BINDING.finditer(text))):
        end = _block_end(_mask(text), text.index("{\n", text.index("for (", m.start())))
        if end is None:
            continue
        if not re.search(_BARE + m["name"] + r"\b", _mask(text[end:])):
            head = f"{m['pad']}for ({m['name']} in {m['source']}) {{\n"
        else:
            # The last element stays in use after the loop, never initialized.
            head = m[0].replace(" = null;", ";", 1)
        text = text[: m.start()] + head + text[m.end() :]
    return text


_CDB_WALK = re.compile(
    r"^([ \t]+)for \((\w+) in \(cast \(cast \((Data\.\w+\.all)\)\) : (Array<.*>)\)\) \{\n", re.M
)


def sheet_walk(text, original, trial):
    """A sheet's iterator reads its backing array before initializing the index."""

    def late_index(node):
        ops = node.get("ops", ())
        return sum(ops[i].startswith("Int. ") and ops[i + 1] == "Label" for i in range(len(ops) - 1))

    if late_index(original) <= late_index(trial):
        return text

    def replace(m):
        pad, item, sheet, typ = m.groups()
        rows, index = f"{item}Rows", f"{item}Index"
        if re.search(rf"\b(?:{rows}|{index})\b", text):
            return m[0]
        return (
            f"{pad}var {rows}: {typ} = cast {sheet};\n{pad}var {index} = 0;\n"
            f"{pad}while ({index} < {rows}.length) {{\n{pad}    var {item} = {rows}[{index}++];\n"
        )

    return _CDB_WALK.sub(replace, text)


def empty_scalar_array(text, original, trial):
    """An empty literal of a value type materializes its own zero operands."""

    def zeros(node):
        ops = node.get("ops", ())
        return sum(
            ops[i].startswith("Int. ") and ops[i + 1].startswith("Int. ") and "$ArrayBase.alloc" in ops[i + 2]
            for i in range(len(ops) - 2)
        )

    if zeros(original) <= zeros(trial):
        return text
    return re.sub(r"cast hl\.types\.ArrayBase\.alloc\w+\(new hl\.Bytes\(0\), 0\)", "[]", text)


_DECL_LINE = (
    r"(?:(?P=pad)var [^\n]*;\n"
    r"|(?P=pad)if \((?P<d>\w+) == null\) \{\n(?P=pad)    (?P=d) = [^\n]*;\n(?P=pad)\}\n)"
)
_TRANSITIONS = re.compile(
    r"^(?P<pad>[ \t]+)(?:var (?P<anim>\w+): AnimManager = this\.spr\.get_anim\(\);\n(?P=pad))?"
    r"(?P<first>(?:var )?\w+(?:: Array<String>)? = \[[^\n]*\];\n)"
    r"(?P<decls>(?:" + _DECL_LINE + r")*?)"
    r"(?P<loop>(?P=pad)for \(\w+ in (?P<src>\w+_src)\) \{\n"
    r"(?P=pad)    for \(\w+ in \w+\) \{\n"
    r"(?P=pad)        (?P<recv>this\.spr\.get_anim\(\)|(?P=anim))\.registerTransition\([^\n]*\);\n"
    r"(?P=pad)    \}\n(?P=pad)\}\n)",
    re.M,
)


def transition_groups(text, original, trial):
    """Scope each table-driven transition group: receiver, sources, targets, loops.

    The block releases its registers, so every later group reuses them.
    """
    if original.get("ops") == trial.get("ops"):
        return text
    index = 0
    hoisted = []
    split = re.compile(r"^([ \t]+)var (\w+): ([^\n=;]+);\n\1\2 = ([^\n]*);\n", re.M)
    joined = split.sub(r"\1var \2: \3 = \4;\n", text)

    def replace(m):
        nonlocal index
        pad, src_name = m["pad"], m["src"]
        first = m["first"]
        if not first.startswith("var "):
            # A target list declared outside the group moves into its block.
            name = first.split(" = ")[0]
            declared = re.search(r"^[ \t]+var " + name + r": (Array<String>);\n", joined, re.M)
            if not declared or len(re.findall(_BARE + name + r"\b", _outer(joined))) != 3:
                return m[0]
            first = f"var {name}: {declared[1]} = " + first.split(" = ", 1)[1]
            hoisted.append(declared[0])
        lines = first + textwrap.dedent(m["decls"])
        source = re.search(r"^var " + src_name + r"[^\n]*\n", lines, re.M)
        if not source:
            return m[0]
        lines = source[0] + lines[: source.start()] + lines[source.end() :]
        anim = m["anim"] or f"groupAnim{index}"
        index += 1
        head = f"var {anim}: AnimManager = this.spr.get_anim();\n"
        loop = m["loop"].replace(m["recv"] + ".registerTransition", anim + ".registerTransition")
        deeper = pad + "    "
        return (
            f"{pad}{{\n"
            + textwrap.indent(head + lines, deeper)
            + textwrap.indent(loop, "    ")
            + f"{pad}}}\n"
        )

    grouped = _TRANSITIONS.sub(replace, joined)
    for line in hoisted:
        grouped = grouped.replace(line, "", 1)
    return grouped if index else text


_PARENT_RULES = (
    loop_condition,
    explicit_frame,
    scalar_cell,
    length_bound,
    loop_binding,
    sheet_walk,
    empty_scalar_array,
    transition_groups,
    erased_element,
)


def inline_helpers(src, module):
    """Turn every generated helper use back into the lexical function literal.

    A bytecode closure built from a source literal has an unnamed target, while
    a delegate to a named helper adds a frame and an explicit environment.
    """
    if "__anon_" not in src:
        return src
    declarations = {}
    for decl in _DECL.finditer(module):
        declarations[decl[1]] = None if decl[1] in declarations else decl.groups()
    # Outermost first; nested delegates appear in the next round.
    for _ in range(8):
        edits, limit = [], 0
        for m in _SITE.finditer(src):
            if m.start() < limit or not (m["name"] or m["bound"] or m["value"]):
                continue
            if edit := _lambda(src, m, declarations):
                edits.append(edit)
                limit = edit[1]
        if not edits:
            break
        for start, end, literal in reversed(edits):
            src = src[:start] + literal + src[end:]
    return src


def recover(src, original, trial, module=""):
    """Propose a lexical callback form from paired parent and closure snapshots.

    Snapshots map `ops`, `regs`, `type` and `children` (site to snapshot). The
    module text is only needed while the trial still delegates to lifted helpers;
    rebuild after that step before applying the closure rules.
    """
    inline = inline_helpers(src, module)
    if inline != src:
        return inline
    # Child rules pair literals by position, so they run before parent edits.
    src = _walk(src, original, trial, _CHILD_RULES, False)
    for rule in _PARENT_RULES:
        src = rule(src, original, trial)
    return src
