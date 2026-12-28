"""Recover typed null initializers when a paired build introduced checked casts."""

import re

# Only consider the generated block of simple local declarations at entry.
_DECL = re.compile(
    r"\s*var [A-Za-z_]\w*:\s*([\w.]+(?:<[^;{}=]+>)?)(?: = "
    r'(cast null|null|false|true|""|-?\d+(?:\.\d+)?))?;\s*'
)


def _null_casts(ops):
    return sum(
        1
        for src, dst in zip(ops, ops[1:])
        if src.startswith("Null. r") and dst.startswith("SafeCast. r") and dst.rsplit(". ", 1)[-1] == src[6:]
    )


def recover(body, original, rebuilt):
    """Offer a paired-source candidate for recompilation and strict verification.

    Retain the null initializer itself. A catch or another path may read the
    local before the assignment that usually replaces the initial value.
    """
    if " = cast null;" not in body or _null_casts(original):
        return body
    lines = body.splitlines(keepends=True)
    if not lines or "function " not in lines[0] or not lines[0].rstrip().endswith("{"):
        return body
    found = []
    for i, line in enumerate(lines[1:], 1):
        decl = _DECL.fullmatch(line)
        if not decl:
            break
        if decl[2] == "cast null":
            if decl[1] in {"Int", "Float", "Bool", "UInt", "Void", "Dynamic"}:
                return body
            found.append(i)
    if not found or len(found) != _null_casts(rebuilt):
        return body
    for i in found:
        lines[i] = lines[i].replace(" = cast null;", " = null;")
    return "".join(lines)
