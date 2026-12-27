"""Reconstruct an integer range and receiver evaluation in sibling callbacks."""

import re

_INIT = re.compile(r"^( +)(this\.\w+) = cast hl\.types\.ArrayBase\.allocI32\(new hl\.Bytes\(0\), 0\);", re.M)
_RANGE = re.compile(
    r"^( +)var (\w+): Int = (this\.\w+) \+ (\w+);\n"
    r"\1for \((\w+) in \3 - \4\.\.\.\2\) \{",
    re.M,
)
_PRODUCT = re.compile(
    r"^( +)var (\w+): Int = (this\.\w+\.length);\n\1var (\w+): Float = (cast\([\w.]+, Float\));\n"
    r"\1var (\w+): Float = \2 \* \4;",
    re.M,
)
# A copied receiver and argument temporary were both printed with an
# additional field read. Preserve the original order by emitting a call.
_CALL = re.compile(
    r"^( +)(\w+) = this;\n\1\w+ = \2\.(\w+);\n\1(\w+) = \2\.\3\.(\w+);\n"
    r"\1(?:var )?(\w+)(?:: Float)? = (\(\w+ \+ \d+\.\d+\) \* \d+\.\d+);\n"
    r"\1if \(this\.\3 == null\) \{\n\1    (\w+) = null;\n\1} else \{\n"
    r"\1    \8 = this\.\3\.(\w+);\n\1}\n"
    r"\1(\w+) = this;\n\1(?:var )?\w+(?:: Int)? = \10\.(\w+);\n"
    r"\1(?:var )?(\w+)(?:: Float)? = \8\.(\w+\(\w+, )\10\.\11(, null, null\) \* \d+);\n"
    r"\1(\w+) = (\w+);\n\1\w+ = \15\.(\w+);\n"
    r"\1\4\.(\w+)\(\6, \12, cast\(\15\.\17\.(\w+), Float\), (\d+)\);",
    re.M,
)


def _method(m, ops):
    if not any(line.startswith("Call") and "." + m[18] + ". " in line for line in ops):
        return m[0]
    # Each assignment we elide must be dead after the consuming call.
    targets = re.findall(r"^ +(?:var )?(\w+)(?:: \w+)? = ", m[0], re.M)
    tail = m.string[m.end() :].split("\n};", 1)[0]
    if any(re.search(r"(?<![.\w])" + name + r"\b", tail) for name in targets):
        return m[0]

    receiver = f"this.{m[3]}.{m[5]}.{m[18]}"
    arg = f"(this.{m[3]} == null ? null : this.{m[3]}.{m[9]}).{m[13]}this.{m[11]}{m[14]}"
    return f"{m[1]}{receiver}({m[7]}, {arg}, cast({m[16]}.{m[17]}.{m[19]}, Float), {m[20]});"


def _range(body):
    init = _INIT.search(body)
    upper = _RANGE.search(body)
    product = _PRODUCT.search(body)
    if not init or not upper or not product or not init.end() < upper.start() < product.start():
        return body
    if (
        product[3] != init[2] + ".length"
        or init[2] + ".push(" + upper[5] + ");" not in body[upper.end() : product.start()]
    ):
        return body
    for name in (upper[2], product[2], product[4]):
        if len(re.findall(r"(?<!\w\.)\b" + name + r"\b", body[init.start() :])) != 2:
            return body
    product_expr = f"{product[1]}var {product[6]}: Float = {product[3]} * {product[5]};"
    bounds = f"{upper[1]}for ({upper[5]} in {upper[3]} - {upper[4]}...{upper[3]} + {upper[4]}) {{"
    literal = f"{init[1]}{init[2]} = ([] : Array<Int>);"
    return (
        body[: init.start()]
        + literal
        + body[init.end() : upper.start()]
        + bounds
        + body[upper.end() : product.start()]
        + product_expr
        + body[product.end() :]
    )


def recover(body: str, original: dict, trial: dict) -> str:
    """Propose typed range edits and consolidate duplicate reads on call arguments."""
    for k, child in original.get("children", {}).items():
        other = trial.get("children", {}).get(k, {})
        if not child.get("digest") or not other.get("digest") or child["digest"] == other["digest"]:
            continue
        a, b = child.get("ops", []), other.get("ops", [])
        x, y = (" ".join(line.partition(".")[0] for line in part) for part in (a, b))
        if (
            "allocI32." in "\n".join(a)
            and "NullCheck Int Call1 Int Int Call2 SetField" in x
            and "Int Call1 EnumField NullCheck Int Call2 SetField" in y
        ):
            body = _range(body)
        if (
            "Field NullCheck Field NullCheck ToSFloat Float Add Float Mul" in x
            and "Field Field NullCheck Field ToSFloat Float Add Float Mul" in y
        ):
            body = _CALL.sub(lambda match: _method(match, a), body)
    return body
