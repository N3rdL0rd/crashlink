"""Recover repeated DecisionHelper predicates when temporaries were hoisted."""

import re

from . import helper_loops

_LOOP = re.compile(
    r"^( +)var (\w+): Int = (\w+)\.elementsCount;\n"
    r"\1for \((\w+) in 0\.\.\.\2\) \{\n"
    r"\1    if \(!\3\.all\[\4\]\.out\) \{\n"
    r"\1        (\w+) = \3\.all\[\4\];\n",
    re.MULTILINE,
)


def _replace(m, body, element, aliases):
    pad, bound, helper, idx, first = m.groups()
    access = f"{helper}.all[{idx}]"
    pred = re.fullmatch(
        rf"{pad}        (\w+) = {first}\.item;\n"
        rf"([\s\S]*?)^{pad}        (\w+) = ([^;\n]+);\n"
        rf"{pad}    }} else {{\n{pad}        \3 = false;\n"
        rf"{pad}    }}\n{pad}    if \(\3\) {{\n"
        rf"{pad}        {re.escape(access)}\.out = true;\n{pad}    }}",
        body,
        re.MULTILINE,
    )
    if pred:
        name, statements, flag, expr = pred.groups()
        if statements.count("{") != statements.count("}") or re.search(
            rf"\b(?:{first}|{idx}|{flag}|{bound}|super|return)\b", statements + expr
        ):
            return None
        block = "\n".join(line[4:] for line in statements.split("\n"))
        return f"{pad}{helper}.remove(function({name}) {{\n{block}{pad}    return {expr};\n{pad}}});"
    score = re.fullmatch(
        rf" +(\w+) = {first}\.score;\n +(\w+) = {re.escape(access)};\n"
        rf"(?: +(\w+) = \2\.item;\n)? +{first}\.score = \1 \+ ([^;\n]+);\n{pad}    }}",
        body,
    )
    if score:
        _, second, param, expr = score.groups()
        name = param or aliases.get(second)
        if not name:
            return None
        expr = expr.replace(f"({second}.item : {element})", name)
        if name not in expr or re.search(rf"\b(?:{first}|{second}|{idx}|{bound}|super)\b", expr):
            return None
        if expr.startswith("(") and expr.endswith(")") and expr.count("(") == 1:
            expr = expr[1:-1]
    elif re.fullmatch(
        rf" +{first}\.item;\n +(\w+) = {re.escape(access)};\n"
        rf" +\1\.score \+= Math\.random\(\);\n{pad}    }}",
        body,
    ):
        name = aliases.get(first)
        expr = "Math.random()"
        if not name:
            return None
    else:
        return None
    return f"{pad}{helper}.score(function({name}) return {expr});"


def recover(source, original):
    """Keep the filter and score loops together. Skip a partially understood chain."""
    if source.count(".elementsCount;") < 2 or source.count("new tool.DecisionHelper(") != 1:
        return source
    element = helper_loops.element_type(original["ops"], original["regs"])
    if not element:
        return source
    aliases = {}

    def dead(m):
        name, base, field = m.groups()
        if len(re.findall(r"\b" + name + r"\b", source)) != 2 or not re.search(
            r"^ +var " + name + r": [^;\n]+;$", source, re.MULTILINE
        ):
            return m[0]
        if field == "item":
            aliases[base] = name
        return ""

    updated = re.sub(r"^ +(\w+) = (?:cast )?(\w+)\.(all|item|affects);\n", dead, source, flags=re.MULTILINE)
    updated = helper_loops.fold(updated, element)
    updated = updated.replace("DecisionElement<Dynamic>", f"DecisionElement<{element}>")
    loops = list(_LOOP.finditer(updated))
    if not loops or len(loops) != updated.count(".elementsCount;"):
        return source
    for m in reversed(loops):
        end = updated.find("\n" + m[1] + "}\n", m.end())
        if end < 0:
            return source
        text = _replace(m, updated[m.end() : end], element, aliases)
        if text is None:
            return source
        updated = updated[: m.start()] + text + updated[end + len(m[1]) + 2 :]
    return updated


def _split_filter(source, element):
    """The predicate may use an intermediate boolean before writing .out."""
    start = re.search(
        r"^( +)var (\w+): Int = (\w+)\.elementsCount;\n\1for \((\w+) in 0\.\.\.\2\) \{\n"
        r"\1    var (\w+): Bool;\n\1    if \(!\3\.all\[\4\]\.out\) \{\n"
        r"\1        var (\w+): tool\.DecisionHelper\.DecisionElement<Dynamic>;\n"
        r"\1        \6 = \3\.all\[\4\];\n\1        var (\w+): Dynamic;\n"
        r"\1        \7 = \6\.item;\n\1        var (\w+): " + re.escape(element) + r";\n"
        r"\1        \8 = \6\.item;\n",
        source,
        re.MULTILINE,
    )
    if not start:
        return source
    pad, bound, helper, idx, flag, rec, dead, param = start.groups()
    tail = (
        f"\n{pad}    }} else {{\n{pad}        {flag} = false;\n{pad}    }}\n"
        f"{pad}    if ({flag}) {{\n{pad}        {helper}.all[{idx}].out = true;\n{pad}    }}\n{pad}}}"
    )
    end = source.find(tail, start.end())
    if end < 0:
        return source
    inner = source[start.end() : end]
    if inner.count("{") != inner.count("}") or re.search(
        rf"\b(?:{idx}|{rec}|{dead}|{bound}|super|return)\b", inner
    ):
        return source
    inner, n = re.subn(rf"^( +){flag} = ([^;\n]+);$", r"\1return \2;", inner, flags=re.MULTILINE)
    if not n or re.search(rf"\b{flag}\b", inner):
        return source
    body = "\n".join(line[4:] for line in inner.splitlines())
    return (
        source[: start.start()]
        + f"{pad}{helper}.remove(function({param}) {{\n{body}\n{pad}}});"
        + source[end + len(tail) :]
    )


def _direction(match):
    pad, helper, param, owner, _, actor, out, other, inner, yes, no = match.groups()
    if {actor, other} != {owner, param} or "trSelf" in match[0]:
        return match[0]
    if (
        "? -1 : 1);" not in inner
        or any(c in inner for c in ("{", "}", "return", "//", "/*"))
        or not all(a + "." + k in inner for a in (actor, other) for k in ("cx", "xr"))
        or not inner.strip().splitlines()[-1].strip().startswith(out + " = ")
    ):
        return match[0]
    a, b = ("trSelf", param) if actor == owner else (param, "trSelf")
    test = f"({b} == null ? {a}.dir : (({a}.cx + {a}.xr) * 24.0 > ({b}.cx + {b}.xr) * 24.0 ? -1 : 1))"
    return (
        f"{pad}{helper}.score(function({param}) {{\n{pad}    var trSelf = this.owner;\n"
        f"{pad}    return {a}.dir == {test} ? {yes} : {no};\n{pad}}});"
    )


def _affect(match):
    pad, helper, param, _, _out, first, _, second, penalty = match.groups()
    return (
        f"{pad}{helper}.score(function({param}) return ({param}.affects[{first}].length > 0 || "
        f"{param}.affects[{second}].length > 0) ? {penalty} : 0.0);"
    )


def scoring(source, original):
    """Preserve callback evaluation order in typed filter and score chains."""
    if source.count("new tool.DecisionHelper(") != 1 or source.count(".elementsCount;") < 2:
        return source
    element = helper_loops.element_type(original["ops"], original["regs"])
    if not element:
        return source
    folded = helper_loops.fold(source, element)
    src = _split_filter(folded, element)
    if src == folded:
        return source
    src, n = re.subn(
        r"^( +)(\w+)\.score\(function\((\w+)\) \{\n\1    var (\w+): Entity;\n\1    \4 = this\.owner;\n"
        r"\1    var (\w+): Int;\n\1    \5 = (\w+)\.dir;\n\1    var (\w+): Int;\n"
        r"\1    if \((\w+) == null\) \{\n\1        \7 = \6\.dir;\n\1    \} else \{\n"
        r"((?:\1        [^\n]+\n){10,20})\1    \}\n"
        r"\1    return \5 == \7 \? ([-\d.]+) : ([-\d.]+);\n\1\}\);$",
        _direction,
        src,
        flags=re.MULTILINE,
    )
    if not n:
        return source
    src = re.sub(
        r"^( +)(\w+)\.score\(function\((\w+)\) \{\n\1    var (\w+): Array<Dynamic>;\n"
        r"\1    \4 = \3\.affects;\n\1    var (\w+): Float;\n"
        r"\1    if \(\3\.affects\[(\d+)\]\.length <= 0\) \{\n"
        r"\1        var (\w+): Array<Dynamic>;\n\1        \7 = \3\.affects;\n"
        r"\1        \5 = \(\3\.affects\[(\d+)\]\.length > 0 \? ([-\d.]+) : 0\.0\);\n"
        r"\1    \} else \{\n\1        \5 = \9;\n\1    \}\n\1    return \5;\n\1\}\);$",
        _affect,
        src,
        flags=re.MULTILINE,
    )
    return _distance(src, element)


def _distance(source, element):
    """Separate the squared distance from a shared float used later by reference."""
    if "trDistanceSq" in source:
        return source
    head = re.search(
        r"^( +)var (\w+): Int = (\w+)\.elementsCount;\n\1for \((\w+) in 0\.\.\.\2\) \{\n"
        r"\1    if \(!\3\.all\[\4\]\.out\) \{\n"
        r"\1        var (\w+): tool\.DecisionHelper\.DecisionElement<Dynamic>;\n"
        r"\1        \5 = \3\.all\[\4\];\n\1        var (\w+): Float;\n\1        \6 = \5\.score;\n"
        r"\1        var (\w+): tool\.DecisionHelper\.DecisionElement<Dynamic>;\n"
        r"\1        \7 = \3\.all\[\4\];\n\1        var (\w+): Dynamic;\n"
        r"\1        \8 = \7\.item;\n\1        var (\w+): " + re.escape(element) + r";\n"
        r"\1        \9 = \7\.item;\n",
        source,
        re.MULTILINE,
    )
    if not head:
        return source
    pad, bound, helper, idx, rec, score, tmp, dead, param = head.groups()
    tail = re.compile(
        rf"^({pad}        )    (\w+) = Math\.sqrt\((\w+)\);\n{pad}        }}\n"
        rf"\1\3 = {score} \+ (-\2 \* [\d.]+);\n"
        rf"\1{rec}\.score = {score} \+ \4;\n{pad}    }}\n{pad}}}$",
        re.MULTILINE,
    ).search(source, head.end())
    if not tail:
        return source
    _, distance, square, expr = tail.groups()
    body = source[head.end() : tail.start()]
    if (
        body.count(param + " == null") != 2
        or body.count(square + " = ") != 2
        or body.count("{") - body.count("}") != 1
        or re.search(rf"\b(?:return|super|{bound}|{idx}|{rec}|{score}|{tmp}|{dead})\b", body)
    ):
        return source
    body = re.sub(rf"\b{square}\b", "trDistanceSq", body)
    decl = f"var {distance}: Float;"
    if body.count(decl) != 1:
        return source
    body = body.replace(decl, decl + "\n" + pad + "        var trDistanceSq: Float;")
    text = (
        f"{pad}{helper}.score(function({param}) {{\n"
        + body[4:]
        + f"{pad}            {distance} = Math.sqrt(trDistanceSq);\n{pad}        }}\n"
        f"{pad}        return {expr};\n{pad}}});"
    )
    return source[: head.start()] + text + source[tail.end() :]
