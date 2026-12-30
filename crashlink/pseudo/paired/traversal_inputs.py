"""Narrow, optional variants for inputs adjacent to an inlined walk."""

import re


def _unique(source, regex, sub, name, uses):
    def change(m):
        if len(re.findall(r"\b" + m[name] + r"\b", source)) != uses:
            return m[0]
        return m.expand(sub)

    return re.sub(regex, change, source, flags=re.MULTILINE)


def local(source, ops):
    # Dead reads of an untyped array add a checked coercion.
    source = _unique(
        source, r"^( +)var (\w+): Array<Dynamic>;\n\1\2 = (\w+)\.affects;\n(?=\1if \(\3\.affects\[)", "", 2, 2
    )
    if any("hl.BaseType.check." in op for op in ops):
        source = _unique(
            source,
            r"^( +)var (\w+): Bool = Std\.is\((\w+), ([\w.]+)\);\n"
            r"\1if \(\2\) \{\n\1    (\w+) = \(cast \3 : \4\);\n"
            r"\1\} else \{\n\1    \5 = null;\n\1\}",
            r"\1\5 = Std.downcast(\3, \4);",
            2,
            2,
        )
    # Restore argument evaluation after receiver and earlier argument checks.
    source = _unique(
        source,
        r"^( +)var (\w+): (?:Float|Int) = ((?:Math|Std)\.random\(\d*\));\n"
        r"\1(\w+\.(?:lightningBoltWhip|playEventOn)\([^\n]*?)\2\b",
        r"\1\4\3",
        2,
        2,
    )
    return source


def skill_property(source):
    # Recombine the property read into its argument, only for single-use temps.
    pattern = (
        r"^( +)var (\w+): [^\n]*;\n\1\2 = (super\.get_curSkillInf\(\));\n"
        r"\1var (\w+): [^\n]*;\n\1\4 = \2\.props;\n"
        r"\1(\w+\.setAffectS\([^\n]*?)\2\.props"
    )

    def replace(m):
        if (
            len(re.findall(r"\b" + m[2] + r"\b", source)) != 4
            or len(re.findall(r"\b" + m[4] + r"\b", source)) != 2
        ):
            return m[0]
        return m.expand(r"\1\5\3.props")

    return re.sub(pattern, replace, source, flags=re.MULTILINE)


def height_target(source):
    """The bound receiver of an inlined coordinate expression is evaluated once."""
    if "trTarget" in source:
        return source
    return re.sub(
        r"^( +)(if \(\((this\.aTarget)\.cy \+ \3\.yr\) \* 24\.0 - \3\.hei \* 0\.5 < \(this\.cy \+ this\.yr\) \* 24\.0 - this\.hei \* 0\.5\) \{)$",
        lambda m: m[1] + "var trTarget = " + m[3] + ";\n" + m[1] + m[2].replace(m[3] + ".", "trTarget."),
        source,
        flags=re.MULTILINE,
        count=1,
    )


def scoped_numbers(source):
    """Recover a branch-local binding before a rounding or absolute-value select."""
    lines = source.splitlines()
    for i, line in enumerate(lines[:-1]):
        m = re.fullmatch(r"( +)(\w+) = (Std\.int\(\w+ - 0\.5\)|\w+\.cy - [^;]+\.getCeilY\([^;]+\));", line)
        if not m:
            continue
        pad, name, expr = m.groups()
        typ = "Int" if expr.startswith("Std.int") else "Float"
        check = (
            rf"\w+ = \({name} < \w+ \? {name} \+ 1 : {name}\);"
            if typ == "Int"
            else rf"\w+ = \({name} < 0\.0 \? -{name} : {name}\) <= [\d.]+;"
        )
        if not re.fullmatch(check, lines[i + 1].strip()):
            continue
        indices = [
            j for j in range(max(0, i - 32), i) if lines[j] and lines[j].strip() == f"var {name}: {typ};"
        ]
        if len(indices) != 1:
            continue
        j = indices[0]
        if any(line_text and re.search(r"\b" + name + r"\b", line_text) for line_text in lines[j + 1 : i]):
            continue
        # A closing brace at the declaration's indent may only close a
        # nested conditional. The enclosing scope ends one level earlier.
        level = len(lines[j]) - len(lines[j].lstrip())
        stop = next(
            (
                k
                for k in range(i + 2, len(lines))
                if lines[k].strip() and len(lines[k]) - len(lines[k].lstrip()) < level
            ),
            len(lines),
        )
        if any(line_text and re.search(r"\b" + name + r"\b", line_text) for line_text in lines[i + 2 : stop]):
            continue
        lines[j] = None
        lines[i] = pad + f"var {name}: {typ} = " + expr + ";"
    return "\n".join(line_text for line_text in lines if line_text is not None)


def remove_filter(source, element):
    """Recognize the split, negated DecisionHelper predicate with a hoisted declaration."""
    if not element or source.count("new tool.DecisionHelper(") != 1:
        return source
    start = re.compile(
        r"^( +)var (\w+): Int = (\w+)\.elementsCount;\n"
        r"(\1var \w+: String;\n)"
        r"\1for \((\w+) in 0\.\.\.\2\) \{\n"
        r"\1    var (\w+): Bool;\n\1    if \(!\3\.all\[\5\]\.out\) \{\n"
        r"\1        var (\w+): tool\.DecisionHelper\.DecisionElement<Dynamic>;\n"
        r"\1        \7 = \3\.all\[\5\];\n"
        r"\1        var (\w+): Dynamic;\n\1        \8 = \7\.item;\n"
        r"\1        var (\w+): " + re.escape(element) + r";\n\1        \9 = \7\.item;\n",
        re.MULTILINE,
    )
    m = start.search(source)
    if not m:
        return source
    pad, bound, helper, decl, idx, flag, item, dead, alias = m.groups()
    tail = re.compile(
        rf"^{pad}        {flag} = !(\w+);\n{pad}    }} else {{\n"
        rf"{pad}        {flag} = false;\n{pad}    }}\n{pad}    if \({flag}\) {{\n"
        rf"{pad}        {helper}\.all\[{idx}\]\.out = true;\n{pad}    }}\n{pad}}}",
        re.MULTILINE,
    )
    stop = tail.search(source, m.end())
    if not stop:
        return source
    body = source[m.end() : stop.start()]
    if body.count("{") != body.count("}") or re.search(
        rf"\b(?:{idx}|{item}|{dead}|{bound}|{flag}|return)\b", body
    ):
        return source
    text = (
        decl
        + pad
        + helper
        + ".remove(function("
        + alias
        + ") {\n"
        + "\n".join(line_text[4:] for line_text in body.split("\n"))
        + pad
        + "    return !"
        + stop[1]
        + ";\n"
        + pad
        + "});"
    )
    source = source[: m.start()] + text + source[stop.end() :]
    source = source.replace(
        helper + ": tool.DecisionHelper<Dynamic>", helper + ": tool.DecisionHelper<" + element + ">"
    )
    return _unique(
        source,
        r"^( +)var (\w+): Float = \((\w+) == null \? 0\.0 : \3.frames\);\n"
        r"\1(\w+)\.lockControlsS\(\2 / this\.cd\.baseFps (.+)$",
        r"\1\4.lockControlsS((\3 == null ? 0.0 : \3.frames) / this.cd.baseFps \5",
        2,
        2,
    )
