"""Remove artificial empty-string initializers before enum payload dispatch."""

import re

_DECL = re.compile(r'^    var (\w+): String = "";\n', re.M)
_SWITCH = re.compile(
    r"^( +)switch \([\w.]+\) \{\n((?:\1    case \w+(?:\(\w+\))?:\n\1        \w+ = \w+;\n){2,})\1\}$",
    re.M,
)
_ARM = re.compile(r"case \w+(?:\((\w+)\))?:\n +(?P<dest>\w+) = (\w+);")


def _covered(src, name, pos, switches):
    """Require every read to be in the same scope after a complete payload selection."""
    token = re.compile(r"\b" + re.escape(name) + r"\b")
    end = pos
    found = False
    for match in switches:
        if match.start() < pos:
            continue
        arms = _ARM.findall(match[2])
        if not arms or not all(dst == name and rhs == (arg or "null") for arg, dst, rhs in arms):
            continue
        if not any(arg for arg, _, _ in arms):
            continue
        if match.start() > end and token.search(src, end, match.start()):
            return False
        found = True
        # Ignore reads after the assignment only until this block exits.
        close = re.search(r"\n {0," + str(len(match[1]) - 1) + r"}\S", src[match.end() :])
        end = max(end, match.end() + close.start() if close else len(src))
    return found and not token.search(src, end)


def recover(src, orig, rebuilt, pseudo):
    """Recover a declaration only with an extra leading string load and enum evidence."""
    if 'String = "";' not in src or not orig or not rebuilt:
        return src

    def leading(lines):
        count = 0
        for line in lines:
            if not re.fullmatch(r"GetGlobal\. r\d+\. global\[String\]", line):
                break
            count += 1
        return count

    excess = leading(rebuilt) - leading(orig)
    if excess <= 0 or not any(op.startswith("EnumField.") for op in orig):
        return src
    matches = list(_DECL.finditer(src))
    if excess != len(matches):
        return src
    source = src
    switches = list(_SWITCH.finditer(src))
    for m in reversed(matches):
        if _covered(source, m[1], m.end(), switches):
            src = src[: m.start()] + "    var " + m[1] + ": String;\n" + src[m.end() :]
    return src
