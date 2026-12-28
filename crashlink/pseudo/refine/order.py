"""Recover comparison operand order, conditional polarity and override bindings."""

import re

# Haxe canonicalizes x > y to a less-than jump on (y,x), but emits
# operand *evaluation* in source order. Require that ordering in the trace.
_COORD = re.compile(r"\((\w+)\.(c[xy]) \+ \1\.([xy]r)\) \* (\d+\.0) < \(this\.\2 \+ this\.\3\) \* \4")
_SCALE = r"ToSFloat [A-Za-z]+ Add Float Mul "
_BEFORE = re.compile("GetThis " + _SCALE + "(?:NullCheck )?Field " + _SCALE + "JNotLt")
_AFTER = re.compile("Field " + _SCALE + "GetThis " + _SCALE + "JNotLt")
_GUARD = re.compile(r"if \((\w+) == null \|\| (\w+) >= \1\.(\w+)\) \{")


def recover(s, a, b, module):
    x, y = [" ".join(row.partition(".")[0] for row in rows) for rows in (a, b)]
    if " < (this." in s:
        count = len(_COORD.findall(s))
        if count and count <= len(_BEFORE.findall(x)) and count <= len(_AFTER.findall(y)):
            s = _COORD.sub(r"(this.\2 + this.\3) * \4 > (\1.\2 + \1.\3) * \4", s)
    if " >= " in s:
        count = len(_GUARD.findall(s))
        if (
            count
            and count <= x.count("JSLt") - y.count("JSLt")
            and count <= y.count("JNotGte") - x.count("JNotGte")
        ):
            s = _GUARD.sub(r"if (!(\1 != null && \2 < \1.\3)) {", s)
    return s


_INSTALL = re.compile(r"InstanceClosure\. r\d+\. [\w.$]+\.(\w+)\. r0")
_OVERRIDE = re.compile(
    r"^    public override dynamic function (\w+)\([^\n]* \{\n.*?^    }$",
    re.MULTILINE | re.DOTALL,
)


def overrides(text, a, b):
    """Restore the constructor's implicit binding order for inherited slots."""

    def installed(rows):
        return [m[1] for op in rows if (m := _INSTALL.fullmatch(op))]

    wanted, current = installed(a), installed(b)
    if wanted == current or sorted(wanted) != sorted(current) or len(set(current)) != len(current):
        return text
    members = list(_OVERRIDE.finditer(text))
    if [m[1] for m in members] != current:
        return text
    if any(text[: m.start()].rstrip().split("\n")[-1].strip().startswith("@") for m in members):
        return text
    blocks = {m[1]: m[0] for m in members}
    for m, name in reversed(list(zip(members, wanted))):
        text = text[: m.start()] + blocks[name] + text[m.end() :]
    return text
