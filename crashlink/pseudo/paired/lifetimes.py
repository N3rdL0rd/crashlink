"""Move single-use expressions to the receiver/argument boundary indicated by the bytecode."""

import re

_POS = re.compile(
    r"^( +)if \(([\w.]+\.spr) != null\) \{\n\1    (\w+) = \2\.([xy]);\n\1} else \{\n\1    \3 = (\([\w.]+ \+ [\w.]+\) \* [\d.]+);\n\1}\n",
    re.M,
)


def positions(s, a, b):
    if ".spr != null" not in s or b.count("Mov.") <= a.count("Mov."):
        return s
    drop = []
    for m in reversed(list(_POS.finditer(s))):
        pad, obj, name, axis, expr = m.groups()
        decl = "    var " + name + ": Float;\n"
        if s.count(decl) != 1 or len(re.findall(r"\b" + name + r"\b", s)) != 4:
            continue
        after = s[m.end() :]
        t = re.search(r"\b" + name + r"\b", after)
        if not t or "\n" in after[: t.start()]:
            continue
        line = after[: t.start()]
        if not re.fullmatch(
            r" +(?:var \w+: Float = |[\w.]+\((?:[\w.]+, )*|[\w.]+\(\([^;\n]*?\), )",
            line,
        ):
            continue
        inline = f"({obj} != null ? {obj}.{axis} : {expr})"
        s = s[: m.start()] + line + inline + after[t.end() :]
        drop.append(decl)
    for decl in drop:
        s = s.replace(decl, "", 1)
    return s


def staging(s, a, b):
    # Preserve the receiver lifetime for call chains with a distinct result register.
    if "rtPairedNode" in s or ".set_parent(" not in s or ".createNode(" not in s:
        return s
    pattern = r"^Call2\. (r\d+)\. [\w.]+\.set_parent\. (r\d+)\. r\d+$"
    original = re.findall(pattern, a, re.M)
    rebuilt = re.findall(pattern, b, re.M)
    if len(original) != len(rebuilt):
        return s
    flags = [left != r and x == y for (left, r), (x, y) in zip(original, rebuilt)]
    calls = list(re.finditer(r"\.set_parent\(", s))
    if len(flags) != len(calls):
        return s
    for hit, m in reversed(list(zip(flags, calls))):
        if not hit:
            continue
        j = s.rfind("\n", 0, m.start()) + 1
        receiver = re.fullmatch(r"( +)((?:super|this)\.createNode\([^;\n]+\))", s[j : m.start()])
        if not receiver:
            continue
        pad, value = receiver.groups()
        name = "rtPairedNode" + str(j)
        s = s[:j] + pad + "var " + name + " = " + value + ";\n" + pad + name + s[m.start() :]
    return s


def recover(s, a, b):
    s = staging(positions(s, a, b), a, b)
    if "rtAudioLoader" in s:
        return s
    # Inline one-shot loads after explicitly evaluating the loader.
    if "get_loader\nNullCheck." in a:
        pat = r'^( +)var (\w+): [\w.]+ = \(cast ([\w.]+\.get_loader\(\))(\.loadCache\("[^"\n]+", [\w.]+\) : [\w.]+\));\n\1(\w+\.\w+\()\2, '

        def sub(m):
            if len(re.findall(r"\b" + m[2] + r"\b", s)) != 2:
                return m[0]
            name = "rtAudioLoader" + str(m.start())
            return f"{m[1]}var {name} = {m[3]};\n{m[1]}{m[5]}(cast {name}{m[4]}, "

        s = re.sub(pat, sub, s, flags=re.M)
    return s
