"""Materialize the callback argument of an inlined rounded timer update.

The source-preserving text transform is opt-in. All proposals require
full recompilation and comparison before adoption.
"""

from __future__ import annotations

import re

_GUARD = re.compile(r"^( +)if \(null != null\) \{$")
_BIND = re.compile(r"^(?:var )?(\w+)(?:: [\w.]+)? = (\w+\._getCdObject\([^;]+\));$")
_TIMER = re.compile(r"^( +)((?:var )?(\w+)(?:: Float)? = )Math\.ffloor\((.+) \* 1000\.0\) / 1000\.0;$")


def recover(src, orig, rebuilt, pseudo):
    """Propose an explicit null callback only when a closure call disappeared."""
    if not rebuilt or "rtInlineCallback" in src or "(null : () -> Dynamic)();" not in src:
        return src

    def missed(ops):
        return sum(bool(re.fullmatch(r"CallClosure\. r\d+\. r\d+\. \[\]", op)) for op in ops)

    if missed(orig) <= missed(rebuilt):
        return src
    lines = src.split("\n")
    for i, line in enumerate(lines):
        m = _GUARD.fullmatch(line)
        if not m or i + 10 >= len(lines):
            continue
        pad = m[1]
        if lines[i + 2].strip() != "(null : () -> Dynamic)();" or lines[i + 3] != pad + "    } else {":
            continue
        bind = _BIND.fullmatch(lines[i + 4].strip())
        if not bind or lines[i + 8].strip() != bind[1] + ".cb = null;" or lines[i + 10] != pad + "}":
            continue
        for j in range(i - 1, max(-1, i - 35), -1):
            timer = _TIMER.fullmatch(lines[j])
            if not timer:
                continue
            p, lhs, name, expr = timer.groups()
            if pad != p + "    " or lines[i + 1].strip() != "if (" + name + " <= 0.0) {":
                break
            lookup = _BIND.fullmatch(lines[j + 1].strip())
            if not lookup or lookup[2] != bind[2]:
                break
            slot = "rtInlineCallback" + str(i)
            stage = slot + "Time"
            if stage in src:
                break
            # Preserve evaluation order and the register shared with the callback.
            lines[j] = (
                f"{p}var {stage}:Float = {expr};\n{p}var {slot}:Void->Void = null;\n{p}{lhs}Math.ffloor({stage} * 1000.0) / 1000.0;\n{p}{stage} = {name};"
            )
            lines[i] = f"{pad}if ({slot} != null) {{"
            lines[i + 1] = f"{pad}    if ({stage} <= 0.0) {{"
            lines[i + 2] = f"{pad}        {slot}();"
            lines[i + 8] = f"{pad}        {bind[1]}.cb = {slot};"
            break
    return "\n".join(lines)
