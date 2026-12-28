"""Opt-in, source-assisted recovery for structured Haxe. Validate candidates by rebuilding."""

import argparse
import difflib
import os
import re
import subprocess
import sys
import tempfile
import textwrap
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from crashlink import disasm
from crashlink.equivalence import signature
from .paired import direct, locations


def block(lines, i):
    pad = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
    j = lines.index(pad + "} else {", i + 1)
    k = lines.index(pad + "}", j + 1)
    return j, k


def coalesce(source, render):
    """Use rendered Boolean guards where the curated source duplicates an else."""
    x = source.splitlines()
    for i in reversed(range(len(x) - 1)):
        m = re.fullmatch(r"([ ]*)if \((.+) <= 0\) \{", x[i])
        if not m or not x[i + 1].strip().startswith("if ("):
            continue
        pad, a = m.groups()
        h = pad + "if (" + a + " > 0 || " + x[i + 1].strip()[4:]
        if h.strip() not in render:
            continue
        j, k = block(x, i)
        b, e = block(x, i + 1)
        if e + 1 == j and textwrap.dedent("\n".join(x[i + 2 : b])) == textwrap.dedent(
            "\n".join(x[j + 1 : k])
        ):
            x[i : k + 1] = [h] + x[i + 2 : e + 1]
            x[i + 1 : e] = [s[4:] for s in x[i + 1 : e]]
    return "\n".join(x)


def guards(source, render):
    x = source.splitlines()
    for h in reversed(render.splitlines()):
        m = re.match(
            r"if \((\(.+? : true\)) && (.+? >= \(.+? == null \? null : .+?\)\.(\w+)\(([^()]+)\) && .+)\) \{",
            h.strip(),
        )
        if not m:
            continue
        first, tail, method, args = m.groups()
        key = "." + method + "(" + args + ");"
        sites = [i for i, s in enumerate(x) if s.endswith(key)]
        if not sites:
            continue
        i = sites[-1]
        if not (x[i + 1].strip().startswith("if (") and x[i + 2].endswith(" = true;")):
            continue
        pad = x[i][: len(x[i]) - len(x[i].lstrip())][4:]
        j = next(j for j in range(i - 1, -1, -1) if x[j].startswith(pad + "if ("))
        b, e = block(x, j)
        c, d = block(x, i + 1)
        if d + 1 != b or [s.strip() for s in x[c + 1 : d]] != [s.strip() for s in x[b + 1 : e]]:
            continue
        test = x[j].strip()[4:-3]
        if re.fullmatch(r"\w+\.\w+\(.+\)", test):
            first = "(" + test + ")"
        x[j:b] = [pad + "if (" + first + " && " + tail + ") {", pad + "    " + x[i + 2].strip()]
    return "\n".join(x)


def locals_and_literals(s, p):
    # Align explicitly typed omitted arguments with an otherwise identical line.
    for line in p.splitlines():
        typed = line.strip()
        plain = re.sub(r"\(null : Null<\w+>\)", "false, null", typed)
        if plain != typed and plain in s:
            s = s.replace(plain, typed)

    # A fully initialized record which never escapes before its final store.
    def literal(m):
        pad, key, decl, body, dest = m.groups()
        fields = re.findall(r"\.(\w+) = (.*);", body)
        if (
            sorted(k for k, _ in fields) != sorted(re.findall(r"var (\w+):", decl))
            or len(set(k for k, _ in fields)) != len(fields)
            or len(re.findall(r"\b" + key + r"\b", s)) != len(fields) + 2
        ):
            return m[0]
        return pad + dest + " = { " + ", ".join(k + ": " + value for k, value in fields) + " };"

    s = re.sub(
        r"^( +)var (\w+): (\{ [^\n]+ \}) = cast \{\};\n((?:\1\2\.\w+ = .+;\n)+)\1(this\.\w+) = \2;",
        literal,
        s,
        flags=re.M,
    )
    # Sink a formerly hoisted local and bound the lifetimes of the two
    # adjacent initializer temporaries when neither escapes the conditional.
    x = s.splitlines()
    for i in range(len(x) - 4):
        if i < 2:
            continue
        m = re.fullmatch(r"    var (\w+): Float;", x[i])
        if not m or not x[i + 1].startswith("    if ("):
            continue
        pair = [re.match(r"    var (\w+): [\w.]+ = ", v) for v in x[i - 2 : i]]
        if not all(pair):
            continue
        end = x.index("    }", i + 1)
        names = [v[1] for v in pair if v] + [m[1]]
        if any(re.search(r"\b" + v + r"\b", "\n".join(x[end + 1 :])) for v in names):
            continue
        j = next((k for k in range(i + 2, end) if x[k].startswith("        " + m[1] + " = ")), None)
        if j is None:
            continue
        init = x[j].replace(m[1] + " = ", "var " + m[1] + ": Float = ", 1)
        if init.strip() not in p:
            continue
        x[j] = init
        del x[i]
        x[i - 2 : end] = ["    {"] + ["    " + line for line in x[i - 2 : end]] + ["    }"]
        break
    return "\n".join(x)


def inline_wrapper(s, root):
    # Recognize a Boolean map probe followed by a scaled write. Discover
    # the corresponding inline forwarding method in the receiver's module.
    m = re.search(
        r"^    var (\w+): ([\w.]+) = (this\.\w+);\n    var (\w+): Float = ([\d.]+) \* \3\.(\w+);\n    var (\w+): Bool;\n    var \w+: Float;\n    if \(\1\.(\w+)\.exists\((-?\d+)\)\) \{\n        \7 = true;\n    } else \{\n(.*?)        \7 = false;\n    }",
        s,
        re.M | re.S,
    )
    if not m:
        return s
    obj, typ, receiver, scale, t, unit, flag, table, key, body = m.groups()
    file = root / (typ.replace(".", "/") + ".hx")
    if not file.is_file() or obj + "." + table + ".get(" + key + ")" not in body or "|| !false)" not in body:
        return s
    defs = file.read_text(encoding="utf-8")
    for a in re.finditer(
        r"inline function (\w+)\((\w+): Int, (\w+): Float, (\w+): Bool\): Bool \{\s*return this\.(\w+)\(\2, \3 \* this\."
        + unit
        + r", \4\);",
        defs,
    ):
        if re.search(
            r"inline function "
            + a[5]
            + r"\((\w+): Int, .*?\): Bool \{\s*if \(this\."
            + table
            + r"\.exists\(\1\)\)",
            defs,
        ):
            return (
                s[: m.start()] + f"    var {flag}:Bool = {receiver}.{a[1]}({key}, {t}, false);" + s[m.end() :]
            )
    return s


def repeated_scale(s, p):
    for value in sorted(set(re.findall(r" = (\d+\.\d{8,});", p))):
        for row in s.splitlines():
            if row.count(value + " * ") == 2:
                pad = row[: len(row) - len(row.lstrip())]
                decl = pad + "var roundtripScale:Float = " + value + ";"
                s = s.replace(row, decl + "\n" + row.replace(value, "roundtripScale"))
    return s


def traversal(s, p, aliases):
    if len(aliases) != 1 or "if (null != null)" not in s:
        return s
    pair = re.search(r"( +)var (\w+): Bool = false;\n +var (\w+): Null<Int> = null;", p)
    if not pair:
        return s
    pad, flag, opt = pair.groups()
    key = re.search(
        r"^( +)var (\w+): Bool;\n\1if \(!Std.is\((.+?)\) && !Std.is\((.+?)\)\) \{\n\1    \2 = false;\n\1} else \{\n(.*?)^\1}",
        s,
        re.S | re.M,
    )
    if not key:
        return s
    pad, test, a, b, body = key.groups()
    s = (
        s[: key.start()]
        + f"""{pad}var {flag}:Bool = false;
{pad}var {opt}:Null<Int> = null;
{pad}var roundtripReceiver:{aliases[0]} = this;
{pad}var {test}: Bool;
{pad}if (Std.is({a}) || Std.is({b})) {{
{body}{pad}}} else {{
{pad}    {test} = false;
{pad}}}"""
        + s[key.end() :]
    )
    start = s.index("if (null != null)")
    end = s.index("false ? this.", start)
    mid = (
        s[start:end]
        .replace("null != null", opt + " != null")
        .replace("cast(null, Int)", "cast(" + opt + ", Int)")
        .replace("if (false)", "if (" + flag + ")")
    )
    s = s[:start] + mid + flag + s[end + 5 :]
    x = s.splitlines()
    for match in re.finditer(r"if \(!\((.+?)\) \|\| \(\1 \? (.+?) : true\) && (.+?)\) \{", p):
        cond, value, last = match.groups()
        hits = [i for i, line in enumerate(x) if line.strip() == "if (" + cond + ") {"]
        if not hits:
            continue
        i = hits[0]
        pad = x[i].split("if (")[0]
        j, k = block(x, i)
        if x[j + 1].strip() != "if (" + flag + ") {":
            continue
        fallback = x[j + 1 : k]
        if "\n".join(line.strip() for line in fallback) not in "\n".join(line.strip() for line in x[i:j]):
            continue
        success = next(line.strip() for line in x[j - 1 : i : -1] if line.endswith(" = true;"))
        # Keep an existing inline helper where the source already names it.
        head = match[0]
        if x[i + 1].endswith(" && " + last + ") {"):
            head = f"if (!({cond}) || " + x[i + 1].strip()[4:]
        x[i : k + 1] = [pad + head] + fallback + [pad + "} else {", pad + "    " + success, pad + "}"]
    s = "\n".join(x)

    def above(m):
        row = m[0]
        expr = m[2]
        if row.count(expr) != 3 or " = " + expr + ";" not in p:
            return row
        return m[1] + "var roundtripIndex = " + expr + ";\n" + row.replace(expr, "roundtripIndex")

    s = re.sub(r"^( +)\w+ = .*?&& (\w+ - 1) >= 0 .*;$", above, s, flags=re.M)
    s = re.sub(r"^( +)(\w+) = (\w+ > \w+);\n\1if \(\3\)", r"\1\2 = \3;\n\1if (\2)", s, flags=re.M)
    s = re.sub(r"^( +)var (\w+): Int;\n\1\2 = (\w+ \+ 1);\n( +for .*?\.\.\.)\2\)", r"\4(\3))", s, flags=re.M)

    def residue(m):
        if len(re.findall(r"\b" + m[2] + r"\b", s)) == 2 and m[3] in m[4]:
            return m[4]
        return m[0]

    s = re.sub(
        r"^( +)var (\w+): Int;\n\1\2 = (\w+\.\w+);\n(\1var \w+: Int;\n\1\w+ = .+;)", residue, s, flags=re.M
    )
    split = s.index("for (", start)
    end = s.index(flag + " ? this.", split)
    s = (
        s[:start]
        + s[start:split].replace("this.", f"(this : {aliases[0]}).")
        + s[split:end].replace("this.", "roundtripReceiver.")
        + s[end:]
    )
    x = s.splitlines()
    for i, line in enumerate(x):
        m = re.match(r"^( +)if \(((\w+)\([^()]+\) && \3\([^()]+\))\) \{", line)
        if not m:
            continue
        j, k = block(x, i)
        if k == j + 2 and x[j + 1].endswith(" = false;"):
            x[i : k + 1] = [m[1] + "if (!(" + m[2] + ")) {", x[j + 1], x[j]] + x[i + 1 : j] + [x[k]]
    return "\n".join(x)


def captured_callbacks(s, p, module):
    # Reuse module-qualified types and local adapters in a lifted helper.
    def inline(m):
        dest, formals, fn, ctx, captured, arg = m.groups()
        if dest + " = " not in p:
            return m[0]
        match = re.search(
            r"^    public static function "
            + fn
            + r"\((\w+): "
            + ctx
            + r"(?:, ([^\n]+))?\): Void \{\n(.*?)^    }",
            module,
            re.S | re.M,
        )
        if not match:
            return m[0]
        env, params, body = match.groups()
        if bool(params) != bool(arg) or (arg and formals.split(":")[0] != arg):
            return m[0]
        values = captured.split(", ")

        def slot(use):
            fields = use[1].split(", ")
            if len(fields) != len(values) or fields.count("__param") != 1:
                return use[0]
            return values[fields.index("__param")]

        body = re.sub(
            r"\(switch \(" + env + r"\) \{ case " + ctx + r"\.Ctx\(([_a-z, ]+)\): __param; \}\)", slot, body
        )
        if "switch (" + env + ")" in body:
            return m[0]

        def store(q):
            pad, temp, rhs, lhs, typ = q.groups()
            if lhs.split(".")[-1] + " = cast(" + rhs + ", " + typ + ")" not in p:
                return q[0]
            return pad + lhs + " = cast(" + rhs + ", " + typ + ");"

        body = re.sub(
            r"^( +)var (\w+): Null<\w+> = ([\w.]+);\n\1(\w+\.\w+) = cast\(\2, (\w+)\);",
            store,
            body,
            flags=re.M,
        )
        body = guards(repeated_scale(body, p), p)
        return "    " + dest + " = function(" + (params or "") + ") {\n" + body.rstrip() + "\n    };"

    return re.sub(
        r"^    ([\w.]+) = \(([^)]*)\) -> (__anon_\d+)\((__ClosureCtx_\d+)\.Ctx\(([\w, ]+)\)(?:, (\w+))?\);",
        inline,
        s,
        flags=re.M,
    )


def staged_comparisons(s, p):
    x = s.splitlines()
    for i in reversed(range(len(x) - 5)):
        q = re.fullmatch(r"( +)if \((.+)\) \{", x[i])
        if not q:
            continue
        pad, a = q.groups()
        y = re.fullmatch(r" +(\w+) = ([\w.]+\(\));", x[i + 1])
        z = re.fullmatch(r" +(\w+) = (.+) >= (\w+);", x[i + 2])
        if y and z and z[3] == y[1] and x[i + 4].strip() == z[1] + " = false;":
            line = f"{z[1]} = {a} && {y[2]} <= {z[2]};"
            if line not in p:
                continue
            x[i : i + 6] = [pad + line]
            for j in (i - 1, i - 2):
                w = re.fullmatch(pad + r"(\w+) = (.+);", x[j])
                if w and w[1] in a and "    var " + w[1] + ": Float;" in x:
                    x[j] = pad + "var " + w[1] + ":Float = " + w[2] + ";"
                    x[x.index("    var " + w[1] + ": Float;")] = ""
            if "    var " + y[1] + ": Float;" in x:
                x[x.index("    var " + y[1] + ": Float;")] = ""
    # A staged subtract in a nested test sharing the same false write.
    s = "\n".join(x)

    def nested(m):
        pad, a, b, v, rhs, result, expr = m.groups()
        if s.count("var " + v + ": Float;") != 1 or v not in expr:
            return m[0]
        return (
            pad
            + f"if ({a} && {b}) {{\n"
            + pad
            + f"    var {v}:Float = {rhs};\n"
            + pad
            + f"    {result} = {expr};\n"
            + pad
            + "} else {"
        )

    v = re.sub(
        r"^( +)if \((.+)\) \{\n\1    if \((.+\.length <= 0)\) \{\n\1        (\w+) = ([\w.]+ - [\w.]+);\n\1        (\w+) = (.+);\n\1    } else \{\n\1        \6 = false;\n\1    }\n\1} else \{(?=\n\1    \6 = false;)",
        nested,
        s,
        flags=re.M,
    )
    for name in re.findall(r"var (\w+):Float = ", v):
        v = v.replace("    var " + name + ": Float;\n", "")
    return v


def infer_provider(root, ctor):
    if not re.fullmatch(r"\w+(?:\.\w+)*", ctor):
        return None
    path = root / (ctor.replace(".", "/") + ".hx")
    if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
        return None
    s = path.read_text(encoding="utf-8")
    getter = re.search(r"function new\(.*?, (\w+): \(Void -> Array<Dynamic>\)\)", s)
    if not getter:
        return None
    types = set()
    for f in root.rglob("*.hx"):
        text = f.read_text(encoding="utf-8")
        for name in re.findall(r"new " + re.escape(ctor) + r"\(.*?, this\.(\w+)\);", text):
            types.update(re.findall(r"function " + name + r"\(\): Array<([\w.]+)>", text))
    if len(types) != 1 or "Dynamic" in types:
        return None
    key = getter[1] + ": (Void -> Array<Dynamic>)"
    if s.count(key) != 2:
        return None
    return path, s.replace(key, key.replace("Dynamic", types.pop()))


def evidence(code, f):
    def reg(r):
        return disasm.type_name(code, f.regs[r].resolve(code))

    aliases = []
    constructors = []
    for a, b, o, d in zip(f.ops, f.ops[1:], f.ops[2:], f.ops[3:]):
        if (a.op, b.op, o.op) == ("Bool", "Null", "Mov") and o.df["src"].value == 0:
            aliases.append(reg(o.df["dst"].value))
        if (
            o.op == "InstanceClosure"
            and d.op == "CallN"
            and d.df["args"].value
            and d.df["args"].value[-1].value == o.df["dst"].value
        ):
            target = code.fn(o.df["fun"].value)
            ret = disasm.type_name(code, target.type.resolve(code).definition.ret.resolve(code))
            ctor = code.full_func_name(code.fn(d.df["fun"].value))
            if ret == "hl.types.ArrayObj" and ctor and ctor.endswith(".__constructor__"):
                constructors.append(ctor.rsplit(".", 1)[0].replace("$", ""))
    return aliases, constructors


def relocate(s):
    """Bind hoisted scalar locals where the initializer dominates the entire use range."""
    lines = s.splitlines()
    for i, line in enumerate(lines):
        decl = re.fullmatch(r"    var (\w+): (Int|Bool|Float);", line)
        if not decl:
            continue
        name, typ = decl.groups()
        ref = re.compile(r"\b" + name + r"\b")
        uses = [j for j in range(i + 1, len(lines)) if ref.search(lines[j])]
        if not uses:
            continue
        start, end = uses[0], uses[-1]
        assignment = re.fullmatch(r"( +)" + name + r" = ([^;]+);", lines[start])
        if not assignment or ref.search(assignment[2]):
            continue
        pad, value = assignment.groups()
        if any(row.strip() and not row.startswith(pad) for row in lines[start : end + 1]):
            continue
        lines[i] = ""
        lines[start] = f"{pad}var {name}: {typ} = {value};"
    # A declaration shared by both arms belongs immediately before the fork.
    # An expression initializer for the callback avoids branch-local copies.
    for i, line in enumerate(lines):
        decl = re.fullmatch(r"    var (\w+): (Bool|\(\(Int, Int\) -> Bool\));", line)
        if not decl:
            continue
        name, typ = decl.groups()
        ref = re.compile(r"\b" + name + r"\b")
        uses = [j for j in range(i + 1, len(lines)) if ref.search(lines[j])]
        if not uses:
            continue
        j = uses[0]
        if typ != "Bool":
            test = re.fullmatch(r"( +)if \((\w+)\) \{", lines[j - 1])
            first = re.fullmatch(r" +\w+ = (\w+\.isPositionEmptyWithoutOneWay);", lines[j])
            if not test or not first or uses[1:2] != [j + 2]:
                continue
            pad, flag = test.groups()
            second = first[1].removesuffix("WithoutOneWay")
            if lines[j + 1 : j + 4] == [pad + "} else {", pad + f"    {name} = {second};", pad + "}"]:
                lines[i] = ""
                lines[j - 1 : j + 4] = [pad + f"var {name}: {typ} = ({flag} ? {first[1]} : {second});"]
            continue
        if not lines[j].strip().startswith(name + " = "):
            continue
        while j > i + 1:
            pad = lines[j][: len(lines[j]) - len(lines[j].lstrip())]
            if len(pad) <= 4 or all(
                not row.strip() or row.startswith(pad) for row in lines[j : uses[-1] + 1]
            ):
                break
            j = next((k for k in range(j - 1, i, -1) if lines[k].strip() and not lines[k].startswith(pad)), i)
        if j > i and lines[j].lstrip().startswith("if (") and len(pad) > 4:
            lines[i] = ""
            lines[j] = pad + line.strip() + "\n" + lines[j]
    return "\n".join(row for row in lines if row)


def neighborhood(s, p):
    """Recover iterator exits and the order of cooldown argument evaluation."""
    if "isPositionEmptyWithoutOneWay" in s and "while (true)" in s and "opposingTeams" in s:
        # Recombine consecutive loop exits only for the repeated team lookup.
        guard = r"        var \w+: tool\.Team = \w+\.team;\n        if \(([^\n]+)\) \{\n            break;\n        }\n"
        m = re.search(r"    while \(true\) \{\n" + guard * 4, s)
        if m and all(".opposingTeams" in g and (" == null" in g or " >= " in g) for g in m.groups()):
            cond = " && ".join(g.replace(" == null", " != null").replace(" >= ", " < ") for g in m.groups())
            s = s.replace(m[0], f"    while ({cond}) {{\n")
            s = re.sub(
                r"^( +)var (\w+): Int = (\w+.cx - this.cx);\n( *var \w+: Int = this.cy;\n *var \w+: Bool;\n *\w+ = this.activeCells.exists\(Const.coordId\()\2,",
                r"\4\3,",
                s,
                flags=re.M,
            )

            def unused(m):
                return (
                    ""
                    if len(re.findall(r"\b" + m[2] + r"\b", s)) == m[0].count(m[2])
                    and m[3] in s[m.end() : m.end() + 175]
                    else m[0]
                )

            s = re.sub(
                r"^( +)var (\w+): (?:Int|Float)(?:;\n\1\2)? = (\w+\.(?:cx|cy|xr|yr|hei|wid));\n",
                unused,
                s,
                flags=re.M,
            )
    if "._hasSetF(" in s and "Math.cos(" in s and "baseFps" in s:
        s = re.sub(
            r"^( +)(var \w+: Float = \((\w+) < )(\w+ - [\d.]+)( \? \3 : )\4\);",
            r"\1var rtDistance = \4;\n\1\2rtDistance\5rtDistance);",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^( +)if \(!this.cd._hasSetF\((\d+), (\([^\n]+\)) \* this.cd.baseFps,",
            r"\1var rtClock = this.cd;\n\1var rtRate = this.cd;\n\1if (!rtClock._hasSetF(\2, \3 * rtRate.baseFps,",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^( +)if \(!this.cd.fastCheck.exists\((\d+)\) && !this.(\w+)\) \{\n\1    (\w+) = false;\n\1} else \{\n(.*?)^\1}",
            r"\1if (this.cd.fastCheck.exists(\2) || this.\3) {\n\5\1} else {\n\1    \4 = false;\n\1}",
            s,
            flags=re.M | re.S,
        )
        s = re.sub(
            r"^( +)(this.\w+.a = )(\d+\.\d+) \+ (\d+\.\d+) \* Math.cos\((.*)\);",
            r"\1\2\3 + (\4 * Math.cos(\5));",
            s,
            flags=re.M,
        )
    if "onDirChange" in s and "switch (" in s:
        s = re.sub(
            r"^( +)var (\w+): Int = (this\.\w+);\n\1switch \(\2\)",
            lambda m: m[1] + f"switch ({m[3]})" if len(re.findall(r"\b" + m[2] + r"\b", s)) == 2 else m[0],
            s,
            flags=re.M,
        )
    return s


def callers(s, p):
    """Use original operand order, capture type and loop bound when visible in IR."""
    if "case TClass(Array)" in s:
        for m in re.finditer(
            r"(\(\w+.cx \+ \w+.xr\) \* [\d.]+|\w+.cy) < (\(\w+.cx \+ \w+.xr\) \* [\d.]+|\w+.cy)", s
        ):
            rev = m[2] + " > " + m[1]
            if rev in p:
                s = s.replace(m[0], rev)
        m = re.search(
            r"^( +)var (\w+): Int;\n\1\2 = (this\.\w+);\n(\1var \w+: Float;\n)?\1switch \(\2\)", s, re.M
        )
        if m and f"switch ({m[3]})" in p:
            s = s.replace(m[0], (m[4] or "") + m[1] + f"switch ({m[3]})")
        cap = re.search(r"var _capturedThis: ([\w.]+) = this;", p)
        loop = re.search(r"^( +)while \((\w+) < (\w+)\)", s, re.M)
        if cap and loop and re.search(r"(\w+) = " + loop[3] + r";\s+while \(" + loop[2] + r" < \1\)", p):

            def captured(m):
                call = re.search(r"sightCheckCase\((\w+, \w+), false, null\)", m[0])
                if not call:
                    return m[0]
                new = f"sightCheckCase({call[1]}, (null : Null<Int>))"
                if "_capturedThis." + new not in p:
                    return m[0]
                return m[0].replace(call[0], new).replace("this.", "rtCaptured.")

            changed = re.sub(r"\(\w+, \w+\) -> \{.*?\n *\}\);", captured, s, flags=re.S)
            if changed != s:
                s = changed.replace("{\n", "{\n    var rtCaptured:" + cap[1] + " = this;\n", 1)
                s = s.replace(
                    loop[0], f"{loop[1]}var rtBound:Int = {loop[3]};\n{loop[1]}while ({loop[2]} < rtBound)"
                )
    # Limit temporary lifetimes when a later call takes a value by reference.
    movement = re.search(
        r"^    var (\w+): [\w.]+ = this\.owner;\n    var (\w+): Float = [^\n]+;\n"
        r"    if \(\1\.life > 0 && !\1\.destroyed\) \{\n.*?^    }\n(?=    this\.owner\.)",
        s,
        re.M | re.S,
    )
    if movement and ".radiusExplosion(" in s:
        tail = s[movement.end() :]
        if not any(re.search(r"\b" + name + r"\b", tail) for name in movement.groups()):
            s = s[: movement.start()] + "    {\n" + textwrap.indent(movement[0], "    ") + "    }\n" + tail
    if ".hitFromWeapon(" in s:
        s = re.sub(
            r"^( +)var (\w+): Int = (super\.get_cycle\(\));\n\1switch \(\2\)", r"\1switch (\3)", s, flags=re.M
        )
    return s


def room_and_array(s, p):
    """Restore evaluation sites for distance, room, sprite and captured values."""
    s = re.sub(
        r"^( +)((?:var \w+: Float;\n\1)?\w+ = [^\n]+\.cx [^\n]+;\n\1var \w+: Float;\n)(\1var roundtripScale:Float = .*;\n)",
        r"\3\1\2",
        s,
        flags=re.M,
    )
    for m in re.finditer(
        r"var (\w+): hl.NativeArray<([\w.]+)> = (?:untyped cast (\[[^\n;]+\])|\(cast \((\[null\]) : Array<\2>\) : hl.NativeArray<\2>\));",
        s,
    ):
        name, typ, lit, other = m.groups()
        cell = lit or other
        alias = re.search(r"var (\w+): hl.NativeArray<" + re.escape(typ) + "> = " + name + ";", s)
        if not alias or f"var {name}: Array<{typ}> = {cell};" not in p:
            continue
        if s.count(alias[1] + "[0] = ") != 1 or not re.fullmatch(r"\[(?:null|this\.\w+)\]", cell):
            continue
        tmp = s.replace(alias[0], "").replace(m[0], "")
        if re.search(r"\b(?:" + name + "|" + alias[1] + r")\b(?!\[0\])", tmp):
            continue
        s = s.replace(m[0], f"var {name}: {typ} = {cell[1:-1]};").replace(alias[0], "")
        s = s.replace(alias[1] + "[0]", name).replace(name + "[0]", name)
    if "0 < 0 || !" in s and "(Std.random == null ? Std.random : Std.random)" in s:
        s = re.sub(
            r"^( +)(var (\w+): SpriteLib = \w+.lib;\n)\1if \(0 < 0 \|\| !\3.groups",
            r"\1var rtLib:SpriteLib = null;\n\1var rtRandom = Std.random;\n\1\2\1var rtFrame = 0;\n\1if (rtFrame < 0 || !\3.groups",
            s,
            flags=re.M,
        )
        if "var rtRandom" in s:
            s = (
                s.replace(".frames.length <= 0", ".frames.length <= rtFrame")
                .replace(
                    "(Std.random == null ? Std.random : Std.random)",
                    "(rtRandom == null ? Std.random : rtRandom)",
                )
                .replace(".set(null, ", ".set(rtLib, ")
            )
    if ".isConnected(" in s and s.count("return false;") == 1:
        x = s.splitlines()
        for i, line in enumerate(x):
            m = re.fullmatch(r"( +)if \((\w+) != (\w+)\) \{", line)
            if not m or i + 17 >= len(x) or ".isConnected(" not in x[i + 15]:
                continue
            j, k = block(x, i)
            if j != i + 16 or k != j + 2 or not x[j + 1].endswith(" = true;"):
                continue
            pair = []
            for z in [i + 1, i + 8]:
                r = re.fullmatch(r" +if \((\w+)._level == null\) \{", x[z + 1])
                if not r or not x[z + 5].endswith(f".getRoomAt({r[1]}.cx, {r[1]}.cy);"):
                    break
                v = r[1]
                pair.append(
                    f"({v}._level == null ? null : ({v}._level == null ? null : {v}._level.map).getRoomAt({v}.cx, {v}.cy))"
                )
            if len(pair) == 2:
                flag = x[j + 1].strip().split()[0]
                x[i : k + 1] = [f"{m[1]}{flag} = {m[2]} == {m[3]} || {pair[0]}.isConnected({pair[1]});"]
                s = "\n".join(x)
                marker = "    } else {\n        return false;\n    }"
                if f"    if ({flag}) {{" in s and marker in s:
                    s = s.replace(marker, "").rstrip()[:-1] + marker + "\n}"
                break
    return s


def dynamic(s, p):
    """Splice one delimited conversion region, preserving referenced declarations."""

    def section(t):
        lines = t.splitlines()
        i = next(i for i, line in enumerate(lines) if "= Type.typeof(" in line)
        j = next(j for j in range(i - 1, -1, -1) if "== null) {" in lines[j])
        indent = lines[j].split("if (")[0]
        k = lines.index(indent + "}", i)
        return lines, j, k, indent

    x, j, k, ws = section(s)
    y, a, b, pad = section(p)
    # Split declarations put the result between the two default inputs and
    # their guard. Keep the curated result binding and replace only the inputs
    # and conversion, never the caller's surrounding setup.
    if a >= 5 and j and y[a - 1].strip() == x[j - 1].strip():
        result = re.fullmatch(r"var (\w+): Float;", y[a - 1].strip())
        guard = re.fullmatch(r"if \((\w+) == null\) \{", y[a].strip())
        defaults = re.fullmatch(
            r"var (\w+): libs\.Rand;\n\1 = null;\nvar (\w+): Bool;\n\2 = false;",
            textwrap.dedent("\n".join(y[a - 5 : a - 1])),
        )
        if defaults and result and guard and x[j].strip() == guard[0]:
            converted = "\n".join(y[a : b + 1])
            other = "\n".join(x[:j] + x[k + 1 :])
            rng, mode = defaults.groups()
            if (
                f"Type.typeof({guard[1]})" not in converted
                or f"{result[1]} = 0.0;" not in converted
                or f"{rng}.seed" not in converted
                or f"if ({mode} || " not in converted
                or re.search(rf"^{ws}var (?:{rng}|{mode})\b", other, re.M)
                or any(not line.startswith(pad) for line in y[a - 5 : b + 1])
            ):
                return s
            x[j : k + 1] = [ws + line[len(pad) :] for line in y[a - 5 : a - 1] + y[a : b + 1]]
            return "\n".join(x)
    if a < 2 or "= null;" not in y[a - 2] or "= false;" not in y[a - 1]:
        return s
    body = textwrap.dedent("\n".join(y[a - 2 : b + 1]))
    other = "\n".join(x[:j] + x[k + 1 :])
    decls = []
    for v, typ in re.findall(r"^    var (\w+): ([\w.<>]+);$", p, re.M):
        if re.search(r"\b" + v + r"\b", body) and not re.search(
            r"\bvar " + v + r": " + re.escape(typ) + r"\s*[=;]", other
        ):
            decls.append("var " + v + ": " + typ + ";")
    x[j : k + 1] = [textwrap.indent("\n".join(decls + [body]), ws)]
    return "\n".join(x)


def refine(s, p, aliases):
    """Conservative proposal boundary. Unrecognized input retains the earlier pass."""
    if re.search(
        r"\brt(?:Lib|Random|Frame|Captured|Bound|Direction|Distance|Clock|Rate|Index|Limit|Flag|Owner)\d*\b",
        s,
    ):
        return s
    try:
        return _refine(s, p, aliases)
    except (StopIteration, ValueError, IndexError):
        # A partial block or unsupported indentation cannot justify an edit.
        return s


def _refine(s, p, aliases):
    s = room_and_array(s, p)
    if (
        s.count(" = Type.typeof(") == 1
        and p.count(" = Type.typeof(") == 1
        and "case TClass(Array)" in p
        and "hl.types.ArrayBase" in s
        and ".isPositionEmptyWithoutOneWay" not in s
    ):
        s = dynamic(s, p)
    s = neighborhood(callers(s, p), p)
    s = re.sub(
        r"^( +)if \(this.onDirChange != null && this.dir != (\d+)\) \{\n\1    this.onDirChange\(\2\);\n\1}\n\1this.dir = \2;",
        r"\1var rtDirection = \2;\n\1if (this.onDirChange != null && this.dir != rtDirection) {\n\1    this.onDirChange(rtDirection);\n\1}\n\1this.dir = rtDirection;",
        s,
        flags=re.M,
    )

    if (
        "isPositionEmptyWithoutOneWay" not in s
        or "if (!Std.is(" not in s
        or ".sightCheckCase(" not in s
        or ".collisions[" not in s
    ):
        return s
    key = re.compile(
        r"^( +)if \(!Std.is\(([^\n]+?)\) && !Std.is\(([^\n]+?)\)\) \{\n\1    (\w+) = false;\n\1} else \{\n(.*?)^\1}",
        re.M | re.S,
    )
    # Start at the last guard so offsets for earlier regions remain valid.
    for num, m in reversed(list(enumerate(key.finditer(s)))):
        pad, a, b, test, body = m.groups()
        if ".hasColl(" not in body:
            continue
        tail = s[m.end() :]
        cb = re.search(r"(\w+)\.isPositionEmptyWithoutOneWay", tail)
        if not cb or ".sightCheckCase(" not in tail[: cb.start()] or "for (" not in tail[: cb.start()]:
            continue
        pre = s[: m.start()]
        head = f"{pad}if (Std.is({a}) || Std.is({b})) {{\n{body}{pad}}} else {{\n{pad}    {test} = false;\n{pad}}}"
        mid = tail[: cb.start()]
        rec = cb[1]
        if "if (null != null)" in mid:
            typ = aliases[num] if num < len(aliases) else "Entity"
            opt, flag, alias = [v + str(num) for v in ("rtLimit", "rtFlag", "rtOwner")]
            if "if (false)" in mid or "false ? " in mid:
                pre += f"{pad}var {flag}:Bool = false;\n"
            pre += f"{pad}var {opt}:Null<Int> = null;\n{pad}var {alias}:{typ} = {rec};\n"
            start = mid.index("if (null != null)")
            split = mid.index("for (", start)
            mid = (
                mid[:start]
                + mid[start:split].replace("this._level", f"(this : {typ})._level")
                + mid[split:].replace(rec + "._level", alias + "._level")
            )
            mid = (
                mid.replace("null != null", opt + " != null")
                .replace("cast(null, Int)", "cast(" + opt + ", Int)")
                .replace("if (false)", "if (" + flag + ")")
                .replace("false ? ", flag + " ? ")
            )
        else:
            opening = re.search(r"^( +)if \([^\n]+\) \{\n((?:\1    \w+ = \w+;\n){3})\Z", pre, re.M)
            if opening:
                outer = opening[1]
                marker = "\n" + outer + "} else {\n" + outer + "    return false;\n" + outer + "}"
                if mid.startswith(marker):
                    for v, val in re.findall(r"(\w+) = (\w+);", opening[2]):
                        decl = re.search(r"^ +var " + v + r": ([\w<>.]+);\n", pre, re.M)
                        if decl:
                            pre = pre.replace(decl[0], "").replace(
                                f"{v} = {val};", f"var {v}: {decl[1]} = {val};"
                            )
                    mid = mid[len(marker) :]
                    tail = tail.rstrip()[:-1] + outer + "}\n" + outer + "return false;\n}"
            if rec == "this" and "for (" in mid:
                start = mid.find(" != null) {")
                split = mid.index("for (")
                if 0 < start < split:
                    mid = (
                        mid[:start]
                        + mid[start:split].replace("this._level", "(this : Entity)._level")
                        + mid[split:]
                    )
        s = pre + head + mid + tail[cb.start() :]
    return _collapse_sight(s)


def _collapse_sight(s):
    # Collapse only duplicated failure paths with the matching bit test.
    x = s.splitlines()
    for i in reversed(range(len(x))):
        row = x[i]
        m = re.match(r"^( +)if \(((\w+) >= 0 && \3 < (\w+).wid && (\w+) >= 0 && \5 < \4.hei)\) \{", row)
        if m:
            pad, cond, a, owner, b = m.groups()
            val = f"{owner}.collisions[{a} + {b} * {owner}.wid]"
            last = val + " & 4 == 0"
            if last not in "\n".join(x[i + 1 : i + 18]):
                continue
            j, k = block(x, i)
            fallback = x[j + 1 : k]
            if len(fallback) < 4 or "\n".join(line.strip() for line in fallback) not in "\n".join(
                line.strip() for line in x[i:j]
            ):
                continue
            success = next(line.strip() for line in x[j - 1 : i : -1] if line.endswith(" = true;"))
            head = f"if (!({cond}) || ({cond} ? {val} & 1 != 0 : true) && {last}) {{"
            if x[i + 1].endswith(" && " + last + ") {"):
                head = f"if (!({cond}) || " + x[i + 1].strip()[4:]
            x[i : k + 1] = [pad + head] + fallback + [pad + "} else {", pad + "    " + success, pad + "}"]
        m = re.match(r"^( +)if \(((\w+)\([^()]+\) && \3\([^()]+\))\) \{", row)
        if m:
            j, k = block(x, i)
            if k == j + 2 and (x[j + 1].endswith(" = false;") or x[j + 1].endswith("return false;")):
                x[i : k + 1] = [m[1] + "if (!(" + m[2] + ")) {", x[j + 1], x[j]] + x[i + 1 : j] + [x[k]]
    s = "\n".join(x)

    def above(m):
        return (
            m[1] + "var rtIndex = " + m[2] + ";\n" + m[0].replace(m[2], "rtIndex")
            if m[0].count(m[2]) == 3
            else m[0]
        )

    s = re.sub(r"^( +)\w+ = .*?&& (\w+ - 1) >= 0 .*;$", above, s, flags=re.M)
    s = re.sub(
        r"^( +)((?:var )?(\w+)(?:: Bool)? = (\w+ > \w+);)\n\1if \(\4\)", r"\1\2\n\1if (\3)", s, flags=re.M
    )
    s = re.sub(r"^( +)(\w+) = (\w+ \+ 1);\n( +for .*?\.\.\.)\2\)", r"\4(\3))", s, flags=re.M)

    s = re.sub(r"^( +)var (\w+): Int = (\w+ \+ 1);\n( +for .*?\.\.\.)\2\)", r"\4(\3))", s, flags=re.M)
    s = re.sub(
        r"^( +)(\w+) = ((\w+) - (\w+));\n(?=\1var \w+T: Int = \(\2 < 0 )",
        r"\1var \2: Int = \3;\n",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)(var \w+: Float = [^\n]+\.cx [^\n]+;\n)(\1var roundtripScale:Float = .*;\n)",
        r"\3\1\2",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)(\w+) = (\w+).collisions;\n\1(\w+) = \3.wid;\n\1(\w+) = (\w+ \+ \w+ \* )\4;\n\1(\w+) = \2\[\5\];",
        r"\1\7 = \3.collisions[\6\3.wid];",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)(\w+) = (?:cast )?(\w+\.(?:wid|fastSpots));\n(?=(?:\1var \w+: [^;\n]+;\n)?\1\w+ = [^\n]*\3)",
        lambda m: "" if len(re.findall(r"\b" + m[2] + r"\b", s)) == 2 else m[0],
        s,
        flags=re.M,
    )
    return relocate(s) if "rtFlag" in s and "var rtFlag1:" not in s else s


def decision_provider(root, s):
    if "RtBlendIndex" in s and "super.getParallaxOnAddCallback(p, tiles, inf)" in s:
        path = root / "level/LevelDisp.hx"
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(path)
        module = path.read_text(encoding="utf-8")
        anchor = "function getParallaxOnAddCallback(p: ParallaxGroup, tiles: Array<Dynamic>,"
        if module.count(anchor) != 1:
            raise ValueError("Unrecognized parallax provider")
        return path, module.replace(anchor, anchor.replace("Array<Dynamic>", "Array<h2d.Tile>"))
    if "tool.DecisionHelper.RecoveredElement<" not in s:
        return None
    path = root / "tool/DecisionHelper.hx"
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(path)
    module = path.read_text(encoding="utf-8")
    anchor = '@:native("tool._DecisionHelper.DecisionElement")\nclass DecisionElement {\n    public var item: Dynamic;'
    if module.count(anchor) != 1 or module.count("function new(item: Dynamic)") != 1:
        raise ValueError("Unrecognized decision provider")
    return path, module.replace(
        anchor,
        'typedef DecisionElement = RecoveredElement<Dynamic>;\n\n@:native("tool._DecisionHelper.DecisionElement")\nclass RecoveredElement<T> {\n    public var item: T;',
    ).replace("function new(item: Dynamic)", "function new(item: T)")


def decision(s, p):
    # A typed item on an erased generic changes the emitted SafeCast to UnsafeCast.
    if "new tool.DecisionHelper(" not in s or "Std.random(4 + 1)" not in s or "tool.CPoint;" not in s:
        return s
    s = s.replace("if (t == this.parent)", "var rtRadius = 4;\n        if (t == this.parent)").replace(
        "Std.random(4 + 1)", "Std.random(rtRadius + 1)"
    )
    s = re.sub(
        r"^( +)var (\w+): Int;\n\1\2 = (\w+.elementsCount);\n\1for \((\w+) in 0\.\.\.\2\)",
        r"\1for (\4 in 0...\3)",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)((?:\w+ = )?)(\w+\.all\[\w+\])\.item;",
        lambda m: (
            m[1]
            + (m[2] or "var rtIgnored:tool.CPoint = ")
            + f"(cast {m[3]} : tool.DecisionHelper.RecoveredElement<tool.CPoint>).item;"
        ),
        s,
        flags=re.M,
    )
    s = s.replace("this.cx < t.cx", "t.cx > this.cx")
    s = re.sub(
        r"^( +)(\w+\._setF\(\d+, [^\n]*Math.random[^\n]*\* )this.cd.baseFps",
        r"\1var rtRate = this.cd;\n\1\2rtRate.baseFps",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)if \(!this.cd._hasSetF\((\d+), (.*) \* this.cd.baseFps,",
        r"\1var rtClock = this.cd;\n\1var rtRate = this.cd;\n\1if (!rtClock._hasSetF(\2, \3 * rtRate.baseFps,",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)var (\w+): Int;\n\1if \((\w+) < (\w+)\) \{\n\1    \2 = \4;\n\1} else \{\n\1    if \((\w+) < \3\).*?^\1}\n\1var (\w+): Platform;\n\1\6 = super.get_pf\(\);\n\1(\w+).goto\(\2, \6.walkY\);",
        r"\1\7.goto((\3 < \4 ? \4 : (\5 < \3 ? \5 : \3)), super.get_pf().walkY);",
        s,
        flags=re.M | re.S,
    )
    s = re.sub(
        r"^( +)var (\w+): Int = (\([^\n]+\));\n\1var (\w+): Platform;\n\1\4 = super.get_pf\(\);\n\1(\w+).goto\(\2, \4.walkY\);",
        r"\1\5.goto(\3, super.get_pf().walkY);",
        s,
        flags=re.M,
    )
    return s


def bind_adapters(s, p, module):
    # Resolve wrappers only where the parameter is unused and the environment is explicit.
    def try_bind(m):
        dest, arg, typ, fn, ctx, vals = m.groups()
        decl = re.search(
            r"^    public static function "
            + fn
            + r"\((\w+): "
            + ctx
            + r", (\w+): "
            + re.escape(typ)
            + r"\): Void \{\n(.*?)^    }",
            module,
            re.M | re.S,
        )
        if not decl or re.search(r"\b" + decl[2] + r"\b", decl[3]):
            return m[0]
        expr = f"    {dest} = ({arg}: {typ}) -> {fn}({ctx}.Ctx({vals}), {arg});"
        expanded = captured_callbacks(expr, p, module)
        if expanded == expr:
            return m[0]
        return expanded.replace("function(" + decl[2] + ":", "function(" + arg + ":", 1)

    return re.sub(
        r"^    ([\w.]+) = function\((\w+): ([\w.]+)\): Void \{ (__anon_\d+)\((__ClosureCtx_\d+)\.Ctx\(([\w., ]+)\), \2\); };",
        try_bind,
        s,
        flags=re.M,
    )


def scalar_captures(s):
    s = re.sub(
        r"^( +)var (\w+): Array<Int> = (\w+);\n\1var (\w+): Int = \2\[0\] \+ 1;\n\1\2\[0\] = \4;",
        r"\1var \4: Int = ++\3[0];",
        s,
        flags=re.M,
    )
    for m in list(
        re.finditer(r"var (\w+): Array<(Int|Float|Null<Float>|Bool)> = \[(0(?:\.0)?|null|false)\];", s)
    ):
        name, typ, val = m.groups()
        t = re.sub(
            r"^( +)var (\w+): Array<" + typ + "> = " + name + r";\n\1\2\[0\] = ",
            r"\1" + name + "[0] = ",
            s,
            flags=re.M,
        )
        if t == s or re.search(r"\b" + name + r"\b(?!\[0\])", t.replace(m[0], "")):
            continue
        s = t.replace(m[0], f"var {name}: {typ} = {val};").replace(name + "[0]", name)
    return s


def guarded_cooldown(s):
    guard = r"^( +)if \((\w+ != null && \w+ < \w+.frames && false)\) \{\n\1    continue;\n\1}\n(\1if \([^\n]+ <= 0.0 .*?^\1})\n(?=\1    |^ +}\n)"
    return re.sub(
        guard,
        lambda m: m[1] + "if (!(" + m[2] + ")) {\n" + textwrap.indent(m[3], "    ") + "\n" + m[1] + "}\n",
        s,
        flags=re.M | re.S,
    )


def sprite_argument(s):
    return re.sub(
        r"^( +)(var (\w+): HSprite = \w+.spr;\n)\1(var (\w+): String = [\w.]+;)\n +\3.set\(null, \5, 0\);",
        r"\1\2\1var rtSource:SpriteLib = null;\n\1\4\n\1var rtFrameIndex = 0;\n\1\3.set(rtSource, \5, rtFrameIndex);",
        s,
        flags=re.M,
    )


def more_defaults(s):
    if "null.addChild(" not in s:
        s = re.sub(
            r"^( +)(if \()0 < 0( \|\| !\w+.groups.exists\(.*\.frames.length <= )0\) \{",
            r"\1var rtStartFrame:Int = 0;\n\1\2rtStartFrame < 0\3rtStartFrame) {",
            s,
            flags=re.M,
        )
    s = re.sub(
        r"^( +)var (\w+): Array<Int> = (\w+);\n(\1var [^\n]+;\n)\1\2\[0\] = ",
        r"\4\1var \2: Array<Int> = \3;\n\1\2[0] = ",
        s,
        flags=re.M,
    )
    if "createPagedSections(" in s:
        s = re.sub(
            r"^( +)var (\w+): Array<[^\n]+> = (\w+);\n(?=\1var \w+: \(\(Array<Dynamic>)",
            r"\1var \2: Array<Dynamic> = cast \3;\n",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^( +)var (\w+): \(\(Array<Dynamic>, Array<Dynamic>\) -> Void\) = cast (this\.\w+);\n\1var (\w+): \(\(Array<Dynamic>, Array<Dynamic>\) -> Void\) = \(\2 == null \? null : \(var1, var2\) -> \2\(cast var1, \(cast \(var2\)\)\)\);",
            r"\1var \4: ((Array<Dynamic>, Array<Dynamic>) -> Void) = cast \3;",
            s,
            flags=re.M,
        )
    return s


def angle_calls(s, p, module):
    if "dynOnExecute" not in s or "Math.atan2" not in s or ".linePreviewFaded(" not in s:
        return s
    # The loop body must retain the pre-increment index for every use.
    if "rtCounter" in s:
        return s
    s = bind_adapters(s, p, module)
    s = re.sub(
        r"^( +)(?:var )?(\w+)(?:: Float)? = this.cx \+ this.xr;\n\1(\w+) = \((\(\w+.cx \+ \w+.xr\) \* 24.0) < \2 \* 24.0",
        r"\1\3 = ((this.cx + this.xr) * 24.0 > \4",
        s,
        flags=re.M,
    )
    s = re.sub(r"(\(\w+.cx \+ \w+.xr\) \* 24.0) < (\(this.cx \+ this.xr\) \* 24.0)", r"\2 > \1", s)
    s = re.sub(
        r"^( +)if \(((\w+) != null && \3.life > 0 && !\3.destroyed)\) \{\n(.*?)^\1} else \{\n\1    (\w+) = null;\n\1}",
        r"\1if (!(\2)) {\n\1    \5 = null;\n\1} else {\n\4\1}",
        s,
        flags=re.M | re.S,
    )
    s = re.sub(
        r"^( +)(\w+ = this.cx \+ this.xr - .*;\n)(\1var roundtripScale:Float = .*;\n)",
        r"\3\1\2",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)if \((\w+) == null\) \{\n\1    (\w+) = this.dir;\n\1} else \{\n\1    \3 = (.*);\n\1}\n\1(\w+) = \3;",
        r"\1\5 = (\2 == null ? this.dir : \4);",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)if \((\w+)\) \{\n\1    (\w+) = (\w+);\n\1} else \{\n\1    \3 = (\w+\[0\]);\n\1}\n\1(\w+\[0\]) = \3;",
        r"\1\6 = (\2 ? \4 : \5);",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)var (\w+): Int = (cast\(.*\));\n\1var (\w+): Float = (cast\(.*\));\n\1(\w+).hJump\(\2 \* \4,",
        r"\1\6.hJump(\3 * \5,",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)var (\w+): Null<Int> = (\w+.props.count);\n\1for \((\w+) in 1...cast\(\2, Int\)\) \{",
        r"\1var rtCounter = 1;\n\1var \2: Null<Int> = \3;\n\1while (rtCounter < cast(\2, Int)) {\n\1    var \4 = rtCounter++;",
        s,
        flags=re.M,
    )
    if "var rtCounter" in s:
        s = re.sub(
            r"^( +)(\w+) = this.getOldSkillInfos\(([^\n]+)\);\n\1\w+ = \2.props;\n\1(\w+) = 0.5 \* cast\(\2.props.ang, Float\) \* i;",
            r"\1\4 = 0.5 * cast(this.getOldSkillInfos(\3).props.ang, Float) * i;",
            s,
            flags=re.M,
        )
        s = re.sub(r"^( +)\w+ = (\w+).props;\n(?=\1\w+ = .*cast\(\2.props.count)", "", s, flags=re.M)
        s = re.sub(r"^( +)\w+ = (\w+)._level;\n(?=\1\2._level.fx.linePreviewFaded)", "", s, flags=re.M)
    return scalar_captures(guarded_cooldown(s))


def _forwarded_coordinates(s, module):
    m = re.search(r"\(\) -> (__anon_\d+)\((__ClosureCtx_\w+).Ctx\(\w+, \(this.cx ", s)
    if not m:
        return False
    fn, ctx = m.groups()
    h = re.search(
        r"^    public static function " + fn + r"\((\w+): " + ctx + r"\): Void \{\n(.*?)^    }",
        module,
        re.M | re.S,
    )
    if not h:
        return False
    fields = [
        f"(switch ({h[1]}) {{ case {ctx}.Ctx({args}): __param; }})"
        for args in ("__param, _, _", "_, __param, _", "_, _, __param")
    ]
    return h[2].strip() == f"{fields[0]}({fields[1]}, {fields[2]});"


def recover_skills(s, module):
    """Opt-in source proposals for two initializer shapes. Require a strict rebuild."""
    if re.search(r"\b(?:rtCall|rtX|rtY|rtRange|rtClock|rtBomb|rtInCinematic)\b", s):
        return s
    if ".dynOnTouchEntity" in s and ".entityHorizontalTeleport(" in s and _forwarded_coordinates(s, module):
        s = narrow_callbacks(s)
        s = re.sub(
            r"^    (var (\w+): Float = cast\(\w+.props.distance, Float\) \+ 2.0;\n    var (\w+): Int = .*;)\n    for \((\w+) in 1...\3\) \{",
            r"    var rtRange = 1;\n    \1\n    while (rtRange < \3) {\n        var \4 = rtRange++;",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^        var (?:dir|cy)\d+: Int = (\w+\.\w+);\n(?=        var \w+: Int = .*\1)",
            "",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^        if \(!(\w+)\) \{\n            break;\n        }\n        (\w+) = \(\) -> __anon_\d+\(__ClosureCtx_\w+\.Ctx\((\w+), (\(this.cx .*?), (\(this.cy .*?)\)\);\n        (.*\.delayer.addS\(null, \2, .*;)",
            r"""        if (\1) {
            var rtCall = \3;
            var rtX = \4;
            var rtY = \5;
            var \2 = () -> rtCall(rtX, rtY);
            \6
        } else {
            break;
        }""",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^( +)if \((\w+) == -1\) \{\n +var (\w+): Int = (\w+.cx);\n +(\w+) = this.aTarget;\n +if \(\5.cx >= \3\) \{\n(.*?)^ +} else \{\n +(\w+) = true;\n +}\n\1} else \{",
            r"\1if (\2 == -1 && \4 > this.aTarget.cx) {\n\1    \7 = true;\n\1} else {",
            s,
            flags=re.S | re.M,
        )
        s = teleport_arguments(s)
        s = s.replace(
            "if (var10 != null) {\n            atk.playReleaseSfx",
            "if (var10 == null) return;\n        {\n            atk.playReleaseSfx",
        )
        s = s.replace(
            "            return;\n        }\n    }\n    return;\n};\n}",
            "        }\n    }\n    return;\n};\n}",
        )
        s = re.sub(
            r"^( +)(var \w+: Float = this.cx \+ this.xr - .*;\n)(\1var roundtripScale:Float = .*;\n)",
            r"\3\1\2",
            s,
            flags=re.M,
        )
    if ".switchRoomSkill." in s and ".energyBallSkill." in s:
        s = re.sub(
            r"^( +)if \(!(\w+)\) \{\n +break;\n\1}\n\1(this.addOrgue\(.*;)",
            r"\1if (\2) {\n\1    \3\n\1} else {\n\1    break;\n\1}",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^( +)this.cd._setS\((\-?\d+), (.*), false\);",
            r"\1var rtClock = this.cd;\n\1rtClock._setF(\2, \3 * this.cd.baseFps, false);",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^( +)var (\w+): [\w.]+ = this;\n\1if \((\w+) == null\) \{\n\1    (\w+) = 0.0;\n\1} else \{\n\1    \4 = \3.frames;\n\1}\n\1\4 /= this.cd.baseFps;\n(?:\1\4 \+= (0.2);\n)?\1\2\.(setAffectS\(6, |lockAiS\()\4\);",
            lambda m: (
                m[1]
                + "this."
                + m[6]
                + f"({m[3]} == null ? 0.0 : {m[3]}.frames) / this.cd.baseFps"
                + (" + 0.2" if m[5] else "")
                + ");"
            ),
            s,
            flags=re.M,
        )
        s = s.replace(
            "this.dir, false, 90, 1.0, this.laserBeamSkill", "this.dir, 90, 1.0, this.laserBeamSkill"
        )
        s = re.sub(r"^( +)\w+ = (\w+\.c[xy]);\n(?=\1\w+ = \2 [+-] )", "", s, flags=re.M)
        s = s.replace(
            "randomSay2 = this.randomSay;\n            if (currentSay2 >= randomSay2.length)",
            "if (currentSay2 >= this.randomSay.length)",
        )
        s = re.sub(
            r"^( +)([\w.]+\.dynOnCharging) = function\((\w+): Float\): Void \{ (__anon_\d+)\((__ClosureCtx_\d+).Ctx\(this, (\w+)\), \3\); };",
            lambda m: charged(m, module),
            s,
            flags=re.M,
        )
        s = room_scope(scalar_slot(collector_locals(room_transition(receiver_order(s, module), module))))
    return s


def charged(m, module):
    pad, dest, arg, fn, ctx, cell = m.groups()
    h = re.search(
        r"^    public static function " + fn + r"\((\w+): " + ctx + r", (\w+): Float\): Void \{\n(.*?)^    }",
        module,
        re.M | re.S,
    )
    if not h:
        return m[0]
    body = re.sub(r"\b" + h[2] + r"\b", arg, h[3])
    for slot, val in [("__param, _", "this"), ("_, __param", cell)]:
        body = body.replace(f"(switch ({h[1]}) {{ case {ctx}.Ctx({slot}): __param; }})", val)
    if ctx in body:
        return m[0]
    return pad + dest + " = function(" + arg + ": Float): Void {\n" + body + pad + "};"


def narrow_callbacks(s):
    def local(m):
        return m[1] + relocate(m[2]) + "\n};"

    return re.sub(r"^(    \w+.dynOnTouchEntity = .*? -> \{\n)(.*?)\n^};", local, s, flags=re.M | re.S)


def receiver_order(s, module):
    # Keep the iteration value separate from the loop counter when captured.
    s = re.sub(
        r"^( +)if \(([^\n]+\.getGroundYr\([^\n]+)\) \{\n\1    (\w+) = true;\n\1} else \{\n(.*?)^\1}",
        r"\1if (!(\2)) {\n\4\1} else {\n\1    \3 = true;\n\1}",
        s,
        flags=re.M | re.S,
    )
    s = re.sub(
        r"^    var (\w+): Int = (cast\(\w+.props.count, Int\) \+ 2);\n    for \((\w+) in 1...\1\) \{\n        (\w+) = this.delayer;\n        (\w+) = \(\) -> \{\n(.*?)^    };\n        (\w+) = \5;\n        \4.addS\(null, \7, (.*)\);",
        r"""    var rtBomb = 1;
    var \1: Int = \2;
    while (rtBomb < \1) {
        var \3 = rtBomb++;
        this.delayer.addS(null, {
        \5 = () -> {
\6    };
        \7 = \5;
        \7;
        }, \8);""",
        s,
        flags=re.M | re.S,
    )
    s = re.sub(
        r"^( +)o1 = o.next\(\);\n( +var \w+: tool.Area = .*;\n)\1if \((o1.life > 0 && !o1.destroyed)\) \{\n(.*?)^\1} else \{\n\1    (\w+) = false;\n\1}\n\1if \(\5\)",
        r"\1var o1 = o.next();\n\2\1if (!(\3)) {\n\1    \5 = false;\n\1} else {\n\4\1}\n\1if (\5)",
        s,
        flags=re.M | re.S,
    )
    return s


def room_transition(s, module):
    s = re.sub(r"^( +)(this.battleZone = .*;)$", r"\1\2\n\1var rtInCinematic:Bool = false;", s, flags=re.M)
    s = re.sub(
        r"\(this._level.entitiesByClass.get\((\d+)\) : Array<Dynamic>\)\[0\].isActive",
        r"(cast this._level.entitiesByClass.get(\1) : Array<en.FocusEntity>)[0].isActive",
        s,
    )

    def closure(m):
        fn, ctx = m.groups()
        h = re.search(
            r"^    public static function " + fn + r"\((\w+): " + ctx + r"\): Void \{\n(.*?)^    }",
            module,
            re.M | re.S,
        )
        if not h:
            return m[0]
        body = h[2]
        for slot, val in [("__param, _", "rtInCinematic"), ("_, __param", "this")]:
            body = body.replace(f"(switch ({h[1]}) {{ case {ctx}.Ctx({slot}): __param; }})", val)
        if ctx in body:
            return m[0]
        return "function() {\n" + body + "    }"

    s = re.sub(r"\(\) -> (__anon_\d+)\((__ClosureCtx_\d+).Ctx\(false, this\)\)", closure, s)
    pattern = r"^( +)if \(this._level == null\) \{\n\1    \w+ = null;\n\1} else \{\n\1    if \(this._level == null\) \{\n\1        \w+ = null;\n\1    } else \{\n\1        \w+ = this._level.map;\n\1    }\n\1    \w+ = \w+.getRoomAt\(this.cx, this.cy\);\n\1}\n"
    pair = (
        pattern
        + r"\1(?:var )?(\w+)(?:: Int)? = \w+.x \+ (\w+).cx;\n"
        + pattern.replace("^( +)", r"\1")
        + r"\1(\w+).setPosCase\(\2, \w+.y \+ \3.cy, null, null\);"
    )

    def args(m):
        pad, x, marker, receiver = m.groups()
        if receiver == "this":
            return m[0]
        room = "(this._level == null ? null : (this._level == null ? null : this._level.map).getRoomAt(this.cx, this.cy))"
        return f"{pad}{receiver}.setPosCase({room}.x + {marker}.cx, {room}.y + {marker}.cy, null, null);"

    return re.sub(pair, args, s, flags=re.M)


def teleport_arguments(s):
    # Inline a single-use chain only if every definition feeds the call.
    def combine(m):
        pad, block, receiver, args = m.groups()
        defs = re.findall(r"^ +(?:var )?(\w+)(?:: [\w.]+)? = (.*);$", block, re.M)
        if len(defs) != 7 or defs[:2] != [(receiver, "this._level.fx"), (args.split(",")[0], "this")]:
            return m[0]
        expr = receiver + ".entityHorizontalTeleport(" + args + ");"
        for name, rhs in reversed(defs):
            if not re.fullmatch(r"[\w. +*()-]+", rhs) or re.search(r"\w\(", rhs):
                return m[0]
            expr, count = re.subn(r"\b" + name + r"\b", "(" + rhs + ")" if " " in rhs else rhs, expr)
            if count != 1:
                return m[0]
        return pad + expr

    return re.sub(
        r"^(?=( +)\w)((?:\1(?:var )?\w+(?:: [\w.]+)? = [^;\n]+;\n){7})\1(\w+)\.entityHorizontalTeleport\((.*)\);",
        combine,
        s,
        flags=re.M,
    )


def collector_locals(s):
    s = re.sub(
        r"^( +)var (\w+): [\w.]+ = (\w+\[0\]);\n\1\3.sprScaleY = (\w+);\n\1\2.sprScaleX = \4;",
        r"\1\3.sprScaleX = \3.sprScaleY = \4;",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^            if \(o1._level != null\) \{\n                if \(o1._level == null\) \{\n                    (\w+) = null;\n                } else \{\n                    \1 = o1._level.map;\n                }\n                if \(\1 != null\) \{\n(.*?)^                } else \{\n                    (\w+) = false;\n                }\n            } else \{\n                \3 = false;",
        r"            if (o1._level != null && (o1._level == null ? null : o1._level.map) != null) {\n\2            } else {\n                \3 = false;",
        s,
        flags=re.M | re.S,
    )
    s = re.sub(
        r"^    var (\w+): (\(Void -> [\w.]+\));\n    var (\w+): \(Void -> Void\);\n(.*?)^        this.delayer.addS\(null, \{\n        \1 = \(\) -> \{\n(.*?)^    };\n        \3 = \1;\n        \3;\n        }, ",
        r"\4        this.delayer.addS(null, (() -> {\n\5    } : \2), ",
        s,
        flags=re.M | re.S,
    )
    return re.sub(
        r"^(    this\.\w+Skill\.dynOn(?:Interrupt|Execute) = [^;\n]+\{\n)(.*?)\n^};",
        lambda m: m[1] + uniform_clocks(cooldown_locals(relocate(m[2]))) + "\n};",
        s,
        flags=re.M | re.S,
    )


def scalar_slot(s):
    # Only convert non-escaping, single-slot object cells with one writer.
    for m in re.finditer(r"var (\w+): Array<([\w.]+)> = \[null\];", s):
        name, typ = m.groups()
        alias = re.search(r"var (\w+): Array<" + re.escape(typ) + "> = " + name + ";", s)
        if not alias:
            continue
        slot = r"\b(?:" + name + "|" + alias[1] + r")\b"
        tail = s[m.end() :].replace(alias[0], "", 1)
        if re.search(slot + r"(?!\[0\])", tail) or len(re.findall(slot + r"\[0\] = ", tail)) != 1:
            continue
        return s[: m.start()] + f"var {name}: {typ} = null;" + re.sub(slot + r"\[0\]", name, tail)
    return s


def cooldown_locals(s):
    """Narrow a single-assignment receiver only within its lexical block."""
    lines = s.splitlines()
    for i, line in enumerate(lines):
        d = re.fullmatch(r"    var (\w+): tool\.Cooldown;", line)
        if not d:
            continue
        name = d[1]
        ref = re.compile(r"\b" + name + r"\b")
        uses = [j for j in range(i + 1, len(lines)) if ref.search(lines[j])]
        if not uses:
            continue
        j = uses[0]
        init = re.fullmatch(r"( +)" + name + r" = this\.cd;", lines[j])
        if not init or any(row.strip() and not row.startswith(init[1]) for row in lines[j : uses[-1] + 1]):
            continue
        if any(re.search(r"\b" + name + r"\s*=(?!=)", lines[k]) for k in uses[1:]):
            continue
        lines[i] = ""
        lines[j] = init[1] + f"var {name}: tool.Cooldown = this.cd;"
    return "\n".join(line for line in lines if line)


def room_scope(s):
    # Both callbacks belong to the same inlined helper. Capture its receiver
    # after its Boolean parameter, and release helper locals at the scope end.
    flag = "    var rtInCinematic:Bool = false;"
    start = s.find(flag)
    calls = "    this._level.delayer.addS(null, function() {"
    a = s.find(calls, start)
    end = s.find("\n    (cast this._level.entitiesByClass.get(", a)
    if start < 0 or a < 0 or end < 0 or s.count(calls, a, end) != 2 or "rtRoomSelf" in s:
        return s
    block = s[start:a].replace(flag, flag + "\n    var rtRoomSelf = this;")
    for body in s[a:end].split(calls)[1:]:
        block += calls + re.sub(r"\bthis\b", "rtRoomSelf", body)
    return s[:start] + "    {\n" + textwrap.indent(block, "    ") + "\n    }" + s[end:]


def uniform_clocks(s):
    if ".stepPhase1" not in s or ".stepPhase3" not in s:
        return s
    # Equal inlined tails must reuse the same registers for HL block sharing.
    # Only fold a full expansion with matching key, aliases, and mutation order.
    pattern = r"^( +)var (\w+): Float = Math\.ffloor\((.+) \* 1000\.0\) / 1000\.0;\n\1(?:var )?(\w+)(?:: tool\.Cooldown\.CdInst)? = (\w+)\.fastCheck\.get\((\d+)\);\n\1if \(!\(\4 != null && \2 < \4\.frames && false\)\) \{\n((?:\1    .*\n)+)\1}"

    def fold(m):
        pad, f, expr, g, c, key, body = m.groups()
        ci = re.search(r"(\w+) = new tool\.Cooldown\.CdInst", body)
        if not ci:
            return m[0]
        i = ci[1]
        expected = f"""if ({f} <= 0.0 && {g} != null) {{
    if ({g} != null) {{
        {c}.cdList.remove({g});
        {g}.frames = 0.0;
        {c}.fastCheck.remove({g}.k);
    }}
}} else {{
    if ({g} != null) {{
        {g}.frames = {f};
    }} else {{
        {i} = new tool.Cooldown.CdInst({key}, {f});
        {c}.fastCheck.set({key}, {i});
        {c}.cdList.push({i});
    }}
}}"""
        if textwrap.dedent(body).strip() != expected:
            return m[0]
        return f"{pad}{c}._setF({key}, {expr}, false);"

    s = re.sub(pattern, fold, s, flags=re.M)
    s = re.sub(
        r"^( +)var (\w+): Int = (this\.(?:phase|numAtkBeforePause));\n\1if \(\2 (== \d|> 0)\) \{",
        r"\1if (\3 \4) {",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)var (\w+): Int = (this\.stepPhase\d+);\n\1if \(\2 == 1\) \{\n\1    (\w+) = (\d+\.0);\n\1} else \{\n\1    \4 = (\(\3 == 2 .*\));\n\1}\n\1(\w+\._setF\(\d+, )\4 \*",
        r"\1\7(\3 == 1 ? \5 : \6) *",
        s,
        flags=re.M,
    )
    return s


def batch_forms(s, p, module):
    """Propose source-level repairs. Require a fresh strict rebuild before acceptance."""
    if "rtBatch" in s:
        return s
    if "function createLegalMentions(" in s:
        s = re.sub(r" = new hl.NativeArray<.*?>\((\d+)\);", r" = untyped $aalloc(\1);", s)
    s = scope_locals(branch_locals(recover_iterations(s)))
    s = indexed_controls(s)
    if "function onBuff(" in s and "item18._itemData" in s:
        s = s.replace('var var23: String = "";', "var var23: String;")
    if ("function getDiveAttackData(" in s or "function getEliteSkillInfos(" in s) and "Data." in s:
        s = re.sub(
            r"^    for \((\w+) in (\(cast .*\))\) \{",
            r"""    var rtBatchList = \2;
    var rtBatchPos = 0;
    while (rtBatchPos < rtBatchList.length) {
        var \1 = rtBatchList[rtBatchPos++];""",
            s,
            flags=re.M,
        )
    if "var rtAffixes" in s:
        s = re.sub(
            r"^        for \((\w+) in (rtAffixes|this.itemInf.legendAffixes)\) \{",
            lambda m: (
                ("        var rtBatchOther = this.itemInf.legendAffixes;\n" if m[2] != "rtAffixes" else "")
                + "        var rtBatchI = 0;\n        while (rtBatchI < "
                + ("rtAffixes" if m[2] == "rtAffixes" else "rtBatchOther")
                + ".length) {\n            var "
                + m[1]
                + " = "
                + ("rtAffixes" if m[2] == "rtAffixes" else "rtBatchOther")
                + "[rtBatchI++];"
            ),
            s,
            flags=re.M,
        )
    if "function getPossibleWeapons(" in s and "super.getTargetTier(this.tier)" in s:
        s = (
            s.replace("    var allWeapons:", "    var rtBatchSelf = this;\n    var allWeapons:")
            .replace("this.", "rtBatchSelf.")
            .replace("super.getTargetTier", "rtBatchSelf.getTargetTier")
        )
    if "var rtChooser:" in s:
        s = re.sub(
            r"^( +)var (\w+): Int = (\w+\(.*\.frames.length\));\n\1var (\w+): Null<Int> = \2;",
            r"\1var \4: Null<Int> = \3;",
            s,
            flags=re.M,
        )
    if "var rtAction:" in s:
        s = re.sub(
            r"^( +)var (\w+): Bool;\n(\1if \((.*ENABLE_KEY.*)\) \{\n\1    \2 = false;\n\1} else \{\n\1    \2 = (hxd.Key.isPressed\(\w+\));\n\1}\n\1\w+ = \2;)",
            lambda m: (
                m[1]
                + "var "
                + m[2]
                + ": Bool = "
                + m[4]
                + " ? false : "
                + m[5]
                + ";\n"
                + m[3].splitlines()[-1]
            ),
            s,
            flags=re.M,
        )
    if ".getOnlyName(false)" in s and s.count(".getOnlyName(false)") >= 10:
        s = re.sub(
            r"^( +)(var \w+: tool.InventItemKind = .*;)",
            r"\1var rtBatchNames = false;\n\1\2",
            s,
            count=1,
            flags=re.M,
        ).replace(".getOnlyName(false)", ".getOnlyName(rtBatchNames)")
    if "function onDie(" in s:
        s = re.sub(
            r"^( +)if \(this.lastAtkData.source != null && Std.is\(this.lastAtkData.source, (\w+\.\w+)\)\)",
            r"\1var rtBatchAttack = this.lastAtkData;\n\1if (rtBatchAttack.source != null && Std.is(rtBatchAttack.source, \2))",
            s,
            flags=re.M,
        )
    if "nameBossTxt.get_textWidth()" in s:
        s = re.sub(
            r"var (\w+): Int = (Std.int\(.*nameBossTxt.get_textWidth.*>> 1;)", r"var \1: Float = \2", s
        )
    s = stage_rectangles(s)
    s = re.sub(
        r"^( +)var (\w+) = (\w+\._fxLineWhite);\n\1var (\w+) = \3;\n\1var (\w+): Int = Std.random\(\4.length\);\n\1(var \w+: HParticle = this.alloc\w+\()\2\[\5\]",
        r"\1\6\3[Std.random(\3.length)]",
        s,
        flags=re.M,
    )
    if "function createMask(" in s:
        s = re.sub(r"\((\w+ >>> 24) : UInt\)", r"(\1 : Int)", s)
    if "._fxLightningBall" in s:
        s = re.sub(
            r"\(e.cy \+ e.yr\) \* 24.0 - \(3.0 \+ Math.random\(\) \* \(e.hei - 3.0\)\)",
            r"{ var rtBatchHeight = e.hei; (e.cy + e.yr) * 24.0 - (3.0 + Math.random() * (rtBatchHeight - 3.0)); }",
            s,
        )
    if "var GRID: Int = 24;" in s:
        s = re.sub(
            r"^( +)var (\w+): HParticle = this\.(allocTop(?:Normal)?\()",
            r"\1var rtBatchFx = this;\n\1var \2: HParticle = rtBatchFx.\3",
            s,
            flags=re.M,
        )
    if "function onChangeSpr(" in s and ".playDookuAnim(" in s:
        s = s.replace(", 1, false, 6, 1.2, null);", ", 1, 6, 1.2, null);")
    s = s.replace("() -> new SkinSelector(1, this)", "function(): Void { new SkinSelector(1, this); }")
    if "modelNumRandDeck.pop()" in s:
        s = s.replace(
            "cast(this.modelNumRandDeck.pop(), Int)", "cast((this.modelNumRandDeck.pop() : Null<Int>), Int)"
        )
    s = typed_adapters(serialized_fields(s), p)
    s = narrow_types(local_extents(s, module))
    return callback_types(stage_records(s))


def serialized_fields(s):
    # Preserve the order of iterator, buffer bounds and varint operations.
    if "hxbit.Serializer" not in s or "words2.keys()" not in s:
        return s
    s = re.sub(
        r"^( +)(\w+)\.push\((\w+)\.next\(\)\);",
        r"\1var rtBatchKey = \3.next();\n\1\2.push(rtBatchKey);",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"\(@:privateAccess (\w+)\.size\) < \(@:privateAccess \1\.pos\) \+ 4",
        r"(@:privateAccess \1.pos) + 4 > (@:privateAccess \1.size)",
        s,
    )
    s = re.sub(
        r"^( +)(\w+) = (\w+) \+ 1;\n\1if \(\3 \+ 1 >= 0 && \3 \+ 1 < 128\)",
        r"\1\2 = \3 + 1;\n\1if (\2 >= 0 && \2 < 128)",
        s,
        flags=re.M,
    )
    return s


def typed_adapters(s, p):
    if "createPagedSections(fadeSections," in s:
        s = re.sub(
            r"var (\w+): \(\(Array<Dynamic>, Array<Dynamic>\) -> Void\) = cast (this\.create\w+Section);",
            r"var \1: ((Array<Pkg_cine_Credits_Section>, Array<Dynamic>) -> Void) = cast \2;",
            s,
        )
        s = re.sub(r"(this\.createPagedSections\(fadeSections, \w+, )(\w+),", r"\1cast \2,", s)
    if "this.buildGreenhousePath(" in s:
        s = s.replace(
            "cast this.rng.arraySplice((cast dimCombos : Array<Dynamic>))",
            "(cast this.rng.arraySplice((cast dimCombos : Array<Dynamic>)) : Array<{ var big: Int; var small: Int; }>)",
        )
    if "function onActivate(" in s and "gc.heroWalkUntil(" in s:
        s = re.sub(r"(gc.heroWalkUntil\(.*?, null), 2.0, null\)", r"\1, (null : Void -> Void))", s)
        s = re.sub(
            r"gc.cm.__add\(\(\) -> (this\._level\.lAudio\.playEvent\(.*\)), 0, null\);",
            r"gc.cm.__add(function() { \1; }, 0, null);",
            s,
        )
    # Never infer a zero-trip loop from the class or parameter name. Require
    # the same index, assignment and final field in the original decompilation.
    loop = re.search(
        r"    for \((\w+) in 0\.\.\.frameCount\) \{\n        var (\w+): Array<(Float|Int)>;\n(        \2 = \(\[\] : Array<\3>\);\n        (\w+)\[\1\] = \2;\n    }\n    this\.(?:drawOrders|frameVertices) = \5;)",
        s,
    )
    if (
        loop
        and "function new(frameCount: Int)" in s
        and s.count(" in 0...frameCount)") == 1
        and f"for ({loop[1]} in 0...0) {{\n{loop[4]}" in p
    ):
        s = re.sub(
            r"^(    var \w+: Int = Std.int\(frameCount\);\n)(    var \w+: Array<Array<\w+>> = .*)\n",
            r"\1    var rtBatchZero = 0;\n\2\n",
            s,
            flags=re.M,
        )
        if "var rtBatchZero" in s:
            s = s.replace(" in 0...frameCount)", " in 0...rtBatchZero)")
    return s


def local_extents(s, module):
    if "function resetInsect(" in s and "var type: InsectType;" in s:
        s = re.sub(r"^(    var \w+: Float) = 0\.0;", r"\1;", s, count=1, flags=re.M)
        s = re.sub(
            r"    var (\w+): Int = Type.enumIndex\(insect.type\);\n    switch \(\1\) \{(.*?)\n    }",
            lambda m: (
                "    switch (insect.type) {"
                + m[2]
                .replace("case 0:", "case Big:")
                .replace("case 1:", "case Medium:")
                .replace("case 2:", "case Small:")
                + "\n    }"
            ),
            s,
            flags=re.S,
        )
    if "function drawPipe(" in s and "var childs: Array<DynElem>" in s:
        s = s.replace(
            "childs: Array<Dynamic>",
            "childs: Array<{ var childs: Array<DynElem>; var cx: Int; var cy: Int; }>",
        ).replace("cy: cy, childs: childs", "cy: cy, childs: cast childs")
    return s


def narrow_types(s):
    s = s.replace(
        "(cast (cast this.parent : en.Hero).inventory.items : Array<tool.InventItem>)",
        "cast(this.parent, en.Hero).inventory.items",
    )
    if "var rtBatchSelf = this;" in s:
        s = re.sub(
            r"^(            )var (\w+): User = (.*);\n            if \(\2 != null\) \{\n                var (\w+): User = \3;\n                if \(!\4\.itemMeta.hasUnlockedItem\((\w+).id\) && !(.*)\) \{\n                    continue;\n                }\n            }\n            if \((.*)\) \{\n                var (\w+): CustomGameData = (.*);\n                if \(\8.itemIsLocked\(\5.id\)\) \{\n                    continue;\n                }\n            }\n            filteredWeapons.push\(\5\);",
            r"""            if (\3 == null || \3.itemMeta.hasUnlockedItem(\5.id) || \6) {
                if (!(\7) || !\9.itemIsLocked(\5.id)) {
                    filteredWeapons.push(\5);
                }
            }""",
            s,
            flags=re.M,
        )
    return s


def stage_records(s):
    # Keep the complete row type until after field selection, then narrow the array.
    s = re.sub(
        r'^( +)var (rtBatchList|rtAffixes) = \(cast \(cast (Data\.\w+\.byId\.get\("[^"]+"\)) : (\{ .*? \})\)\.(skills?|legendAffixes) : Array<(.*)>\);',
        r"\1var rtBatchRecord: \4 = cast \3;\n\1var \2 = (cast rtBatchRecord.\5 : Array<\6>);",
        s,
        flags=re.M,
    )
    if "var rtBatchNames" in s and "function onFocus(" in s:
        s = re.sub(r"^    var onlyName\d*: String;\n", "", s, flags=re.M)
        s = re.sub(r"^( +)(onlyName\d* = \w+.getOnlyName\(rtBatchNames\);)", r"\1var \2", s, flags=re.M)
    if ".addBgScroller(" in s:
        s = re.sub(
            r"(super\.addBgScroller\(.*?, cast 1), true, null, null\);", r"\1, (null:Null<Float>), null);", s
        )
    s = re.sub(
        r"^( +)if \((\w+)\.onDirChange != null && \2.dir != (-?1)\) \{\n\1    \2.onDirChange\(\3\);\n\1}\n\1\2.dir = \3;",
        r"\1var rtBatchDir = \3;\n\1if (\2.onDirChange != null && \2.dir != rtBatchDir) {\n\1    \2.onDirChange(rtBatchDir);\n\1}\n\1\2.dir = rtBatchDir;",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"if \(!super.hasSkillCharging\(\) && !this.cd._hasSetS\((\d+), (\(.*?\)), false\)\)",
        r"if (!super.hasSkillCharging() && !{ var rtBatchCd = this.cd; var rtBatchBase = this.cd; rtBatchCd._hasSetF(\1, \2 * rtBatchBase.baseFps, false); })",
        s,
    )
    s = s.replace("if (!(2.0 < (dx4 < 0.0 ? -dx4 : dx4)))", "if (!((dx4 < 0.0 ? -dx4 : dx4) > 2.0))")
    return s


def callback_types(s):
    # Let Haxe adapt typed functions instead of building dynamic closure wrappers.
    if "this.cm.__add(" in s:
        s = re.sub(
            r"^( +)var (\w+): \(Void -> Dynamic\) = \(\) -> (\w+\.(?:zoom|alpha));\n\1var (\w+): \(Void -> Float\) = \(\2 == null \? null : \(\) -> cast\(\2\(\), Float\)\);",
            r"\1var \2: (Void -> Dynamic) = function(): Dynamic { return \3; };\n\1var \4: (Void -> Float) = \2;",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"(var \w+: \(\(Dynamic\) -> Void\) = )\((\w+)\) -> (\w+\.(?:set_zoom\(|alpha = )cast\(\2, Float\)\)?);",
            r"\1function(\2: Dynamic): Void { \3; };",
            s,
        )
        s = re.sub(
            r"(this.cm.__addParallel\()\(\) -> (pr.Game.ME.curLevel.lAudio.playEvent\(.*\)), (\d+), null\);",
            r"\1function(): Void { \2; }, \3, null);",
            s,
        )
    if "function onEnd(" in s and "super.set_healings(super.get_healings() - 1);" in s:
        s = s.replace(
            "super.set_healings(super.get_healings() - 1);",
            "var rtBatchHeal = this;\n        rtBatchHeal.set_healings(rtBatchHeal.get_healings() - 1);",
        )
    if "var lastAng2: Float = this.lastAng;" in s and "this.lastAng = lastAng2 +" in s:
        s = s.replace(
            "var lastAng2: Float = this.lastAng;",
            "var rtBatchAngle = this;\n    var lastAng2: Float = rtBatchAngle.lastAng;",
        ).replace("this.lastAng = lastAng2 +", "rtBatchAngle.lastAng = lastAng2 +")
    for side in ("stompLeft", "stompRight"):
        if f"{side}2 = this.{side};" in s and f"this.{side} = {side}2 " in s:
            s = s.replace(
                f"{side}2 = this.{side};",
                f"var rtBatch{side} = this;\n            {side}2 = rtBatch{side}.{side};",
            ).replace(f"this.{side} = {side}2 ", f"rtBatch{side}.{side} = {side}2 ")
    if "this.titleScreenBg.updateTitleScreen()" in s or "function createMask(" in s:
        s = re.sub(
            r"^( +)if \(!(\w+).pivot.isUndefined && (!?)\2.pivot.usingFactor\) \{",
            r"\1var rtBatchPivot = \2.pivot;\n\1if (!rtBatchPivot.isUndefined && \3rtBatchPivot.usingFactor) {",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^( +)(\w+.setSize\(\w+, Std.int\()(\w+)\)\);",
            r"\1var rtBatchSize: Float = \3;\n\1\2rtBatchSize));",
            s,
            flags=re.M,
        )
    return s


def indexed_controls(s):
    # Restore the positive controller guard and the early returns inside it.
    if not re.search(r"function hasButton(Down|Pressed)ForWeapon\(", s):
        return s
    s = s.replace(
        "    var mainWeaponsLength: Int = this.mainWeapons.length;\n    for (i in 0...mainWeaponsLength)",
        "    for (i in 0...this.mainWeapons.length)",
    )
    s = re.sub(
        r"^( +)if \((parent2.mode & tool.Controller.ENABLE_KEY) != 0 && (\w+) >= 0\) \{\n\1    (\w+) = (hxd.Key.is\w+\(\3\));\n\1} else \{\n\1    \4 = false;",
        r"\1if (\2 == 0 || \3 < 0) {\n\1    \4 = false;\n\1} else {\n\1    \4 = \5;",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"\(parent2.mode & tool.Controller.ENABLE_KEY != 0 && (\w+) >= 0 \? (hxd.Key.is\w+\(\1\)) : false\)",
        r"(parent2.mode & tool.Controller.ENABLE_KEY == 0 || \1 < 0 ? false : \2)",
        s,
    )
    s = re.sub(
        r"^(                var42 = parent2.get_bindings\(\).padA\[var10\];)\n            } else \{\n                return false;\n            }\n(.*?)^                } else \{\n                    return true;\n                }\n                if \(parent2.mode & tool.Controller.ENABLE_KEY != 0 && var90 >= 0\) \{\n                    return (hxd.Key.is\w+\(var90\));\n                }\n                return false;\n            }\n            return true;",
        r"""\1
\2                    if (parent2.mode & tool.Controller.ENABLE_KEY == 0 || var90 < 0) {
                        return false;
                    }
                    return \3;
                }
                return true;
            }
            return true;
            }
            return false;""",
        s,
        flags=re.S | re.M,
    )
    return relocate(s)


def provider_shapes(module):
    module = final_providers(switch_domains(module))
    # Apply same-module parameter fixes after composing all method edits.
    if (
        "this.createPagedSections(fadeSections," in module
        and "((Array<Pkg_cine_Credits_Section>, Array<Dynamic>) -> Void) = cast this.create" in module
    ):
        module = module.replace(
            "createSectionFunc: ((Array<Dynamic>, Array<Dynamic>) -> Void)",
            "createSectionFunc: ((Array<Pkg_cine_Credits_Section>, Array<Dynamic>) -> Void)",
        )
    if "this.buildGreenhousePath(" in module and "(cast this.rng.arraySplice((cast dimCombos" in module:
        module = module.replace(
            "roomAfter: RoomNode, sizes: Array<Dynamic>, toLeft:",
            "roomAfter: RoomNode, sizes: Array<{ var big: Int; var small: Int; }>, toLeft:",
        )
    return module


def branch_locals(s):
    if "var rtAction:" in s and ".third[rtAction]" in s:
        s = relocate(s)
    if (
        'super.autoPlace(r, "tailordaughter"' in s
        and "    this.dir = var25;" in s
        and "    var var25: Int =" in s
    ):
        s = s.replace("    var var25: Int =", "    {\n    var var25: Int =").replace(
            "    this.dir = var25;", "    this.dir = var25;\n    }"
        )
    if "function onFocus(" in s and s.count(".getOnlyName(false)") >= 10:
        for v in re.findall(r"if \(\w+\.hasLevels\(\)\) \{\n +(\w+) = ", s):
            if s.count("    var " + v + ": String;\n") == 1:
                s = s.replace("    var " + v + ": String;\n", "")
                s = re.sub(
                    r"^( +)(if \(\w+\.hasLevels\(\)\) \{\n +" + v + r" = )",
                    r"\1var " + v + r": String;\n\1\2",
                    s,
                    flags=re.M,
                )
    return s


def recover_iterations(s):
    if (
        "skill.setCount(count.i, count.max)" in s
        and "var max: Null<Int>; } = null;\n    var var16: Bool;" in s
        and "var16 = count != null;" in s
        and "if (var16) {" in s
    ):
        s = s.replace("var max: Null<Int>; } = null;\n    var var16: Bool;", "var max: Null<Int>; };")
        s = s.replace(
            """        if (skill.getItem() != null) {
            count = skill.getItem().getCountdown();
            var16 = count != null;
        } else {
            var16 = false;
        }
        if (var16) {""",
            """        if (skill.getItem() != null && (count = skill.getItem().getCountdown()) != null) {""",
        )
    if (
        "function getBossRoom(" in s
        and s.count("for (room in this._level.map.rooms)") == 2
        and "    var var7: Room;" in s
        and not re.search(r"var7\w", s)
    ):
        s = (
            s.replace("    var var7: Room;\n", "")
            .replace(
                "    for (room in this._level.map.rooms) {",
                "    for (rtBatchRoom in this._level.map.rooms) {\n        room = rtBatchRoom;",
            )
            .replace("var7", "room")
            .replace("    for (rtBatchRoom", "    var room: Room;\n    for (rtBatchRoom", 1)
        )
    return s


def scope_locals(s):
    if (
        "var loreRoomRunIds2 = this.loreRoomRunIds;" in s
        and "cast((loreRoomRunIds2.get(var292) : Int), Int)" in s
    ):
        s = s.replace(
            "var loreRoomRunIds2 = this.loreRoomRunIds;",
            "var loreRoomRunIds2: haxe.Constraints.IMap<Dynamic,Int> = cast this.loreRoomRunIds;",
        ).replace("cast((loreRoomRunIds2.get(var292) : Int), Int)", "cast(loreRoomRunIds2.get(var292), Int)")
    if "U35_DOOM_BRINGER_WALK_SPEECH_" in s:
        s = re.sub(r"        var (var57|var104|var160): String;\n", "", s)
        s = re.sub(
            r"^                ((?:var57|var104|var160) = GetText)", r"            var \1", s, flags=re.M
        )
    if "var var2: Int = Type.enumIndex(this.pos);" in s and "y_offsetChainLR" in s:
        s = relocate(s)
    return s


def stage_rectangles(s):
    """Fold only paired, complete stage-size reads in decompiled resize handlers."""
    if "function onResize(" not in s or s.count(".drawRect(0.0, 0.0,") != 2:
        return s
    dims = []
    for axis in ("width", "height"):
        field = "Process.CUSTOM_STAGE_" + axis.upper()
        getter = "hxd.Window.getInstance().get_" + axis + "()"
        dims.append(f"({field} > 0 ? {field} : {getter})")
    w, h = dims
    # Both expanded branches reuse the same Int slot. Capture the widened
    # width before that slot is reused for height.
    expanded = (
        r"var (\w+): Int = Process\.CUSTOM_STAGE_WIDTH;\n"
        r"\s*if \(\1 > 0\) \{\s*\1 = Process\.CUSTOM_STAGE_WIDTH;\s*} else \{\s*\1 = hxd\.Window\.getInstance\(\)\.get_width\(\);\s*}\n"
        r"\s*var (\w+): Float = \1;\s*\1 = Process\.CUSTOM_STAGE_HEIGHT;\n"
        r"\s*if \(\1 > 0\) \{\s*\1 = Process\.CUSTOM_STAGE_HEIGHT;\s*} else \{\s*\1 = hxd\.Window\.getInstance\(\)\.get_height\(\);\s*}"
        r"\s*(\w+)\.drawRect\(0\.0, 0\.0, \2, \1\);"
    )
    compact = (
        r"var (\w+): Int = "
        + re.escape(w)
        + r";\s*var (\w+): Float = \1;\s*var (\w+): Int = "
        + re.escape(h)
        + r";\s*(\w+)\.drawRect\(0\.0, 0\.0, \2, \3\);"
    )
    out = s
    for pattern in (expanded, compact):
        match = re.search(pattern, out)
        if not match or not re.search(
            r"var " + match.groups()[-1] + r": h2d\.Graphics = [^;]+;\s*\Z", out[: match.start()]
        ):
            return s
        out = (
            out[: match.start()]
            + match.groups()[-1]
            + f".drawRect(0.0, 0.0, ({w} : Int), ({h} : Int));"
            + out[match.end() :]
        )
    return out


def switch_domains(module):
    # Use private compile-time types to recover exhaustive lowering without a default assignment.
    for typ, base, pattern, prefix in [
        ("RtBlendIndex", "Int", r"\bRtBlend_(\d+)\b", "RtBlend_"),
        ("RtShotKey", "String", r"\bRtShot_(\w+)\b", "RtShot_"),
        ("RtMobKey", "String", r"\bRtMob_(\w+)\b", "RtMob_"),
    ]:
        if ": " + typ + ")" not in module or "abstract " + typ + "(" in module:
            continue
        labels = "\n".join(re.findall(r"^ +case [^:\n]+:", module, re.M))
        values = list(dict.fromkeys(re.findall(pattern, labels)))
        if values:
            module += "\nprivate enum abstract " + typ + "(" + base + ") from " + base + " {\n"
            module += (
                "".join(
                    "    var " + prefix + v + " = " + ('"' + v + '"' if base == "String" else v) + ";\n"
                    for v in values
                )
                + "}\n"
            )
    return module


def exhaustive_values(s):
    """Declare switch results without an initializer for recognized closed sets."""
    m = re.search(r"var (\w+): h2d.BlendMode = cast null;", s)
    if m and s.count("switch (infBlendMode)") == 1:
        cases = re.findall(r"case (\d+):\s+" + m[1] + r" = h2d\.BlendMode\.\w+;", s)
        if cases == list(map(str, range(11))) and len(re.findall(r"^ +" + m[1] + r" = ", s, re.M)) == 11:
            s = s.replace(m[0], f"var {m[1]}: h2d.BlendMode;").replace(
                "switch (infBlendMode)", "switch (infBlendMode : RtBlendIndex)"
            )
            s = re.sub(r"case (\d+):(?=\s+" + m[1] + r" = h2d\.BlendMode\.)", r"case RtBlend_\1:", s)
    if (
        s.count("function create(k: String") == 1
        and s.count(" -> en.Mob) = null;") == 1
        and s.count("switch (k)") == 1
        and s.count("switch (") == 1
        and "default:" not in s
        and "return createFunc(" in s
        and re.search(r'^        case "\w+":', s, re.M)
        and all(
            re.fullmatch(r'        case "\w+"(?:, "\w+")*:', line)
            for line in s.splitlines()
            if line.lstrip().startswith("case ")
        )
    ):
        s = s.replace(" -> en.Mob) = null;", " -> en.Mob);").replace("switch (k)", "switch (k : RtMobKey)")
        s = re.sub(
            r'^        case ("[\w]+"(?:, "\w+")*):',
            lambda m: re.sub(r'"(\w+)"', r"RtMob_\1", m[0]),
            s,
            flags=re.M,
        )
    return s


def numeric_slots(s):
    """Promote a captured scalar only when its sole alias writes slot zero once."""
    for m in re.finditer(r"var (\w+): Array<(Int|Float)> = \[(0|1|0\.0)\];", s):
        name, typ, value = m.groups()
        alias = re.search(r"var (\w+): Array<" + typ + "> = " + name + ";", s)
        if not alias or alias.start() < m.end() or re.search(r"\b" + alias[1] + r"\b", s[: alias.start()]):
            continue
        slot = r"\b(?:" + name + "|" + alias[1] + r")\b"
        tail = s[m.end() :].replace(alias[0], "", 1)
        if re.search(slot + r"(?!\[0\])", tail) or len(re.findall(slot + r"\[0\] = ", tail)) != 1:
            continue
        return s[: m.start()] + f"var {name}: {typ} = {value};" + re.sub(slot + r"\[0\]", name, tail)
    return s


def skill_adapters(s, module):
    """Inline wrappers only when the generated context and parameters resolve."""
    if not (("function initSkill(" in s or "function initSkills(" in s) and "__ClosureCtx_" in s):
        return s

    def sub(m):
        pad, target, param, fn, ctx, args = m.groups()
        values = args.split(", ")
        head = (
            r"^    public static function "
            + fn
            + r"\((\w+): "
            + ctx
            + (r", (\w+): Float" if param else "")
            + r"\): Void \{\n(.*?)^    }$"
        )
        d = re.search(head, module, re.M | re.S)
        if not d:
            return m[0]
        body = d.groups()[-1]
        if param:
            body = re.sub(r"(?<!\.)\b" + d[2] + r"\b", "rtElapsed", body)

        def read(x):
            a = x[1].split(", ")
            if len(a) != len(values) or a.count("__param") != 1:
                return x[0]
            return values[a.index("__param")]

        body = re.sub(
            r"\(switch \(" + d[1] + r"\) \{ case " + ctx + r"\.Ctx\(([_a-z, ]+)\): __param; \}\)", read, body
        )
        if ctx in body or any(re.search(r"\bvar " + v + r"\b", body) for v in values):
            return m[0]
        return (
            pad
            + target
            + " = function("
            + ("rtElapsed:Float" if param else "")
            + "): Void {\n"
            + body
            + pad
            + "};"
        )

    s = re.sub(
        r"^( +)(\w+\.dynOn\w+) = function\((__lam0: Float)?\): Void \{ (__anon_\d+)\((__ClosureCtx_\d+)\.Ctx\(([\w, ]+)\)(?:, __lam0)?\); };",
        sub,
        s,
        flags=re.M,
    )
    for name in ("playedAnim", "playedNonHeldParryAnim"):
        decl = "var " + name + ": Array<Dynamic> = [false];"
        if decl in s and not re.search(r"\.Ctx\([^\n]*\b" + name + r"\b", s):
            s = s.replace(decl, "var " + name + ": Bool = false;")
            s = re.sub(
                r"var (\w+): Array<Dynamic>(?:;\n +\1)? = " + name + r";\n +\1\[0\] = ", name + " = ", s
            )
            s = s.replace(name + "[0]", name)
    return s


def delayed_hits(s, module):
    if "shockWaveHit" not in s:
        return s

    def emit(m):
        receiver, fn, ctx, callback, x, y, delay = m.groups()
        if "function " + fn + "(f: " + ctx + "): Void" not in module:
            return m[0]
        return (
            "        var rtHit = "
            + callback
            + ";\n        var rtHitX:Float = "
            + x
            + ";\n        var rtHitY:Float = "
            + y
            + ";\n        "
            + receiver
            + ".addS(null, function():Void { rtHit(rtHitX,rtHitY); }, "
            + delay
            + ");"
        )

    s = re.sub(
        r"^        (\w+)\.addS\(null, \(\) -> (__anon_\d+)\((__ClosureCtx_\d+)\.Ctx\((\w+), (\(\w+ \+ 0\.5\) \* 24\.0), (\(\w+\.getGroundY\(cx, \w+\.cy\) \+ 1\) \* 24)\)\), (d \* 0\.05)\);",
        emit,
        s,
        flags=re.M,
    )
    return s


def track_queue(s):
    if "rtIndex" not in s or not (
        ("this.leftArm.anim.state" in s and s.count("if (true) {") == 2)
        or ("queue8.drainDisabled" in s and s.count("if (true) {") == 1)
    ):
        return s

    def branch(m):
        pad, decls, index, body = m.groups()
        parts = re.split("^" + pad + r"        case (\d+):\n", body, flags=re.M)
        if parts[1::2] != list("012345"):
            return m[0]
        out = pad + "while (true) {\n" + decls
        for n, block in zip(parts[1::2], parts[2::2]):
            out += (
                pad
                + "    if ("
                + index
                + " == "
                + n
                + ") {\n"
                + block
                + pad
                + "        break;\n"
                + pad
                + "    }\n"
            )
        return out + pad + "    break;\n" + pad + "}"

    s = re.sub(
        r"^( +)if \(true\) \{\n((?:\1    var [^\n]+\n)+)\1    switch \((var\d+)\) \{\n(.*?)^\1    }\n\1}",
        branch,
        s,
        flags=re.M | re.S,
    )
    s = re.sub(
        r"^( +)var (\w+): Int;(?:\n +\2)? = (get\d+)\.length;\n\1for \((\w+) in 0\.\.\.\2\)",
        r"\1for (\4 in 0...\3.length)",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)(obtain\d+)\.interruptAlpha \*= Std.int\(Math.min\(1.0, Std.int\((\w+\.mixTime / \w+\.mixDuration)\)\)\);",
        r"\1var rtRatio = \3;\n\1\2.interruptAlpha *= Std.int(Math.min(1.0, Std.int(rtRatio)));",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)if \((\w+\.tracks.length) > rtIndex(var\d+)\) \{\n((?:(?!^\1}$).)*?)^\1}(?=\n\1if \(\3 != null\))",
        lambda m: (
            m[1]
            + "var rtEntry = if ("
            + m[2]
            + " > rtIndex"
            + m[3]
            + ") {\n"
            + m[4].replace(" " + m[3] + " = ", " ")
            + m[1]
            + "};\n"
            + m[1]
            + m[3]
            + " = rtEntry;"
        ),
        s,
        flags=re.M | re.S,
    )
    return s


def investment_callback(s, module):
    if "function tryInvest()" not in s or "_tween.onEnd = () -> __anon_" not in s:
        return s

    def expose(m):
        fn, ctx, args = m.groups()
        values = args.split(", ")
        pattern = r"^    public static function " + fn + r"\((\w+): " + ctx + r"\): Void \{\n(.*?)^    }$"
        d = re.search(pattern, module, re.M | re.S)
        if not d:
            return m[0]
        body = d[2]

        def read(x):
            a = x[1].split(", ")
            if len(a) != len(values) or a.count("__param") != 1:
                return x[0]
            return values[a.index("__param")]

        body = re.sub(
            r"\(switch \(" + d[1] + r"\) \{ case " + ctx + r"\.Ctx\(([_a-z, ]+)\): __param; \}\)", read, body
        )
        if ctx in body or "var var4: Bar = sb;" not in body:
            return m[0]
        body = re.sub(
            r"        var var4: Bar = sb;.*?new h2d.col.Point\(var5, sb.padY\)\)\);",
            r"        var t = leftFlow2.globalToLocal(sb.localToGlobal(new h2d.col.Point(sb.padX + sb.innerWid * sb.primaryPos.to, sb.padY)));",
            body,
            flags=re.S,
        )
        body = body.replace(
            "            var var19: Array<Dynamic>;\n            var19 = assetsFxTile._fxDotWhite;\n", ""
        ).replace("tY + var73.innerHei", "tY + innerHei2")
        body = body.replace(
            "            var var90: Float;", "            var rtFactor = 1.0;\n            var var90: Float;"
        )
        body = re.sub(
            r"(\w+) = 16777215 (.*?);",
            r"var rtWhite\1 = 16777215;\n            \1 = (rtWhite\1 \2 : UInt);",
            body,
        )
        body = re.sub(r"\(get2 (>>> 16|>>> 8 & 255)\)", r"(get2 \1 : UInt)", body)
        body = re.sub(
            r"(\w+) = (\w+ \+ \(\w+ - \w+\)) \* 1.0;\n            p\.(\w) = Std.int\(\(\2 \* 1.0 >",
            r"\1 = \2 * rtFactor;\n            p.\3 = Std.int((\1 >",
            body,
        )
        body = body.replace("            pixelScale = var167.get_pixelScale;\n", "")
        return "_tween.onEnd = function():Void {\n" + body + "        };"

    return re.sub(r"_tween.onEnd = \(\) -> (__anon_\d+)\((__ClosureCtx_\d+)\.Ctx\(([\w, ]+)\)\);", expose, s)


def init_recovery(s, p, module):
    """Source-assisted proposals. Apply to fresh inputs and verify with the strict scorer."""
    if re.search(
        r"\b(?:RtMobKey|RtBlendIndex|rt(?:Mix|White|Zero|Frame|Axis|Gen|Rand|Spot|Callback|Scene|Hit|Entry|Next|Ratio|FoodOwner|Unit|Floor|Ceil|Inner|Solid|Noise|Lib|Pivot|Meta|Visual|Loot|Upper|Elapsed|AnimIndex|Animation|FirstFrame|FirstB|Random|cx|cy|Factor|Mod)\w*)\b",
        s,
    ):
        return s
    s = exhaustive_values(s)
    if "function initSkill(" in s and ("playedNonHeldParryAnim" in s or "playedAnim" in s):
        s = skill_adapters(s, module)
    if "var var41: en.mob.Minimoth = this;" in s and "this.rollInfo" in s:
        s = delayed_hits(s, module)
    if any(
        token in s
        for token in (
            "var playedNonHeldParryAnim: Bool",
            "var shockDir: Array<Int>",
            "var toX: Array<Int>",
            "var shootAng: Array<Float>",
        )
    ):
        s = numeric_slots(s)
    if "this.woodRechargeFXDone" in s and "var affix: { var affix: String; } = null;" in s:
        s = batch_forms(
            scoped_iterators(
                s.replace("var affix: { var affix: String; } = null;", "var affix: { var affix: String; };")
            ),
            p,
            module,
        )
    s = variable_order(s, module)
    s = restore_initial_flags(s, module)
    s = restore_sprite_inputs(s, module)
    s = restore_color_inputs(s, module)
    s = restore_axis_inputs(s, module)
    s = restore_parallax_inputs(s, module)
    s = restore_skill_inputs(s, module)
    s = restore_track_inputs(s, module)
    s = track_queue(s)
    if "function tryInvest()" in s and "cd2.fastCheck.exists(50331648)" in s:
        s = re.sub(
            r"        var var30: Float = Math.ffloor\(var82 \* 1000.0\);.*?        var28 = false;",
            r"""        var rtCallback: Void->Void = null;
        cd2._setCd(50331648, var82, false, rtCallback);
        var28 = false;""",
            s,
            flags=re.S,
        )
    s = investment_callback(s, module)
    s = restore_map_inputs(s, module)
    s = restore_rock_inputs(s, module)
    if "function renderFrontRocks(" in s and "var rtMod" in s:
        s = s.replace(
            "var var26 = this.horizonY;\n            var var32 = pos[i][1];\n            var32 *= 24.0;\n            var26 += var32;\n            var26 += 3.0;",
            "var var26 = this.horizonY + pos[i][1] * 24.0 + 3.0;",
        )
    if "function renderFrontRocks(" in s and "var rtMod" in s:
        s = s.replace("return (b[1] < a[1] ? 1 : 0);", "return (a[1] > b[1] ? 1 : 0);")
    if "var rtRatio" in s and "this.leftArm.anim.state" in s:
        s = re.sub(r"(\w+) = (\w+);\n +\2\+\+;\n +(\w+) = (objects\d+)\[\1 \+ 2\];", r"\3 = \4[\2++ + 2];", s)
        s = re.sub(r"^( +)break;\n( +}\n +break;\n +}\n +var\d+ \+= 2;)", r"\2", s, flags=re.M)
    if "var rtRatio" in s and "this.leftArm.anim.state" in s:
        s = re.sub(
            r"^( +)if \((\w+\.tracks.length) > rtIndex(var\d+)\) \{\n((?:(?!^\1}$).)*?)^\1}(?=\n\1\w+.tracks\[0\] = obtain)",
            lambda m: (
                m[1]
                + "var rtNext = if ("
                + m[2]
                + " > rtIndex"
                + m[3]
                + ") {\n"
                + m[4].replace(" " + m[3] + " = ", " ")
                + m[1]
                + "};\n"
                + m[1]
                + m[3]
                + " = rtNext;"
            ),
            s,
            flags=re.M | re.S,
        )
    if "function tryInvest()" in s and "var rtFactor" in s:
        s = s.replace(
            "this.fxPool.alloc(this.fxSb, var21, tX, var78 + var81, false, null, null);",
            "this.fxPool.alloc(this.fxSb, var21, tX, var78 + var81, (null:{var __alloc:Int;}), null);",
        )
    if "var shootAng: Float = 0.0;" in s:
        s = pet_caches(s)
    return s


def variable_order(s, module):
    """Preserve nullable values and evaluate iteration bounds at loop entry."""
    if "var rtChooser:" in s and "function addOrgue(" in s:

        def nullable_frame(m):
            if len(re.findall(r"\b" + m[1] + r"\b", s)) != 2:
                return m[0]
            return f"        var {m[3]}: Null<Int> = {m[2]};"

        s = re.sub(
            r"        var (\w+): Int = (\w+\(.*\.frames.length\));\n        var (\w+): Null<Int>;\n        \3 = \1;",
            nullable_frame,
            s,
        )
    if "function decorateZone(" in s and "var74 = x + z.ymin * lmap4.wid;" in s:
        s = (
            s.replace(
                "var74 = x + z.ymin * lmap4.wid;",
                "var rtSpot = 17;\n            var74 = x + z.ymin * lmap4.wid;",
            )
            .replace("31 < 17 ? var20.high", "31 < rtSpot ? var20.high")
            .replace("var79 & 1 << 17", "var79 & 1 << rtSpot")
        )
    if "function decorateZone(" in s:
        s = re.sub(
            r"^( +)var (\w+): Int = z.xmax;\n\1for \(x in z.xmin\.\.\.\2\)",
            r"\1for (x in z.xmin...z.xmax)",
            s,
            flags=re.M,
        )
    if "function getRandomFood(): en.inter.ItemDrop" in s:
        s = re.sub(
            r"    var (\w+): Int = dh.elementsCount;\n    for \((\w+) in 0\.\.\.\1\)",
            r"    for (\2 in 0...dh.elementsCount)",
            s,
        )
    if "function getRandomFood(): en.inter.ItemDrop" in s and "item2 = dh.all[var8].item;" in s:
        s = (
            s.replace(
                "var dh: tool.DecisionHelper", "var rtFoodOwner = this;\n    var dh: tool.DecisionHelper"
            )
            .replace("parentHero = this.parent.hero;", "parentHero = rtFoodOwner.parent.hero;")
            .replace(
                "item2 = dh.all[var8].item;",
                "item2 = (cast dh.all[var8] : tool.DecisionHelper.RecoveredElement<en.inter.ItemDrop>).item;",
            )
        )
    if "this.woodRechargeFXDone" in s and "var var10: Float = 0.0;" in s:
        s = s.replace("var var10: Float = 0.0;", "var var10: Float;").replace(
            "        var9 = 0.0;", "        var10 = 0.0;\n        var9 = var10;"
        )
        s = s.replace(
            "var var53: Int = (var43 > 0 ? var43 : 0);\n    return { i: var53,",
            "return { i: (var43 > 0 ? var43 : 0),",
        )
    if "woodRechargeFXDone" in s:
        s = s.replace("    var var47: Int;\n", "").replace(
            "var47 = Std.int(var10 - 0.5);", "var var47 = Std.int(var10 - 0.5);"
        )
    return s


def restore_initial_flags(s, module):
    """Retain distinct flag defaults and bind tween closures at call time."""
    if (
        "    var var32: Null<Int> = 3;" in s
        and "infosFlagsProps.gameplayFlags" in s
        and s.count("cast(null, Int)") == 4
        and s.count("if (null != null)") == 3
    ):
        s = s.replace(
            "    var var32: Null<Int> = 3;",
            """    var rtGen: Null<Int> = null;
    var rtLoot: Null<Int> = null;
    var var32: Null<Int> = 3;
    var rtMeta: Null<Int> = null;
    var rtVisual: Null<Int> = null;""",
        )
        for k in ("rtGen", "rtLoot", "rtMeta"):
            s = s.replace("if (null != null)", "if (" + k + " != null)", 1).replace(
                "cast(null, Int)", "cast(" + k + ", Int)", 1
            )
        s = s.replace(
            "null == null || infosFlagsProps.visualFlags", "rtVisual == null || infosFlagsProps.visualFlags"
        ).replace("cast(null, Int)", "cast(rtVisual, Int)")
    if "var rtGen:" in s:
        s = re.sub(
            r"    var var7: \(Void -> Dynamic\) = function\(\): Dynamic \{ return curLevelViewport.zoom; \};\n    var var8: .*?\n    var var9: .*?\n    var10 = var9;\n    tw2.create_\(var8, var10,",
            r"""    tw2.create_((function():Dynamic { return curLevelViewport.zoom; }:Void->Dynamic), (function(v:Dynamic):Void { curLevelViewport.set_zoom(cast(v,Float)); }:Dynamic->Void),""",
            s,
        )
        s = re.sub(
            r"    var var4: \(Void -> Dynamic\) = \(\) -> lever.runeScale;.*?    var _tween: Tween = tw2.create_\(var5, var7,",
            r"""    var _tween: Tween = tw2.create_((function():Dynamic { return lever.runeScale; }:Void->Dynamic), (function(v:Dynamic):Void { lever.runeScale = cast(v, Float); }:Dynamic->Void),""",
            s,
            flags=re.S,
        )
    if "function updateBiomeFx(" in s and "var gearsLength: Int = this.gears.length;" in s:
        s = s.replace("        fastCheck2 = cd2.fastCheck;\n", "").replace(
            "cd2._setCd(var47, var48, false, null);",
            "var rtCallback:Void->Void = null;\n            cd2._setCd(var47, var48, false, rtCallback);",
        )
    if "function updateBiomeFx(" in s and "var gearsLength: Int = this.gears.length;" in s:
        s = s.replace(
            "    var gearsLength: Int = this.gears.length;\n    for (i in 0...gearsLength)",
            "    for (i in 0...this.gears.length)",
        )
        s = re.sub(
            r"            var37 = \(\) -> g.hbe.rotation;.*?            var40 = var39;",
            r"""            var37 = function():Dynamic { return g.hbe.rotation; };
            var38 = var37;
            var39 = function(_setV:Dynamic):Void { g.hbe.rotation = cast(_setV, Float); };
            var40 = var39;""",
            s,
            flags=re.S,
        )
    if "function updateBiomeFx(" in s and "g.hbe.rotation" in s:
        s = re.sub(
            r"            var37 = function\(\):Dynamic.*?_tween = tw2.create_\(var38, var40,",
            r"""            _tween = tw2.create_((function():Dynamic { return g.hbe.rotation; } : Void -> Dynamic), (function(_setV:Dynamic):Void { g.hbe.rotation = cast(_setV, Float); } : Dynamic -> Void),""",
            s,
            flags=re.S,
        )
    if "var rtCallback:" in s and "this.gears.length" in s:
        for name, typ in [("cd2", "Cooldown"), ("var47", "Int"), ("var48", "Float")]:
            s = s.replace("    var " + name + ": " + typ + ";\n", "").replace(
                "        " + name + " = ", "        var " + name + ": " + typ + " = ", 1
            )
    return s


def restore_sprite_inputs(s, module):
    """Keep frame, library, pivot and random inputs live until their uses."""
    if "function initGfx()" in s and "var spr3: HSprite = this.spr;" in s and s.count("if (null.pages") == 2:
        s = s.replace(
            "if (0 >= 0 && sprLib.groups.exists",
            "var rtFirstFrame = 0;\n    if (rtFirstFrame >= 0 && sprLib.groups.exists",
        ).replace(".frames.length > 0) {", ".frames.length > rtFirstFrame) {", 1)
        s = s.replace(
            "var spr2: HSprite = this.spr;",
            "var spr2: HSprite = this.spr;\n        var rtLibA:SpriteLib = null;\n        var rtFrameA = 0;",
        )
        s = s.replace(
            "var spr3: HSprite = this.spr;",
            "var spr3: HSprite = this.spr;\n    var rtRandom:Int->Int = Std.random;",
        )
        s = s.replace(
            "var groupName4: String = spr3.groupName;",
            "var rtLibB:SpriteLib = null;\n        var groupName4: String = spr3.groupName;",
        ).replace("Std.random == null ? Std.random : Std.random", "rtRandom == null ? Std.random : rtRandom")
        s = s.replace(
            "if (groupName4 == null || 0 < 0",
            "var rtFirstB = 0;\n        if (groupName4 == null || rtFirstB < 0",
        ).replace(".frames.length <= 0)", ".frames.length <= rtFirstB)")
        for i, v in [("2", "rtLibA"), ("3", "rtLibB")]:
            s = (
                s.replace("if (null != null) {", "if (" + v + " != null) {", 1)
                .replace("null.pages", v + ".pages", 2)
                .replace("spr" + i + ".lib = null;", "spr" + i + ".lib = " + v + ";")
            )
        s = s.replace("var118.frames[0]", "var118.frames[rtFrameA]").replace(
            "spr2.setFrame(0)", "spr2.setFrame(rtFrameA)"
        )
    if "var rtFrameA = 0;" in s and "function initGfx()" in s:
        s = s.replace('if (spr2.groupName != "atkA")', 'if ("atkA" != spr2.groupName)').replace(
            "(\x24{0})", "($rtFrameA)"
        )
        s = re.sub(
            r"^( +)if \(!(\w+).pivot.isUndefined && (!?)\2.pivot.usingFactor\) \{",
            r"\1var rtPivot = \2.pivot;\n\1if (!rtPivot.isUndefined && \3rtPivot.usingFactor) {",
            s,
            flags=re.M,
        )
    if (
        "function createCounterBullet(" in s
        and s.count("if (null == null)") == 2
        and "var var39: Float;" in s
        and s.count("null.seed") == 4
    ):
        s = (
            s.replace("    var var39: Float;", "    var rtRand:libs.Rand = null;\n    var var39: Float;")
            .replace("if (null == null)", "if (rtRand == null)")
            .replace("null.seed", "rtRand.seed")
        )
    if "function createCounterBullet(" in s and "var rtRand:" in s:
        s = s.replace(
            "var39 = var80 + Math.random() * (var4[1] - var80);",
            "var rtUpper = var4[1];\n            var39 = var80 + Math.random() * (rtUpper - var80);",
        )
        s = s.replace(
            "dir = ((source.cx + source.xr) * 24.0 < (cBullet.cx + cBullet.xr) * 24.0 ?",
            "dir = ((cBullet.cx + cBullet.xr) * 24.0 > (source.cx + source.xr) * 24.0 ?",
        )
    return s


def restore_color_inputs(s, module):
    """Keep channel arithmetic and unsigned conversions visible to HashLink."""
    if "function applyGlowLight(" in s and "var destColor4: Int" in s:
        s = s.replace(
            "var destColor4: Int = cast(this.destColor, Int);",
            "var destColor4: Int = cast(this.destColor, Int);\n        var rtMix = 1.0;",
        ).replace(") * 1.0;", ") * rtMix;")
        s = re.sub(
            r"^(        )if \((\w+) < 0.0\) \{\n            (\w+) = 0.0;\n        } else \{\n            if \(\2 > 1.0\) \{\n                \3 = 1.0;",
            r"\1var rtFloor\3 = 0.0;\n        var rtCeil\3 = 1.0;\n        if (\2 < rtFloor\3) {\n            \3 = rtFloor\3;\n        } else {\n            if (\2 > rtCeil\3) {\n                \3 = rtCeil\3;",
            s,
            flags=re.M,
        )
    if (
        "function applyGlowLight(" in s
        and "var destColor2: Int = cast(this.destColor, Int);" in s
        and s.count(" * 0.00392156862745098;") == 4
    ):
        s = s.replace(" * 0.00392156862745098;", " * rtUnit;")
        s = s.replace(
            "var destColor2: Int = cast(this.destColor, Int);",
            "var destColor2: Int = cast(this.destColor, Int);\n        var rtUnit = 0.00392156862745098;",
        )
    if "var spr5: HSpriteBE = this.spr;" in s and "var var163: Float = 16777215 >>> 16;" in s:
        s = s.replace(
            "var var163: Float = 16777215 >>> 16;",
            "var rtMix = 1.0;\n    var var163: Float = 16777215 >>> 16;",
        )
        s = re.sub(r"(\(\(0 (?:>>> 16|>>> 8 & 255|& 255)\) - \w+\)) \* 1.0;", r"\1 * rtMix;", s)
    if "var rtMix = 1.0;" in s:
        s = re.sub(
            r"^( +)var (\w+): Float = 16777215 (>>> 16|>>> 8 & 255|& 255);",
            r"\1var rtWhite\2 = 16777215;\n\1var \2: Float = rtWhite\2 \3;",
            s,
            flags=re.M,
        )
        s = re.sub(r"\(0 (>>> 16|>>> 8 & 255|& 255)\) - ", r"({ var rtZero = 0; rtZero \1; }) - ", s)
    if "function applyGlowLight(" in s and "var rtMix" in s:
        s = s.replace(
            "var var36: hl.NativeArray",
            "var rtInner = var33 * 255.0 + 0.499;\n        var var36: hl.NativeArray",
        ).replace("Std.int(var33 * 255.0 + 0.499)", "Std.int(rtInner)")
        s = re.sub(r"(\b(?:destColor4|rtWhite\w+) (?:>>> 16|>>> 8 & 255|& 255))", r"(\1 : UInt)", s)
    return s


def restore_axis_inputs(s, module):
    """Reconstruct shared key indices, lock polarity and value-producing branches."""
    if ".getMovementSticks(" in s and "tool.Controller.ENABLE_KEY" in s:

        def keys(m):
            body = m[0]
            vals = list(dict.fromkeys(re.findall(r"\.primary\[(\d+)\]", body)))
            if len(vals) != 2:
                return body
            decl = ""
            for v in vals:
                name = "rtAxis" + v + "_" + str(m.start())
                decl += m[1] + "var " + name + " = " + v + ";\n"
                body = re.sub(r"(\.get_bindings\(\)\.\w+)\[" + v + r"\]", r"\1[" + name + "]", body)
            return body.replace(m[2], m[2] + decl, 1)

        s = re.sub(
            r"^( +)(.*?\.getMovementSticks\([^\n]*\);\n)(?:(?![^\n]*\.getMovementSticks\()[^\n]*\n)*",
            keys,
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^( +)if \((\w+\.mode & tool.Controller.ENABLE_KEY) != 0 && (\w+) >= 0\) \{\n\1    (\w+) = (hxd.Key.isDown\(\3\));\n\1} else \{\n\1    \4 = false;",
            r"\1if (\2 == 0 || \3 < 0) {\n\1    \4 = false;\n\1} else {\n\1    \4 = \5;",
            s,
            flags=re.M,
        )
    if "var rtAxis" in s and "tool.Controller.ENABLE_KEY" in s:

        def invert(m):
            pad, v, body, output = m.groups()
            return (
                f"{pad}if ({v}.manualLock || {v}.parent.isLocked || ({v}.parent.exclusiveId != null && {v}.parent.exclusiveId != {v}.id) || Sys.time() < {v}.parent.suspendTimer) {{\n{pad}    {output} = 0.0;\n{pad}}} else {{\n"
                + body
                + pad
                + "}"
            )

        s = re.sub(
            r"^( +)if \(!(\w+)\.manualLock && !\2\.parent\.isLocked && \(\2\.parent\.exclusiveId == null \|\| \2\.parent\.exclusiveId == \2\.id\) && !\(Sys\.time\(\) < \2\.parent\.suspendTimer\)\) \{\n(.*?)^\1} else \{\n\1    (\w+) = 0.0;\n\1}",
            invert,
            s,
            flags=re.S | re.M,
        )
    if "var rtAxis" in s and "tool.Controller.ENABLE_KEY" in s:
        s = re.sub(
            r"var (\w+): Float;\n +if \(([^\n]+(?:device.values.length|< 0.0))\) \{\n +\1 = ([\w.\[\]]+);\n +} else \{\n +\1 = ([\w.]+);\n +}",
            r"var \1: Float = (\2 ? \3 : \4);",
            s,
        )
    return s


def restore_parallax_inputs(s, module):
    """Use a typed tile null to skip the preceding optional Float argument."""
    if (
        "function generateParallaxGroup(" in s
        and "RtBlendIndex" in s
        and "var lmapBounds:" in s
        and "if (infTileName == null)" in s
    ):
        s = s.replace("    var lmapBounds:", "    var rtScene = this;\n    var lmapBounds:", 1).replace(
            "limitBounds.yMax = limitBounds.yMin + this.horizonY;",
            "limitBounds.yMax = this.horizonY + limitBounds.yMin;",
        )
        s = s.replace(
            "    if (infTileName == null) {", "    var rtAnimIndex = 0;\n    if (infTileName == null) {", 1
        )
        s = re.sub(
            r"    for \((\w+) in var43.anim\) \{",
            r"""    var rtAnimation = var43.anim;
    while (rtAnimIndex < rtAnimation.length) {
        var \1 = rtAnimation[rtAnimIndex];
        rtAnimIndex++;""",
            s,
        )
        s = s.replace("tile2 = this.level.slib.getTile(", "tile2 = rtScene.level.slib.getTile(").replace(
            "this.rng.random, onAdd, 0.0, null);", "this.rng.random, onAdd, (null:h2d.Tile));"
        )
    return s


def restore_skill_inputs(s, module):
    """Retain closure capture order and avoid repeated checked field reads."""
    if "var playedAnim: Bool" in s:
        s = re.sub(
            r"                var animLength: Int;.*?var25.speed = animLength / var53;",
            "                var25.speed = var22.anim.length / (cast(animDurationMultiplier, Float) * 30.0);",
            s,
            flags=re.S,
        )
    if "var playedNonHeldParryAnim: Bool" in s:
        s = re.sub(
            r"    if \(this.canBeHeld\) \{\n        var50 = preShortPressParryDurationS;.*?owner2.setAffectS\(96, var50",
            "    owner2.setAffectS(96, (this.canBeHeld ? preShortPressParryDurationS : this.totalParryDurationS)",
            s,
            flags=re.S,
        )
        s = re.sub(
            r"    if \(this.canBeHeld && !\(ratio < 1.0\)\) \{\n(.*?)    } else \{\n        this.startParry\(\);",
            r"    if (!this.canBeHeld || ratio < 1.0) {\n        this.startParry();\n    } else {\n\1",
            s,
            flags=re.S,
        )
    if "var shockDir: Int = 0;" in s and "var rtHitY" in s and "this.rollInfo" in s:
        s = s.replace(
            "    var var41: en.mob.Minimoth = this;\n    shockDir = var41.dir;", "    shockDir = this.dir;"
        )
        s = re.sub(
            r"    var (\w+): Int = (Std.int\(cast\(inf.props.range, Int\).*);\n    for \(d in 1\.\.\.\1\)",
            r"    for (d in 1...\2)",
            s,
        )
        s = re.sub(r"^        (?:cy[25] = var\d+.cy|wave\d+ = var\d+.wave);" + "\n", "", s, flags=re.M)
        s = re.sub(
            r"        (var\d+) = this;\n        var\d+ = \1._level;\n        (map\d+) = \1._level.map;\n        (var\d+) = this;\n        cy\d+ = \3.cy;\n(        var rtHit = .*?\n        var rtHitX:Float = .*?;\n)        var rtHitY:Float = \(\2.getGroundY\(cx, \3.cy\)",
            r"\4        var rtHitY:Float = (this._level.map.getGroundY(cx, this.cy)",
            s,
        )
        s = s.replace(
            "(arg0ATarget.cx + arg0ATarget.xr) * 24.0 < (this.cx + this.xr) * 24.0",
            "(this.cx + this.xr) * 24.0 > (arg0ATarget.cx + arg0ATarget.xr) * 24.0",
        )
    if (
        "new en.mob.S_ZombieFly(" in s
        and "eCd.fastCheck.get(377487360)" in s
        and "var var88: en.mob.FlyZombie = this;" in s
        and "0.4 * e.cd.baseFps * 1000.0" in s
    ):
        for typ, i, j in [
            ("survivalTier", 41, 2),
            ("tacticTier", 43, 2),
            ("survivalTier", 50, 3),
            ("tacticTier", 52, 3),
        ]:
            s = s.replace("+ var" + str(i) + "." + typ, "+ " + typ + str(j))
        s = s.replace(
            "var var21: Int = Std.int((var51 + tacticTier3) / 3.0);",
            "var var21 = (var51 + tacticTier3) / 3.0;",
        ).replace("cy2, var47, var21);", "cy2, var47, Std.int(var21));")
        s = s.replace("e.distance = var59.radius", "e.distance = radius2").replace(
            "cast(var62.props.speed, Float)", "cast(props2.speed, Float)"
        )
        s = re.sub(
            r"        var eCd2: tool.Cooldown = e.cd;.*?        var var88: en.mob.FlyZombie = this;\n        var children2: Array<Dynamic> = var88.children;",
            r"        eCd._setF(377487360, 0.4 * e.cd.baseFps, false);\n        var var88: en.mob.FlyZombie = this;",
            s,
            flags=re.S,
        )
        s = s.replace(
            "var var15: Int = (distMax < distToTarget ? distMax : distToTarget);\n    toX = var15;",
            "toX = (distMax < distToTarget ? distMax : distToTarget);",
        ).replace(
            "this.cd._setS(1700790272, 99999.0, false);",
            "this.cd._setF(1700790272, 99999.0 * this.cd.baseFps, false);",
        )
        s = s.replace(
            "    var var56: Int = this.cx + toX * this.dir;\n    var var57: en.mob.FlyZombie = this;\n    move2.goto(var56, var57.cy);",
            "    move2.goto(this.cx + toX * this.dir, this.cy);",
        )
    return s


def restore_track_inputs(s, module):
    """Retain track sizes before lowering the event dispatch loop."""
    if "this.leftArm.anim.state" in s or "animState.tracks[0]" in s and "queue8.drainDisabled" in s:
        s = re.sub(
            r"^( +)var (tracks\d+): Array<spine.AnimationState.TrackEntry>;\n\1\2 = (cast .*?);\n\1var (length\d+): Int;\n\1\4 = \2.length;",
            r"\1var \2: Array<spine.AnimationState.TrackEntry> = \3;\n\1var \4: Int = \2.length;",
            s,
            flags=re.M,
        )
    if "this.leftArm.anim.state" in s or "animState.tracks[0]" in s and "queue8.drainDisabled" in s:

        def tracks(m):
            idx = m[2]
            return (
                m[1]
                + "var rtIndex"
                + idx
                + " = 0;\n"
                + m[0]
                .replace(".tracks.length > 0)", ".tracks.length > rtIndex" + idx + ")")
                .replace(m[4] + " = " + m[3] + ".length;", m[4] + " = " + m[3] + ".length;")
                .replace(
                    "var " + m[4] + ": Int =",
                    "var rtSize" + idx + " = 1;\n" + m[1] + "    var " + m[4] + ": Int =",
                )
                .replace(" > 1)", " > rtSize" + idx + ")")
                .replace(" < 1)", " < rtSize" + idx + ")")
                .replace(".splice(1, 1 - ", ".splice(rtSize" + idx + ", rtSize" + idx + " - ")
                .replace("[1 - 1]", "[rtSize" + idx + " - 1]")
            )

        s = re.sub(
            r"^( +)if \(animState\d*.tracks.length > 0\) \{\n +(\w+) = .*?\n\1} else \{\n +var (tracks\d+): Array<spine.AnimationState.TrackEntry> = .*?;\n +var (length\d+): Int = \3.length;.*?^\1}",
            tracks,
            s,
            flags=re.M | re.S,
        )
    return s


def restore_map_inputs(s, module):
    """Stage bounds and retain the noise result while emitting tile arguments."""
    if "var flags: Int = 16777216;" in s and s.count(".collisions[") == 8:
        s = re.sub(
            r"    var (\w+): Int = this.lmap.hei >> 1;\n    for \(y in 0\.\.\.\1\)",
            "    for (y in 0...(this.lmap.hei >> 1))",
            s,
        )
        s = re.sub(
            r"        var (\w+): Int;\n        \1 = this.lmap.wid >> 1;\n        for \(x in 0\.\.\.\1\)",
            "        for (x in 0...(this.lmap.wid >> 1))",
            s,
        )
    if "var flags: Int = 16777216;" in s and s.count(".collisions[") == 8:

        def stage(m):
            pad, expr = m.groups()
            pre = ""
            for axis in ["cx", "cy"]:
                if axis + " + 1" in expr:
                    pre += pad + "var rt" + axis + " = " + axis + " + 1;\n"
                    expr = expr.replace("(" + axis + " + 1)", "rt" + axis).replace(axis + " + 1", "rt" + axis)
            if " & 225 == 1" in expr:
                expr = re.sub(r" \|\| (lmap\d+\.collisions)", r" ? true : \1", expr)
                if expr.startswith("if ("):
                    expr = "var rtSolid = " + expr[4:-3] + ";\n" + pad + "if (rtSolid) {"
            return pre + pad + expr

        s = re.sub(r"^( +)([^\n]*\.collisions\[[^\n]*)$", stage, s, flags=re.M)
    if "rtSolid" in s:

        def inside(m):
            bounds = m[1].replace(" < 0", " >= 0").replace(" >= lmap", " < lmap").replace(" || ", " && ")
            return bounds + " ? " + m[2] + " : true"

        s = re.sub(
            r"(\w+ < 0 \|\| \w+ >= lmap\d+.wid \|\| \w+ < 0 \|\| \w+ >= lmap\d+.hei) \? true : (lmap\d+.collisions\[.*?\] & 225 == 1)",
            inside,
            s,
        )
    if "var rtSolid =" in s:
        s = re.sub(
            r"            if \(var219 && threshold < (\(perlin.perlin[^\n]*0.5)\) \{\n(.*?)^            }",
            lambda m: (
                "            if (var219) {\n                var rtNoise = "
                + m[1]
                + ";\n                if (threshold < rtNoise) {\n"
                + re.sub("^", "    ", m[2].rstrip(), flags=re.M)
                + "\n                }\n            }"
            ),
            s,
            flags=re.M | re.S,
        )
    return s


def restore_rock_inputs(s, module):
    """Recover random samples and constrain lifetime of reference arguments."""
    if "function renderFrontRocks(" in s and "rockGard" in s:
        s = re.sub(r"^( +)(\w+) = (\w+).seed;\n(?=\1\2 = \3.seed \*)", "", s, flags=re.M)
        s = (
            s.replace("var33 -= 1;", "var33 = var33 - 1;")
            .replace("var34 -= water2.yMin;", "var34 -= yMin2;")
            .replace("        seed2 = rng3.seed;\n", "")
        )
        s = re.sub(
            r"        var var39: hl.Bytes;\n        var39 = new hl.Bytes\(16\);\n        var39.setF64\(0 << 3, (.*)\);\n        var39.setF64\(0 \+ 1 << 3, (.*)\);\n        pos.push\(cast hl.types.ArrayBase.allocF64\(var39, 2\)\);",
            r"        pos.push(([\1, \2] : Array<Float>));",
            s,
        )
        s = s.replace(
            "    var posLength: Int = pos.length;\n    for (i in 0...posLength)",
            "    for (i in 0...pos.length)",
        )
    if "function renderFrontRocks(" in s and "rockGard" in s and "pos.sort(var47)" in s:
        s = s.replace("var33 *= 2;\n            var33 = var33 - 1;", "var33 = var33 * 2 - 1;")

        def cmp(m):
            d = re.search(
                r"    public static function "
                + m[1]
                + r"\(a: Array<Float>, b: Array<Float>\): Int \{\n(.*?)^    }$",
                module,
                re.M | re.S,
            )
            if (
                not d
                or d[1].strip()
                != "if (a[1] < b[1]) {\n            return -1;\n        }\n        return (b[1] < a[1] ? 1 : 0);"
            ):
                return m[0]
            return "    pos.sort(function(a:Array<Float>,b:Array<Float>):Int {\n" + d[1] + "    });"

        s = re.sub(
            r"    var var47: \(\(Dynamic, Dynamic\) -> Int\);\n    if \((__anon_\d+) == null\) \{\n        var47 = null;\n    } else \{\n        var47 = \1;\n    }\n    pos.sort\(var47\);",
            cmp,
            s,
        )
        s = s.replace("        var32 = pos[i][1];\n        var32 *= 0.08;\n", "").replace(
            "createParallax(var113, 1.0 + var32,", "createParallax(var113, 1.0 + pos[i][1] * 0.08,"
        )
    if "function renderFrontRocks(" in s and "rockGard" in s:
        s = (
            s.replace("    var var26: Float;\n    var var32: Float;\n", "")
            .replace("        var26 = lmapBounds2.xMin;", "        var var26 = lmapBounds2.xMin;")
            .replace("        var32 = ((Std.int", "        var var32:Float = ((Std.int")
            .replace("        var26 = this.horizonY;", "        var var26 = this.horizonY;")
            .replace("        var32 = pos[i][1];", "        var var32 = pos[i][1];")
        )
    if "function renderFrontRocks(" in s and "var var32:Float = ((Std.int" in s:
        s = re.sub(
            r"        var var23: Float;.*?        var23 \*= var25;",
            "        var var23 = (lmapBounds.xMax - lmapBounds.xMin) * (i / n);",
            s,
            flags=re.S,
        )
        s = re.sub(
            r"        var25 = lmapBounds2.xMax;.*?        var25 /= n;",
            "        var var25 = (lmapBounds2.xMax - lmapBounds2.xMin) * 0.6 / n;",
            s,
            flags=re.S,
        )
        s = s.replace(
            "var26 = rng2.seed * 16807.0;\n        var26 %= 2147483647.0;",
            "var var26 = rng2.seed * 16807.0 % 2147483647.0;",
        )
        s = s.replace(
            " % 10007;\n        var32 /= 10007.0;\n        var32 *= var25;", " % 10007 / 10007.0 * var25;"
        )
        s = s.replace("        var var34: Float;\n        var var33: Int;\n", "")
        s = re.sub(
            r"            var34 = rng2.seed \* 16807.0;.*?            var83 = var33;",
            r"""            var var34 = rng2.seed * 16807.0 % 2147483647.0;
            rng2.seed = var34;
            var var33 = (Std.int(var34) & 1073741823) % 2 * 2 - 1;
            var83 = var33;""",
            s,
            flags=re.S,
        )
        s = re.sub(
            r"        var34 = water2.yMax;.*?        var33 = Std.int\(var34\);",
            r"        var var33 = Std.int(water2.yMax - water2.yMin + 2.0);",
            s,
            flags=re.S,
        )
        s = s.replace(
            "        var seed2: Float;\n        var var89: Float;\n        var89 =", "        var var89 ="
        )
    if "function renderFrontRocks(" in s and "var var32:Float = ((Std.int" in s:
        s = s.replace("rng2.seed * 16807.0 %", "(rng2.seed * 16807.0) %")
        s = s.replace(
            "var var32:Float = ((Std.int(var26) & 1073741823) : Int) % 10007 / 10007.0 * var25;",
            "var rtMod = ((Std.int(var26) & 1073741823) : Int) % 10007;\n        var var32:Float = rtMod / 10007.0 * var25;",
        )
        s = s.replace(
            "var var33 = (Std.int(var34) & 1073741823) % 2 * 2 - 1;",
            "var var33 = ((Std.int(var34) & 1073741823) % 2) * 2 - 1;",
        )
        s = re.sub(
            r"^        var var26 = this.horizonY;.*?^        p.y = var26;",
            lambda m: "        {\n" + re.sub("^", "    ", m[0], flags=re.M) + "\n        }",
            s,
            flags=re.S | re.M,
        )
    return s


def pet_caches(s):
    """Join the three cache branches only when all duplicate fallbacks agree."""
    before = s
    if (
        "var shootAng: Float = 0.0;" not in s
        or s.count("        if (this.cd.fastCheck.exists(230686720)) {") != 3
    ):
        return s

    def join(m):
        good, a, b = m.groups()

        def clean(t):
            return re.sub("enumParam[0-9]+", "enumParam", re.sub("^ +", "", t, flags=re.M)).strip()

        if clean(a) != clean(b):
            return m[0]
        return (
            "    if (this.cd != null && this.cd.fastCheck.exists(230686720)) {\n"
            + re.sub("^    ", "", good, flags=re.M)
            + "    } else {\n"
            + b
            + "    }"
        )

    s = re.sub(
        r"^    if \(this.cd != null\) \{\n        if \(this.cd.fastCheck.exists\(230686720\)\) \{\n(.*?)^        } else \{\n(        .*?)^        }\n    } else \{\n(.*?)^    }",
        join,
        s,
        flags=re.M | re.S,
    )
    if "    if (this.cd != null) {" in s:
        return before
    s = re.sub(r'    var (var\d+): String = "";', r"    var \1: String;", s)
    s = re.sub(
        r"^([ ]+)(?:var )?(var\d+)(?:: en\.pet\.\w+)? = this;\n\1(\w+) = \(cast (\w+)._itemData\);\n\1\2._baseInfCache = \3;",
        r"\1\3 = this._baseInfCache = (cast \4._itemData);",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^([ ]+)(var\d+) = this;\n\1(commonProps\d+) = (\w+).commonProps;\n\1(\w+) = \(cast \(\(cast \3 : Data.Item_commonProps\).item\)\);\n\1\2._buffedInfCache = \5;\n\1(\w+) = \5;",
        r"\1\6 = this._buffedInfCache = (cast ((cast \4.commonProps : Data.Item_commonProps).item));",
        s,
        flags=re.M,
    )
    # Preserve the string local across the later item-kind switch merge.
    s = re.sub(
        r'                if \(propsDps == null\) \{\n                    (\w+) = null;\n                } else \{\n                    \1 = Std.string\(propsDps\);\n                }\n                (\w+) = \1.substr\(1, 999\);\n                (\w+) = cast\(Std.parseInt\("0x" \+ \2\), Int\);',
        r'                \3 = cast(Std.parseInt("0x" + (\2 = (propsDps == null ? null : Std.string(propsDps)).substr(1, 999))), Int);',
        s,
    )
    s = re.sub(
        r'                if \(var31 == null\) \{\n                    (\w+) = null;\n                } else \{\n                    \1 = Std.string\(var31\);\n                }\n                (\w+) = \1.substr\(1, 999\);\n                (\w+) = cast\(Std.parseInt\("0x" \+ \2\), Int\);',
        r'                \3 = cast(Std.parseInt("0x" + (\2 = (var31 == null ? null : Std.string(var31)).substr(1, 999))), Int);',
        s,
    )
    return s.replace(
        "createFromHeroItem(var578, var55.item, dps * t)", "createFromHeroItem(var578, item18, dps * t)"
    )


def fold_frame_updates(s):
    """Reject incomplete cooldown expansions, even when the guard matches."""

    def fold(m):
        indent, value, expr, cd, key, body = m.groups()
        expected = f"""if ({value} <= 0.0 && get2 != null) {{
            if (get2 != null) {{
                {cd}.cdList.remove(get2);
                get2.frames = 0.0;
                {cd}.fastCheck.remove(get2.k);
            }}
        }} else {{
            if (get2 != null) {{
                get2.frames = {value};
            }} else {{
                cdInst = new tool.Cooldown.CdInst({key}, {value});
                {cd}.fastCheck.set({key}, cdInst);
                {cd}.cdList.push(cdInst);
            }}
        }}"""
        if expected.split() != body.split():
            return m[0]
        return f"{indent}{cd}._setF({key}, {expr}, false);"

    return re.sub(
        r"^( +)(?:var )?(\w+)(?:: Float)? = Math\.ffloor\((.*?) \* 1000\.0\) / 1000\.0;\n(?:\1fastCheck2 = gCd\.fastCheck;\n)?\1(?:var )?get2(?:: tool\.Cooldown\.CdInst)? = (\w+)\.fastCheck\.get\(([-\w]+)\);\n\1if \(get2 == null \|\| !\(\2 < get2\.frames\) \|\| !false\) \{\n((?:[^\n]*\n)*?)^\1}$",
        fold,
        s,
        flags=re.M,
    )


def local_sprite_set(root, s):
    """Specialize the pinned inline provider at literal reflow calls only."""
    if (
        'subIcon.set(null, "unlocked");' not in s
        or ".onBeforeReflow = () -> {" not in s
        or "ii._itemData.tier1" not in s
    ):
        return s
    path = root / "libs/heaps/slib/HSprite.hx"
    if not path.exists():
        return s
    match = re.search(
        r"public inline function set\(l: SpriteLib, g: String, frame: Int = 0, stopAllAnims: Bool = false\): Void \{\n(.*?)^    }",
        path.read_text(encoding="utf-8"),
        re.M | re.S,
    )
    if not match:
        return s
    # The local specialization assumes precisely the audited inline body.
    # Refuse provider drift, including unrecognized side effects.
    from hashlib import sha256

    body = match[1]
    if (
        sha256(body.encode()).hexdigest()
        != "e64a49df576c0d2350103fb81ea3c54218af922749c639dad4c7f8fc1472ccb9"
    ):
        return s
    body = re.sub(
        r"            if \(g == null\) \{[^{}]*}\n|            if \(stopAllAnims && this._animManager != null\) \{[^{}]*}\n",
        "",
        body,
    )
    body = body.replace("g != null && g !=", "g !=")
    body = body.replace(
        "                var pivot2: SpritePivot;",
        "                var rtY = this.lib.defaultCenterY;\n                var pivot2: SpritePivot;",
    ).replace("pivot2.centerFactorY = this.lib.defaultCenterY;", "pivot2.centerFactorY = rtY;")
    body = body.replace("            var var59: FrameData = ", "            this.frameData = ").replace(
        "            this.frameData = var59;\n", ""
    )
    if "var rtY" not in body or "this.frameData = (var56" not in body or "stopAllAnims" in body:
        return s
    body = re.sub(r"\bl\b", "rtSheet", body).replace("this.", "subIcon.").replace("(this)", "(subIcon)")
    body = re.sub(r"\bframe\b", "rtFrame", body)
    body = body.replace("Unknown rtFrame:", "Unknown frame:")

    def expand(m):
        block = (
            "{\n        var rtSheet:SpriteLib = null;\n        var rtFrame = 0;\n"
            + re.sub(r"\bg\b", m[2], body)
            + "    }"
        )
        return "\n".join(m[1] + line for line in block.splitlines())

    return re.sub(r'^( +)subIcon.set\(null, ("(?:un)?locked")\);', expand, s, flags=re.M)


def residual_initializers(s, module):
    """Propose source forms for the two-tier labels and captured skill initializers."""
    original = s
    if "var rtBatchNames = false;" in s and s.count("ii.getOnlyName(rtBatchNames)") == 144:
        # The second group is evaluated only when the item supplies a tier.
        if (
            not all(
                x in s
                for x in (
                    "tier12 = ii._itemData.tier1;",
                    'if (null == "Brutality")',
                    "var subIcon: HSprite",
                    "var tName: Text",
                    ': String = "Legendary";',
                )
            )
            or "rtInner" in s
        ):
            return s
        s = s.replace("        var rtBatchNames = false;\n", "")
        s = re.sub(
            r'        var (\w+): String = "Legendary";',
            r"        var \1: String;\n        var rtTier:String = null;\n        var rtBatchNames = false;",
            s,
        )
        s = s.replace("if (null == null)", "if (rtTier == null)").replace('if (null == "', 'if (rtTier == "')
        s = re.sub(r"case (\w+)\(_\):(?=\s+onlyName)", r"case \1(rtValue):", s)
        s = s.replace(
            "                    tier12 = ii._itemData.tier1;",
            "                    var tier12 = ii._itemData.tier1;\n                    var rtInner = false;",
        )
        a = s.find("var rtInner")
        b = s.index('if (rtTier == "Brutality")')
        if a < 0 or b <= a or s[a:b].count("ii.getOnlyName(rtBatchNames)") != 72:
            return original
        s = s[:a] + s[a:b].replace("getOnlyName(rtBatchNames)", "getOnlyName(rtInner)") + s[b:]

        def localize(m):
            return m[1] + "var " + m[2] + "\n" + m[1] + "var " + m[4] + ": String;\n" + m[1] + m[3]

        s = re.sub(
            r"^( +)(onlyName\d* = ii.getOnlyName\(\w+\);)\n +(if \(ii.hasLevels\(\)\) \{\n +(\w+) = )",
            localize,
            s,
            flags=re.M,
        )
        s = re.sub(
            r'(        var subIcon: HSprite = new HSprite\(Assets.ui, "unlocked")\);\n(        var zzParent2: .*?\n)(.*?)^(        var zzSmooth\d+: Null<Bool> = null;\n)',
            r"\4\2\1, 0, null);\n\3",
            s,
            flags=re.M | re.S,
        )
        s = re.sub(
            r"        var (var\d+): Icon = icon;\n        var (var\d+): Text = tName;\n        var (var\d+): Text = tDesc;\n        \1.alpha = \2.alpha = \3.alpha = ",
            r"        icon.alpha = tName.alpha = tDesc.alpha = ",
            s,
        )
        s = re.sub(
            r"            (\w+) = icon;\n            (\w+) = tName;\n            (\w+) = tDesc;\n            \1.alpha = \2.alpha = \3.alpha = ",
            r"            icon.alpha = tName.alpha = tDesc.alpha = ",
            s,
        )
        if "perk.canBeSelected = () -> {" in s:
            s = re.sub(r'    var (var27|var6|var7): String = "";', r"    var \1: String;", s)
            s = s.replace(
                "    } else {\n        return false;\n    }\n    return this.requirementsOk(var7);",
                "        return this.requirementsOk(var7);\n    }\n    return false;",
            )
            s = s.replace(
                "(this.hero.inventory.countItemGroup(12) > 0 && this.hero._level.game.data.money >= this.getResetCost() && this.isRemainingPerksCanBeRerolled() ? 16777215 : 10066329)",
                "(this.hero.inventory.countItemGroup(12) <= 0 || this.hero._level.game.data.money < this.getResetCost() || !this.isRemainingPerksCanBeRerolled() ? 10066329 : 16777215)",
            )
        # Keep switch temporaries inside their respective tier and affix cases.
        s = re.sub(
            r"^([ ]+)((?:langT|iiKind|dataItem)\d* = (?:Lang.t|ii.kind|Data.item);)",
            r"\1var \2",
            s,
            flags=re.M,
        )
        result = re.search(r"(\w+) = langT\.untranslated\(", s)
        if not result:
            return original

        # An unused copy before the item lookup forces the wrong destination
        # on an unmatched enum arm. Keep only the value consumed by byId.get.
        def lookup_switch(m):
            block = m[0]
            dest = m[2]
            copies = re.findall(r"^ +(\w+) = (\w+);\n +" + dest + r" = \2;", block, re.M)
            if len(copies) != 12 or len({a for a, b in copies}) != 1:
                return block
            tmp = copies[0][0]
            return re.sub(r"^ +" + tmp + r" = \w+;\n", "", block, flags=re.M)

        s = re.sub(
            r"^( +)switch \(iiKind\d+\) \{\n(?:(?!^\1}).)*?^\1}\n\1ii\._itemData = dataItem\d*\.byId\.get\((\w+)\);",
            lookup_switch,
            s,
            flags=re.M | re.S,
        )
        # A branch-local suffix lets the expression result occupy the first
        # available string slot after the enum payload and item name.
        s = re.sub(
            r'^( +)(var\d+) = (\(" " : LocaleString\)\.add\(ii\.getNameSuffix\(\)\)|"");(?=\n +\})',
            r"\1var rtSuffix = \3;\n\1\2 = rtSuffix;",
            s,
            flags=re.M,
        )

        result_name = result[1]

        def narrow(m):
            block = m[0]
            names = list(
                dict.fromkeys(
                    re.findall(
                        r"^ +(var\d+) = (?:\(onlyName\d* : LocaleString\)|var\d+;|enumParam\d+;|null;)",
                        block,
                        re.M,
                    )
                )
            )
            return "".join(m[1] + "var " + n + ":String;\n" for n in names if n != result_name) + block

        s = re.sub(r"^( +)switch \(iiKind\d+\) \{\n.*?^\1}", narrow, s, flags=re.M | re.S)
        s = re.sub(
            r"^( +)if \(((?:rtTier|tier12)) == null\) \{(.*?)\n\1if \((var\d+)\) \{",
            r"\1var \4:Bool;\n\1if (\2 == null) {\3\n\1if (\4) {",
            s,
            flags=re.M | re.S,
        )
        s = s.replace("    var var28: String;\n    var var27: String;", "    var var27: String;")
        s = re.sub(
            r"^            var28 = (var\d+);(?=\n            var27 = \1;)",
            r"            var rtDup = \1;",
            s,
            flags=re.M,
        )
        s = s.replace(
            "        var kind3: tool.InventItemKind = ii.kind;",
            "        var var28: String;\n        var kind3: tool.InventItemKind = ii.kind;",
        )
        return s
    if "function initSkills(" not in s:
        return s
    if "var rtCellX" in s and "atk.dynNeedFacing" in s and "if (var23.hasColl(arg0Cx, var25))" in s:
        # Restore the shared short circuit, including unordered Float comparisons.
        if not all(
            x in s
            for x in (
                "var8 = this._level.map;",
                "arg0Yr = this.yr;",
                "var8.getGroundYr(this.cx, this.cy, this.xr, this.yr)",
            )
        ):
            return s
        s = skill_adapters(s, module)
        s = re.sub(
            r"            if \(var23.hasColl\(arg0Cx, var25\)\) \{\n                arg0Yr = this\.yr;\n                if \(this\._level == null\) \{\n                    var8 = null;\n                } else \{\n                    var8 = this\._level\.map;\n                }\n                if \(arg0Yr >= var8\.(getGroundYr\(this\.cx, this\.cy, this\.xr, this\.yr\)) && this.dy == 0.0\) \{\n                    return true;\n                }\n            }\n            if \(!this.ignoreSlopes && Math.abs\(this.dy\) < 0.1\) \{\n(.*?)            } else \{\n                return false;\n            }\n(.*?)            } else \{\n                return false;\n            }\n            return var59 & 512 != 0;",
            r"""            if (!var23.hasColl(arg0Cx, var25) || !(this.yr >= (this._level == null ? null : this._level.map).\1) || this.dy != 0.0) {
                if (!this.ignoreSlopes && Math.abs(this.dy) < 0.1) {
\2\3                    return var59 & 512 != 0;
                    }
                    return false;
                }
                return false;
            }
            return true;""",
            s,
            flags=re.S,
        )
        s = s.replace(
            "    } else {\n        return false;\n    }\n    return var16 >= 2.0;",
            "        return var16 >= 2.0;\n    }\n    return false;",
        )
        s = s.replace(
            "        var propsSpeed: Null<Float> = inf1.props.speed;\n        var13.speed = cast(propsSpeed, Float);",
            "        var13.speed = cast(inf1.props.speed, Float);",
        )
        s = re.sub(
            r"    var propsDistance: Float = cast\(inf1.props.distance, Float\);\n    if \(aTarget2 == null\) \{\n        var16 = this.dir;\n    } else \{\n        var16 = (.*?);\n    }\n    mvWalk.hJump\(propsDistance \* -var16,",
            r"    mvWalk.hJump(cast(inf1.props.distance, Float) * -(aTarget2 == null ? this.dir : \1),",
            s,
        )
        if "var cx5: Float = null.cx;" in s:
            s = s.replace(
                "    var cx4: Null<Float> = (this.cx : Float);",
                "    var rtOrigin:tool.CPoint = null;\n    var cx4: Null<Float> = (this.cx : Float);",
            )
            s = (
                s.replace(
                    "if (null != null) {\n        var var69", "if (rtOrigin != null) {\n        var var69"
                )
                .replace("= null.cx;", "= rtOrigin.cx;")
                .replace("= null.cy;", "= rtOrigin.cy;")
            )
        if "g_.onTrigger" in s:
            # The loop-local receiver must be captured after the skill descriptor.
            if s.count("var20 = var87 >=") != 3 or "var g_: en.gr.EnemyGrenadeSub;" not in s:
                return original
            s = re.sub(
                r"            if \(var44.hasColl\(cx2, var49\)\) \{.*?\n            } else \{\n(                if \(!g.ignoreSlopes.*?\n            })\n        } else",
                r"""            if (!var44.hasColl(cx2, var49) || !(g.yr >= (g._level == null ? null : g._level.map).getGroundYr(g.cx, g.cy, g.xr, g.yr)) || g.dy != 0.0) {
\1 else {
                var20 = true;
            }
        } else""",
                s,
                flags=re.S,
            )
            s = s.replace("    var g_: en.gr.EnemyGrenadeSub;\n", "").replace(
                "        g_ = new en.gr.EnemyGrenadeSub(g);", "        var g_ = new en.gr.EnemyGrenadeSub(g);"
            )
            s = s.replace(
                "    var propsCount: Null<Int> = cInf.props.count;\n    for (i in 0...cast(propsCount, Int)) {",
                "    var rtIndex = 0;\n    var propsCount: Null<Int> = cInf.props.count;\n    while (rtIndex < cast(propsCount, Int)) {\n        var i = rtIndex++;",
            )
    elif "var shockDir: Int = 0;" in s and "var var61: en.mob.boss.Behemoth = this;" in s:
        s = delayed_hits(skill_adapters(s, module), module)
        s = s.replace("}, true, 0.0, null);", "}, true, (null:hxd.snd.Channel->Void));")
        s = s.replace(
            "    var var61: en.mob.boss.Behemoth = this;\n    shockDir = var61.dir;",
            "    shockDir = this.dir;",
        )
        s = re.sub(
            r"    var (\w+): Int = (Std.int\(cast\(dist, Float\) \+ minDist\));\n    for \(d in 0\.\.\.\1\)",
            r"    for (d in 0...\2)",
            s,
        )
        s = re.sub(r"^        cy[25] = var\d+.cy;\n", "", s, flags=re.M)
        s = re.sub(
            r"        (var\d+) = this;\n        var\d+ = \1._level;\n        (map\d+) = \1._level.map;\n        (var\d+) = this;\n        cy\d+ = \3.cy;\n(        var rtHit = .*?\n        var rtHitX:Float = .*?;\n)        var rtHitY:Float = \(\2.getGroundY\(cx, \3.cy\)",
            r"\4        var rtHitY:Float = (this._level.map.getGroundY(cx, this.cy)",
            s,
        )
    else:
        return s
    s = re.sub(
        r"(?m)^([ ]+)(\w+)\.cd\._setS\((\d+), (.*), false\);",
        r"\1\2.cd._setF(\3, \4 * \2.cd.baseFps, false);",
        s,
    )
    s = fold_frame_updates(s)
    s = s.replace("        gCd2 = g_.cd;\n", "")
    return s


def local_paths(s):
    """Keep branch and statement scopes separate where Haxe would otherwise reuse live registers."""
    if (
        "function addSmallArch(" in s
        and "var var150: Float = (rng2.seed * 16807.0)" in s
        and s.count("this.addWallLight(z.rooms[0], lightX, lightY)") == 3
    ):
        s = s.replace("    var lightX: Float;\n", "").replace(
            "        var rng2:", "        var lightX:Float;\n        var rng2:"
        )
        s = re.sub(
            r"            lightX = (.*?);\n            this.addWallLight\(z.rooms\[0\], lightX, lightY\);\n            lightX = (.*?);\n            this.addWallLight\(z.rooms\[0\], lightX, lightY\);",
            r"            var rtEast = \1;\n            this.addWallLight(z.rooms[0], rtEast, lightY);\n            var rtWest = \2;\n            this.addWallLight(z.rooms[0], rtWest, lightY);",
            s,
        )
    if "function checkAreahit(" in s and "owner3.sightCheckCase(e.cx" in s and "if (e.useRectHitbox)" in s:
        s = re.sub(
            r"^( +)if \(e\.life > 0 && !e\.destroyed\) \{\n(\1    if \(e\.useRectHitbox\).*?)^\1} else \{\n\1    (\w+) = false;\n\1}",
            r"\1if (e.life <= 0 || e.destroyed) {\n\1    \3 = false;\n\1} else {\n\2\1}",
            s,
            flags=re.M | re.S,
        )
        s = s.replace("e.cy, false, null)", "e.cy, (null:Null<Int>))")
    if "st_counterReducing" in s and "co_alphaLine" in s and "var rtWidth" in s:
        s = (
            s.replace("    var var60: String = GetText.", "    {\n    var var60: String = GetText.")
            .replace("    var var90: String = GetText.", "    }\n    {\n    var var90: String = GetText.")
            .replace(
                "    var6 = this.fContent.children.length;", "    var var6 = this.fContent.children.length;"
            )
        )
        s = re.sub(
            r"^    var zzSmooth(\d+): Null<Bool> = null;",
            r"    }\n    var zzSmooth\1: Null<Bool> = null;",
            s,
            flags=re.M,
        )
    if "getAllValidExitCombos(parentRoom: RoomNode): Array<Array<RoomTemplateLink>>" in s:
        s = s.replace(
            "var validLinks: Array<Array<Dynamic>>", "var validLinks: Array<Array<RoomTemplateLink>>"
        )
    return s


def inline_callbacks(s, module, *, nested=False):
    """Inline a generated helper only when all of its context reads can be resolved."""
    if "__ClosureCtx_" not in s:
        return s
    if not (
        nested
        or "function purpleTeleportLightBeam(" in s
        or "function launchGame(" in s
        or "gc.heroWalkUntil(" in s
    ):
        return s

    def adapt(m):
        fn, ctx, args, proc = m.groups()
        values = args.split(", ")
        if not all(re.fullmatch(r"[a-zA-Z_]\w*", name) for name in values):
            return m[0]
        h = re.search(
            r"^    public static function "
            + fn
            + r"\((\w+): "
            + ctx
            + (r", (\w+): Process" if proc else "")
            + r"\): ((?:Void|Process|\(Void -> Void\))) \{\n(.*?)^    }$",
            module,
            re.M | re.S,
        )
        if not h:
            return m[0]
        body = h.groups()[-1]
        if proc:
            body = re.sub(r"(?<!\.)\b" + h[2] + r"\b", "rtProcess", body)

        def read(x):
            a = x[1].split(", ")
            return values[a.index("__param")] if len(a) == len(values) and a.count("__param") == 1 else x[0]

        body = re.sub(
            r"\(switch \(" + h[1] + r"\) \{ case " + ctx + r"\.Ctx\(([_a-z, ]+)\): __param; \}\)", read, body
        )
        if ctx in body or "__param" in body:
            return m[0]
        return (
            "function("
            + ("rtProcess:Process" if proc else "")
            + "): "
            + h.groups()[-2]
            + " {\n"
            + body
            + "    }"
        )

    for _ in range(3):
        s = re.sub(
            r"\((?:__lam0: Process)?\) -> (__anon_\d+)\((__ClosureCtx_\d+)\.Ctx\(([\w, ]+)\)(, __lam0)?\)",
            adapt,
            s,
        )
    return s.replace("(var52 >>> 24 : UInt)", "(var52 >>> 24 : Int)")


def arm_tracks(s, module):
    if "animState.tracks[0]" not in s or "queue8.drainDisabled" not in s or "this.arms" not in s:
        return s
    s = track_queue(restore_track_inputs(s, module))
    s = s.replace("findAnimation2 = animState.data.skeletonData", "findAnimation2 = data2.skeletonData")
    s = s.replace("obtain2 = animState.trackEntryPool.obtain();", "obtain2 = trackEntryPool2.obtain();")
    s = s.replace("animState.tracks[0] = obtain2;", "tracks5[0] = obtain2;")
    s = re.sub(r"(mixingFrom\d+) = (\w+\.mixingFrom);\n( +.*? = )\2;", r"\1 = \2;\n\3\1;", s)
    s = re.sub(
        r"((?:objects|var)\d+) = (queue7\.(?:objects|AnimationState_this));\n( +)\2\.", r"\1 = \2;\n\3\1.", s
    )
    return s


def particles(s):
    """Restore omitted optionals and explicit conversions in the particle loops."""
    eye = "function eyeShine(" in s and "fxSmallStar" in s
    dust = "function dustParticlesFX(" in s and "bigDustColor" in s
    rocks = "function risingRocksFar(" in s and "assetsFxTile._rockPart" in s
    if not (eye or dust or rocks):
        return s
    if eye:
        s = re.sub(r"var (i?rnd): [^=]+ = Lib\.\1;", r"var \1 = Lib.\1;", s)
        s = re.sub(
            r"^    (var p: HParticle = this\..*?;)$", r"    var rtOwner = this;\n    \1", s, flags=re.M
        )
        s = re.sub(
            r"^    (?:var p: HParticle|p) = this\..*?;$",
            lambda m: m[0].replace("this.", "rtOwner."),
            s,
            flags=re.M,
        )
    if rocks:
        s = re.sub(
            r"        var var9: .*? = cast assetsFxTile\._rockPart;\n        var var11: .*?\n        var random2: .*?\n        var var13: .*? = var9\[random2\];",
            r"        var var13 = assetsFxTile._rockPart[Std.random(assetsFxTile._rockPart.length)];",
            s,
        )
        s = s.replace("var143 + var148 >", "var32 >").replace("var182 + var187 >", "var188 >")
        s = s.replace("var279 - p.y", "var279 - pY").replace("var284 - p.x", "var284 - pX")
        s = re.sub(
            r"\(3159397 (>>> 16|>>> 8 & 255|& 255)\)", r"({ var rtShade = 3159397; (rtShade \1 : UInt); })", s
        )
    if dust:
        s = re.sub(
            r"^( +)if \(!(\w+)\.pivot\.isUndefined && (!?)\2\.pivot\.usingFactor\) \{",
            r"\1var rtDustPivot = \2.pivot;\n\1if (!rtDustPivot.isUndefined && \3rtDustPivot.usingFactor) {",
            s,
            flags=re.M,
        )
        s = re.sub(
            r'getTileRandom\(("[^"]+"), 0\.0, 0\.0, null, null\)',
            r"getTileRandom(\1, (null:Int->Int), null)",
            s,
        )
    s = re.sub(
        r"^( +)(.*?\.alloc\(.*?), false, null, null\);$",
        r"\1\2, (null:{var __alloc:Int;}), null);\n\1var rtMix = 1.0;",
        s,
        flags=re.M,
    )
    s = s.replace(" * 1.0;", " * rtMix;")
    s = re.sub(
        r"^( +)var (\w+): Float = 16777215 (>>> 16|>>> 8 & 255|& 255);",
        r"\1var rtWhite\2 = 16777215;\n\1var \2: Float = (rtWhite\2 \3 : UInt);",
        s,
        flags=re.M,
    )
    return s


def gui_keys(s):
    """Keep the key live across each GUI lookup and its error path."""

    def key(m):
        pad, before, name, tail = m.groups()
        temp = "rtGui" + name
        if temp in s:
            return m[0]
        return pad + "var " + temp + ' = "' + name + '";\n' + pad + before + temp + tail + temp + ";"

    return re.sub(
        r'^([ ]+)([^\n]*?Data\.gui\.byId\.get\()"(\w+)"([^\n]*\n +if \(\w+ == null\) \{\n +throw "Castle - GUI : there is no float value for " \+ )"\3";',
        key,
        s,
        flags=re.M,
    )


def selection_forms(s):
    if "this.selection.tile = " in s and "Tweenie.inlineL357" in s and "ts_speedCursor" in s:
        s = gui_keys(s)
        s = re.sub(
            r"    var (pixelScale\d*): Float = this.get_pixelScale\(\);\n    (\w+\.set_\w+)\(Std\.int\((\(\w+ \+ \w+\)) / \1\)\);",
            r"    var rtSpan\1:Float = \3;\n    var \1:Float = this.get_pixelScale();\n    \2(Std.int(rtSpan\1 / \1));",
            s,
        )
        s = re.sub(
            r"\+ (fbBox\d+\.hei \+ Std\.int\(fbBox\d+\.padV \* fbBox\d+\.get_pixelScale\(\)\) \* 2)",
            r"+ (\1)",
            s,
        )
        s = re.sub(
            r"        var (var\d+): Float = (\(newY < 0\.0 \? 1\.0 : 0\.0\));\n(        _tween = .*?return this\.gt\.alpha;.*?null, )\1,",
            r"\3\2,",
            s,
        )
    if "st_counterReducing" in s and "co_alphaLine" in s and "hSprite.scaleX" in s:
        s = gui_keys(s)
        s = re.sub(
            r"    var (var\d+): Null<Int> = var6;\n    (properties\d*)\.minWidth = \1;\n    (makeText\d+)\.maxWidthWanted = cast\(\1, Int\);",
            r"    var \1:Null<Int> = \2.minWidth = var6;\n    var rtWidth\1:Float = cast(\1, Int);\n    \3.maxWidthWanted = rtWidth\1;",
            s,
        )
        s = re.sub(
            r'(    var fContent2: )h2d.Flow( = this.fContent;\n    var hSprite: HSprite = new HSprite\(Assets.ui, "walterWhite")\);(.*?)^(    var zzSmooth\d+: Null<Bool> = null;\n)',
            r"\4\1h2d.Object<Dynamic>\2, 0, null);\3",
            s,
            flags=re.S | re.M,
        )
        s = (
            s.replace("get2 = dataItem.byId.get(i);", "get2 = byId2.get(i);")
            .replace("Std.int(skill.get_pixelScale() * var216)", "Std.int(pixelScale2() * var216)")
            .replace("var57 = var220 - flow3.horizontalSpacing;", "var57 = var220 - horizontalSpacing2;")
        )
    return s


def level_rows(root, s):
    if "parallax_: Dynamic" in s and "super(p, m, cast parallax_);" in s:
        path = root / "level/LevelDisp.hx"
        if path.is_file() and path.resolve().is_relative_to(root.resolve()):
            row = re.search(
                r"function new\(p: pr.Level, map: LevelMap, parallaxInfo: (Array<\{ .*? \}>)\) \{",
                path.read_text(encoding="utf-8"),
            )
            if row:
                s = s.replace("parallax_: Dynamic", "parallax_: Array<DynElem>")
    return s


def related_sources(root, s):
    """Keep consumer and provider array representations consistent in the review diff."""
    edits = []
    if "this.teleJump.listAlikes = function(): Array<Entity>" in s and re.search(
        r"var \w+: Array<Entity> = \(\[\] : Array<Entity>\);", s
    ):
        edits.append(
            (
                root / "tool/skill/mobSkill/TeleJump.hx",
                r"(public dynamic function listAlikes\(\): )Array<Dynamic>",
                r"\1Array<Entity>",
            )
        )
    if (
        "super(file, filePrefix, parent);" in s
        and "this.addAnimationGroups(file);" in s
        and "var features: Array<DynElem>" in s
    ):
        edits.append(
            (
                root.parent / "vendor/h2d/KeyFrames.hx",
                r"(function new\(file: \{ .*?var features: )Array<Dynamic>",
                r"\1Array<DynElem>",
            )
        )
    if "super(p, m, biome1, biome2, blendConf," in s and "var parallax: Array<DynElem>" in s:
        edits.append(
            (
                root / "level/DynamicBiomeDisp.hx",
                r"parallaxInfo: Array<Dynamic>\) \{",
                "parallaxInfo: Array<DynElem>) {",
            )
        )
    for path, pattern, sub in edits:
        if path.is_file() and path.resolve().is_relative_to(root.parent.resolve()):
            before = path.read_text(encoding="utf-8")
            after, n = re.subn(pattern, sub, before)
            if n == 1:
                yield path, after


def final_providers(s):
    if "getAllValidExitCombos(parentRoom: RoomNode): Array<Array<RoomTemplateLink>>" in s:
        s = s.replace(
            "getAllLinkSwaps(links: Array<Array<Dynamic>>, filter: Array<RoomTemplateLink>): Array<Dynamic>",
            "getAllLinkSwaps(links: Array<Array<RoomTemplateLink>>, filter: Array<RoomTemplateLink>): Array<Array<RoomTemplateLink>>",
        )
        s = s.replace("slice2: Array<Array<Dynamic>>;", "slice2: Array<Array<RoomTemplateLink>>;")
    return s


def remaining_forms(s, module):
    """Propose source forms for the audited project. Require a strict rebuild before accepting them."""
    if re.search(
        r"\brt(?:Gui\w+|Power|DustPivot|Process|NextTracks|PreviousEntry|White\w+|Mix|Shade|Callback|Frames|East|West)\b",
        s,
    ):
        return s
    s = selection_forms(s)
    s = particles(s)
    s = inline_callbacks(s, module)
    if "function launchGame(" in s and "this.loadDailySeed(" in s and "this.transition(" in s:
        s = s.replace("case LoadSave, NewScoringGame:", "case LoadSave:").replace(
            "            case NewTrainingGame(_):\n                dispData",
            "            case NewScoringGame:\n            case NewTrainingGame(_):\n                dispData",
        )
        s = s.replace(", true, null, null);", ", (null:Null<Float>), null);").replace(
            ", true, null, null));", ", (null:Null<Float>), null));"
        )
        s = re.sub(
            r"\(\) -> __anon_\d+\(__ClosureCtx_\d+.Ctx\(this.getGame, mode\)\)", "this.getGame.bind(mode)", s
        )
    s = arm_tracks(s, module)
    if "super.getEntryAt(this.curX, this.curY)" in s and "heroSpr = this.lockedSprite;" in s:
        s = re.sub(
            r"    if \(var2 != null\) \{\n        var userItemMeta: [^=]+ = (.*?);\n        var var31: .*? = (\(super.getEntryAt.*?\));\n        var hasUnlockedItem2: .*?\n        if \(hasUnlockedItem2 && !(.+)\) \{\n(.*?)        } else \{\n            heroSpr = this.lockedSprite;\n        }\n    } else \{\n        heroSpr = this.lockedSprite;\n    }",
            r"    if (var2 == null || !\1.hasUnlockedItem(\2.id) || \3) {\n        heroSpr = this.lockedSprite;\n    } else {\n\4    }",
            s,
            flags=re.S,
        )
    if "function getAllValidExitCombos(" in s and "getAllLinkSwaps(validLinks, null)" in s:
        s = s.replace(
            "parentRoom: RoomNode): Array<Dynamic>", "parentRoom: RoomNode): Array<Array<RoomTemplateLink>>"
        ).replace(
            "if (lnk.type == RoomLinkType.Enter || filter",
            "if (lnk.type == RoomLinkType.Enter) continue;\n        if (filter",
        )
    if (
        "function trigger(" in s
        and "var bullet: en.Bullet = cast null;" in s
        and 'case "Default":' in s
        and 'case "Custom":' in s
        and "this.spawnDefaultBullet(" in s
        and s.count("case ") == 5
    ):
        s = (
            s.replace("bullet: en.Bullet = cast null;", "bullet: en.Bullet;")
            .replace("switch (typeId)", "switch (typeId : RtShotKey)")
            .replace('case "Custom":', "case RtShot_Custom:")
            .replace('case "Default":', "case RtShot_Default:")
        )
    if "function updateState(" in s and "this.lvl.entitiesByClass.get(54511)" in s:
        s = s.replace(
            "this.lvl.entitiesByClass.get(54511) : Array<Dynamic>",
            "cast this.lvl.entitiesByClass.get(54511) : Array<en.inter.button.ATSwitch>",
        )
    if (
        "function startPrepare(" in s
        and "ArrayStd.getRandom" in s
        and "var110 >= get2.frames" in s
        and "anim.play(var141, null, null);" in s
    ):
        s = s.replace("var110 >= get2.frames", "!(var110 < get2.frames)")
        s = re.sub(
            r"    var anim: AnimManager = (.*?);\n    var random: Dynamic = (.*?);\n    var var141: String = \(random == null \? null : Std.string\(random\)\);\n    anim.play\(var141,",
            r"    \1.play(\2,",
            s,
        )
    if "function addSmallArch(" in s and "wid2 = lmap2.wid;" in s:
        s = s.replace("cy * lmap2.wid;", "cy * wid2;")
    if "this.fillBossDoor();" in s and 'var33.parent.rType == "Combat"' in s:
        s = re.sub(
            r"        var var40: Int;\n        if \(var15.parent.rGroup == 71\).*?d.openAndUnlock\(var40\);",
            r'        d.openAndUnlock(var15.parent.rGroup == 71 && (d._level == null ? null : (d._level == null ? null : d._level.map).getRoomAt(d.cx, d.cy)).parent.rType == "Combat" ? 1 : -1);',
            s,
            flags=re.S,
        )
    if "function getGameplayDesc(" in s or "function getAmbiantDesc(" in s:
        s = re.sub(
            r"            (var\d+) = (langT\d*\.get\(this\._itemData\.\w+, null\));\n            (var\d+) = \1;",
            r"            \3 = \2;",
            s,
        )
        s = re.sub(r"^( +)(dataItem\d* = Data.item;|kind\d+ = this.kind;)", r"\1var \2", s, flags=re.M)
        s = re.sub(
            r"^( +)switch \(kind(\d+)\) \{\n( +case Weapon\(enumParam\d+\):\n +)(var\d+) = ",
            lambda m: m[0] if m[2] == "2" else m[1] + "var " + m[4] + ":String;\n" + m[0],
            s,
            flags=re.M,
        )
    if (
        "arg0RepelArea = this.repelArea;" in s
        and "if (g.life > 0 && !g.destroyed)" in s
        and s.count("if (arg0RepelArea.isCircle)") == 2
    ):
        s = re.sub(
            r"            if \(g.life > 0 && !g.destroyed\) \{\n(                if \(g.useRectHitbox\).*?)            } else \{\n                var53 = false;\n            }\n        } else",
            r"            if (g.life <= 0 || g.destroyed) {\n                var53 = false;\n            } else {\n\1            }\n        } else",
            s,
            flags=re.S,
        )
    if "this.bowAtk.dynOnExecute" in s and "this.teleJump.chooseDestination" in s:
        s = skill_adapters(
            s.replace("this.bowAtk.dynOnExecute = function", "bowAtk.dynOnExecute = function"), module
        ).replace("bowAtk.dynOnExecute = function", "this.bowAtk.dynOnExecute = function")
    s = local_paths(s)
    s = call_shapes(s, module)
    s = direct_tweens(s)
    s = actor_tracks(s, module)
    s = actor_branches(s)
    s = queue_indices(s)
    s = effect_and_skill_callbacks(s)
    s = modal_shapes(s)
    s = extended_callbacks(s, module)
    return staged_attack_guards(callback_scopes(allocation_scopes(s)))


def call_shapes(s, module):
    if "function addSmallArch(" in s and "var rtEast =" in s:
        s = s.replace(
            "var var150: Float = (rng2.seed * 16807.0) % 2147483647.0;\n        rng2.seed = var150;\n        if (((Std.int(var150)",
            "if (((Std.int(rng2.seed = (rng2.seed * 16807.0) % 2147483647.0)",
        )
    if "function dustParticlesFX(" in s and "var rtDustPivot" in s:
        s = re.sub(r"(bg\d+\.rawTile\.(?:width|height)) \+ padding;", r"(\1:Float) + padding;", s)
        s = re.sub(
            r"        var (var\d+): Float = (z \* [^;]+);\n        p\.scaleX = p\.scaleY = 0.2 \+ \1;",
            r"        p.scaleX = p.scaleY = 0.2 + \2;",
            s,
        )
    if (
        "function onActivate(" in s
        and "gc.heroWalkUntil(" in s
        and ("this.isOpening = true;" in s or "hasJustUnlockedGuillainHead" in s)
    ):
        s = s.replace(", 2.0, null), 0, null);", ", (null:Void->Void)), 0, null);")
        s = s.replace(
            "this.cd._setS(1017118720, 99999.0, false);",
            "this.cd._setF(1017118720, 99999.0 * this.cd.baseFps, false);",
        )
    if "animState.tracks[0]" in s and "queue8.drainDisabled" in s and "this.arms" in s:
        s = re.sub(
            r"                var mixingFrom2: .*?;\n                mixingFrom2 = var22.mixingFrom;\n                tracks3\[0\] = mixingFrom2;",
            r"                tracks3[0] = var22.mixingFrom;",
            s,
        )
    if "function launchGame(" in s and "this.loadDailySeed(" in s and "this.transition(" in s:
        s = s.replace("bossRuneActivated: null", "bossRuneActivated: (null:Null<Int>)")

        def popup(m):
            match = re.search(
                r"^    public static function " + m[0] + r"\(\): Process \{\n(.*?)^    }$",
                module,
                re.M | re.S,
            )
            if not match or "new ModalPopUp(true, null)" not in match[1]:
                return m[0]
            return "function():Process {\n" + match[1] + "    }"

        s = re.sub(r"(?<=transition\(null, )__anon_\d+", popup, s)
        s = s.replace("new ModalPopUp(true, null)", "new ModalPopUp((null:Null<Int>))")
    if "this.isOpening = true" in s and "gc.cm.__add(" in s:
        s = re.sub(
            r"gc\.cm\.__add\(\(\) -> (Audio\.ME\.playUIEvent\(.*?\)), 0, null\);",
            r"gc.cm.__add(function() { \1; }, 0, null);",
            s,
        )
    return s


def queue_indices(s):
    if "queue8.drainDisabled" in s and "if (true)" not in s and "var rtIndex" in s:
        s = re.sub(
            r"                var mixingFrom2: .*?;\n                mixingFrom2 = (\w+).mixingFrom;\n                tracks3\[0\] = mixingFrom2;",
            r"                tracks3[0] = \1.mixingFrom;",
            s,
        )
        s = re.sub(
            r"        var var43: spine.AnimationState.TrackEntry;\n(        var rtIndexvar43 = 0;\n)        if (.*?\{)\n            var43 = (.*?;)\n(.*?)            var43 = null;\n        }",
            r"\1        var var43 = if \2\n            \3\n\4            null;\n        };",
            s,
            flags=re.S,
        )
        ix = re.findall(r"while \((var\d+) < listeners2.length\)", s)
        if len(ix) == 7 and len(set(ix)) == 7:
            for a in ix[1:]:
                s = re.sub(r"^ +var " + a + r": Int;\n", "", s, flags=re.M)
                s = re.sub(r"\b" + a + r"\b", ix[0], s)
    return s


def actor_branches(s):
    if "arg0RepelArea = this.repelArea;" in s and "if (g.life <= 0 || g.destroyed)" in s:
        for name, other in [("var342", "var39"), ("var613", "var39")]:
            s = s.replace("    var " + name + ": Bool;\n", "")
            s = re.sub(r"\b" + name + r"\b", other, s)
    if "var40.cb = null;" in s and "arg0Boss.setPosCase" in s and "arg0Cd._getCdObject(167772160)" in s:
        s = s.replace(
            "var var24: Float = Math.ffloor(2.0 * this.cd.baseFps * 1000.0)",
            "var rtFrames = 2.0 * this.cd.baseFps;\n    var rtCallback:Void->Void = null;\n    var var24: Float = Math.ffloor(rtFrames * 1000.0)",
        )
        s = (
            s.replace("if (null != null)", "if (rtCallback != null)")
            .replace("(null : () -> Dynamic)();", "rtCallback();")
            .replace("var40.cb = null;", "var40.cb = rtCallback;")
        )
        s = re.sub(
            r"__addParallel\(\(\) -> (hero\.spr\.get_anim\(\).play\(.*?\)), 300,",
            r"__addParallel(function() { \1; }, 300,",
            s,
        )
        room = r"if \(arg0Boss\._level == null\) \{\s+(var\d+) = null;\s+} else \{\s+if \(arg0Boss\._level == null\) \{\s+(var\d+) = null;\s+} else \{\s+\2 = arg0Boss._level.map;\s+}\s+\1 = \2.getRoomAt\(arg0Boss.cx, arg0Boss.cy\);\s+}\s+"
        pos = "(arg0Boss._level == null ? null : (arg0Boss._level == null ? null : arg0Boss._level.map).getRoomAt(arg0Boss.cx, arg0Boss.cy))"
        s = re.sub(
            room
            + r"(?:var )?(var\d+)(?:: Int)? = \1.x \+ marker2.cx;\s+"
            + room.replace(r"\1", r"\4").replace(r"\2", r"\5")
            + r"(gameHero|var\d+).setPosCase\(\3, \4.y \+ marker2.cy,",
            r"\6.setPosCase(" + pos + ".x + marker2.cx, " + pos + ".y + marker2.cy,",
            s,
        )
    if "var rtEast =" in s and "this.addWallLight" in s:
        s = (
            s.replace("        var lightX:Float;\n", "")
            .replace("        if (((Std.int(rng2.seed =", "        var lightX = if (((Std.int(rng2.seed =")
            .replace("            lightX = ", "            ")
            .replace(
                "        }\n        this.addWallLight(z.rooms[0], lightX,",
                "        };\n        this.addWallLight(z.rooms[0], lightX,",
            )
        )
    return s


def direct_tweens(s):
    """Keep the getter and setter inline so the receiver is checked before either closure is built."""
    if not ("this.isOpening = true" in s or "var heroSpawnPos: Marker" in s):
        return s

    def reduce(m):
        pad, _, field, read, _, rhs, dest, call = m.groups()
        p = "function():Dynamic { return " + field + "; }"
        setter = re.fullmatch(r"\((\w+)\) -> (.+)", rhs)
        if setter:
            rhs = "function(" + setter[1] + ":Dynamic) { " + setter[2] + "; }"
        if "(" + read + ", " + dest + "," not in call and ", " + read + ", " + dest + "," not in call:
            return m[0]
        if call.startswith("Tweenie.inlineL357("):
            t, args = call.partition("(")[2].split(", ", 1)
            a = args.split(", ")
            if len(a) != 5:
                return m[0]
            call = t + ".create_(" + ", ".join(a[:4] + ["null", a[4]])
        call = (
            call.replace(read + ", " + dest + ",", p + ", " + rhs + ",")
            .replace("cast 1000", "(1000:Float)")
            .replace("cast 1,", "(1:Float),")
        )
        return pad + ("var _tween:Tween = " if "var _tween: Tween =" in m[0] else "") + call

    s = re.sub(
        r"^( +)var (var\d+): \(Void -> Dynamic\) = \(\) -> ([\w.]+);\n +var (var\d+): \(Void -> Float\) = \(\2 == null [^\n]*?;\n +var (var\d+): \(\(Dynamic\) -> Void\) = ((?:(?!\n *\}, 0, null\);).)*?);\n +(\w+) = \5;\n +(?:var _tween: Tween = )?((?:\w+\.create_|Tweenie.inlineL357)\([^\n]*?;)$",
        reduce,
        s,
        flags=re.M | re.S,
    )
    s = re.sub(
        r"var (var\d+): \(Void -> Dynamic\) = \(\) -> ([\w.]+);\n +var (var\d+): \(Void -> Float\) = \(\1 == null [^\n]+;\s+var _tween: Tween = tw2.create_\(\3,",
        r"var _tween: Tween = tw2.create_(function():Dynamic { return \2; },",
        s,
    )
    return s


def actor_tracks(s, module):
    """Recover track storage, typed listener records and key/value iteration in the cinematic event loop."""
    if (
        "var langT: spine.AnimationState.TrackEntry;" not in s
        or "bossSprite.anim.state" not in s
        or "var listeners2: Array<Dynamic>;" not in s
        or "queue8.drainDisabled" not in s
    ):
        return s
    f = "spine.AnimationState.TrackEntry"
    listener_type = (
        "Array<{ "
        + " ".join(
            "function " + n + "(a0: " + f + (", a1: spine.Event" if n == "event" else "") + "): Void;"
            for n in ("start", "interrupt", "event", "end", "dispose", "complete")
        )
        + " }>"
    )
    s = s.replace("var listeners2: Array<Dynamic>;", "var listeners2: " + listener_type + ";").replace(
        "listeners2 = queue8.", "listeners2 = cast queue8."
    )
    s = s.replace(
        "var get2: Array<Dynamic>;",
        "var get2: Array<spine.support.utils.AnimationStateMap.Entry_AnimationStateMap<spine.AnimationStateData.AnimationStateDataKey>>;",
    ).replace("get2 = data2.animationToMixTime", "get2 = cast data2.animationToMixTime")
    s = s.replace(
        "length3 = get2.length;\n                for (var144 in 0...length3)",
        "for (var144 in 0...get2.length)",
    )
    before, after = s.split("    var langT: spine.AnimationState.TrackEntry;", 1)
    s = before + "    var var980: spine.AnimationState.TrackEntry;" + re.sub(r"\blangT\b", "var980", after)
    for t, n in [("tracks2", "length2"), ("tracks3", "length4")]:
        s = s.replace("    var " + t + ": Array<Dynamic>;\n", "").replace("    var " + n + ": Int;\n", "")
        s = s.replace(
            t + " = animState.tracks;", "var " + t + ": Array<" + f + "> = cast animState.tracks;"
        ).replace(n + " = " + t + ".length;", "var " + n + ": Int = " + t + ".length;")
    s = s.replace(
        "animState.tracks[0] = var980.mixingFrom;",
        "var rtTracks: Array<"
        + f
        + "> = cast animState.tracks;\n                rtTracks[0] = var980.mixingFrom;",
    )
    s = s.replace(
        "animState.tracks[0] = obtain2;",
        "var rtNextTracks: Array<" + f + "> = cast animState.tracks;\n        rtNextTracks[0] = obtain2;",
    )
    s = s.replace("    var var222: Int;\n", "").replace(
        "                if (true) {\n                    switch (var214)",
        "                if (true) {\n                    var var222:Int;\n                    switch (var214)",
    )
    s = track_queue(restore_track_inputs(s, module))
    s = (
        s.replace("    var var42: spine.AnimationState.TrackEntry;\n", "")
        .replace(
            "        if (animState.tracks.length > rtIndexvar42) {\n            var42 = animState.tracks[0];",
            "        var var42 = if (animState.tracks.length > rtIndexvar42) {\n            animState.tracks[0];",
        )
        .replace(
            "            var42 = null;\n        }\n        var rtNextTracks:",
            "            null;\n        };\n        var rtNextTracks:",
        )
    )
    return s


def effect_and_skill_callbacks(s):
    if (
        "function purpleTeleportLightBeam(" in s
        and "var onUpdate:" in s
        and "var var232: Array<Dynamic>;" in s
    ):
        s = re.sub(r"(var var(?:112|128|232): )Array<Dynamic>;", r"\1Array<Bool>;", s)
        s = re.sub(r"var (i?rnd): [^;\n]+;\n +\1 = Lib\.\1;", r"var \1 = Lib.\1;", s)
        s = s.replace("rad = MLib.toRad;", "rad = MLib.toRad;\n                    var rtPower = Math.pow;")
        s = s.replace("0.5 * pT.width", "0.5 * width2").replace("var199 * pT.height", "var199 * height2")
    if (
        "this.bowAtk.dynOnExecute = function(rtElapsed" in s
        and "this.teleJump.chooseDestination" in s
        and "bCx4 + b.xr" in s
    ):
        s = s.replace(
            "var var40: Int = (this.elite ? 2 : 1);\n        for (i in 0...var40)",
            "for (i in 0...(this.elite ? 2 : 1))",
        )
        s = re.sub(
            r'            bCx = b\.cx;\n.*?            fx2.playAnimOld\("shot", .*?;',
            """            b.setPosPixel((b.cx + b.xr) * 24.0, (b.cy + b.yr) * 24.0 - b.hei * 0.5 + i * 22);
            this._level.fx.playAnimOld("shot", (b.cx + b.xr) * 24.0, (b.cy + b.yr) * 24.0 - b.hei * 0.5, this.dir, null, null, null);""",
            s,
            flags=re.S,
        )
        s = re.sub(
            r"            var var92: .*?fx3\.shoot\(.*?;",
            r"            this._level.fx.shoot(this.get_shootX(), this.get_shootY(), Math.atan2(b.dy + b.bdy, b.dx + b.bdx), 16711680);",
            s,
            flags=re.S,
        )
        s = s.replace(
            "if (this.fleeDestination != null && this.fleeDestination.jumpDest != null) {\n        return this.fleeDestination.jumpDest;\n    }\n    return null;",
            "if (this.fleeDestination == null || this.fleeDestination.jumpDest == null) return null;\n    return this.fleeDestination.jumpDest;",
        )
        s = re.sub(
            r"    if \(this.fleeDestination != null\) \{\n +var fleeDestination2:.*?    this\.teleJump\.interrupt\(\);",
            r"""    if (this.fleeDestination == null || this.fleeDestination.jumpDest == null) {
        this.fleeDestination = null;
        this.teleJump.interrupt();
        return;
    }
    teleJumpChargeStart();
    this.fleeDestination = null;""",
            s,
            flags=re.S,
        )
    return s


def modal_shapes(s):
    if (
        "var dlcIds: Array<Dynamic> = Type.allEnums(tool.DLCId);" not in s
        or "var fbY: Float = this.fb.y;" not in s
        or 'new HSprite(Assets.ui, "sliderButtonOff")' not in s
    ):
        return s
    s = (
        s.replace("var dlcIds: Array<Dynamic>", "var dlcIds: Array<tool.DLCId>")
        .replace(
            "    var dlcIdsLength: Int = dlcIds.length;\n    for (i in 0...dlcIdsLength)",
            "    for (i in 0...dlcIds.length)",
        )
        .replace("this.mask.width = Std.int(var36);", "this.mask.width = Std.int((var36:Float));")
    )
    s = (
        s.replace("    var zzSmooth0: Null<Bool> = null;\n", "")
        .replace(
            "    var mask2: h2d.Mask = this.mask;",
            "    var zzSmooth0: Null<Bool> = null;\n    var mask2: h2d.Object<Dynamic> = this.mask;",
        )
        .replace(
            'new HSprite(Assets.ui, "sliderButtonOff")', 'new HSprite(Assets.ui, "sliderButtonOff", 0, null)'
        )
    )
    return re.sub(
        r"    var fbY: Float = this.fb.y;\n    var var167: Int = (.*?);\n(    var _tween: Tween = tw2\.create_\(.*?\}, null, )fbY \+ var167,",
        r"\2this.fb.y + \1,",
        s,
        flags=re.S,
    )


def extended_callbacks(s, module):
    if not ("var onChargingCC:" in s and "var onExecuteCC:" in s and "this.teleJump.listAlikes =" in s):
        return s

    def adapt(m):
        fn, ctx, listener = m.groups()
        match = re.search(
            r"^    public static function "
            + fn
            + r"\(arg0: "
            + ctx
            + ", "
            + listener
            + r"(: .+?)\): Void \{\n(.*?)^    }$",
            module,
            re.M | re.S,
        )
        if not match:
            return m[0]
        body = match[2]
        body = re.sub(r"(?<!\.)\b" + listener + r"\b", "rtInf", body)
        body = body.replace("(switch (arg0) { case " + ctx + ".Ctx(__param, _): __param; })", "this").replace(
            "(switch (arg0) { case " + ctx + ".Ctx(_, __param): __param; })", listener
        )
        if ctx in body or "__param" in body:
            return m[0]
        return "function(rtInf" + match[1] + "):Void {\n" + body + "    }"

    s = re.sub(
        r"\(__lam0: .+?\) -> (__anon_\d+)\((__ClosureCtx_\d+)\.Ctx\(this, (\w+)\), __lam0, __lam1, __lam2, __lam3\)",
        adapt,
        s,
    )
    s = re.sub(
        r"if \(get2 == null \|\| !\((var\d+) < get2.frames\) \|\| !false\) \{",
        r"if (get2 != null && \1 < get2.frames && false) {} else {",
        s,
    )
    s = s.replace(
        "this.cd._setS(-1698693120, 1.5, false);", "this.cd._setF(-1698693120, 1.5 * this.cd.baseFps, false);"
    )
    s = re.sub(
        r"        var var59: .*? = this;\n        var var61: .*? = 16776960;.*?var o: (.*?) = tool.OnionSkin.fromEntity\(var59, null, var61, cast 1, var4, false\);",
        r"        var o: \1 = tool.OnionSkin.fromEntity(this, null, 16776960, cast 1, inf.charge * 0.8, false);",
        s,
        flags=re.S,
    )
    s = s.replace(
        "var var77: Int = (this.teleportTo.cy + 1) * 24;", "var var77: Float = (this.teleportTo.cy + 1) * 24;"
    )
    s = s.replace(
        "var var33: Float = this.cx + this.xr;\n        var4 = ((aTarget2.cx + aTarget2.xr) * 24.0 < var33 * 24.0",
        "var var33: Float = (this.cx + this.xr) * 24.0;\n        var4 = ((aTarget2.cx + aTarget2.xr) * 24.0 < var33",
    )
    s = re.sub(
        r"    if \(\(var60 < 0.0 \? -var60 : var60\) > 2.5\) \{\n        if \((this.cy - .*? > 2)\) \{\n(.*?)        } else \{\n            var81 = .*?^    } else \{\n(        var81 = .*?)^    }\n    this.move.stop",
        r"    if ((var60 < 0.0 ? -var60 : var60) > 2.5 && \1) {\n\2    } else {\n\3    }\n    this.move.stop",
        s,
        flags=re.S | re.M,
    )
    s = s.replace(
        "if ((var91 < 0.0 ? -var91 : var91) < 2.5) {\n            if (this.cy - this._level.game.hero.cy >= 3) {",
        "if ((var91 < 0.0 ? -var91 : var91) < 2.5 && this.cy - this._level.game.hero.cy >= 3) {",
    ).replace(
        '            } else {\n                this.spr.get_anim().play("atkBLoad", null, null).stopOnLastFrame();\n            }\n        } else {',
        "        } else {",
    )
    s = re.sub(
        r"    var fx2: Fx = this._level.fx;\n    var arg0SbFx: .*?var p: HParticle = fx2.playDynamicAtlasAnim\(.*?;",
        r"    var p: HParticle = this._level.fx.playDynamicAtlasAnim(this.sbFx, DynamicLoadAtlas.FxServante, inf.fxId, (this.cx + this.xr) * 24.0, (this.cy + this.yr) * 24.0, this.dir, (90: Int), 1.0, atk.getCastSpeed() * cast((this.bossRushModifiers.modifiersEnabled ? 1.0 / this.survivalBossRushModifiers.ccChargeMultiplier : inf.execAnimSpd), Float));",
        s,
        flags=re.S,
    )
    s = re.sub(
        r"        var infExecAnimSpd: .*?\n        if \(this.bossRushModifiers.modifiersEnabled\) \{\n            var33 = 1\.0 / this\.survivalBossRushModifiers.ccChargeMultiplier;.*?        var15.speed = infExecAnimSpd \* var33;",
        r"        var15.speed = cast(inf.execAnimSpd, Float) * (this.bossRushModifiers.modifiersEnabled ? 1.0 / this.survivalBossRushModifiers.ccChargeMultiplier : 1.0);",
        s,
        flags=re.S,
    )
    return s


def allocation_scopes(s):
    """Restore captured values and loop-local indices for the compiled callback shapes."""
    if "var rtPower = Math.pow;" in s and "function purpleTeleportLightBeam" in s:
        s = re.sub(r"var (isOpening|isStaying|isClosing): Array<Bool> = \[false\];", r"var \1 = false;", s)
        s = re.sub(
            r"var (var\d+): Array<Bool>;\n +\1 = (isOpening|isStaying|isClosing);\n +\1\[0\] = true;",
            r"\2 = true;",
            s,
        )
        s = re.sub(r"(isOpening|isStaying|isClosing)\[0\]", r"\1", s)
        s = re.sub(
            r"                        var (?:width2|height2): Int;\n +(?:width2|height2) = pT.(?:width|height);\n",
            "",
            s,
        )
        s = s.replace("0.5 * width2", "0.5 * pT.width").replace("var199 * height2", "var199 * pT.height")
    if "this.isOpening = true;" in s and "var11.launchGame(var5, null, null);" in s:
        s = re.sub(
            r"__addParallel\(\(\) -> ((?:Audio.ME.playUIEvent|this._level.lAudio.playEvent)\(.*?\)), (\d+), null\)",
            r"__addParallel(function() { \1; }, \2, null)",
            s,
        )
        s = re.sub(
            r"    if \(this\._level\.game\.isScoring\(\)\) \{\n        var5 = LaunchMode.LoadSave;.*?    var11\.launchGame\(var5, null, null\);",
            r"    var11.launchGame(this._level.game.isScoring() ? LaunchMode.LoadSave : LaunchMode.NewScoringGame, null, null);",
            s,
            flags=re.S,
        )
    if "var rtCallback:Void->Void" in s and "arg0Boss.setPosCase(var98," in s:
        s = s.replace("    var var98: Int = var90.x + marker.cx;\n", "").replace(
            "arg0Boss.setPosCase(var98, var100.y + marker.cy,",
            "arg0Boss.setPosCase(var90.x + marker.cx, var100.y + marker.cy,",
        )
        s = re.sub(
            r"    if \(arg0Boss._level == null\) \{\n        var100 = null;.*?    arg0Boss\.setPosCase\(var90.x \+ marker.cx, var100.y \+ marker.cy,",
            "    arg0Boss.setPosCase(var90.x + marker.cx, (arg0Boss._level == null ? null : (arg0Boss._level == null ? null : arg0Boss._level.map).getRoomAt(arg0Boss.cx, arg0Boss.cy)).y + marker.cy,",
            s,
            flags=re.S,
        )
    if "var rtEntry = if (animState.tracks.length" in s and "queue8.drainDisabled" in s:
        s = re.sub(
            r"        var (var4[23]) = if \(animState\.tracks\.length(.*?)^        };",
            r"        var \1:spine.AnimationState.TrackEntry;\n        var rtNext = if (animState.tracks.length\2        };\n        \1 = rtNext;",
            s,
            flags=re.S | re.M,
        )
        s = re.sub(
            r"^( +)(var\d+) = 0;\n\1while \(\2 < listeners2.length\)",
            r"\1var \2 = 0;\n\1while (\2 < listeners2.length)",
            s,
            flags=re.M,
        )
        s = re.sub(r"(\w+) = (\w+);\n +\2\+\+;\n +(\w+) = (objects\d+)\[\1 \+ 2\];", r"\3 = \4[\2++ + 2];", s)
        s = re.sub(r"^( +)break;\n( +}\n +break;\n +}\n +var\d+ \+= 2;)", r"\2", s, flags=re.M)
    return s


def list_owner_sources(root):
    """Pair an ArrayObj result on the dynamic method with existing concrete array producers."""
    for path in sorted((root / "en/mob").glob("*.hx")):
        if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
            continue
        original = path.read_text(encoding="utf-8")
        if list_owner_shape(original) != original:
            yield path


def list_owner_shape(s):
    return re.sub(
        r"(this\.teleJump\.listAlikes = function\(\): )Array<Dynamic>( \{\n +var (\w+): Array<Entity> = \(\[\] : Array<Entity>\);\n +for \([^\n]+\) \{\n +\3\.push\(\w+\);\n +}\n +return \3;\n *};)",
        r"\1Array<Entity>\2",
        s,
    )


def callback_scopes(s):
    if "var rtPower = Math.pow;" in s and "function purpleTeleportLightBeam" in s:
        s = s.replace("}, (_setV:Dynamic) -> {", "}, function(_setV:Dynamic):Void {")
    if "var rtCallback:Void->Void" in s and "arg0Boss.setPosCase(var90.x" in s:
        s = re.sub(r"    var var(?:69|71|79|81|100|102|118|120|126|128|130): (?:Int|Room|LevelMap);\n", "", s)
        s = s.replace(
            "    var gameHero: en.Hero = arg0Boss._level.game.hero;",
            "    {\n    var gameHero: en.Hero = arg0Boss._level.game.hero;",
        ).replace(
            "    for (var32 in (cast arg0Boss._level.entitiesByClass.get(21201)",
            "    }\n    for (var32 in (cast arg0Boss._level.entitiesByClass.get(21201)",
        )
    if "arg0RepelArea = this.repelArea;" in s and "if (g.life <= 0 || g.destroyed)" in s:
        s = re.sub(r"    var var(?:37|39|287|555): Bool;\n", "", s)
        for v, k in [("37", "32"), ("287", "236"), ("555", "497")]:
            s = re.sub(
                r"(                        if \(arg0RepelArea\.relativeTo == null\) \{\n                            var"
                + k
                + " = )",
                "                        var var"
                + v
                + ":Bool;\n                        var var39:Bool;\n"
                + r"\1",
                s,
            )
    if "var onExecuteCC:" in s and "var onChargingCC:" in s and "var frontDist:" in s:
        s = (
            s.replace("var var34: Int = frontDist + 1;", "")
            .replace("2...var34)", "2...(frontDist + 1))")
            .replace("var var237: Int = backDist + 1;", "")
            .replace("2...var237)", "2...(backDist + 1))")
        )
        s = re.sub(
            r"            var var(?:170|238): .*?\n.*?            cx = .*?\.cx ([+-]) d \* shockDir;",
            r"            cx = this.cx \1 d * shockDir;",
            s,
            flags=re.S,
        )
        s = re.sub(
            r"            var var(?:175|246): .*?\n.*?            if \((var\d+)\.hasColl\(cx, var\d+\)\)",
            lambda m: (
                "            var "
                + ("var45" if m[1] == "var39" else "var289")
                + ":Bool;\n            if ("
                + m[1]
                + ".hasColl(cx, this.cy + 1))"
            ),
            s,
            flags=re.S,
        )
        s = re.sub(
            r"            var infDelayer\d*: Delayer;\n.*?            infDelayer\d*\.addS\(null, \(\) -> __anon_\d+\(.*?, delay\);",
            r"            var rtDelayer = inf.delayer;\n            var rtWave = shockWaveHit;\n            var rtWaveX = (cx + 0.5) * 24.0;\n            var rtWaveY:Float = (this._level.map.getGroundY(cx, this.cy) + 1) * 24;\n            rtDelayer.addS(null, rtWave.bind(rtWaveX,rtWaveY), delay);",
            s,
            flags=re.S,
        )
        s = s.replace(
            "        var91 = this.cx + this.xr - (var81.cx + var81.xr);",
            "        var var91 = this.cx + this.xr - (var81.cx + var81.xr);",
        )
    return s


def staged_attack_guards(s):
    if not ("var onExecuteCC:" in s and "var onChargingCC:" in s and "var frontDist:" in s):
        return s
    s = s.replace(
        "var var3: Bool = this.cd.fastCheck.exists(-1746927616);\n    if (!var3) {",
        "if (!this.cd.fastCheck.exists(-1746927616)) {",
    )
    s = s.replace(
        "        var3 = this.fledChase;\n        if (var3) {", "        if (this.fledChase) {"
    ).replace(
        "            var3 = this.tpAwayFromHeroBool;\n            if (var3) {",
        "            if (this.tpAwayFromHeroBool) {",
    )
    s = re.sub(
        r"    if \(this_ >= 0\.4\) \{\n        var cd2: tool.Cooldown = this.cd;\n        var cdBaseFps: Float = this.cd.baseFps;\n        if \(cd2.fastCheck.exists\(-1740636160\)\).*?    if \(var58\) \{",
        r"    if (this_ >= 0.4 && !this.cd._hasSetF(-1740636160, this.cd.baseFps, false)) {",
        s,
        flags=re.S,
    )
    if "var58 = !var17;" not in s:
        s = s.replace(
            "    var var17: Bool;\n    var var42: Float;\n    var get2: tool.Cooldown.CdInst;\n    var cdInst: tool.Cooldown.CdInst;\n    var var58: Bool;\n",
            "",
        )
    return s


class _UnknownCharge(ValueError):
    """The generated callback chain is not one of the supported shapes."""


def _charge_sub(s, pattern, replace, count=1):
    out, n = re.subn(pattern, replace, s, flags=re.MULTILINE)
    if n != count:
        raise _UnknownCharge(pattern)
    return out


def _charge_callbacks(s):
    """Recover expression-valued setters before lowering to Void callbacks.

    A separate function temporary checks the receiver too late. The result
    type matters here, including the implicit adapter to Void at each level.
    """
    s = _charge_sub(
        s,
        r"^( +)var (\w+): [\w.]+ = (this\.\w+);\n\1var (\w+): \(Void -> Array<Int>\) = \(\) -> \{\n"
        r"((?:[^\n]*\n)*?)\1var (\w+): [\w.]+ = this;\n\1var (\w+): Array<Int> = (\[[0-9, ]+\]);\n"
        r"\1\6\.(\w+) = \7;\n\1return \7;\n};\n\1var (\w+): \(Void -> Void\);\n\1\10 = \4;\n\1\2\.dynOnChargeStart = \10;",
        r"\1\3.dynOnChargeStart = function(): Array<Int> {\n\5\1return this.\9 = \8;\n};",
    )

    # Pair the generated stores from inside out. Each callback immediately
    # returns the value of the onEnd assignment, except the outer setter.
    def bind(m):
        pad, var, typ, body, adapter, receiver, field, result = m.groups()
        if (result is None) != (field == "dynOnChargeComplete") or (result and result != (adapter or var)):
            raise _UnknownCharge(field)
        return (
            pad
            + ("return " if result else "")
            + receiver
            + "."
            + field
            + " = function(): "
            + typ
            + " {\n"
            + body
            + "};"
        )

    pattern = (
        r"^( +)var (\w+): \(Void -> (Void|\(Void -> Void\))\) = function\(\): \3 \{\n"
        r"((?:(?! *var \w+: \(Void -> [^\n]*? = function\(\): )[^\n]*\n)*? *)};\n"
        r"(?: +var (\w+): \(Void -> Void\);\n +\5 = \2;\n)?"
        r" +(\w+)\.(onEnd|dynOnChargeComplete) = (?(5)\5|\2);(?:\n +return (\w+);)?"
    )
    for _ in range(3):
        s = _charge_sub(s, pattern, bind)
    s = _charge_sub(s, r"var (\w+): Array<Dynamic> = this\.tweens;", r"var \1: Array<Tween> = this.tweens;")
    return _charge_sub(
        s,
        r"^( +)var (\w+): Int = (\w+);\n\1var (\w+): TType = (TType\.\w+);\n"
        r"\1var (\w+): Float = (cast\(\w+, Float\) / [\d.]+);\n"
        r"(\1var \w+: Tween = \w+\.create_\([^\n]+, null, )\2( \* \d+, )\4, \6( \* [\d.]+\);)",
        r"\8\3\9\5, \7\10",
    )


def _charge_cells(s):
    # Do not let a shadowing setter parameter appear to be an escaping cell.
    s = _charge_sub(
        s,
        r"function\((\w+): Dynamic\): Void \{ (this\.\w+) = cast\(\1, Float\); \}",
        r"function(rtValue: Dynamic): Void { \2 = cast(rtValue, Float); }",
        3,
    )
    # Each cell alias must be used only for its one store. A later helper
    # can legitimately redeclare the same temporary in a different scope.
    for m in re.finditer(
        r"^( +)var (\w+): Array<(?:Int|Float)>(?:;\n\1\2)? = (?:destX|destY|peakY|landCY);\n\1\2\[0\] = ",
        s,
        re.MULTILINE,
    ):
        rest = re.split(r"^ +var " + m[2] + r": ", s[m.end() :], maxsplit=1, flags=re.MULTILINE)[0]
        if re.search(r"\b" + m[2] + r"\b", rest):
            raise _UnknownCharge("escaping alias")
    s = scalar_captures(s)
    if any("var " + k + ": Float = 0.0;" not in s for k in ("destX", "destY", "peakY")):
        raise _UnknownCharge("coordinates")
    s = _charge_sub(
        s, r"^( +)var (\w+): Array<Int>(?:;\n\1\2)? = landCY;\n\1\2\[0\] = ", r"\1landCY[0] = ", 2
    )
    s = _charge_sub(s, r"var landCY: Array<Int> = \[(\w+)\];", r"var landCY: Int = \1;")
    if re.search(r"\blandCY\b(?!\[0\]|: Int = )", s):
        raise _UnknownCharge("escaping cell")
    return s.replace("landCY[0]", "landCY")


def _charge_reads(body, expr):
    """Substitute only the compiler's local arithmetic and coordinate loads.
    Refuse to discard calls, stores, branches or unknown field accesses."""
    values = {}

    def expand(text):
        return re.sub(r"(?<![\w.])\w+\b", lambda m: values.get(m[0], m[0]), text)

    for line in body.splitlines():
        m = re.fullmatch(r" +(?:var )?(\w+)(?:: [\w.]+)?(?: = ([\w.()+* /-]+))?;", line)
        if not m or m[1] in values:
            raise _UnknownCharge("local")
        if not m[2]:
            continue
        rhs = m[2]
        if re.search(r"\w\s*\(|\+\+|--", rhs) or any(
            x not in {"cx", "cy", "xr", "yr", "hei", "dir", "_level", "fx", "radius"}
            for x in re.findall(r"\.([a-zA-Z_]\w*)", rhs)
        ):
            raise _UnknownCharge("unsupported access")
        rhs = expand(rhs)
        if len(rhs) > 256:
            raise _UnknownCharge("expression")
        values[m[1]] = "(" + rhs + ")" if " " in rhs else rhs
    return expand(expr)


def _charge_bumps(s):
    # Keep the horizontal comparison in source evaluation order. Haxe
    # reverses the operands of > when lowering it to JNotLt.
    def direction(target, reads, expr):
        comp = _charge_reads(reads, expr)
        pair = re.fullmatch(r"\(([^<>]+) < ([^<>]+) \? (-?\d+) : (-?\d+)\)", comp)
        if not pair or not pair[1].startswith("(" + target + ".cx") or not pair[2].startswith("(this.cx"):
            raise _UnknownCharge("comparison")
        return f"({target} == null ? this.dir : ({pair[2]} > {pair[1]} ? {pair[3]} : {pair[4]}))"

    branch = (
        r"(?P<p> +)if \((?P<enemy>\w+) == null\) \{\n(?P=p)    (?P<sign>\w+) = this.dir;\n(?P=p)} else \{\n"
        r"(?P<reads>(?: +[^ ;{}\n][^;{}\n]+;\n)+?)(?P=p)    (?P=sign) = (?P<expr>\([^\n]+?\));\n(?P=p)}\n"
    )

    def merge(m):
        sign = direction(m["enemy"], m["reads"], m["expr"])
        return m["p"] + m["use"].replace(m["sign"] + " * " + m["factor"], sign + " * " + m["bump"])

    s = _charge_sub(
        s,
        "^"
        + branch
        + r"(?P=p)(?:var )?(?P<factor>\w+)(?:: Float)? = (?P<bump>cast\(\w+\.props\.bump, Float\));\n"
        r"(?P=p)(?P<use>(?:(?P=enemy)\.bump\(|\w+ = )(?P=sign) \* (?P=factor)[^\n]*;)",
        merge,
        2,
    )

    def impact(m):
        sign = direction(m["enemy"], m["reads"], m["expr"])
        return m["p"] + m["enemy"] + ".bump(cast(" + m["skill"] + ".props.bump, Float) * " + sign + m["args"]

    s = _charge_sub(
        s,
        r"^(?P<i> +)var (?P<info>\w+): \{[^\n]+;\n(?P=i)(?P=info) = (?P<skill>\w+);\n"
        r"(?P=i)var (?P<props>\w+): \{[^\n]+;\n(?P=i)(?P=props) = (?P=info)\.props;\n"
        r"(?P=i)var (?P<strength>\w+): Float;\n(?P=i)(?P=strength) = cast\((?P=info)\.props.bump, Float\);\n"
        r"(?P=i)var \w+: Int;\n"
        + branch
        + r"(?P=p)(?P=enemy)\.bump\((?P=strength) \* (?P=sign)(?P<args>, [^\n]+;)",
        impact,
    )
    # Drop declarations made redundant by the two expression folds.
    return re.sub(
        r"^ +var (\w+): (?:Int|Float);\n",
        lambda m: "" if len(re.findall(r"\b" + m[1] + r"\b", s)) == 1 else m[0],
        s,
        flags=re.MULTILINE,
    )


def _scope_touch(s):
    """Move single-definition hit temporaries to the branch that writes them.

    In particular the local used for the absolute distance must remain
    live in both arms of the sign test. Hoisting it into the callback
    preamble lets Haxe coalesce the negation into its input.
    """

    def scope(m):
        head, body = m.groups()
        for decl in re.findall(r"^ +var (\w+): (Int|Float|Platform);\n", body, re.MULTILINE):
            name, typ = decl
            writes = list(re.finditer(r"^( +)" + name + r" = ", body, re.MULTILINE))
            if len(writes) != 1:
                continue
            pad = writes[0][1]
            before = re.sub(
                r"^ +var " + name + r": " + typ + r";\n", "", body[: writes[0].start()], flags=re.MULTILINE
            )
            tail = body[writes[0].end() :]
            token = r"\b" + name + r"\b"
            rest = re.split(r"^" + pad[:-4] + r"}", tail, maxsplit=1, flags=re.MULTILINE)
            if re.search(token, before) or len(rest) == 2 and re.search(token, rest[1]):
                continue
            body = before + pad + "var " + name + ": " + typ + " = " + tail
        return head + body

    return _charge_sub(
        s, r"^( +this\.\w+\.dynOnTouchEntity = \(\w+\) -> \{\n)((?: +[^ \n][^\n]*\n)+)(?=^};)", scope
    )


def _charge_loops(s):
    def dirt_loop(m):
        pad, alias, cond, body, expr = m.groups()
        line = _charge_reads(body, expr)
        if not line.startswith("this._level.fx.landDirt("):
            raise _UnknownCharge("receiver")
        return pad + "while (" + _charge_reads(alias or "", cond) + ") {\n" + pad + "    " + line

    s = _charge_sub(
        s,
        r"^( +)while \(true\) \{\n(\1    var \w+: Float = \w+\.radius;\n)?"
        r"\1    if \(!\(([\w.]+ >= \w+)\)\) \{\n\1        break;\n\1    }\n"
        r"((?:\1    var [^\n]+;\n)+)\1    (\w+\.landDirt\([^\n]+;)",
        dirt_loop,
        2,
    )
    s = _charge_sub(
        s,
        r"^( +)var (\w+): Int;\n\1\2 = landCY;\n\1for \((\w+) in this\.cy\.\.\.\2\)",
        r"\1for (\3 in this.cy...landCY)",
    )
    # Redundant width reads unrolled from the array bounds checks.
    s = re.sub(
        r"^( +)var (\w+): Int;\n\1\2 = (\w+)\.wid;\n(?=\1\w+ = \3\.collisions\[.*?\3\.wid\])",
        "",
        s,
        flags=re.MULTILINE,
    )
    return s


def _charge_sight(s):
    def distance(m):
        pad, reads, dest, left, right, height, other, offset = m.groups()
        vals = (left, height, right, other + " - " + offset)
        names = ("rtX", "rtY", "rtEX", "rtEY")
        coords = "".join(
            pad + "var " + n + " = " + _charge_reads(pad + reads.rstrip(), v) + ";\n"
            for n, v in zip(names, vals)
        )
        return (
            coords + pad + dest + " = Math.sqrt((rtX - rtEX) * (rtX - rtEX) + (rtY - rtEY) * (rtY - rtEY));"
        )

    s = _charge_sub(
        s,
        r"^( +)((?:var [^\n]+;\n\1)+)(\w+) = Math.sqrt\(\((\w+) - (\w+)\) \* \(\4 - \5\) \+ \((\w+) - \((\w+) - (\w+)\)\) \* \(\6 - \(\7 - \8\)\)\);",
        distance,
    )
    s = _charge_sub(
        s,
        r"^( +)var (\w+): \{[^\n]+;\n\1\2 = (\w+);\n\1var \w+: Float = \2\.radius;\n(\1var \w+: Bool;\n\1if \()\2\.radius",
        r"\4\3.radius",
    )
    s = _charge_sub(
        s,
        r"^( +)var \w+: Dynamic = (\w+\.power);\n(?=\1var \w+: [\w.]+ = [\w.]+\.createFromMob\(\w+, \2, null\);)",
        "",
    )
    # The optional inputs are locals in the enclosing closure. Literal
    # tests would let the compiler erase the entire collision path.
    s = _charge_sub(
        s,
        r"^( +)(var \w+: Entity = this;\n\1var \w+: Bool;\n\1)if \(!Std\.is\(([^)]+)\) && !Std\.is\(([^)]+)\)\) \{\n"
        r"\1    (\w+) = false;\n\1} else \{\n((?:\1    [^\n]+\n)+)\1}",
        r"\1var rtOneWay:Bool = false;\n\1var rtSpot:Null<Int> = null;\n\1\2if (Std.is(\3) || Std.is(\4)) {\n\6\1} else { \5 = false; }",
    )
    s = _charge_sub(s, r"if \(null != null\)", "if (rtSpot != null)")
    s = _charge_sub(s, r"if \(false\)", "if (rtOneWay)", 8)
    s = _charge_sub(s, r"cast\(null, Int\)", "cast(rtSpot, Int)", 4)
    s = _charge_sub(
        s, r"false \? this\.isPositionEmptyWithoutOneWay", "rtOneWay ? this.isPositionEmptyWithoutOneWay"
    )

    # Inline the two adjacent-cell checks. Explicit false would box the
    # optional Boolean and create another reference-taking instruction.
    def nearby(m):
        pad, left, _flag, call1, _result, right, call2, dest = m.groups()
        calls = [
            _charge_reads(body, call).replace(", false, null)", ", (null : Null<Int>))")
            for body, call in ((left, call1), (right, call2))
        ]
        if any(not c.startswith("this.sightCheckCase(") for c in calls):
            raise _UnknownCharge("neighbor")
        return pad + dest + " = " + " || ".join(calls) + ";"

    temps = r"(?: +(?:var \w+: [\w.]+|\w+ = [\w. +-]+);\n)+"
    call = r"(\w+\.sightCheckCase\(\w+, \w+\.cy, false, null\))"
    s = _charge_sub(
        s,
        r"^(?=( +)var )(" + temps + r")\1(\w+) = " + call + r";\n\1var (\w+): Bool;\n\1if \(!\3\) \{\n"
        r"(" + temps + r")\1    \5 = " + call + r";\n\1} else \{\n\1    \5 = true;\n\1}\n\1(\w+) = \5;",
        nearby,
    )

    def grid(m):
        body, pad, name, expr = m.groups()
        if not body.rstrip().endswith("var " + name + ": Int;"):
            raise _UnknownCharge("grid")
        return pad + "var " + name + " = " + _charge_reads(body, expr) + ";"

    s = _charge_sub(
        s,
        r"^((?: +(?:var \w+: [\w.]+|\w+ = (?!Std\.int)[\w. +*/()-]+);\n)+)( +)(\w+) = (Std\.int\([^\n]+\));",
        grid,
        4,
    )
    return _collapse_sight(s)


def _charge_collision(s):
    # A separate Boolean local changes register reuse at the later Ref.
    # Keep the out-of-bounds result in the expression at each use.
    s = _charge_sub(
        s,
        r"^( +)var (\w+): Bool;\n\1if \((\w+) >= 0 && \3 < (\w+)\.wid\) \{\n"
        r"\1    var (\w+): Int;\n\1    \5 = landCY;\n\1    if \(\5 >= 0\) \{\n"
        r"\1        \2 = landCY >= \4\.hei \|\| (\4\.collisions\[\3 \+ landCY \* \4\.wid\] & 1 != 0);\n"
        r"\1    } else \{\n\1        \2 = true;\n\1    }\n\1} else \{\n\1    \2 = true;\n\1}\n\1if \(\2\) \{",
        r"\1if ((\3 >= 0 && \3 < \4.wid && landCY >= 0 && landCY < \4.hei ? \6 : true)) {",
    )
    return _charge_sub(
        s,
        r"^( +)if \((\w+ >= 0 && \w+ < \w+\.wid && \w+ >= 0 && \w+ < \w+\.hei)\) \{\n"
        r"\1    (\w+) = (\w+\.collisions\[[^\n]+\] & 1 != 0);\n\1} else \{\n\1    \3 = true;\n\1}\n\1if \(!\3\) \{",
        r"\1if (!(\2 ? \4 : true)) {",
    )


def _indent_charge(s):
    """The helper bodies have the indentation of separate module methods."""
    lines = []
    level = 0
    for line in s.splitlines():
        t = line.strip()
        if t.startswith("}"):
            level -= 1
        if level < 0:
            raise _UnknownCharge("braces")
        lines.append("    " * level + t)
        if t.endswith("{"):
            level += 1
    if level:
        raise _UnknownCharge("braces")
    return "\n".join(lines)


def nested_charge(s, module):
    """Recover the nested charge, flight and landing callbacks as a unit.

    This pass expects the generated single-cell coordinate captures and
    two levels of onEnd. Leave helpers untouched if any step is ambiguous.
    """
    if (
        "var peakY: Array<Float> = [0.0];" not in s
        or ".dynOnTouchEntity =" not in s
        or "var tweens: Array<Tween>;" not in module
        or not re.search(r"__ClosureCtx_\d+\.Ctx\(this, destX, destY, peakY, \w+, \w+\)", s)
    ):
        return s
    t = inline_callbacks(s, module, nested=True)
    if "__ClosureCtx_" in t or "__anon_" in t or re.search(r"\brt(?:X|Y|EX|EY|Value|Spot|OneWay|Index)\b", t):
        return s
    try:
        t = _charge_callbacks(_charge_cells(t))
        t = _scope_touch(_charge_bumps(t))
        t = _charge_collision(_charge_loops(t))
        return _indent_charge(_charge_sight(t))
    except (ValueError, IndexError, StopIteration):
        return s


def skill_cells(s, p, module):
    s = init_recovery(batch_forms(recover_skills(_skill_cells(s, p, module), module), p, module), p, module)
    return nested_charge(remaining_forms(residual_initializers(s, module), module), module)


def _skill_cells(s, p, module):
    s = ordered_arguments(angle_calls(sprite_argument(viewport_checks(s)), p, module))
    s = nested_skills(s, p, module)
    # Keep heap cells in allocation order. Alias them in capture order after the receiver.
    cells = re.search(
        r"^    var (\w+): Array<Int> = \(\[\] : Array<Int>\);\n    var (\w+): Array<Int> = \(\[\] : Array<Int>\);\n    ([\w.]+)\.SEQ << 24;\n    \3.UID\+\+;\n    \2\[0\] = -1;\n    \1\[0\] = -1;",
        s,
        re.M,
    )
    if not cells or "rtCellX" in s or "rtCellY" in s or "rtID" in s:
        return s
    y, x, owner = cells.groups()
    tail = s[cells.end() :]
    rew = pair_callbacks(bind_adapters(tail, p, module), module)
    if re.search(r"__ClosureCtx_\d+.Ctx\([^\n]*, " + x + ", " + y + r"\)", rew):
        return s
    rew = re.sub(
        r"^    (\w+) = super.getOldSkillInfos\(", r"    var \1 = super.getOldSkillInfos(", rew, flags=re.M
    )
    hook = re.search(r"^    [\w.]+.dynOnChargeStart = ", rew, re.M)
    if hook:
        before, after = rew[: hook.start()], rew[hook.start() :]
        after = re.sub(r"\b" + x + r"\b(?=\[0\]|;)", "rtCellX", after)
        after = re.sub(r"\b" + y + r"\b(?=\[0\]|;)", "rtCellY", after)
        rew = before + f"    var rtCellX = {x};\n    var rtCellY = {y};\n" + after
    rew = re.sub(
        r"^( +)var (\w+): Array<Bool> = (\w+);\n\1\2\[0\] = (false|true);", r"\1\3[0] = \4;", rew, flags=re.M
    )
    for name in re.findall(r"var (\w+): Array<Bool> = \[false\];", rew):
        if not re.search(r"\b" + name + r"\s*\[0\] = ", rew):
            continue
        rew = rew.replace(
            "var " + name + ": Array<Bool> = [false];", "var " + name + ":Bool = false;"
        ).replace(name + "[0]", name)
    s = (
        s[: cells.start()]
        + f"""    var {y}: Array<Int> = ([] : Array<Int>);
    var {x}: Array<Int> = ([] : Array<Int>);
    var rtID:Int = ({owner}.SEQ << 24) | ++{owner}.UID;
    {x}[0] = -1;
    {y}[0] = -1;"""
        + rew
    )
    s = re.sub(
        r"^( +)if \(([^\n]*\.getGroundYr\([^\n]* && this.dy == 0.0)\) \{\n\1    (\w+) = true;\n\1} else \{\n(.*?)^\1}",
        r"\1if (!(\2)) {\n\4\1} else {\n\1    \3 = true;\n\1}",
        s,
        flags=re.M | re.S,
    )
    s = re.sub(
        r"^( +)var (\w+): Float = this.cx \+ this.xr;\n\1(\w+) = \((\(\w+.cx \+ \w+.xr\) \* 24.0) < \2 \* 24.0",
        r"\1\3 = ((this.cx + this.xr) * 24.0 > \4",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)if \((\w+) == null\) \{\n\1    (\w+) = this.dir;\n\1} else \{\n\1    \3 = (\(.*\));\n\1}\n\1var (\w+): Float = (cast\(.*\));\n\1(\w+).hJump\(-\3 \* \5,",
        r"\1\7.hJump(-(\2 == null ? this.dir : \4) * \6,",
        s,
        flags=re.M,
    )
    return s


def callbacks(s, p):
    if "Serializer.SEQ << " in s:
        for name in re.findall(r"var (\w+): Array<Bool> = \[false\];", s):
            s = s.replace("Array<Dynamic> = " + name + ";", "Array<Bool> = " + name + ";")
    return s


def graphics_options(s):
    if "function initGfx()" not in s or any(v in s for v in ("chooseFrame", "overrideLib", "firstFrame")):
        return s
    changes = [
        (
            "if (!spr2.destroyed",
            "var chooseFrame:Int->Int = null;\n        if (!spr2.destroyed",
        ),
        (
            "var groupName2: String",
            "var overrideLib:SpriteLib = null;\n            var groupName2: String",
        ),
        (
            "null == null ? Std.random : null",
            "chooseFrame == null ? Std.random : chooseFrame",
        ),
        (
            "if (groupName2 == null || 0 < 0",
            "var firstFrame:Int = 0;\n            if (groupName2 == null || firstFrame < 0",
        ),
        (".frames.length <= 0)", ".frames.length <= firstFrame)"),
        ("spr2.set(null,", "spr2.set(overrideLib,"),
    ]
    for old, new in changes:
        if s.count(old) != 1:
            return s
    for old, new in changes:
        s = s.replace(old, new)
    return s


def inline_defaults(s):
    """Materialize optional arguments before Haxe can fold the guards."""

    def emitter(m):
        pad, ctor, name = m.groups()
        out = []
        for field in ("x", "y", "tickS"):
            slot = "rt_" + name + "_" + field
            out.append(f"{pad}var {slot}:Null<Float> = null;")
        out.append(pad + ctor)
        for field in ("x", "y", "tickS"):
            slot = "rt_" + name + "_" + field
            out.append(
                f"{pad}if ({slot} != null) {{\n{pad}    {name}.{field} = cast({slot}, Float);\n{pad}}}"
            )
        return "\n".join(out)

    template = r"^( +)(var (\w+): Emitter = new Emitter\([^\n]*\);)"
    for field in ("x", "y", "tickS"):
        template += r"\n\1if \(null != null\) \{\n\1    \3\." + field + r" = cast\(null, Float\);\n\1}"
    s = re.sub(template, emitter, s, flags=re.M)
    if "null.addChild(" in s and "null == null ? Std.random : null" in s and s.count("new HSprite(") == 1:
        s = re.sub(
            r"^( +)var groups\d*: haxe.ds.StringMap<LibGroup>;\n\1groups\d* = (\w+.groups);\n\1var (\w+): LibGroup;\n\1\3 = (\2.get\(.*\));\n\1var \w+: Array<Dynamic>;\n\1\w+ = \3.frames;\n\1var (\w+): Int;\n\1\5 = \3.frames.length;\n\1\5 = (\w+)\(\3.frames.length\);",
            r"\1var \5: Int = (\4 : LibGroup).frames.length;\n\1\5 = \6(\5);",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^( +)(if \((?:\w+ == null \|\| )?)0 < 0( \|\| !.*\.frames.length <= )0\) \{",
            r"\1var rtChooser:Int->Int = null;\n\1var rtParent:Null<h2d.Object<Dynamic>> = null;\n\1var rtFirst = 0;\n\1\2rtFirst < 0\3rtFirst) {",
            s,
            flags=re.M,
        )
        if "var rtChooser" in s:
            s = s.replace("null == null ? Std.random : null", "rtChooser == null ? Std.random : rtChooser")
            s = re.sub(
                r"^( +)(if \((\w+) == null\) \{\n\1    \3 = 0;\n\1})",
                r"\1var rtSmooth:Null<Bool> = null;\n\1\2",
                s,
                flags=re.M,
            )
            s = s.replace("if (null != null) {\n", "if (rtParent != null) {\n", 1).replace(
                "null.addChild(", "rtParent.addChild("
            )
            s = re.sub(
                r"if \(null != null\) \{\n( +\w+.smooth) = null;",
                r"if (rtSmooth != null) {\n\1 = rtSmooth;",
                s,
            )
    if "var __dcNp:" in s and "var __dcNs:" in s and "null.pages" in s:
        m = re.search(
            r'    var spr2: HSprite = this.spr;\n    if \(null != null\).*?^    if \(spr2.groupName != ("[^"\n]+")\) .*?^        spr2.setEmptyTexture\(\);\n    }\n    (var \w+: HSprite = new HSprite\([\w.]+, "[^"]+")\);',
            s,
            re.M | re.S,
        )
        defs = re.search(r"^    var __dcNp: .*\n    var __dcNs: .*\n", s, re.M)
        if m and defs and m[0].count("spr2.setFrame(0)") == 1:
            s = (
                s[: m.start()]
                + f"    {{\n    var spr2: HSprite = this.spr;\n    var rtLib:SpriteLib = null;\n    var rtFrame = 0;\n    spr2.set(rtLib, {m[1]}, rtFrame);\n    }}\n"
                + defs[0].splitlines(True)[1]
                + defs[0].splitlines(True)[0]
                + m[2]
                + ", 0);"
                + s[m.end() :]
            )
            s = s.replace(defs[0], "", 1)
    return s


def local_forms(s):
    s = re.sub(
        r"^( +)var (\w+): Int;\n\1\2 = \(@:privateAccess (\w+)\.pos\);\n\1@:privateAccess \3.pos = \2 \+ 1;",
        r"\1var \2: Int = (@:privateAccess \3.pos++);",
        s,
        flags=re.M,
    )
    # Drop initialization only when a loop immediately overwrites the binding.
    s = re.sub(
        r"^( +)(var (\w+): [^\n]+?) = null;\n(\1for \(\3_it in [^\n]+\) \{\n\1    \3 = \3_it;)",
        r"\1\2;\n\4",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)var (\w+): Int = \(@:privateAccess (\w+)\.pos\);\n\1@:privateAccess \3.pos = \2 \+ 1;",
        r"\1var \2: Int = (@:privateAccess \3.pos++);",
        s,
        flags=re.M,
    )
    for m in list(re.finditer(r"var (\w+): Array<(Int|Float)> = \[(0(?:\.0)?)\];", s)):
        name, typ, val = m.groups()
        t = re.sub(
            r"^( +)var (\w+): Array<" + typ + "> = " + name + r";\n\1\2\[0\] = ",
            r"\1" + name + "[0] = ",
            s,
            flags=re.M,
        )
        if t == s or re.search(r"\b" + name + r"\b(?!\[0\])", t.replace(m[0], "")):
            continue
        s = t.replace(m[0], f"var {name}: {typ} = {val};").replace(name + "[0]", name)
    return s


def decision_loops(s):
    for helper in re.findall(r"^    var (\w+): tool.DecisionHelper = new tool.DecisionHelper\(", s, re.M):
        field = rf"{helper}\.all\[\w+\]\.item"
        types = set(re.findall(r"\(" + field + r" : ([\w.]+)\)", s))
        if len(types) != 1 or s.count(helper + ".elementsCount;") < 2:
            continue
        typ = types.pop()
        s = re.sub(
            r"^( +)var (\w+): Int = " + helper + r"\.elementsCount;\n\1for \((\w+) in 0\.\.\.\2\)",
            r"\1for (\3 in 0..." + helper + ".elementsCount)",
            s,
            flags=re.M,
        )
        s = re.sub(r"^( +)(" + field + r");", r"\1var rtIgnored:" + typ + r" = \2;", s, flags=re.M)
        s = re.sub(
            r"(" + field[:-6] + r")\.item\b(?!\s*=(?!=))",
            r"(cast \1 : tool.DecisionHelper.RecoveredElement<" + typ + ">).item",
            s,
        )
    if ".RecoveredElement<" in s:
        s = re.sub(r"(\(\w+.cx \+ \w+.xr\) \* 24\.0) < (\(this.cx \+ this.xr\) \* 24\.0)", r"\2 > \1", s)
        for name in re.findall(r"^    var (\w+): tool.DecisionHelper.DecisionElement;", s, re.M):
            if len(re.findall(r"^ +" + name + " = ", s, re.M)) == 1:
                s = s.replace("    var " + name + ": tool.DecisionHelper.DecisionElement;\n", "").replace(
                    " " + name + " = ", " var " + name + " = "
                )
    return s


def direction_local(s):
    direction = r"^( +)if \((\w+) == null\) \{\n\1    (\w+) = this.dir;\n\1} else \{\n\1    \3 = (\(.*\? -1 : 1\));\n\1}"
    for m in list(re.finditer(direction, s, re.M)):
        decl = "    var " + m[3] + ": Int;\n"
        if decl in s:
            s = s.replace(decl, "", 1).replace(
                m[0], f"{m[1]}var {m[3]}: Int = ({m[2]} == null ? this.dir : {m[4]});"
            )
    return s


def ordered_arguments(s):
    if "var rtChooser" in s:
        s = re.sub(
            r"^( +)var (\w+): Int = (\(.*\.groups.get\(.*\) : LibGroup\).frames.length);\n\1\2 = (\w+)\(\2\);",
            r"\1var \2: Int = \4(\3);",
            s,
            flags=re.M,
        )
    if "var rtCounter" in s:
        s = direction_local(s)
        angle = r"^( +)if \((\w+) == null\) \{\n\1    (\w+) = 0.0;\n\1} else \{\n\1    \3 = (Math.atan2\(.*\));\n\1}"
        for m in list(re.finditer(angle, s, re.M)):
            decl = "    var " + m[3] + ": Float;\n"
            if s.count(decl) == 1:
                s = s.replace(decl, "").replace(
                    m[0], f"{m[1]}var {m[3]}: Float = ({m[2]} == null ? 0.0 : {m[4]});"
                )
    return s


def pair_callbacks(s, module):
    """Rename formals before substituting captures to avoid shadowing a captured variable."""

    def inline(m):
        pad, dest, a, t, b, u, fn, ctx, args = m.groups()
        match = re.search(
            r"^    public static function "
            + fn
            + r"\((\w+): "
            + ctx
            + r", (\w+): "
            + re.escape(t)
            + r", (\w+): "
            + re.escape(u)
            + r"\): Void \{\n(.*?)^    }",
            module,
            re.M | re.S,
        )
        if not match:
            return m[0]
        env, first, second, body = match.groups()
        values = args.split(", ")
        if a in values or b in values or re.search(r"\b(?:" + a + "|" + b + r")\b", body) or '"' in body:
            return m[0]
        body = re.sub(
            r"(?<!\.)\b(" + first + "|" + second + r")\b", lambda x: a if x[1] == first else b, body
        )

        def slot(x):
            fields = x[1].split(", ")
            if len(fields) != len(values) or fields.count("__param") != 1:
                return x[0]
            return values[fields.index("__param")]

        body = re.sub(
            r"\(switch \(" + env + r"\) \{ case " + ctx + r"\.Ctx\(([_a-z, ]+)\): __param; \}\)", slot, body
        )
        if ctx in body or re.search(r"\b" + env + r"\b", body):
            return m[0]
        return f"{pad}{dest} = function({a}: {t}, {b}: {u}): Void {{\n" + body.rstrip() + "\n" + pad + "};"

    return re.sub(
        r"^( +)([\w.]+) = \((\w+): ([\w.]+), (\w+): ([\w.]+)\) -> (__anon_\d+)\((__ClosureCtx_\d+).Ctx\(([\w, ]+)\), \3, \5\);",
        inline,
        s,
        flags=re.M,
    )


def viewport_checks(s):
    if "var rt_e_x" not in s or ".activeCond = () ->" not in s:
        return s

    def cond(m):
        pad, first, left, width, x, second, top, height, y = m.groups()
        return (
            f"{pad}if ({first} || {left} > {x} + {width}) {{\n{pad}    return false;\n{pad}}}\n"
            f"{pad}if ({second} || {top} > {y} + {height}) {{\n{pad}    return false;\n{pad}}}\n{pad}return true;"
        )

    s = re.sub(
        r"^( +)if \(!\(([^\n]+ < \w+)\)\) \{\n +var \w+: Float = ([^\n]+);\n +var \w+: Float = (\w+.wid);\n +if \((\w+) \+ \w+ >= \w+\) \{\n +if \(!\(([^\n]+ < \w+)\)\) \{\n +\w+ = ([^\n]+);\n +\w+ = (\w+.hei);\n +if \((\w+) \+ \w+ >= \w+\) \{\n +return true;\n +}\n +}\n +return false;\n +}\n +}\n +return false;",
        cond,
        s,
        flags=re.M,
    )
    # Eliminate duplicate projections from the two range calculations.
    s = re.sub(
        r"^( +)var (\w+): \w+ = this;\n\1var \w+: pr.Level = \2.level;\n\1((?:var \w+: Viewport = )?)\2.level\.",
        r"\1\3this.level.",
        s,
        flags=re.M,
    )
    s = re.sub(r"^( +)var \w+: Int = (\w+.wid);\n(?=\1var \w+: Float = \w+.realX - \2)", "", s, flags=re.M)
    s = re.sub(
        r"^( +)var (\w+): Int = (\w+).wid;\n\1var (\w+): Float = \3.wid;\n\1var (\w+): Float = Math.random\(\) \* \((\w+) \+ \4( \* [\d.]+ \+ [\d.]+) - (\w+)\);",
        r"\1var rtMaxX: Float = \6 + \3.wid\7;\n\1var \5: Float = Math.random() * (rtMaxX - \8);",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)var (\w+): Emitter = (\w+);\n\1var \w+: Float = \2\.(hei|y);\n\1(var \w+: Float = [^;]*)\2\.\4;",
        r"\1\5\3.\4;",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)var (\w+): Float = (\w+.y|\w+) \+ (\w+.hei);\n\1(var \w+: Float = (?:\w+ \+ )?Math.random\(\) \* \()\2 - 1.0 - ",
        r"\1var \2: Float = \3 + \4 - 1.0;\n\1\5\2 - ",
        s,
        flags=re.M,
    )
    return s


def predicate_callbacks(s, module):
    """Inline the single-argument Boolean adapter when its two capture slots are explicit."""

    def inline(m):
        dest, arg, typ, fn, ctx, limit = m.groups()
        impl = re.search(
            r"^    public static function "
            + fn
            + r"\((\w+): "
            + ctx
            + r", (\w+): "
            + re.escape(typ)
            + r"\): Bool \{\n(.*?)^    }",
            module,
            re.M | re.S,
        )
        if not impl:
            return m[0]
        env, param, body = impl.groups()
        if '"' in body or arg in body or arg == limit or "get_pf() != null" not in body:
            return m[0]
        body = re.sub(r"(?<!\.)\b" + param + r"\b", arg, body)
        for slot, value in [("__param, _", "this"), ("_, __param", limit)]:
            body = body.replace(f"(switch ({env}) {{ case {ctx}.Ctx({slot}): __param; }})", value)
        if ctx in body or re.search(r"\b" + env + r"\b", body):
            return m[0]
        body, n = re.subn(
            r"^        } else \{\n            return false;\n        }\n        return ([^\n]+);\n\Z",
            r"            return \1;\n        }\n        return false;\n",
            body,
            flags=re.M,
        )
        if not n:
            return m[0]
        scale = "0.020833333333333332"
        if body.count(scale) == 2:
            body = body.replace(scale, "rtUnit")
            body = re.sub(
                r"^( +)(var \w+: Float;\n\1\w+ = this.cx )",
                r"\1var rtUnit:Float = " + scale + r";\n\1\2",
                body,
                flags=re.M,
            )
            if "var rtUnit" not in body:
                return m[0]
        return f"    {dest} = function({arg}: {typ}): Bool {{\n" + body + "    };"

    return re.sub(
        r"^    (\w+\.canUseOn) = \((\w+): ([\w.]+)\) -> (__anon_\d+)\((__ClosureCtx_\d+)\.Ctx\(this, (\w+)\), \2\);",
        inline,
        s,
        flags=re.M,
    )


def nested_skills(s, p, module):
    if ".dynOnTouchEntity" in s and "rtOwner" in s:
        s = re.sub(
            r"^    var (\w+): Entity = this;\n(    var rtFlag\d+:Bool = false;\n    var rtLimit\d+:Null<Int> = null;\n)    var rtOwner\d+:Entity = this;",
            r"\2    var \1:Entity = this;",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"(this\.sightCheckCase\(\w+.cx [+-] 1, \w+.cy), false, null\)", r"\1, (null : Null<Int>))", s
        )
        s = re.sub(r"^( +)wid\d+ = (\w+.wid);\n(?=\1(?:var )?\w+(?:: Int)? = .*\* \2;)", "", s, flags=re.M)
        s = re.sub(
            r"^( +)(\w+) = this.cx \+ this.xr;\n\1(\w+) = \((\(\w+.cx \+ \w+.xr\) \* 24.0) < \2 \* 24.0",
            r"\1\3 = ((this.cx + this.xr) * 24.0 > \4",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^( +)(\w+) = (\w+ - \w+);\n(?=\1\w+ = \(\2 < 0\.0 \? -\2 : \2\);)",
            r"\1var \2: Float = \3;\n",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"^( +)(?:var )?(\w+)(?:: Float)? = (cast\(\w+.props.duration, Float\));\n\1(\w+).setAffectS\(8, \2, true\);",
            r"\1\4.setAffectS(8, \3, true);",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"if \((\w+) == null \|\| !\((\w+) < \1.frames\) \|\| !false\)",
            r"if (!(\1 != null && \2 < \1.frames && false))",
            s,
        )
        s = predicate_callbacks(relocate(s), module)
    if "Serializer.SEQ << 24" in s and s.count("Array<Bool> = [false];") > 1:
        s = bind_adapters(s, p, module)
        s = re.sub(
            r"if \((\w+) == null \|\| !\((\w+) < \1.frames\) \|\| !false\)",
            r"if (!(\1 != null && \2 < \1.frames && false))",
            s,
        )
        s = re.sub(
            r"^( +)(var (\w+): Platform = this.get_pf\(\);\n\1var \w+: Int = \3.left .*?;\n)\1for \((\w+) in this.get_pf\(\).left\.\.\.",
            r"\1var rtLeft = this.get_pf().left;\n\1\2\1for (\4 in rtLeft...",
            s,
            flags=re.M,
        )
        s = scalar_captures(s)
    return s


def input_bindings(s):
    # One action index is shared by the three pad and three keyboard checks.
    fields = re.findall(r"\.get_bindings\(\)\.(?:pad[ABC]|primary|secondary|third)\[(\d+)\]", s)
    receiver = ": tool.Controller.ControllerAccess = this.controller;"
    if len(fields) != 6 or len(set(fields)) != 1 or s.count(receiver) != 1:
        return s
    s = re.sub(
        r"^( +)(var \w+: tool.Controller.ControllerAccess = this.controller;)",
        r"\1\2\n\1var rtAction:Int = " + fields[0] + ";",
        s,
        flags=re.M,
    )
    s = re.sub(r"(\.get_bindings\(\)\.(?:pad[ABC]|primary|secondary|third))\[\d+\]", r"\1[rtAction]", s)
    return re.sub(
        r"^( +)if \((\w+.mode & tool.Controller.ENABLE_KEY) != 0 && (\w+) >= 0\) \{\n\1    (\w+) = hxd.Key.isPressed\(\3\);\n\1} else \{\n\1    \4 = false;",
        r"\1if (\2 == 0 || \3 < 0) {\n\1    \4 = false;\n\1} else {\n\1    \4 = hxd.Key.isPressed(\3);",
        s,
        flags=re.M,
    )


def scoped_iterators(s):
    s = re.sub(
        r"^( +)var (\w+): Room;\n\1for \(\2_it in (.*\.rooms)\) \{\n\1    \2 = \2_it;\n(?=\1    if \(\2.rType)",
        r"\1for (\2 in \3) {\n",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)var (\w+): \{ var affix: String; };\n\1for \(\2_it in (\(cast .*\.legendAffixes : Array<\{ var affix: String; }>\))\) \{\n\1    \2 = \2_it;",
        r"\1var rtAffixes = \3;\n\1for (\2 in rtAffixes) {",
        s,
        flags=re.M,
    )
    return s


def followup(s, p):
    if "switch (" in s and "tool.InventItemKind" in s and "case __D_Passive:" in s:
        s = re.sub(r"^(    var \w+: h2d\.Tile) = cast null;", r"\1;", s, flags=re.M)
    s = scoped_iterators(input_bindings(local_forms(more_defaults(decision_loops(s)))))
    s = inline_defaults(graphics_options(decision(callbacks(s, p), p)))
    # Bind the receiver before evaluating the trigonometric expression.
    if "rtClock" in s and "rtSprite" not in s:
        s = re.sub(
            r"^( +)(this\.\w+)(\.a = [\d.]+ \+ .*Math\.cos\(.*;)$",
            r"\1var rtSprite = \2;\n\1rtSprite\3",
            s,
            flags=re.M,
        )
    # Collapse identical fallback blocks before reconstructing the direction ternaries.
    if "super.reduceThreat(" in s and s.count(".goto(") >= 4:
        x = s.splitlines()
        for i, line in enumerate(x):
            m = re.fullmatch(r"( +)if \((this\.\w+\.cx < this\.cx - \d+)\) \{", line)
            if not m or i + 2 >= len(x):
                continue
            pad, cond = m.groups()
            inner = re.fullmatch(r" +if \((super.get_pf\(\).left - \d+) < (\w+)\) \{", x[i + 2])
            if not inner or x[i + 1].strip() != inner[2] + " = " + cond.split()[0] + ";":
                continue
            j, k = block(x, i)
            a, b = block(x, i + 2)
            if b != j - 1 or [v.strip() for v in x[a + 1 : b]] != [v.strip() for v in x[j + 1 : k]]:
                continue
            x[i:j] = [f"{pad}if ({cond} && {cond.split()[0]} > {inner[1]}) {{"] + [
                v[4:] for v in x[i + 3 : a]
            ]
            break
        s = "\n".join(x)
        s = re.sub(
            r"^( +)(\w+ = this.cx \+ this.xr - .*;\n)(\1var roundtripScale:Float = .*;\n)",
            r"\3\1\2",
            s,
            flags=re.M,
        )
        s = re.sub(
            r"(\(\w+\.cx \+ \w+\.xr\) \* 24\.0) < (\(this\.cx \+ this\.xr\) \* 24\.0)",
            lambda m: m[2] + " > " + m[1] if m[2] + " > " + m[1] in p else m[0],
            s,
        )
        s = re.sub(r"this.cx \+ (\d+) < (this\.\w+\.cx)", r"\2 > this.cx + \1", s)
        s = re.sub(
            r"^( +)if \((\w+) == null\) \{\n\1    (\w+) = this.dir;\n\1} else \{\n\1    \3 = (.+);\n\1}\n\1if \(\3 == -1\) \{\n\1    (\w+) = (\w+.left);\n\1} else \{\n\1    \5 = (.+);\n\1}\n(?:\1(\w+) = super.get_pf\(\);\n)?\1(\w+).goto\(\5, (.+)\);",
            lambda m: (
                f"{m[1]}{m[9]}.goto((({m[2]} == null ? this.dir : {m[4]}) == -1 ? {m[6]} : {m[7]}), "
                + (m[10].replace(m[8] + ".", "super.get_pf().") if m[8] else m[10])
                + ");"
            ),
            s,
            flags=re.M,
        )
        s = direction_local(s)
        s = relocate(s)
    return s


def candidate(root, source, p, metadata):
    aliases, ctors = metadata
    s = inline_wrapper(locals_and_literals(guards(coalesce(source, p), p), p), root)
    s = traversal(repeated_scale(s, p), p, aliases)
    return level_rows(root, local_sprite_set(root, followup(refine(s, p, aliases), p)))


def _patch(path, rel, after):
    # Match the bytes in the working tree, including CRLF and an unterminated last line.
    before = path.read_bytes().decode("utf-8")
    if "\r\n" in before:
        after = after.replace("\n", "\r\n")
    for line in difflib.unified_diff(before.splitlines(True), after.splitlines(True), "a/" + rel, "b/" + rel):
        yield line
        if not line.endswith("\n"):
            yield "\n\\ No newline at end of file\n"


def generate(root, names, items, *, direct_paths=None):
    """Resolve all method ranges against the same unmodified source tree."""
    paths = locations.index(root, names)
    types = direct.index(root, *direct_paths) if direct_paths is not None else None
    missing = set(names) - paths.keys()
    if missing:
        raise ValueError("Missing Haxe methods: " + ", ".join(sorted(missing)))
    modules = {}
    edits = {}
    changes = {}

    def provider_edit(path, updated):
        if path in changes and changes[path] != updated:
            raise ValueError("Conflicting edits to " + str(path))
        changes[path] = updated

    for n, p, metadata in items:
        if n not in paths:
            raise ValueError("Unexpected or duplicate method " + n)
        rel, a, b = paths.pop(n)
        file = root / rel
        if file not in modules:
            if not file.resolve().is_relative_to(root.resolve()):
                raise ValueError(file)
            modules[file] = file.read_text(encoding="utf-8")
        module = modules[file]
        source = textwrap.dedent(module[a:b])
        if types is not None:
            try:
                s = direct.body(source, p, types)
            except ValueError as exc:
                raise ValueError(f"{n}: {exc}") from exc
            if s != source:
                edits.setdefault(file, []).append((a, b, textwrap.indent(s, "    ")))
            continue
        if re.search(r"\broundtrip(?:Receiver|Scale|Index)\b", source):
            raise ValueError("Reserved name collision in " + n)
        s = candidate(root, source, p, metadata)
        if "__ClosureCtx_" in s:
            s = staged_comparisons(locals_and_literals(captured_callbacks(s, p, module), p), p)
        s = skill_cells(s, p, module)
        for path, updated in related_sources(root, s):
            provider_edit(path, updated)
        provider = decision_provider(root, s)
        if provider:
            provider_edit(*provider)
        for ctor in metadata[1]:
            result = infer_provider(root, ctor)
            if result:
                provider_edit(*result)
        if s != source:
            edits.setdefault(file, []).append((a, b, textwrap.indent(s, "    ")))
    if paths:
        raise ValueError("Missing evidence: " + ", ".join(sorted(paths)))
    for file, module in modules.items():
        if file not in edits:
            changes.setdefault(file, module)
            continue
        parts = []
        pos = 0
        for a, b, text in sorted(edits[file]):
            if a < pos:
                raise ValueError("Overlapping edits to " + str(file))
            parts.extend((module[pos:a], text))
            pos = b
        parts.append(module[pos:])
        provider_edit(file, "".join(parts))
    if types is not None:
        for file in edits:
            yield from _patch(file, "src/" + file.relative_to(root.parent).as_posix(), changes[file])
        return
    typed_lists = root / "tool/skill/mobSkill/TeleJump.hx" in changes
    if typed_lists:
        for path in list_owner_sources(root):
            if path not in changes:
                changes[path] = path.read_text(encoding="utf-8")
    for f, after in changes.items():
        if typed_lists:
            after = list_owner_shape(after)
        after = provider_shapes(after)
        rel = "src/" + f.relative_to(root.parent).as_posix()
        yield from _patch(f, rel, after)


def recover(image, names, expected):
    from crashlink import Bytecode
    from crashlink.decomp.function import IRFunction

    from .classes import _collect_anonymous_functions, _prepare_closures
    from .render import _generate_function_pseudo_mapped

    c = Bytecode.from_path(image)
    fs = {}
    wanted = set(names)
    for f in c.functions:
        name = c.full_func_name(f)
        if name in wanted:
            if name in fs:
                raise ValueError("Ambiguous method " + name)
            fs[name] = f
    missing = wanted - fs.keys()
    if missing:
        raise ValueError("Missing original methods: " + ", ".join(sorted(missing)))
    for n in names:
        f = fs[n]
        expected[n] = score(c, f)
        ir = IRFunction(c, f)
        _prepare_closures(c, [ir], _collect_anonymous_functions(ir.block, c))
        yield n, _generate_function_pseudo_mapped(ir)[0], evidence(c, f)


def score(c, f):
    result = signature(c, f, strict=True)
    if not result.digest:
        raise ValueError(f"No strict signature for {c.full_func_name(f)}")
    return str(result.digest), len(f.ops)


def validate(expected, built):
    """Compare every target, including unchanged methods. Reject incomplete evidence."""
    missing = expected.keys() - built.keys()
    if missing:
        raise ValueError("Missing: " + ", ".join(sorted(missing)))
    failed = [n for n in expected if expected[n][0] != built[n][0]]
    if failed:
        raise ValueError("Strict mismatch: " + ", ".join(failed))


def propose(root, image, names, direct_paths=None):
    expected = {}
    items = recover(image, names, expected)
    diff = "".join(generate(root / "src/game", names, items, direct_paths=direct_paths))
    return diff, expected


def main():
    parser = argparse.ArgumentParser(
        description="Generate a source-assisted Haxe diff from HashLink bytecode. Use only trusted projects. --build runs Haxe and project macros in a temporary copy."
    )
    parser.add_argument("project", type=Path, help="Directory containing src/game")
    parser.add_argument("image")
    parser.add_argument("manifest", type=Path, help="One fully qualified method per line")
    parser.add_argument(
        "--direct",
        action="store_true",
        help="Replace method bodies from bytecode, retaining project signatures",
    )
    parser.add_argument(
        "--class-path",
        action="append",
        type=Path,
        default=[],
        help="Additional Haxe source root for --direct",
    )
    parser.add_argument(
        "--build",
        metavar="HXML",
        help="Build a temporary copy and withhold the diff unless all targets match bin/hlboot.dat",
    )
    args = parser.parse_args()
    if args.class_path and not args.direct:
        parser.error("--class-path requires --direct")
    for path in args.class_path:
        if not path.is_dir():
            parser.error(f"Not a directory: {path}")
    root = args.project.resolve()
    names = args.manifest.read_text(encoding="utf-8").splitlines()
    if not names or len(set(names)) != len(names) or not all(names):
        raise ValueError("Empty or duplicate method")
    # Release bytecode and analysis caches before invoking the compiler.
    with ProcessPoolExecutor(max_workers=1) as worker:
        paths = args.class_path if args.direct else None
        diff, expected = worker.submit(propose, root, args.image, names, paths).result()
    if args.build:
        from crashlink import Bytecode

        if (
            Path(args.build).name != args.build
            or not args.build.endswith(".hxml")
            or args.build.startswith("-")
        ):
            raise ValueError("Expected a local hxml filename")
        if set(names) != expected.keys():
            raise ValueError("Incomplete original manifest")
        with tempfile.TemporaryDirectory(dir=root.parent, prefix="roundtrip-") as work:
            project = Path(work) / root.name
            locations.copy_project(root, project)
            if diff:
                subprocess.run(
                    ["git", "apply", "--no-index", "-"],
                    cwd=project,
                    env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(root.parent)),
                    input=diff.encode("utf-8"),
                    check=True,
                )
            subprocess.run(["haxe", args.build], cwd=project, stdout=sys.stderr, check=True)
            code = Bytecode.from_path(str(project / "bin/hlboot.dat"))
            built = {}
            for f in code.functions:
                n = code.full_func_name(f)
                if n in expected:
                    if n in built:
                        raise ValueError("Ambiguous rebuilt method " + n)
                    built[n] = score(code, f)
            validate(expected, built)
            print(f"{len(names)}/{len(names)} strict matches", file=sys.stderr)
    sys.stdout.buffer.write(diff.encode("utf-8"))


if __name__ == "__main__":
    main()
