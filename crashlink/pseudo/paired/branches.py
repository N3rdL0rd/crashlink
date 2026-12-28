"""Reinstate inferred local lifetimes and dispatch forms at branch joins."""

import re


def _local(s, name, typ):
    """Narrow a hoisted scratch variable only when its first assignment dominates uses."""
    decl = "    var " + name + ": " + typ + ";\n"
    if s.count(decl) != 1:
        return s
    rest = s.split(decl, 1)[1]
    assign = re.search(r"^( +)" + name + r" = ", rest, re.M)
    token = re.compile(r"\b" + name + r"\b")
    if not assign or token.search(rest, 0, assign.start()):
        return s
    end = re.search(r"\n {0," + str(len(assign[1]) - 1) + r"}\S", rest[assign.end() :])
    if end and token.search(rest, assign.end() + end.start()):
        return s
    return s.replace(decl, "", 1).replace(assign[0], assign[1] + "var " + name + ": " + typ + " = ", 1)


def _absolute(s, a, b):
    if not re.search(
        r"JNotLt\. r\d+\. r\d+\. 2\nNeg\. r\d+\. r\d+\nJAlways\. 1\nMov\. r\d+\. r\d+\nMov\.",
        a,
    ):
        return s
    if not re.search(r"JNotLt\. (r\d+)\. r\d+\. 1\nNeg\. \1\. \1\nMov\.", b):
        return s
    for m in re.finditer(r"^( +)(\w+) = \w+ - \w+;\n\1(\w+) = \(\2 < 0\.0 \? -\2 : \2\);", s, re.M):
        s = _local(s, m[2], "Float")
    return s


def _dispatch(s, a, b):
    # Direct receiver access elsewhere supplies the declaring base type.
    # Annotating the call only avoids allocating a second receiver local.
    if ".get_pf()" not in s or ".bump(" not in s:
        return s
    sites = re.findall(r"CallMethod\. r\d+\. \d+\. \[(\d+), \d+, \d+, \d+\]", a)
    if len(sites) != 1 or b.count(".bump. ") != 1:
        return s
    receivers = set(re.findall(r"Call1\. r\d+\. ([\w.]+)\.get_pf\. r" + sites[0] + r"$", a, re.M))
    if len(receivers) != 1:
        return s
    base = receivers.pop()
    direct = re.search(r"Call4\. r\d+\. ([\w.]+)\.bump\.", b)
    if not direct:
        return s
    method = re.search(r"^( +)(\w+)\.bump\((\w+), 0\.0, true\);", s, re.M)
    if not method or s.count(method[0]) != 1:
        return s
    pad, obj, amount = method.groups()
    if f"{obj}.get_pf()" not in s or f"var {obj}: {direct[1]} =" not in s:
        return s
    s = s.replace(method[0], pad + "(" + obj + " : " + base + ").bump(" + amount + ", 0.0, true);")
    sign = re.search(
        r"^( +)(\w+) = \(" + amount + r" > 0\.0 \? 1 : -1\);\n\1(\w+) = [^;]*\b" + amount + r"\b[^;]*;",
        s,
        re.M,
    )
    if sign:
        s = _local(_local(s, sign[2], "Int"), sign[3], "Float")
    if "ToSFloat." in a and re.search(r"ToSFloat\. r\d+\. r\d+\nCall1\.", a):
        pattern = (
            r"var (\w+): Int = ([\w.]+);\n +var (\w+): Float = cast\([^;]+;\n +var "
            + amount
            + r": Float = \1 \* \3;"
        )
        cast = re.search(pattern, s)
        if cast and len(re.findall(r"\b" + cast[1] + r"\b", s)) == 2:
            s = s[: cast.start()] + cast[0].replace(": Int = ", ": Float = ", 1) + s[cast.end() :]
    return s


def _enum_dispatch(s, a, b):
    # Type.enumIndex on a constant folds to Int. Passing the constructor
    # through a local restores the enum read and the subsequent null check.
    if "Type.enumIndex(" not in s or "rtEnumInput" in s:
        return s
    pattern = (
        r"^( +)(\w+) = false;\n\1([\w.]+) = false;\n( +)}\n"
        r"\4var (\w+): Int = Type\.enumIndex\(([\w.]+)\.(\w+)\);\n"
        r"\4switch \(\5\) \{\n((?:\4    case \d+:\n\4        \2 = [^;\n]+;\n)+)"
    )

    def fix(m):
        arms = re.findall(r"case (\d+):", m[8])
        if arms != list(map(str, range(len(arms)))):
            return m[0]
        evidence = (
            r"SetField\. [^\n]+\nGetGlobal\. (r\d+)\. global\[" + re.escape(m[6]) + r"\]\n"
            r"NullCheck\. \1\nEnumIndex\. (r\d+)\. \1\nSwitch\. \2\. \[([^\]]+)\]"
        )
        code = re.search(evidence, a)
        if not code or len(code[3].split(",")) != len(arms):
            return m[0]
        if not re.search(
            r"Bool\. r\d+\. False\nMov\. [^\n]+\nBool\. r\d+\. False\nGetGlobal\. [^\n]+\nSetField\. [^\n]+\nInt\. r\d+\. \d+\nSwitch\.",
            b,
        ):
            return m[0]
        var = "rtEnumInput" + m[5]
        init = m[6] + "." + m[7]
        return (
            m[0]
            .split("\n", 1)[1]
            .replace(
                "var " + m[5] + ": Int = Type.enumIndex(" + init + ");",
                "var "
                + var
                + " = "
                + init
                + ";\n"
                + m[4]
                + "var "
                + m[5]
                + ": Int = Type.enumIndex("
                + var
                + ");",
            )
        )

    return re.sub(pattern, fix, s, flags=re.M)


def _bounds(s, a, b):
    """Materialize the default result of an out-of-grid test, preserving short circuiting."""
    pattern = (
        r"if \((\w+) < 0 \|\| \1 >= (\w+)\.(\w+) \|\| (\w+) < 0 \|\| \4 >= \2\.(\w+) \|\| "
        r"(\2\.\w+\[\1 \+ \4 \* \2\.\3\] & \d+ != 0)\) \{"
    )
    if " < 0 || " not in s:
        return s
    code = (
        r"And\. [^\n]+\nInt\. r\d+\. 0\nJNotEq\. [^\n]+\. 2\nBool\. (r\d+)\. False\nJAlways\. 1\n"
        r"Bool\. \1\. True\nJAlways\. 1\nBool\. \1\. True\nJFalse\. \1\."
    )
    if len(re.findall(code, a)) - len(re.findall(code, b)) != len(re.findall(pattern, s)):
        return s
    return re.sub(pattern, r"if (\1 >= 0 && \1 < \2.\3 && \4 >= 0 && \4 < \2.\5 ? \6 : true) {", s)


def _shift(s, a, b):
    """Type an integer shift count explicitly when constant folding lost a shift."""
    if " & 1 << " not in s:
        return s
    pattern = r" & 1 << (\d+) (?=[!=]= 0)"

    def fix(m):
        n = int(m[1])
        if not 0 <= n < 31:
            return m[0]
        code = (
            r"Int\. (r\d+)\. 1\nInt\. (r\d+)\. "
            + str(n)
            + r"\nShl\. (r\d+)\. \1\. \2\nAnd\. r\d+\. r\d+\. \3\n"
        )
        folded = r"Int\. (r\d+)\. " + str(1 << n) + r"\nAnd\. r\d+\. r\d+\. \1\n"
        if not re.search(code, a) or not re.search(folded, b):
            return m[0]
        return " & 1 << (" + str(n) + " : Int) "

    return re.sub(pattern, fix, s)


def recover(src, orig, rebuilt, pseudo):
    if not rebuilt:
        return src
    a, b = "\n".join(orig), "\n".join(rebuilt)
    src = _bounds(_shift(src, a, b), a, b)
    return _enum_dispatch(_dispatch(_absolute(src, a, b), a, b), a, b)
