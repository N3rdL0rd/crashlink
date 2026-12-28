"""Restore negated short-circuit float conditions using paired HL traces.

Recompilation and independent comparison are required before keeping proposals.
"""

import re

_COND = re.compile(
    r"^(?P<indent>[ \t]*)if \((?P<object>[A-Za-z_]\w*) == null \|\| "
    r"(?P<limit>[A-Za-z_]\w*) >= (?P=object)\.(?P<field>[A-Za-z_]\w*)"
    r" \|\| !(?P<flag>true|false)\) \{$",
    re.MULTILINE,
)


def _guards(ops, negated):
    """Collect guards with exactly one field read and a short-circuited literal."""
    for i in range(len(ops) - 5):
        if not ops[i].startswith("JNull. "):
            continue
        head, check, field, cmp, store, branch = (op.split(". ") for op in ops[i : i + 6])
        if (len(head), len(check), len(field), len(cmp), len(store), len(branch)) != (
            3,
            2,
            4,
            4,
            3,
            3,
        ):
            continue
        if (
            head[2] != "5"
            or check != ["NullCheck", head[1]]
            or field[0] != "Field"
            or field[2] != head[1]
            or cmp != ["JNotLt" if negated else "JSGte", cmp[1], field[1], "2"]
            or store[0] != "Bool"
            or store[2] not in ("True", "False")
            or branch[0] != ("JTrue" if negated else "JFalse")
            or branch[1] != store[1]
            or not branch[2].isdecimal()
            or int(branch[2]) == 0
        ):
            continue
        yield field[3], (store[2] == "True") == negated


def transform(body: str, orig: list[str], rebuilt: list[str]) -> str:
    """Propose !(x != null && value < x.field && flag) only for paired evidence."""
    matches = list(_COND.finditer(body))
    if not matches:
        return body
    target = list(_guards(orig, True))
    if target != list(_guards(rebuilt, False)) or [f for _, f in target] != [
        m["flag"] == "true" for m in matches
    ]:
        return body

    def rewrite(m):
        obj = m["object"]
        return f"{m['indent']}if (!({obj} != null && {m['limit']} < {obj}.{m['field']} && {m['flag']})) {{"

    return _COND.sub(rewrite, body)
