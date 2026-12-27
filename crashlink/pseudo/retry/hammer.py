"""Recover captured loop bounds and nested inline defaults inside delayed callbacks."""

import re

from ..paired import visuals

_BOUND = re.compile(
    r"^( +)var (\w+): Null<Int> = ([\w.]+);\n\1for \((\w+) in 0\.\.\.cast\(\2, Int\)\) \{", re.M
)
_ALIAS = re.compile(r"^( +)(\w+) = this;\n\1\w+ = \2\.(\w+);\n(\1[^\n]*)\2\.\3([^(\n]*;)$", re.M)
_CLASS = re.compile(
    r"^( +)if \((\w+) != hl\.types\.ArrayBase\) \{\n\1    if \(\2 != String\) \{\n"
    r"\1        (\w+ = 0\.0;)\n\1    } else \{\n\1        ([^\n]+;)\n\1    }\n\1} else \{\n"
    r"((?:\1    [^\n]+\n){1,65})\1}$",
    re.M,
)
_FLAG = re.compile(
    r"^( +)if \(!false && !([\w.]+)\) \{\n((?:\1    [^\n]+\n){1,25})"
    r"\1} else \{\n\1    (\w+ = \w+\[0\];)\n\1}$",
    re.M,
)


def _range(m):
    pad, _, _, name = m.groups()
    counter = "rtIndex" + str(m.start())
    if counter in m.string:
        return m[0]
    return f"{pad}var {counter} = 0;\n{m[0].splitlines()[0]}\n{pad}while ({counter} < cast({m[2]}, Int)) {{\n{pad}    var {name} = {counter}++;"


def _inline_defaults(body, child):
    trace = "\n".join(child.get("ops", []))
    capture = re.findall(r"\nNull\. r(\d+)\nBool\. r\d+\. False\nJNotNull\.", trace)
    if len(capture) != 1 or body.count("null.seed") != 4 or body.count("if (null == null)") != 2:
        return body
    slot = int(capture[0])
    if slot >= len(child.get("regs", [])):
        return body
    typ = child["regs"][slot]
    if not re.fullmatch(r"obj:[\w.]+", typ) or "rtRandom" in body:
        return body
    cls = _CLASS.search(body)
    flag = _FLAG.search(body)
    target = re.search(r"^( +)var (\w+): Dynamic = [\w.]+;\n\1if \(\2 == null\)", body, re.M)
    if not cls or not flag or not target or not target.end() < cls.start() < flag.start() < cls.end():
        return body
    pad, var, default, string, array = cls.groups()
    array = _FLAG.sub(r"\1if (rtRandomOff || \2) {\n\1    \4\n\1} else {\n\3\1}", array)
    array = (
        array.replace("if (false)", "if (rtRandomOff)")
        .replace("if (null == null)", "if (rtRandom == null)")
        .replace("null.seed", "rtRandom.seed")
    )
    array = re.sub(
        r"^( +)(\w+) = (\w+) \+ Math\.random\(\) \* \((\w+\[1\]) - \3\);",
        r"\1var rtRandomEnd = \4;\n\1\2 = \3 + Math.random() * (rtRandomEnd - \3);",
        array,
        flags=re.M,
    )
    # Recover one-write values within the expression where each was used.
    # Materializing them across unrelated branches can change allocation of
    # typed local slots and the structure of the generated code.
    local = []
    head = body[: target.start()]
    scope = max(0, head.rfind("-> {"))
    for name in re.findall(r"^ +var (\w+): Float;$", head[scope:], re.M):
        if len(re.findall(r"^ +" + name + r" = ", array, re.M)) != 1:
            continue
        declaration = re.compile(r"^ +var " + name + r": Float;\n", re.M)
        stop = body.find("\n    };", cls.end())
        outside = declaration.sub(
            "", body[scope : cls.start()] + body[cls.end() : stop if stop >= 0 else None]
        )
        if re.search(r"(?<![.\w])" + name + r"\b", outside):
            continue
        array = re.sub(r"^( +)" + name + r" = ", r"\1var " + name + " = ", array, flags=re.M)
        local.append(declaration)
    text = f"{pad}if (hl.types.ArrayBase == {var}) {{\n{array}{pad}}} else if (String == {var}) {{\n{pad}    {string}\n{pad}}} else {{\n{pad}    {default}\n{pad}}}"
    body = body[: cls.start()] + text + body[cls.end() :]
    start = body.index("\n", target.start()) + 1
    before = body[scope:start]
    for declaration in local:
        before = declaration.sub("", before)
    return (
        body[:scope]
        + before
        + f"{target[1]}var rtRandom:{typ[4:]} = null;\n{target[1]}var rtRandomOff = false;\n"
        + body[start:]
    )


_DISTANCE = re.compile(
    r"^( +)(\w+) = ([^;\n]+);\n\1(\w+) = ([^;\n]+);\n\1(\w+) = \2 \* \2 \+ \4 \* \4;", re.M
)


def _scale(m):
    pad, x, a, y, b, out = m.groups()
    factors = re.findall(r"\b(\d+\.\d{8,}) \* ", b)
    if len(factors) != 2 or factors[0] != factors[1]:
        return m[0]
    name = "rtScale" + str(m.start())
    if name in m.string:
        return m[0]
    # Keep the two operands local to the block that computes their magnitude.
    if any("var " + key + ": Float;" not in m.string[: m.start()] for key in (x, y)):
        return m[0]
    stop = m.string.find("\n" + pad[:-4] + "}", m.end())
    if stop < 0 or re.search(r"\b(?:" + x + "|" + y + r")\b", m.string[m.end() : stop]):
        return m[0]
    staged = m[0].replace(factors[0] + " * ", name + " * ")
    for local in (x, y):
        staged = staged.replace(pad + local + " = ", pad + "var " + local + " = ", 1)
    return f"{pad}var {name} = {factors[0]};\n" + staged


def recover(body: str, original: dict, trial: dict) -> str:
    """Use paired evidence from direct and nested callbacks."""
    if not _BOUND.search(body):
        return body
    pairs = []
    for key, child in original.get("children", {}).items():
        other = trial.get("children", {}).get(key, {})
        if (
            not child.get("digest")
            or not other.get("digest")
            or child["digest"] == other["digest"]
            or not other.get("ops")
        ):
            continue
        x, y = child.get("ops", []), other["ops"]
        if not re.search(r"Label\nSafeCast\. [^\n]+\nJSGte\.", "\n".join(x)):
            continue
        if not re.search(r"SafeCast\. [^\n]+\nLabel\nJSGte\.", "\n".join(y)):
            continue
        pairs.append((child, other))
    if len(pairs) != len(_BOUND.findall(body)):
        return body
    body = _BOUND.sub(_range, body)
    for left, right in pairs:
        if sum(row.startswith("Field.") for row in right["ops"]) - sum(
            row.startswith("Field.") for row in left["ops"]
        ) == len(_ALIAS.findall(body)):
            body = _ALIAS.sub(r"\4this.\3\5", body)
        if len(left.get("children", {})) != 1 or len(right.get("children", {})) != 1:
            continue
        c, d = (next(iter(node["children"].values())) for node in (left, right))
        body = visuals.recover(body, c.get("ops", []), d.get("ops", []), "")
        if len(c.get("children", {})) == 1 and len(d.get("children", {})) == 1:
            body = _inline_defaults(body, next(iter(c["children"].values())))
            body = _DISTANCE.sub(_scale, body)
    return body
