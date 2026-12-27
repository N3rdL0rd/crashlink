"""Recover concrete entity arrays from the receiving slot of a class-index lookup."""

import re

_LOOKUP = re.compile(
    r"\((?:cast )?(?:[\w.]+\.inlineL\d+\([\w.]+\.entitiesByClass, \d+\)|[\w.]+\.entitiesByClass\.get\(\d+\)) : Array<Dynamic>\)"
)


def recover(src, orig, rebuilt, pseudo, module=""):
    if "entitiesByClass" not in src or ": Array<Dynamic>)" not in src:
        return src
    if sum(x.startswith("JULt.") for x in orig) <= sum(x.startswith("JULt.") for x in rebuilt) and not any(
        "ArrayDyn.get_length." in x for x in rebuilt
    ):
        return src
    edits = []
    for m in _LOOKUP.finditer(src):
        tail = src[m.end() :]
        typ = None
        if tail.startswith(".length"):
            typ = "Entity"
        elif tail.startswith("[0];"):
            pre = src[: m.start()].split("\n")[-1]
            assign = re.fullmatch(r" *(?:var |this\.)?(\w+)(?:: ([\w.]+))? = ", pre)
            if not assign:
                continue
            typ = assign[2]
            if typ is None:
                text = module if "this." in pre else src
                fields = set(re.findall(r"\bvar " + assign[1] + r": ([\w.]+)[; ]", text))
                if len(fields) == 1:
                    typ = fields.pop()
        if typ and (typ == "Entity" or typ.startswith("en.")):
            edits.append(
                (
                    m.start(),
                    m.end(),
                    re.sub(r"^\((?!cast )(?=[\w.]+\.entitiesByClass\.get)", "(cast ", m[0]).replace(
                        "<Dynamic>", f"<{typ}>"
                    ),
                )
            )
    for a, b, text in reversed(edits):
        src = src[:a] + text + src[b:]
    return src
