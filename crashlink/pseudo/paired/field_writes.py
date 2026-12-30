"""Candidate rewrites for expanded compound writes."""

import re
from collections import Counter

from .call_sites import _ID, _mask

_RMW = re.compile(
    rf"^( +)var ({_ID}): (Float|Int) = this\.({_ID});\n\1var ({_ID}): \3 = ([^;{{}}\n]+);\n\1this\.\4 = \2 ([+*-]) \5;$",
    re.MULTILINE,
)


def recover(src, a, b):
    if "this." not in src:
        return src
    hits = list(_RMW.finditer(src))
    if not hits:
        return src

    def slots(lines, op):
        return Counter(t.split(". ")[2] for t in lines if t.startswith(op + ". r0. "))

    def reads(lines):
        return Counter(
            t.split(". ")[3]
            for t in lines
            if t.startswith("Field. ") and len(t.split(". ")) == 4 and t.split(". ")[2] == "r0"
        )

    delta = slots(a, "SetField") - slots(b, "SetField")
    if sum(delta.values()) != len(hits) or delta != reads(a) - reads(b):
        return src
    if sum(t.startswith("SetThis. ") for t in b) - sum(t.startswith("SetThis. ") for t in a) != len(hits):
        return src
    masked = _mask(src)
    tokens = Counter(re.findall(r"\w+", masked))
    if any(
        m[2] == m[5] or tokens[m[2]] != 2 or tokens[m[5]] != 2 or m[0] != masked[m.start() : m.end()]
        for m in hits
    ):
        return src
    return _RMW.sub(lambda m: f"{m[1]}this.{m[4]} {m[7]}= {m[6]};", src)
