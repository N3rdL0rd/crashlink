"""Restore receiver and allocation checks before expanded argument evaluation.

Only for the paired, compile-and-compare recovery mode. Reject candidates
unless an independent recompile matches the reference method.
"""

import re
from collections import Counter

_DECL = re.compile(r"    var (\w+): ([^;={}]+);")
_ASSIGN = re.compile(r"( +)(?:var (\w+): ([^;={}]+)|(\w+)) = ([^;{}]+);")
_BRANCH = re.compile(
    r"( +)if \(([^;{}\n]+)\) \{\n\1    (\w+) = ([^;{}\n]+);\n"
    r"\1} else \{\n\1    \3 = ([^;{}\n]+);\n\1}"
)
_CACHE = re.compile(
    r"( +)if \((this\.\w+) == null\) \{\n\1    (\w+) = ([^;{}\n]+);\n"
    r"\1    \2 = \3;\n\1} else \{\n\1    \3 = \2;\n\1}"
)
_STORE = re.compile(r"(?:\w+\.)+\w+ = |(?:(?:var \w+: [^;=]+|[\w.]+) = |return )?[\w.]+\[")
_INVOKE = re.compile(r"(?:(?:var \w+: [^;=]+|[\w.]+) = |return )?(?:new )?[\w.]+\(")
_WORD = re.compile(r"\b\w+\b")


def _definition(lines, end):
    """Extract only contiguous assignments, complete diamonds or lazy caches."""
    if not end or not lines[end - 1]:
        return None
    last = lines[end - 1]
    if last.endswith(";"):
        m = _ASSIGN.fullmatch(last)
        if m:
            pad, new, typ, old, value = m.groups()
            return end - 1, pad, new or old, typ, value, 2 if new else 3
    if last.strip() == "}" and end >= 5:
        m = _BRANCH.fullmatch("\n".join(lines[end - 5 : end]))
        if m:
            pad, cond, name, yes, no = m.groups()
            return end - 5, pad, name, None, f"{cond} ? {yes} : {no}", 4
        if end >= 6:
            m = _CACHE.fullmatch("\n".join(lines[end - 6 : end]))
            if m:
                pad, field, name, value = m.groups()
                expr = f"{field} == null ? ({field} = {value}) : {field}"
                return end - 6, pad, name, None, expr, 5
    return None


def _fold(s, check, allocate):
    lines = s.split("\n")
    counts = Counter(_WORD.findall(s))
    decls = {}
    for i, line in enumerate(lines):
        d = _DECL.fullmatch(line)
        if d:
            decls[d[1]] = (i, d[2])
    for end in range(len(lines) - 1, 0, -1):
        sink = lines[end]
        if not sink.endswith(";") or "function(" in sink or "->" in sink or " // " in sink:
            continue
        candidate = _definition(lines, end)
        if not candidate:
            continue
        start, pad, name, typ, value, needed = candidate
        if not sink.startswith(pad) or counts[name] != needed or name.startswith("rt"):
            continue
        if not typ:
            if name not in decls or decls[name][0] >= start:
                continue
            typ = decls[name][1]
        body = sink[len(pad) :]
        # A delayed check can be on an indirect call, a field assignment
        # or an array. For allocation, accept only a constructor expression.
        invoke = _INVOKE.match(body)
        store = _STORE.match(body)
        if not ((check and (store or invoke)) or (allocate and invoke and "new " in invoke[0])):
            continue
        if value.startswith("cast ") or value in ("null", "[]") or "->" in value:
            continue
        if re.search(r"\+\+|--|\b(?:break|continue|return|throw)\b", value):
            continue
        m = re.search(r"(?<!\.)\b" + re.escape(name) + r"\b", body)
        if not m or not m.start():
            continue
        prefix = body[: m.start()]
        if prefix.count('"') % 2 or prefix.count("'") % 2 or "?" in prefix:
            continue
        if not ((invoke and m.start() >= invoke.end()) or (store and m.start() >= store.end())):
            continue
        # Preserve contextual typing of a conditional assigned to an optional parameter.
        if typ.startswith("Null<") and " ? " in value:
            value = f"({value} : {typ})"
        elif not re.fullmatch(r"[\w.]+", value):
            value = "(" + value + ")"
        lines[start] = pad + prefix + value + body[m.end() :]
        for j in range(start + 1, end + 1):
            lines[j] = ""
        if needed > 2:
            lines[decls[name][0]] = ""
    return "\n".join(line for before, line in zip(s.split("\n"), lines) if line or not before)


# The Haxe source spelling determines which operand is read first, even
# when reversing it gives the same comparison opcode.
_NUMBER = r"\(\w+\.c[xy] \+ \w+\.[xy]r\) \* [\d.]+"
_COORD = re.compile(r"(" + _NUMBER + r") (<|>=) (" + _NUMBER + r")")
_SIMPLE = re.compile(r"if \((this\.\w+) (<|>=) (\w+\.\w+)\) \{")
_COMPARE = {"<": ">", ">=": "<="}


def _comparisons(s, x, y):
    if " < " not in s and " >= " not in s:
        return s
    for m in reversed(list(_COORD.finditer(s))):
        left, op, right = m.groups()
        if right.startswith("(this."):
            continue
        get = "GetThis" if left.startswith("(this.") else "Field"
        scale = r" ToSFloat (?:GetThis|Field) Add Float Mul "
        if not re.search(r"NullCheck Field" + scale + get + scale + r"JNot(?:Lt|Gte)", x):
            continue
        if not re.search(get + scale + r"NullCheck Field" + scale + r"JNot(?:Lt|Gte)", y):
            continue
        s = s[: m.start()] + right + " " + _COMPARE[op] + " " + left + s[m.end() :]
    if (x.count("NullCheck Field GetThis JS") == y.count("GetThis NullCheck Field JS") == 1) and len(
        _SIMPLE.findall(s)
    ) == 1:
        s = _SIMPLE.sub(lambda m: f"if ({m[3]} {_COMPARE[m[2]]} {m[1]}) {{", s)
    return s


# A short-lived alias of 'this' compiles to Field/SetField on r0, whereas
# source accesses spelled this.foo compile to GetThis/SetThis.
_OBSERVER = re.compile(
    r"^( +)(?:var )?(\w+)(?:: Int)? = \(this\.(\w+) \* -1 >= 0 \? 1 : -1\);\n"
    r"\1if \(this\.(\w+) != null && this\.\3 != \2\) \{\n"
    r"\1    this\.\4\(\2\);\n\1}\n\1this\.\3 = \2;",
    re.MULTILINE,
)
_LINK = re.compile(
    r"^( +)var (\w+): Float = \(this\.(\w+) \+ this\.(\w+)\) \* 0\.5;\n"
    r"\1this\.\3 = this\.\4 = \2 ([-+*] [\w.]+);",
    re.MULTILINE,
)


def _self_access(s, a, b):
    if "NullCheck. r0" not in a or "NullCheck. r0" in b:
        return s
    loads = [m[1] for row in a if (m := re.fullmatch(r"Field\. r\d+\. r0\. (\d+)", row))]
    stores = [m[1] for row in a if (m := re.fullmatch(r"SetField\. r0\. (\d+)\. r\d+", row))]
    if (
        not loads
        or not stores
        or not all(any(row.startswith(f"SetThis. {idx}. ") for row in b) for idx in stores)
    ):
        return s
    alias = "rtMotionSelf"
    if alias in s:
        return s
    if len(loads) == 4 and len(stores) == 1 and loads[0] == loads[2] == stores[0] and loads[1] == loads[3]:
        ms = list(_OBSERVER.finditer(s))
        if len(ms) == 1:
            m = ms[0]
            updated = m[1] + f"var {alias} = this;\n" + m[0].replace("this.", alias + ".")
            return s[: m.start()] + updated + s[m.end() :]
    if len(loads) == 2 and stores == loads[::-1]:
        ms = list(_LINK.finditer(s))
        if len(ms) == 1:
            m = ms[0]
            pad, name, left, right, adjustment = m.groups()
            if len(re.findall(r"\b" + name + r"\b", s)) == 2:
                updated = (
                    pad
                    + f"var {alias} = this;\n"
                    + pad
                    + f"{alias}.{left} = {alias}.{right} = ({alias}.{left} + {alias}.{right}) * 0.5 {adjustment};"
                )
                return s[: m.start()] + updated + s[m.end() :]
    return s


_TIMED = re.compile(
    r"^( +)((?:var )?\w+(?:: Float)? = [^\n]*?\w+\.\w+\([^\n]*? \* )"
    r"(this\.\w+)(\.baseFps[^;\n]*;)$",
    re.MULTILINE,
)
_LOAD = re.compile(r'\(cast hxd\.Res\.get_loader\(\)(\.loadCache\("[^"\\\n]+", (hxd\.res\.\w+)\)) : \2\)')
_ARRAY = re.compile(r"^( +)((?:var )?[\w.]+(?:: [\w.<>]+)? = )\[([^;\n]+)\];$", re.MULTILINE)
_INDEX = re.compile(
    r"^( +)([^;\n]*?)(this\.\w+)\[Std\.random\(\3\.length - 1 \+ 1\)\]([^;\n]*;)$",
    re.MULTILINE,
)
_BOUND = re.compile(r"if \(((?:\w+\.)+\w+\.length - 1) < (this\.\w+)\) \{")
_HEIGHT = re.compile(
    r"(this\.\w+\.\w+ \+ this\.\w+\.\w+) >= "
    r"(\((\w+)\.cy \+ \3\.yr\) \* [\d.]+ - \3\.hei \* [\d.]+)"
)


def _stage(s, a, x, y):
    # Reading the receiver before a random draw and dereferencing it after
    # the draw are separate operations. Do not combine two field reads.
    if (
        ".baseFps" in s
        and "GetThis NullCheck Field Mul" in y
        and re.search(
            r"GetThis\. r\d+\. (\d+)\nGetThis\. r\d+\. \1\n(?:Float\. [^\n]+\nCall0|GetGlobal|NullCheck|Call\w+)\.",
            "\n".join(a),
        )
    ):

        def timed(m):
            name = "rtMotionClock" + str(m.start())
            if (
                name in s
                or not s[: m.start()].endswith(" = " + m[3] + ";\n")
                or not re.search(r"\w+\.\w+\(", m[2].replace("Math.ffloor(", ""))
            ):
                return m[0]
            return f"{m[1]}var {name} = {m[3]};\n{m[1]}{m[2]}{name}{m[4]}"

        s = _TIMED.sub(timed, s)

    if (
        "GetThis NullCheck Field Int Sub GetThis NullCheck Int Add" in x
        and "GetThis NullCheck GetThis NullCheck Field Int Sub Int Add" in y
    ):

        def stage_index(m):
            name = "rtMotionLast" + str(m.start())
            if name in s or "if (" in m[2]:
                return m[0]
            return f"{m[1]}var {name} = {m[3]}.length - 1;\n{m[1]}{m[2]}{m[3]}[Std.random({name} + 1)]{m[4]}"

        s = _INDEX.sub(stage_index, s)

    if (
        "GetThis" in x
        and "Field Int Sub GetThis JSGte" in y
        and re.search(r"GetThis (?:GetThis|GetGlobal Field) NullCheck Field Int Sub JSGte", x)
    ):
        s = _BOUND.sub(r"if (\2 > \1) {", s)
    if (
        "Field Float Mul Sub GetThis NullCheck Field GetThis NullCheck Field Add JNotGte" in x
        and "Field Add Field ToSFloat Field Add Float Mul Field Float Mul Sub JNotGte" in y
    ):
        s = _HEIGHT.sub(r"\2 <= \1", s)

    # With a nontrivial last element, only the loader is evaluated before
    # array allocation. Earlier elements are fully evaluated in source order.
    if ".loadCache(" not in s or "Call0 Type Int Call2" not in x:
        return s
    shapes = Counter()
    for i, row in enumerate(a[:-3]):
        if row.endswith(".get_loader") and a[i + 1].startswith("Type. ") and "std.alloc_array" in a[i + 3]:
            shapes[(a[i + 1].split(". ", 2)[-1], a[i + 2].split(". ")[-1])] += 1

    def array(m):
        loads = list(_LOAD.finditer(m[3]))
        if not loads or ", ".join(v[0] for v in loads) != m[3]:
            return m[0]
        key = (loads[0][2], str(len(loads)))
        stem = "rtMotionLoad" + str(m.start()) + "_"
        if not shapes[key] or any(v[2] != key[0] for v in loads) or stem in s:
            return m[0]
        shapes[key] -= 1
        result, items = [], []
        for index, v in enumerate(loads[:-1]):
            name = stem + str(index)
            result.append(f"{m[1]}var {name} = hxd.Res.get_loader(){v[1]};")
            items.append(name)
        result.append(f"{m[1]}var {stem}loader = hxd.Res.get_loader();")
        items.append(stem + "loader" + loads[-1][1])
        result.append(m[1] + m[2] + "[" + ", ".join(items) + "];")
        return "\n".join(result)

    return _ARRAY.sub(array, s)


def recover(s, a, b, module):
    if not a or not b or a == b:
        return s
    x, y = [[op.partition(".")[0] for op in ops] for ops in (a, b)]
    first = next((i for i, (left, r) in enumerate(zip(x, y)) if left != r), None)
    if first is None:
        return s
    s = _stage(s, a, " ".join(x), " ".join(y))
    alias = _self_access(s, a, b)
    if alias != s:
        return alias
    compared = _comparisons(s, " ".join(x), " ".join(y))
    if compared != s:
        return compared
    # Only run the adjacent-expression pass when the first lost opcode is
    # a receiver check or allocation and there is a later counterpart.
    if _CACHE.search(s) and "NullCheck" in x:
        return _fold(s, True, True)
    wanted = x[first]
    if wanted in ("NullCheck", "New") and wanted in y[first + 1 : first + 100]:
        return _fold(s, wanted == "NullCheck", wanted == "New")
    return s
