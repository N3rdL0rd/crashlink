"""Recover explicit result types for arrows with nested HashLink adapters."""

import re
from collections import Counter
from crashlink.pseudo.refine.callbacks import _adapters


def _pairs(ops, types):
    def target(op):
        r = int(op.split(". ")[1][1:])
        return types[r] if r < len(types) else ""

    return Counter((target(ops[i - 4]), target(ops[i])) for i in _adapters(ops))


_GETTER = re.compile(
    r"^( +)var (\w+): \(Void -> Dynamic\) = \(\) -> ([^{};\n]+);$",
    re.M,
)
_SETTER = re.compile(
    r"^( +)var (\w+): \(\(Dynamic\) -> Void\) = \((\w+)\) -> ([^{};\n]+);$",
    re.M,
)


def transform(body, orig, rebuilt, orig_types, rebuilt_types):
    if " -> Dynamic) = " not in body and "((Dynamic) -> Void) = " not in body:
        return body
    a = _pairs(orig, orig_types)
    b = _pairs(rebuilt, rebuilt_types)
    for pattern, intermediate, endpoint in [
        (_GETTER, "fun()->Dyn", "fun()->F64"),
        (_SETTER, "fun(Dyn)->Void", "fun(F64)->Void"),
    ]:
        if not b[intermediate, endpoint] or b[intermediate, endpoint] != a[intermediate, endpoint]:
            continue
        # A primitive-returning arrow created two adapters where a typed
        # function had only one. Require one matching source site per excess.
        if pattern is _GETTER:
            n = b["fun()->F64", intermediate] - a["fun()->F64", intermediate]
        else:
            n = b["fun(Dyn)->F64", intermediate] - a["fun(Dyn)->F64", intermediate]
        sites = list(pattern.finditer(body))
        if n != len(sites) or a == b:
            continue
        for m in reversed(sites):
            if "->" in m.groups()[-1] or "//" in m[0] or "/*" in m[0]:
                continue
            if pattern is _GETTER:
                old = f"() -> {m[3]}"
                new = f"function():Dynamic {{ return {m[3]}; }}"
            else:
                old = f"({m[3]}) -> {m[4]}"
                new = f"function({m[3]}:Dynamic):Void {{ {m[4]}; }}"
            body = body[: m.start()] + m[0].replace(old, new) + body[m.end() :]
    return body
