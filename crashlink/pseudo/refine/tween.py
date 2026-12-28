"""Recognize adjacent generated getter/setter blocks before adapter lowering."""

import re

_PAIR = re.compile(
    r"^( +)(?:var )?(\w+)(?:: \(Void -> Dynamic\))? = \(\) -> ([^{};\n]+);\n"
    r"\1(?:(?P<inline>var )|if \(\2 == null\) \{\n\1    )(?P<read>\w+)"
    r"(?(inline): \(Void -> Float\) = \(\2 == null \? null : \(\) -> cast\(\2\(\), Float\)\);"
    r"| = null;\n\1} else \{\n\1    (?P=read) = \(\) -> cast\(\2\(\), Float\);\n\1})\n"
    r"\1(?:var )?(?P<setter>\w+)(?:: \(\(Dynamic\) -> Void\))? = (?:\((\w+)\) -> ([^{};\n]+)|"
    r"(function\(\w+: Dynamic\) \{\n(?:[^{}\n]*\n){1,12} *}));\n"
    r"\1(?P<write>\w+) = (?P=setter);\n\1((?:(?:var )?[\w.]+(?:: [\w.]+)? = |return )?)"
    r"([\w.]+)\((\w+, )?(?P=read), (?P=write), (.*)\);$",
    re.MULTILINE,
)


def recover(s, a, b):
    if "Void -> Dynamic" not in s or "Tweenie." not in "\n".join(a):
        return s
    if sum(x.startswith("InstanceClosure.") for x in b) <= sum(x.startswith("InstanceClosure.") for x in a):
        return s

    def lift(m):
        pad, g, val, _, r, setter, arg, rhs, block, dest, prefix, call, owner, tail = m.groups()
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
        if block is None:
            block = f"function({arg}:Dynamic) {{ {rhs}; }}"
        rest = s[m.end() :]
        for name in (g, r, setter, dest):
            token = re.compile(r"\b" + name + r"\b")
            if any(token.search(expr) for expr in (val, block, prefix, call, tail)):
                return m[0]
            next_use = token.search(rest)
            if next_use and not (
                rest[: next_use.start()].endswith("var ") or rest[next_use.end() :].startswith(" = ")
            ):
                return m[0]
        return f"{pad}{prefix}{call}(function():Dynamic {{ return {val}; }}, {block}, {tail});"

    return _PAIR.sub(lift, s)
