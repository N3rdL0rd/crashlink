"""Recognize adjacent generated getter/setter blocks before adapter lowering."""

import re

_PAIR = re.compile(
    r"^( +)(?:var )?(\w+)(?:: \(Void -> Dynamic\))? = \(\) -> ([^{};\n]+);\n"
    r"\1if \(\2 == null\) \{\n\1    (\w+) = null;\n\1} else \{\n"
    r"\1    \4 = \(\) -> cast\(\2\(\), Float\);\n\1}\n"
    r"\1(?:var )?(\w+)(?:: \(\(Dynamic\) -> Void\))? = (?:\((\w+)\) -> ([^{};\n]+)|"
    r"(function\(\w+: Dynamic\) \{\n(?:[^{}\n]*\n){1,12} *}));\n"
    r"\1(\w+) = \5;\n\1((?:(?:var )?[\w.]+(?:: [\w.]+)? = |return )?)"
    r"([\w.]+)\((\w+, )?\4, \9, (.*)\);$",
    re.MULTILINE,
)


def recover(s, a, b):
    if "Void -> Dynamic" not in s or "Tweenie." not in "\n".join(a):
        return s
    if sum(x.startswith("InstanceClosure.") for x in b) <= sum(x.startswith("InstanceClosure.") for x in a):
        return s

    def lift(m):
        pad, g, val, r, setter, arg, rhs, block, dest, prefix, call, owner, tail = m.groups()
        # Receiver is a plain, already-evaluated local. All adapter
        # temporaries must be private to the adjacent statements.
        if len({g, r, setter, dest}) != 4:
            return m[0]
        if call.endswith(".inlineL357") and owner:
            items = tail.split(", ")
            if len(items) != 3:
                return m[0]
            call = owner[:-2] + ".create_"
            tail = ", ".join(items[:2] + ["null", items[2]])
        elif owner or not call.endswith((".create_", ".terminate_")):
            return m[0]
        end = s.find("\n" + pad[:-4] + "}", m.end()) if len(pad) > 4 else len(s)
        rest = s[m.end() : end]
        for name in (g, r, setter, dest):
            next_use = re.search(r"\b" + name + r"\b", rest)
            if next_use and not (
                rest[: next_use.start()].endswith("var ") or rest[next_use.end() :].startswith(" = ")
            ):
                return m[0]
        if block is None:
            block = f"function({arg}:Dynamic) {{ {rhs}; }}"
        return f"{pad}{prefix}{call}(function():Dynamic {{ return {val}; }}, {block}, {tail});"

    return _PAIR.sub(lift, s)
