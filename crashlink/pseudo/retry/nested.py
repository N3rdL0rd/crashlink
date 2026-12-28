"""Recover inlined expressions in callbacks whose adapters add extra children."""

import re
from ..paired import paired, folded, construction
from . import gfxclosures, skillclosures


def recover(body, original, trial, signatures):
    left, right = (list(n["children"].values()) for n in (original, trial))
    if not any(len(x["children"]) != len(y["children"]) for x, y in zip(left, right)):
        return body
    # Use only the aligned level. The additional adapters make ordering of
    # all grandchildren unreliable.
    a, b = ([op for c in children for op in c["ops"]] for children in (left, right))
    typed = skillclosures._optional(signatures, skillclosures.optional_sites(original, trial))
    body = construction.recover(body, a, b, "", typed)
    body = paired.guards(body, "\n".join(a), "\n".join(b))
    body = folded.recover(body, a, b, "")
    if any("GetMem." in op for op in a) and body.count("|| !false)") == 0:
        body = _expressions(body)
    return body


def _expressions(text):
    # Move the test into the argument to check the receiver first.
    text = re.sub(
        r"^( +)if \((\w+) == null\) \{\n\1    (\w+) = 0\.0;\n\1} else \{\n\1    \3 = \2\.(\w+);\n\1}\n"
        r"\1(\w+\.\w+\()\3 / ([^;\n]+\);)",
        r"\1\5(\2 == null ? 0.0 : \2.\4) / \6",
        text,
        flags=re.M,
    )
    # The captured receiver and the arithmetic precede subsequent arguments.
    text = re.sub(
        r"^( +)var (\w+): Float = (this\.\w+ \+ this\.\w+);\n\1(\w+) = (this\.\w+);\n"
        r"\1\4 \+= (this\.\w+);\n\1\4 \*= ([\d.]+);\n\1\4 -= (this\.\w+ \* [\d.]+);\n\1(\w+\.\w+\()\2 \* \7, \4, ",
        r"\1\9(\3) * \7, (\5 + \6) * \7 - \8, ",
        text,
        flags=re.M,
    )
    # A discarded load inserted between the receiver and the call.
    short = re.sub(
        r"^( +)(\w+) = (\w+\.\w+);\n(?=\1\2 = \w+\.\w+\(\w+\.\w+, \w+\.\w+, \3, \w+\.\w+\);)",
        "",
        text,
        flags=re.M,
    )
    new = gfxclosures._fold(short)
    if new != short:
        text = new
    text = re.sub(
        r"^( +)(\w+) = this;\n\1\w+ = \2\.(\w+);\n\1(\w+) = \2\.\3 ([+-] \w+);",
        r"\1\4 = this.\3 \5;",
        text,
        flags=re.M,
    )
    return _branch_locals(_narrow_grid(_merge_false(skillclosures._grid(text))))


def _merge_false(text):
    """Fuse consecutive nullable guards when both store the same false value."""

    def fold(m):
        pad, owner, temp, field, branch, value = m.groups()
        if len(re.findall(r"\b" + temp + r"\b", text)) != 4:
            return m[0]
        guard = f"{owner} != null && ({owner} == null ? null : {owner}.{field}) != null"
        return (
            pad
            + "if ("
            + guard
            + ") {\n"
            + "".join(line[4:] for line in branch.splitlines(True))
            + pad
            + "} else {\n"
            + pad
            + "    "
            + value
            + " = false;\n"
            + pad
            + "}"
        )

    return re.sub(
        r"^( +)if \((\w+\.\w+) != null\) \{\n\1    if \(\2 == null\) \{\n"
        r"\1        (\w+) = null;\n\1    } else \{\n\1        \3 = \2\.(\w+);\n"
        r"\1    }\n\1    if \(\3 != null\) \{\n((?:\1        [^\n]*\n){1,90})"
        r"\1    } else \{\n\1        (\w+) = false;\n\1    }\n\1} else \{\n\1    \6 = false;\n\1}\n(?=\1if \(\6 && )",
        lambda m: fold(m).rstrip("\n") + "\n",
        text,
        flags=re.M,
    )


def _narrow_grid(text):
    """Keep each axis local to its bounds check when neither escapes the branch."""
    pattern = re.compile(
        r"^( +)(\w+) = (\w+\.\w+);\n\1(\w+) = (\w+\.\w+(?: \+ 1)?);\n"
        r"\1[^\n]*\b\2 >= 0 && \2 < \w+\.\w+ && \4 >= 0 && \4 < \w+\.\w+[^\n]*",
        re.M,
    )
    # A declaration can precede another pair, so rescan after each edit.
    while True:
        for m in pattern.finditer(text):
            pad, x, lhs, y, rhs = m.groups()
            start = text.rfind(" -> {", 0, m.start())
            end = text.find("\n};", m.end())
            if (
                " != null && (" not in text[start : m.start()]
                or start < 0
                or end < 0
                or x == y
                or lhs.partition(".")[0] != rhs.partition(".")[0]
            ):
                continue
            prefix = text[start : m.start()]
            suffix = text[m.end() : end]
            for name in (x, y):
                decl = re.compile(r"^ +var " + name + r": Int;\n", re.M)
                if len(decl.findall(prefix)) != 1:
                    break
                prefix = decl.sub("", prefix)
                if re.search(r"(?<![.\w])" + name + r"\b", prefix + suffix):
                    break
            else:
                pair = f"{pad}var {x}: Int = {lhs};\n{pad}var {y}: Int = {rhs};\n"
                text = text[:start] + prefix + pair + m[0].split("\n", 2)[2] + text[m.end() :]
                break
        else:
            return text


def _branch_locals(text: str) -> str:
    """Keep branch-only flags and rounded values in their own lexical scope.

    Hoisting these declarations reserves registers used by later Ref arguments
    or prevents the compiler from sharing the tails of sibling conditions.
    Require an inner scope, a first write and no uses outside that scope.
    """
    decl = re.compile(r"^( +)var (\w+): (Bool|Float);\n", re.M)
    edits = []
    for m in decl.finditer(text):
        pad, name, typ = m.groups()
        depth = 0
        # Nested functions can have the same indentation as the outer one.
        for mark in re.finditer(
            r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[{}]""", text[m.end() :], re.S
        ):
            depth += (mark[0] == "{") - (mark[0] == "}")
            if depth < 0:
                block = text[m.end() : m.end() + mark.start()]
                break
        else:
            continue
        use = re.compile(r"(?<![.\w])" + re.escape(name) + r"\b")
        first = use.search(block)
        if not first or len(use.findall(block)) < 2:
            continue
        start = block.rfind("\n", 0, first.start()) + 1
        indent = block[start : first.start()]
        if not indent.isspace() or len(indent) <= len(pad):
            continue
        if typ == "Float":
            if not re.match(
                name + r" = Math\.ffloor\([^)]+\);\n" + indent + name + r" /= [\d.]+;", block[first.start() :]
            ):
                continue
            limit = re.search(r"^ {0," + str(len(indent) - 1) + r"}\}", block[start:], re.M)
            if not limit or use.search(block, start + limit.start()):
                continue
            replacement = indent + "var " + name + ": Float ="
            lo = m.end() + start
            hi = m.end() + first.end() + 2
        else:
            if not block.startswith(" = ", first.end()) or len(indent) <= len(pad) + 4:
                continue
            outer = indent[:-4]
            parents = list(re.finditer("^" + outer + r"if \([^\n]+\) \{\n", block[:start], re.M))
            if not parents:
                continue
            parent = parents[-1].start()
            tail = block[parent:]
            limit = re.search(r"^ {0," + str(len(outer) - 1) + r"}\}", tail, re.M)
            if (
                not limit
                or use.search(tail, limit.start())
                or len(use.findall(tail)) != 3
                or not re.search(
                    r"^"
                    + outer
                    + r"\} else \{\n"
                    + indent
                    + name
                    + r" = false;\n"
                    + outer
                    + r"\}\n"
                    + outer
                    + r"if \("
                    + name
                    + r"\) \{",
                    tail,
                    re.M,
                )
                or re.search("^" + outer + r"\}", block[parent:start], re.M)
            ):
                continue
            replacement = outer + "var " + name + ": Bool;\n"
            lo = hi = m.end() + parent
        edits.extend([(m.start(), m.end(), ""), (lo, hi, replacement)])
    for lo, hi, replacement in sorted(edits, reverse=True):
        text = text[:lo] + replacement + text[hi:]
    return text
