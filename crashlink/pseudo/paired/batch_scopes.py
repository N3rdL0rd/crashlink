"""Shorten lifetimes across repeated switch arms and local controller reads."""

import re
import textwrap


def neutral(src):
    def sw(m):
        if ".getOnlyName(false)" not in m[0]:
            return m[0]
        key = "rtNeutral" + str(m.start())
        return (
            m[1]
            + f"var {key}: Bool = false;\n"
            + m[0].replace(".getOnlyName(false)", ".getOnlyName(" + key + ")")
        )

    src = re.sub(
        r"^( +)(?:var )?\w+(?:: (?:tool\.)?InventItemKind)? = \w+\.kind;\n(?:\1var [^\n]*;\n)*\1switch [^\n]*\n(?:(?!\1\}\n)[^\n]*\n)*\1\}",
        sw,
        src,
        flags=re.MULTILINE,
    )
    return src


def snames(s):
    s = neutral(s)
    pat = r"^( +)(\w+) = ([\w.]+\.getOnlyName\(\w+\));\n\1if \(([^\n]+)\) \{\s+(\w+) = (.*?);\s+\} else \{\s+\5 = (.*?);\s+\}\s+(\w+) = \(\2 : LocaleString\)\.add\(\5\);"
    remove = set()

    def repl(m):
        ind, name, expr, test, suff, x, y, dst = m.groups()
        remove.update([name, suff])
        a = "rtName"
        b = "rtSuffix"
        result = f"{ind}var {a} = {expr};\n"
        result += f"{ind}var {b}: String;\n{ind}if ({test}) {{\n{ind}    {b} = {x};\n{ind}}} else {{\n{ind}    {b} = {y};\n{ind}}}\n"
        return result + f"{ind}{dst} = ({a} : LocaleString).add({b});"

    s = re.sub(pat, repl, s, flags=re.MULTILINE)
    if remove:
        use = set(
            re.findall(r"\b\w+\b", re.sub(r'^ +var \w+: String(?: = "")?;\n', "", s, flags=re.MULTILINE))
        )
        s = re.sub(
            r'^ +var (\w+): String(?: = "")?;\n',
            lambda m: "" if m[1] in remove - use else m[0],
            s,
            flags=re.MULTILINE,
        )
    return s


def last_names(s):
    t = s.replace("return (onlyName", "rtReturn = (onlyName")
    t = snames(t)
    return t.replace("rtReturn = (rtName", "return (rtName")


def scoped_names(s, restore=False):
    pat = r"^( +)switch \((\w+)\) \{\n\1    case Weapon\(_\):[\s\S]*?\n\1\}\n\1(?:var \w+: String = [^\n]*|return [^\n]*)"

    def local(m):
        v = re.findall(r"\b(\w+) = \(rtName : LocaleString\)", m[0])
        if len(v) != 12 or len(set(v)) > 1:
            return m[0]
        new = "rtResult" + str(m.start())
        t = re.sub(r"\b" + v[0] + r"\b", new, m[0])
        t = m[1] + "var " + new + ": String;\n" + t
        if restore and " = " + new + ";" in t:
            t = t.replace(" = " + new + ";", " = " + new + ";\n" + m[1] + v[0] + " = " + new + ";")
        return t

    return re.sub(pat, local, s, flags=re.MULTILINE)


def narrow(s, var):
    t = s
    for m in reversed(
        list(
            re.finditer(
                r"^( +)switch \(\w+\) \{\n(?:\1    [^\n]*\n)*\1\}\n\1this\._itemData = [^\n]*\.get\("
                + var
                + r"\);",
                s,
                re.MULTILINE,
            )
        )
    ):
        t = (
            t[: m.start()]
            + m[1]
            + "var rtItemKind: String;\n"
            + re.sub(r"\b" + var + r"\b", "rtItemKind", m[0])
            + t[m.end() :]
        )
    return t


def bind(s, first, last, items):
    a = s.index(first)
    b = s.index(last, a) + len(last)
    decls = []
    for name in items:
        m = re.search(r"^ +var " + name + r": [^\n]+;\n", s[:a], re.MULTILINE)
        if not m:
            continue
        decls.append(m[0])
    return (
        re.sub(r"^ +var (?:" + "|".join(items) + r"): [^\n]+;\n", "", s[:a], flags=re.MULTILINE)
        + "{\n"
        + textwrap.indent("".join(decls) + "    " + s[a:b], "    ")
        + "\n    }"
        + s[b:]
    )


def early(s):
    def sub(m):
        ind, cd, args = m.groups()
        k = "rtTimer" + str(m.start())
        return f"{ind}var {k} = this.cd;\n{ind}{cd}._setCd({args} * {k}.baseFps, false, null);"

    return re.sub(
        r"^( +)(\w+)\._setCd\((\d+, \(this\.cd\.fastCheck\.exists\([^)]+\) \? [^)]+\)) \* this\.cd\.baseFps, false, null\);",
        sub,
        s,
        flags=re.MULTILINE,
    )


def reuse(s):
    def sub(m):
        _pad, _decl, v, field, nextline = m.groups()
        if (
            nextline.count(field) != 1
            or nextline.startswith(("var ", "return function"))
            or re.match(r"[\w.]+ (=|\+=|-=)", nextline)
        ):
            return m[0]
        if not re.search(r"\b(?:select|remove|push|add|[a-zA-Z0-9_]*To)\(", nextline):
            return m[0]
        return m[0][: m.start(5) - m.start()] + nextline.replace(field, v)

    return re.sub(
        r"^( +)((?:var )?(\w+)(?:: [\w.<>]+)? = (?:cast )?(\w+\.\w+);)\n\1(\S[^\n]+;)$",
        sub,
        s,
        flags=re.MULTILINE,
    )


def nohold(s):
    def inline(m):
        obj, fn, arg = m.groups()
        return f"(!{obj}.isInputLocked() && {obj}.parent.{fn}({arg}))"

    return re.sub(r"\b(controller\d+)\.(is(?:Pressed|Down)(?:Dir)?)\((\w+)\)", inline, s)


def keydelete(s):
    return re.sub(
        r"^ +var (\w+): Int;\n +\1 = (\w+\.k);\n( +\w+\.fastCheck\.remove\()\1\);",
        r"\3\2);",
        s,
        flags=re.MULTILINE,
    )


def localint(s):
    return re.sub(
        r"^(\s+)var (\w+): Int;\n\1\2 = (\w+\.curWidgetId);\n\1this\.select\(\2 ",
        r"\1this.select(\3 ",
        s,
        flags=re.MULTILINE,
    )


def flip_audio(s):
    return re.sub(
        r"^( +)if \((this.curPage != [^\n]+)\) \{\n( +Audio[^\n]+)\n\1\} else \{\n( +Audio[^\n]+)",
        lambda m: (
            m[1]
            + "if ("
            + m[2].replace("!=", "==").replace(" && ", " || ")
            + ") {\n"
            + m[4]
            + "\n"
            + m[1]
            + "} else {\n"
            + m[3]
        ),
        s,
        flags=re.MULTILINE,
    )


def local_page(s):
    def f(m):
        i, v, page, _out = m.groups()
        return (
            i
            + f"var {v} = {page};\n"
            + i
            + f"this.curPage = {v};\n"
            + i
            + f"this.curWidgetId = ({v} == CGPage.CGMain ? this.curWidgetIdMain : 0);"
        )

    return re.sub(
        r"^( +)(var\d+) = (CGPage\.\w+);\s+this.curPage = \2;\s+if \(\2 == CGPage.CGMain\) \{\s+(\w+) = this.curWidgetIdMain;\s+} else \{\s+\4 = 0;\s+}\s+this.curWidgetId = \4;",
        f,
        s,
        flags=re.MULTILINE,
    )


def movement(s, whole):
    match = re.search(r"var computeMovement = \((\w+)\).bind\(ctx,", s)
    if match is None:
        raise ValueError("Missing computeMovement binding")
    key = match[1]
    h = whole.index("public static function " + key)
    body = textwrap.dedent(whole[whole.index("\n", h) + 1 : whole.index("\n    }\n", h)])
    body = re.sub(
        r"\(switch \(dy\).*?; \}\)",
        lambda m: ["dy", "wrapAround", "newX", "newY", "this"][m[0].split("__param", 1)[0].count(",")],
        re.sub(
            r"\b(wrapAround|newX|newY)\b",
            lambda m: {"wrapAround": "start", "newX": "change", "newY": "limit"}[m[0]],
            body,
        ),
    )
    body = body.replace("cast(this_, Bool)", "vertical")
    body = re.sub(r"var (var\d+): Array<Int>;\s+\1 = (\w+);\s+\1\[0\] = ", r"\2 = ", body)
    body = re.sub(
        r"var varrmw0: Int;\s+varrmw0 = newVal\[0\];\s+newVal\[0\] = varrmw0 \+ change;",
        r"newVal += change;",
        body,
    )
    body = (
        body.replace("var newVal: Array<Int> = [start];", "var newVal: Int = start;")
        .replace("newVal[0]", "newVal")
        .replace("newX[0]", "newX")
        .replace("newY[0]", "newY")
    )
    pre = "    var newX = this.curX;\n    var newY = this.curY;\n    var computeMovement = function(start: Int, change: Int, limit: Int, vertical: Bool = false): Int {\n"
    after = (
        s[s.index("    if (dx != 0)") :]
        .replace("dy1[0]", "dy")
        .replace("newX[0]", "newX")
        .replace("newY[0]", "newY")
    )
    after = re.sub(
        r"        var curY2: Int[^}]+;",
        r"        newY = computeMovement(this.curY, dy, this.hei, true);",
        after,
    )
    return s.splitlines()[0] + "\n" + pre + textwrap.indent(body, "        ") + "\n    };\n" + after


def item_names(s):
    """Split repeated temporary writes at each independent enum dispatch."""
    if "switch (kind9)" in s:
        t = narrow(scoped_names(last_names(s)), "var10")
        return re.sub(r"^ +var var12: String;\n", "", t, flags=re.MULTILINE).replace(
            "switch (kind4)", "var var12: String;\n            switch (kind4)"
        )
    t = snames(s)
    if "switch (itemKind2)" in s and "var var20: String" in s:
        return (
            t.replace(" = cast null;", ";")
            .replace(': String = "";', ": String;")
            .replace("var rtName =", "var20 =")
            .replace("(rtName :", "(var20 :")
        )
    return (
        scoped_names(t, True)
        .replace("var var32: String;", "")
        .replace("var32 = rtResult", "var var32 = rtResult")
    )


def controls(s):
    """Recover inline directional reads after folding the pad and keyboard paths."""
    from . import input_calls

    t = reuse(early(input_calls.fold(s)))
    if "controlMoveCheck(" in s:
        return nohold(t)
    u = re.sub(
        r"\b(controller\d+)\.(is(?:Down|Pressed)Dir)\((act\w+)\)", lambda m: nohold(m[0]), keydelete(t)
    )
    return local_page(flip_audio(u)) if "CGPage.CGMain" in s else localint(u)


def control_icons(s):
    # These switches share one output and modify it after the join.
    t = s[: s.index("    if (var1810 != null")]
    t = t.replace('var var18: String = "";', "var var18: String;").replace(
        "var1810 = var18;", 'var1810 = "";'
    )
    t = t.replace("            var1810 = k;\n", "").replace("    var k: String;\n", "")
    t = re.sub(r"\bk = ", "var1810 = ", t)
    cases = re.findall(r'case (\d+):\s+k = ("[^"\n]+") \+ var1810;', s)
    if len(cases) != 2:
        return None
    t += '    if (var1810 != null && var1810 != "btnNone") {\n        switch (Main.ME.options.controlIconsType) {\n'
    for tag, prefix in cases:
        t += f"            case {tag}: var1810 = {prefix} + var1810;\n"
    return t + "        }\n    }\n    return var1810;\n}"
