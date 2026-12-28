"""Fold inlined loops over a generic helper back into calls that take a lambda.

Haxe inlines both an `inline` method and the function literal passed to it. The
compiled loop therefore no longer shows the call, but two traces remain: `this`
is copied to a register when the literal captures it, and an element read
through the type parameter uses `UnsafeCast`. Neither can be written as a loop
over the helper's fields, so the call has to be restored.

The helper must be declared generic with inline methods in the target project.
Rebuild and compare every proposal.
"""

import re

from .skills import _QUOTED

_ID = r"[A-Za-z_]\w*"
_PATH = rf"{_ID}(?:\.{_ID})*"
_ELEMENT = r"tool\.DecisionHelper\.DecisionElement(?:<[^;=\n]*>)?"
_THIS_ALIAS = re.compile(r"Mov\. r\d+\. r0")
_LOOP = re.compile(
    rf"(?:^(?P<bi> +)var (?P<bound>{_ID}): Int(?: = |;\n +(?P=bound) = )(?P<bh>{_PATH})\.elementsCount;\n)?"
    rf"^(?P<i> +)for \((?P<idx>{_ID}) in 0\.\.\.\(?(?P<limit>{_PATH})\)?\) \{{\n",
    re.M,
)
_FLAG = re.compile(rf" +var (?P<n>{_ID}): Bool;\n")
_NEW = (
    r"(?P<lhs>(?:var {h}(?:: tool\.DecisionHelper(?:<Dynamic>)?)?|{h}) = )"
    r"new tool\.DecisionHelper(?:<[^()\n]*>)?\((?P<arg>[^\n]*)\);"
)


def _mask(src):
    return _QUOTED.sub(lambda m: '"' + "_" * (len(m[0]) - 2) + '"', src)


def _block_end(masked, start):
    depth = 0
    for m in re.compile(r"[{}]").finditer(masked, start):
        depth += 1 if m[0] == "{" else -1
        if depth < 0:
            return m.start()
    return None


def _name(name):
    """A variable, not a member. Unlike `a.b`, the end of `0...b` is a variable."""
    return rf"(?:(?<=\.\.\.)|(?<![\w.])){name}\b"


def _uses(src, name):
    return len(re.findall(_name(name), src))


def _strip_parens(expr):
    """Drop one pair of parentheses that encloses the whole expression."""
    if not expr.startswith("("):
        return expr
    depth = 0
    for i, c in enumerate(_mask(expr)):
        depth += (c == "(") - (c == ")")
        if not depth:
            return expr[1:-1] if i == len(expr) - 1 else expr
    return expr


def _element_type(src, helper):
    types = set(re.findall(rf"\({re.escape(helper)}\.all\[\w+\]\.item : ([^()\n]+?)\)", src))
    types |= set(re.findall(rf"\(cast {re.escape(helper)}\.getBest\(\) : ([^()\n]+?)\)", src))
    typed_copy = (
        rf"var ({_ID}): ([^;=\n]+?)(?: = |;\n +\1 = )(?:untyped )?{re.escape(helper)}\.all\[\w+\]\.item;"
    )
    types |= {m[2] for m in re.finditer(typed_copy, src)}
    types -= {"Dynamic"}
    if types:
        return types.pop() if len(types) == 1 else None
    casts = set(re.findall(rf"cast\({re.escape(helper)}\.all\[\w+\]\.item, (\w+)\)", src))
    if casts:
        return casts.pop() if len(casts) == 1 else None
    result = rf"({_ID}) = (?:cast )?{re.escape(helper)}\.(?:getBest|getRemainingRandom|getScoredRandom)\("
    for name in dict.fromkeys(re.findall(result, src)):
        types |= set(re.findall(rf"\bvar {name}: ([^;=\n]+?)(?: =|;)", src))
    source = re.search(
        rf"\b{re.escape(helper)}(?:: [^=\n]+)? = new tool\.DecisionHelper\(\(cast ({_ID}) : ", src
    )
    if not types and source:
        types |= set(re.findall(rf"\bvar {source[1]}: Array<([^;=\n]+)>(?: =|;)", src))
    types -= {"Dynamic"}
    return types.pop() if len(types) == 1 else None


def _single_result(inner, name):
    """Return the predicate itself when the flag is assigned once, just before its test."""
    whole = re.compile(
        rf"\A +var {name}: Bool;\n(?P<s>[\s\S]*?)^ +{name} = (?P<e>[^\n]+);\n\s*^(?P<t> +if \(){name}\) \{{",
        re.M,
    ).match(inner)
    if not whole or _uses(inner, name) != 3:
        return inner
    return f"{whole['s']}{whole['t']}{whole['e']}) {{" + inner[whole.end() :]


def _drop_dead_reads(src, helper):
    """Remove unread copies of the element list left behind by generic casts."""
    read = re.compile(
        rf"^ +var (?P<n>{_ID}): Array<tool\.DecisionHelper\.DecisionElement(?:<[^;=\n]*>)?>"
        rf"(?: = |;\n +(?P=n) = )(?:cast )?{re.escape(helper)}\.all;\n",
        re.M,
    )
    return read.sub(lambda m: "" if _uses(src, m["n"]) == _uses(m[0], m["n"]) else m[0], src)


def _body(inner, site, param):
    """Statements and closing expression of the original literal, or None."""
    aliases = re.findall(rf"^ +var ({_ID}): {_ELEMENT} = {re.escape(site)};\n", inner, re.M)
    inner = re.sub(rf"^ +var {_ID}: {_ELEMENT} = {re.escape(site)};\n", "", inner, flags=re.M)
    split = re.compile(rf"^ +var ({_ID}): {_ELEMENT};\n +\1 = {re.escape(site)};\n", re.M)
    aliases += split.findall(inner)
    inner = split.sub("", inner)
    for name in aliases:
        inner = re.sub(rf"(?<![\w.]){name}\b", lambda _: site, inner)
    read = r"(?:untyped )?" + re.escape(site) + r"\.item"
    inner = re.sub(rf"\({read} : [^()\n]+?\)|cast\({read}, \w+\)|{read}", param, inner)
    # A named copy of the element is the parameter itself.
    unread = re.compile(rf"^ +var (?P<n>{_ID}): Dynamic(?: = |;\n +(?P=n) = ){param};\n", re.M)
    whole = inner
    inner = unread.sub(lambda m: "" if _uses(whole, m["n"]) == _uses(m[0], m["n"]) else m[0], inner)
    copy = re.compile(rf"^ +var ({_ID})(?:: [^;=\n]+)?(?: = |;\n +\1 = ){param};\n", re.M)
    for name in [m[1] for m in copy.finditer(inner)]:
        if not re.search(rf"(?<![\w.]){name} (?:[-+*/]?=)(?!=)", copy.sub("", inner)):
            inner = re.sub(rf"(?<![\w.]){name}\b", param, copy.sub("", inner, count=1))
    score = re.escape(site) + r"\.score"
    old = re.search(rf"^ +var ({_ID}): Float(?: = |;\n +\1 = ){score};\n", inner, re.M)
    if old and _uses(inner, old[1]) == (3 if ";\n" in old[0][:-2] else 2):
        inner = inner[: old.start()] + inner[old.end() :]
        inner = re.sub(rf"(?<![\w.]){old[1]}\b", lambda _: f"{site}.score", inner)
    tail = re.search(rf"^ +{score} (?:\+= |= {score} \+ )(?P<e>[^\n]+);\n\s*\Z", inner, re.M)
    if tail:
        method, expr = "score", _strip_parens(tail["e"])
    else:
        tail = re.search(
            rf"^(?P<p> +)if \((?P<e>[^\n]+)\) \{{\n +{re.escape(site)}\.out = true;\n\s*\}}\n\s*\Z",
            inner,
            re.M,
        )
        if not tail:
            return None
        method, expr = "remove", tail["e"]
        if expr.startswith("!"):
            rest = expr[1:]
            if re.fullmatch(_PATH, rest) or _strip_parens(rest) != rest:
                method, expr = "keepOnly", _strip_parens(rest)
    statements = inner[: tail.start()]
    if site in statements or site in expr or re.search(r"\b(?:return|continue|break)\b", statements):
        return None
    return method, statements, expr


def _fold(src, helper):
    """Rewrite each loop over one helper that has the shape of an inlined call."""
    src = _drop_dead_reads(src, helper)
    masked, edits = _mask(src), []
    for m in _LOOP.finditer(masked):
        direct = m["limit"] == f"{helper}.elementsCount"
        if not direct and not (m["bh"] == helper and m["bound"] == m["limit"]):
            continue
        end = _block_end(masked, m.end())
        if end is None:
            return None
        site = f"{helper}.all[{m['idx']}]"
        block = src[m.end() : end]
        flag = _FLAG.match(block)
        pre = flag.end() if flag else 0
        guard = re.compile(rf"( +)if \(!{re.escape(site)}\.out(?: && (?P<and>[^\n]+))?\) \{{\n").match(
            block, pre
        )
        if not guard:
            continue
        start = m.end() + guard.end()
        close = _block_end(masked, start)
        if close is None:
            continue
        rest = src[close + 1 : end]
        if flag:
            n, p = flag["n"], guard[1]
            tail = rf"\s*else \{{\n +{n} = false;\n +\}}\n +if \({n}\) \{{\n +{re.escape(site)}\.out = true;\n +\}}\s*"
            if guard["and"] or not re.fullmatch(tail, rest):
                continue
        elif rest.strip():
            continue
        if not direct and _uses(src, m["bound"]) != _uses(m[0], m["bound"]):
            continue
        param = f"element{len(edits) + 1}"
        inner = src[start:close]
        if flag:
            # The guard and the predicate were joined into one Boolean.
            inner = f"{flag[0]}{inner}\n{p}    if ({n}) {{\n{p}        {site}.out = true;\n{p}    }}\n"
            inner = _single_result(inner, n)
        elif guard["and"]:
            inner = f"{guard[1]}    if ({guard['and']}) {{\n{inner}\n{guard[1]}    }}\n"
        found = _body(inner, site, param)
        if not found:
            continue
        # A literal cannot name `super`; the inlined receiver is the same object.
        method, statements, expr = (re.sub(r"\bsuper\.", "this.", part) for part in found)
        begin = m.start("i") if direct else m.start()
        pad = m["i"]
        if statements.strip():
            shift = len(guard[1]) - len(pad)
            body = "".join(line[shift:] if line.strip() else line for line in statements.splitlines(True))
            text = f"{pad}{helper}.{method}(function({param}) {{\n{body}{pad}    return {expr};\n{pad}}});\n"
        else:
            text = f"{pad}{helper}.{method}(function({param}) return {expr});\n"
        edits.append((begin, src.index("\n", end) + 1, text))
    if not edits:
        return None
    for start, stop, text in reversed(edits):
        src = src[:start] + text + src[stop:]
    return src


def fold(src, fallback=None):
    """Restore the element type and lambda calls of each helper built in a method.

    `fallback` is the element type to use when the source does not name one.
    """
    if "tool.DecisionHelper" not in src:
        return src
    for helper in dict.fromkeys(re.findall(rf"({_PATH})\.elementsCount\b", src)):
        element = _element_type(src, helper) or fallback
        out = _fold(src, helper) or src
        declared = re.compile(_NEW.replace("{h}", re.escape(helper)))
        if element and element != "Dynamic" and declared.search(out):

            def typed(m, element=element, helper=helper):
                arg = re.fullmatch(r"\(cast (.+) : Array<Dynamic>\)", m["arg"])
                value = f"(cast {arg[1] if arg else m['arg']} : Array<{element}>)"
                lhs = m["lhs"]
                if lhs.startswith("var "):
                    lhs = f"var {helper}: tool.DecisionHelper<{element}> = "
                return f"{lhs}new tool.DecisionHelper<{element}>({value});"

            out = declared.sub(typed, out)
            out = re.sub(
                rf"^( +var {re.escape(helper)}: tool\.DecisionHelper)<Dynamic>;$",
                lambda m, element=element: f"{m[1]}<{element}>;",
                out,
                flags=re.M,
            )
        src = out
    return src


def element_type(ops, regs):
    """The class the original casts elements to, if it only uses one."""
    found = set()
    for before, op in zip(ops, ops[1:]):
        cast = re.fullmatch(r"UnsafeCast\. r(\d+)\. (r\d+)", op)
        if not cast:
            continue
        read = re.fullmatch(rf"Field\. {cast[2]}\. r(\d+)\. 0", before)
        if read and regs[int(read[1])].endswith("DecisionElement"):
            found.add(regs[int(cast[1])])
        elif re.match(rf"Call\w+\. {cast[2]}\. tool\.DecisionHelper\.get\w+\. ", before):
            found.add(regs[int(cast[1])])
    kind = found.pop() if len(found) == 1 else ""
    return kind[4:] if re.fullmatch(rf"obj:{_PATH}", kind) and kind != "obj:String" else None


def recover(src, orig, rebuilt, pseudo):
    """Propose lambda calls when the original kept a trace of the inlined literal."""
    if ".elementsCount" not in src or not orig or not rebuilt:
        return src

    def casts(ops):
        return sum(op.startswith("UnsafeCast. ") for op in ops)

    captured = any(_THIS_ALIAS.fullmatch(op) for op in orig[:3])
    if not captured and casts(orig) <= casts(rebuilt):
        return src
    return fold(src)
