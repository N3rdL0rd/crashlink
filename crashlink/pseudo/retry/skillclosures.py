"""Propose corrections to field callbacks from paired child disassembly.

These transformations are for the recompile-and-verify loop. A matching
parent instruction list by itself does not establish child equivalence.
"""

import re

from ..paired import channels, construction
from ..refine import motion


def optional_sites(original: dict, trial: dict) -> set[str]:
    """Find resolved calls with three null slots replacing two boxed defaults."""
    sites = set()
    if original.get("ops") != trial.get("ops"):
        return sites
    for offset, node in original.get("children", {}).items():
        built = trial.get("children", {}).get(offset, {})
        a, b = (construction._calls(c.get("ops", [])) for c in (node, built))
        for key, calls in a.items():
            op, name, n = key
            if op != "CallN" or n <= 4 or len(calls) != len(b[key]):
                continue
            for x, y in zip(calls, b[key]):
                if x[-3:] == ["null"] * 3 and y[-3:] == ["false", "0.0", "null"]:
                    sites.add(name)
    return sites


def declarations(module: str, callees: set[str]) -> str:
    """Allow a trailing nullable slot after two primitive defaults to be omitted.

    A typed null in this position can be consumed as the preceding Float
    by the Haxe compiler. Marking the last argument optional allows the call
    to omit all three slots. Apply only to the experimental source copy.
    """
    if not callees or "Bool = false," not in module:
        return module
    package = re.search(r"^package ([\w.]+);", module, re.MULTILINE)
    prefix = package[1] + "." if package else ""
    classes = list(re.finditer(r"^(?:(?:private|final) )*class (\w+)", module, re.MULTILINE))
    pattern = re.compile(
        r"^( +public function (\w+)\([^\n]*?, \w+: Bool = false, \w+: Float = 0\.0, \w+: Null<Float>)(\): Void \{)$",
        re.MULTILINE,
    )
    for i in reversed(range(len(classes))):
        start = classes[i].end()
        end = classes[i + 1].start() if i + 1 < len(classes) else len(module)
        owner = prefix + classes[i][1] + "."
        for m in reversed(list(pattern.finditer(module, start, end))):
            if owner + m[2] in callees:
                module = module[: m.end(1)] + " = null" + module[m.end(1) :]
    return module


def _optional(signatures, callees):
    result = {}
    for key, info in signatures.items():
        n, defaults, types, static = info
        if (
            key in callees
            and not static
            and n > 3
            and types[-3:] == ["Bool", "Float", "Null<Float>"]
            and defaults.get(n - 3) == "false"
            and defaults.get(n - 2) == "0.0"
            and n - 1 not in defaults
        ):
            info = (n, {**defaults, n - 1: "null"}, types, static)
        result[key] = info
    return result


def _children(node):
    for child in node.get("children", {}).values():
        yield child
        yield from _children(child)


def _unsigned(src, a, b):
    # The Haxe backend emits ToUFloat only if the extracted channel has UInt
    # type at the point of conversion. An Int annotation on the source color
    # does not preserve that information through a shift or a mask.
    delta = a.count("ToUFloat.") - b.count("ToUFloat.")
    if delta <= 0 or delta != b.count("ToSFloat.") - a.count("ToSFloat."):
        return src
    expr = re.compile(r"(?<=\b)([a-zA-Z_]\w* (?:>>> 16|>>> 8 & 255|& 255))(?=;|\) - )")
    candidates = list(expr.finditer(src))
    if len(candidates) != delta:
        return src
    for m in reversed(candidates):
        src = src[: m.start()] + "(" + m[0] + " : UInt)" + src[m.end() :]
    return src


def _guard(src, a, b):
    # The original short circuits on a materialized bounds value *before*
    # evaluating a second predicate. In Haxe && binds tighter than ||.
    evidence = (
        r"JNotEq\. r\d+\. r\d+\. 2\nBool\. (r\d+)\. False\nJAlways\. 1\n"
        r"Bool\. \1\. True\nJAlways\. 1\nBool\. \1\. True\nJFalse\. \1\."
    )
    if len(re.findall(evidence, a)) != 1 or re.search(evidence, b):
        return src
    pattern = (
        r"if \((\w+) < 0 \|\| \1 >= (\w+)\.(\w+) \|\| (\w+) < 0 \|\| \4 >= \2\.(\w+) \|\| "
        r"(\2\.\w+\[\1 \+ \4 \* \2\.\3\] & \d+ != 0) && !"
    )
    if len(re.findall(pattern, src)) != 1:
        return src
    return re.sub(pattern, r"if ((\1 >= 0 && \1 < \2.\3 && \4 >= 0 && \4 < \2.\5 ? \6 : true) && !", src)


# A branch returning a Boolean directly can share the same fallback as a
# Boolean assignment, but each short-circuit path must return independently.
_RETURN_PATH = re.compile(
    r"^( +)if \((\w+) < 0 \|\| \2 >= (\w+)\.(\w+) \|\| (\w+) < 0 \|\| \5 >= \3\.(\w+) \|\| "
    r"(\3\.\w+\[\2 \+ \5 \* \3\.\4\] & \d+ != 0)\) \{\n"
    r"\1    (\w+) = (\w+\.\w+);\n\1    if \(((\w+\.\w+) == null)\) \{\n"
    r"\1        (\w+) = null;\n\1    } else \{\n\1        \12 = (\11\.\w+);\n\1    }\n"
    r"\1    if \(\8 >= \12\.(\w+\([\w., ]+\)) && ([\w.]+ == [\d.]+)\) \{\n\1        return true;\n\1    }\n\1}\n"
    r"\1if \(([^;{}\n]+)\) \{\n((?:\1    [^\n]+\n){5})\1} else \{\n\1    return false;\n\1}\n"
    r"((?:\1\w+ = \w+\.\w+;\n){2})\1if \(([^;{}\n]+)\) \{\n\1    (\w+) = ([\w.]+\[[^;\n]+\]);\n"
    r"\1} else \{\n\1    return false;\n\1}\n\1return \20( & \d+ != 0);",
    re.MULTILINE,
)


def _return_path(m):
    pad, x, owner, w, y, h, read = m.groups()[:7]
    bounds = f"{x} >= 0 && {x} < {owner}.{w} && {y} >= 0 && {y} < {owner}.{h}"
    call = f"{m[9]} >= ({m[10]} ? null : {m[13]}).{m[14]}"
    a = pad + "    "
    b = a + "    "
    nested = "".join("    " + line for line in m[17].splitlines(True)) + "".join(
        "        " + line for line in m[18].splitlines(True)
    )
    return (
        f"{pad}if (!({bounds} ? {read} : true) || !({call} && {m[15]})) {{\n"
        f"{a}if ({m[16]}) {{\n{nested}{b}if ({m[19]}) {{\n{b}    return {m[21]}{m[22]};\n"
        f"{b}}}\n{b}return false;\n{a}}}\n{a}return false;\n{pad}}}\n{pad}return true;"
    )


def _ordering(body, a, b):
    check = r"Bool\. (r\d+)\. True\nJAlways\. 1\nBool\. \1\. True\nJFalse\. \1\."
    if re.search(check, a) and not re.search(check, b):
        body = _RETURN_PATH.sub(_return_path, body)
    # Compare the nested receiver before the local field as in the reference.
    if re.search(
        r"Field\. (r\d+)\. r0\. \d+\nNullCheck\. \1\nField\. (r\d+)\. \1\. \d+\nField\. (r\d+)\. r0\. \d+\nJSGte\. \3\. \2\. 2",
        a,
    ):
        body = re.sub(
            r"if \((this\.\w+) < (this\.\w+\.\w+)\) \{(?=\n +\w+ = 1;\n +} else \{\n +if \(\2 < \1\))",
            r"if (\2 > \1) {",
            body,
        )
    if re.search(r"Field\. r\d+\. (r\d+)\. (\d+)\nField\. r\d+\. \1\. \2\nEnumField\.", a):

        def stage(m):
            tmp = "rtSaved" + str(m.start())
            if tmp in body:
                return m[0]
            return (
                m[0]
                .replace(m[1] + m[3], f"{m[1]}var {tmp} = {m[2]};\n{m[1]}{m[3]}")
                .replace(m[2] + ".", tmp + ".")
            )

        body = re.sub(
            r"^( +)\w+ = (\w+\.\w+);\n\1(\w+ = Math\.ffloor\([^;]+?\* )\2\.\w+ \* [\d.]+\)",
            stage,
            body,
            flags=re.M,
        )
    return body


_TRAVERSAL = re.compile(
    r"^( +)(var \w+: [\w.]+ = this;)\n\1if \(!Std\.is\(([^)\n]+)\) && !Std\.is\(([^)\n]+)\)\) \{\n"
    r"\1    (\w+) = false;\n\1} else \{\n((?:\1    [^\n]+\n){1,20})\1}$",
    re.MULTILINE,
)


def _bitsets(s):
    """Join bit tests with their null check and keep magnitudes as Int until the join."""
    if "rtMag" in s:
        return s
    s = re.sub(
        r"^( +)if \((\w+) != null\) \{\n\1    if \((\w+) > 31\) \{\n\1        (\w+) = \2\.(\w+);\n\1    } else \{\n\1        \4 = \2\.(\w+);\n\1    }\n\1    (\w+) = \4 & 1 << \3 != 0;\n\1} else \{\n\1    \7 = false;\n\1}",
        r"\1\7 = \2 != null && (\3 > 31 ? \2.\5 : \2.\6) & 1 << \3 != 0;",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"^( +)var (\w+): Int = Math\.floor\(\((\w+) < 0 \? -\3 : \3\)\);",
        r"\1var rtMag\2:Int = (\3 < 0 ? -\3 : \3);\n\1var \2: Int = Math.floor(rtMag\2);",
        s,
        flags=re.M,
    )
    return s


def _grid(s):
    """Materialize the same range predicates on each guarded array access."""
    pat = re.compile(
        r"(\w+) < 0 \|\| \1 >= (\w+)\.(\w+) \|\| (\w+(?: \+ 1)?) < 0 \|\| \4 >= \2\.(\w+) \|\| "
        r"(\2\.\w+\[\1 \+ (?:\4|\(\4\)) \* \2\.\3\] & 1 != 0)"
    )
    for match in reversed(list(pat.finditer(s))):
        x, owner, width, y, height, read = match.groups()
        start = s.rfind("\n", 0, match.start()) + 1
        prefix = s[start : match.start()]
        extra = ""
        if y.endswith(" + 1"):
            if prefix.strip() != "if (":
                continue
            name = "rtBelow" + str(start)
            if name in s:
                continue
            extra = prefix[:-4] + f"var {name} = {y};\n"
            read = read.replace("(" + y + ")", name)
            y = name
        test = f"({x} >= 0 && {x} < {owner}.{width} && {y} >= 0 && {y} < {owner}.{height} ? {read} : true)"
        s = s[:start] + extra + prefix + test + s[match.end() :]
    return re.sub(
        r"^( +)var (\w+): Int = (\w+ - \w+);\n\1var (\w+): Int = Math\.floor\(\(\3 < 0 \? -\2 : \2\)\);",
        r"\1var \2: Int = \3;\n\1var \4: Int = Math.floor((\2 < 0 ? -\2 : \2));",
        s,
        flags=re.MULTILINE,
    )


def _sight(body, a, b):
    """Preserve captured branch inputs that were printed as literals.

    The null guard also protects casts of that same nullable local. Require
    the repeated reads and both arms of the function-valued assignment.
    """
    if "if (null != null)" not in body or "if (false)" not in body:
        return body
    if a.count("GetMem.") <= b.count("GetMem.") or not re.search(
        r"Bool\. r\d+\. False\nNull\. r\d+\nEnumField\.", a
    ):
        return body
    from ..roundtrip import _collapse_sight, relocate

    for idx, m in reversed(list(enumerate(_TRAVERSAL.finditer(body)))):
        pad, receiver, first, second, value, yes = m.groups()
        tail = body[m.end() :]
        final = re.search(
            r"^( +)if \(false\) \{\n\1    (\w+) = this\.(\w+);\n\1} else \{\n\1    \2 = this\.(\w+);\n\1}",
            tail,
            re.MULTILINE,
        )
        if not final:
            continue
        frag = tail[: final.end()]
        if (
            frag.count("if (null != null)") != 1
            or frag.count("cast(null, Int)") != 4
            or frag.count("if (false)") != 9
            or final[3] == final[4]
            or not re.search(r"\.\w+\[.+\](?:;\n +\w+ = \w+)? & 1(?: != 0|;)", yes)
        ):
            continue
        flag, opt = f"rtFlag{idx}", f"rtLimit{idx}"
        if flag in body or opt in body:
            continue
        head = (
            f"{pad}var {flag}:Bool = false;\n{pad}var {opt}:Null<Int> = null;\n{pad}{receiver}\n"
            f"{pad}if (Std.is({first}) || Std.is({second})) {{\n{yes}{pad}}} else {{\n{pad}    {value} = false;\n{pad}}}"
        )
        frag = (
            frag.replace("if (null != null)", f"if ({opt} != null)")
            .replace("cast(null, Int)", f"cast({opt}, Int)")
            .replace("if (false)", f"if ({flag})")
        )
        body = body[: m.start()] + head + frag + tail[final.end() :]
    if "rtLimit" not in body:
        return body

    # Restrict local relocation to one callback at a time. The same name
    # is common in sibling callbacks and must not prevent a narrower scope.
    def fold(m):
        chunk = m[2]
        if "rtLimit" not in chunk:
            return m[0]
        try:
            nested = all(line.startswith("        ") for line in chunk.splitlines())
            if nested:
                chunk = "\n".join(line[4:] for line in chunk.splitlines())
            chunk = _bitsets(_grid(relocate(_collapse_sight(chunk))))
            if nested:
                chunk = "\n".join("    " + line for line in chunk.splitlines())
        except (StopIteration, IndexError, ValueError):
            return m[0]
        return m[1] + chunk

    body = re.sub(
        r"^(    var \w+: \(\(\w+\) -> Void\) = function\(\w+: \w+\): Void \{\n)((?:        [^\n]+\n)*        [^\n]+)(?=\n^    };)",
        fold,
        body,
        flags=re.M,
    )
    body = re.sub(
        r"^( +\w+\.\w+ = \(\w*\) -> \{\n)((?: +[^ \n][^\n]*\n)* +[^ \n][^\n]*)(?=\n^};)",
        fold,
        body,
        flags=re.M,
    )
    body = channels.recover(body, a, b)
    body = re.sub(r"\(\((\d{6,}) (>>> 16|>>> 8 & 255|& 255)\) : UInt\)", r"(((\1 : UInt) \2) : UInt)", body)
    return re.sub(
        r"^( +)(\w+) = (this\.\w+ \+ this\.\w+);\n\1(\w+) = \(\((\w+\.\w+ \+ \w+\.\w+)\) \* ([\d.]+) < \2 \* \6 \? -1 : 1\);",
        r"\1\4 = ((\3) * \6 > (\5) * \6 ? -1 : 1);",
        body,
        flags=re.M,
    )


def _mixed_defaults(body, original, trial, signatures):
    """Account for a direct call mixed with a virtual call in a nested lambda.

    Only collapse the same trailing argument pattern if *all* sites agree.
    This is a proposal only. A virtual slot can have unrelated meanings
    across classes and requires independent validation after compilation.
    """
    if ", 0.0, null)" not in body or not signatures:
        return body
    pairs = {}
    for offset, child in original.get("children", {}).items():
        other = trial.get("children", {}).get(offset, {})
        for left, right in zip(_children({"children": {"0": child}}), _children({"children": {"0": other}})):
            a, b = (construction._calls(c.get("ops", [])) for c in (left, right))
            for key, rows in a.items():
                op, name, n = key
                if op not in ("CallN", "CallMethod") or n != 5:
                    continue
                sites = pairs.setdefault((op, name), [])
                if len(rows) != len(b[key]):
                    sites.append(False)
                sites.extend(
                    x[-2:] == ["null", "null"] and y[-2:] == ["0.0", "null"] for x, y in zip(rows, b[key])
                )
    virtual = [rows for (op, _), rows in pairs.items() if op == "CallMethod" and rows and all(rows)]
    if len(virtual) != 1:
        return body
    for (op, name), rows in pairs.items():
        if op != "CallN" or not rows or not all(rows) or name not in signatures:
            continue
        n, defaults, types, static = signatures[name]
        if (
            static
            or n != 4
            or defaults.get(2) != "0.0"
            or 3 not in defaults
            or types[-2:] != ["Float", "Null<Bool>"]
        ):
            continue
        method = name.rsplit(".", 1)[-1]
        hits = list(re.finditer(r"\." + re.escape(method) + r"\(", body))
        if len(hits) != len(rows) + len(virtual[0]):
            continue
        edits = []
        for hit in hits:
            args, end = construction._args(body, hit.end())
            if len(args) != 4 or args[-2:] != ["0.0", "null"]:
                break
            edits.append((hit.end(), end, ", ".join(args[:2])))
        if len(edits) == len(hits):
            for i, j, t in reversed(edits):
                body = body[:i] + t + body[j:]
    return body


def _receiver(body, src, dst):
    """Move a conditional expression back inside the checked receiver call."""
    # A captured receiver must be checked before evaluating any arguments.
    # Keep the multiplication of two Ints before widening the result.
    proof = r"EnumField\. (r\d+)\. r0\. 0\. (\d+)\nNullCheck\. \1\nEnumField\. r\d+\. r0\. 0\. \2\n"
    early = r"EnumField\. r\d+\. r0\. 0\. (\d+)\nEnumField\. r\d+\. r0\. 0\. \1\nNullCheck\."
    if re.search(proof, src) and re.search(early, dst):
        body = re.sub(
            r"^( +)var (\w+): [\w.]+ = this;\n\1var (\w+): Float = (this\.\w+ \+ this\.\w+);\n"
            r"\1var (\w+): Int = (this\.\w+ \* \d+);\n\1var (\w+): \{[^\n]+} = (\w+);\n"
            r"\1\2\.(\w+)\(\3 \* ([\d.]+) \+ \5 \* \7\.",
            r"\1this.\9((\4) * \10 + (\6) * \8.",
            body,
            flags=re.M,
        )
    if not re.search(r"NullCheck\. (r\d+)\nJNotNull\. \1\. 4\nEnumField\.", src):
        return body
    if not re.search(
        r"NullCheck\. r\d+\nToSFloat\. [^\n]+\nMul\. [^\n]+\nFloat\. [^\n]+\nNull\. [^\n]+\nCallMethod\.", dst
    ):
        return body
    pat = (
        r"^( +)if \((\w+) == null\) \{\n\1    (\w+) = (this\.\w+);\n\1} else \{\n"
        r"\1    (\w+) = (this\.\w+ \+ this\.\w+);\n\1    \3 = \(\((\2\.\w+ \+ \2\.\w+)\) \* ([\d.]+) < \5 \* \8 \? -1 : 1\);\n\1}\n"
        r"\1var (\w+): Float = (cast\([\w.]+, Float\));\n\1\2\.(\w+)\(\3 \* \9, ([\d.]+), null\);"
    )
    return re.sub(
        pat,
        r"\1\2.\11((\2 == null ? \4 : ((\6) * \8 > (\7) * \8 ? -1 : 1)) * \10, \12, null);",
        body,
        flags=re.M,
    )


def _repeat_traversal(body, original):
    """If two callback prefixes follow the same instruction path, try the
    uncluttered Haxe form for both, freshening local names in the new scope.
    """
    if body.count("var rtLimit") != 2:
        return body
    source = re.search(
        r"^    var \w+: \(\(\w+\) -> Void\) = function\((\w+): \w+\): Void \{\n((?:        [^\n]+\n)+)        if \(!(\w+)\) \{\n            return;\n        }",
        body,
        re.M,
    )
    target = re.search(
        r"^( +)if \(\w+\.\w+\((\w+)\) != null\) \{\n(\1    var rtFlag\d+:Bool = false;\n(?:\1    [^\n]+\n)+)\1} else \{\n\1    (\w+) = false;\n\1}\n\1if \(\4\)",
        body,
        re.M,
    )
    if (
        not source
        or not target
        or "rtLimit" not in source[2]
        or "rtLimit" not in target[3]
        or "rtCopy" in body
    ):
        return body
    chunks = []
    for node in _children(original):
        trace = []
        for op in node.get("ops", []):
            row = re.sub(r"\br\d+\b", "r", op)
            row = re.sub(r"\[\d+(?:, \d+)*\]", lambda m: "[" + str(m[0].count(",")) + "]", row)
            trace.append(re.sub(r"(EnumField\. .*?\. 0\. )\d+$", r"\1#", row))
        for j in range(len(trace) - 1):
            if trace[j : j + 4] == ["Bool. r. False", "Null. r", "EnumField. r. r. 0. #", "Mov. r. r"]:
                chunks.append(trace[j:])
    if len(chunks) != 2:
        return body
    prefix = []
    for left, right in zip(*chunks):
        if left != right:
            break
        prefix.append(left)
    if len(prefix) < 100 or not prefix[-1].startswith("Mov.") or not any("GetMem." in row for row in prefix):
        return body
    chunk = source[2].replace(f"        var {source[3]}: Bool;\n", "")
    aliases = {name: "rtCopy" + name for name in re.findall(r"(?:var |for \()(\w+)", chunk)}
    aliases[source[1]] = target[2]
    aliases[source[3]] = target[4]
    if any(char in chunk for char in ["'", '"', "$", "//", "/*"]):
        return body
    chunk = re.sub(r"(?<!\.)\b\w+\b", lambda m: aliases.get(m[0], m[0]), chunk)
    chunk = "".join(target[1] + line[4:] for line in chunk.splitlines(True))
    return body[: target.start(3)] + chunk + body[target.end(3) :]


def _narrow_locals(body):
    """Narrow a pair of loop-exit locals before a by-reference call.

    A hoisted Int changes which earlier register is reused by Ref. Keep
    the initial comparison and the branch result within their own scopes.
    """
    match = re.search(
        r"^( +)var (\w+): Int = (this\.\w+);\n\1if \(\2 > 0 && !this\.\w+\) \{\n"
        r"(?:\1    [^\n]+\n){1,12}?(\1        )if \(\w+ == -1\) \{\n"
        r"\4    (\w+) = this\.\w+\(\)\.\w+;\n\4} else \{\n\4    [^\n]+\n"
        r"\4    \5 = [^;]+;\n\4}\n\4var \w+: Float = \w+ - \5;",
        body,
        re.M,
    )
    if not match:
        return body
    start = body.rfind(" -> {\n", 0, match.start()) + 6
    stop = body.find("\n};", match.end())
    if start < 6 or stop < 0:
        return body
    decl = re.compile(r"^ +var " + match[5] + r": Int;\n", re.M).search(body, start, match.start())
    if not decl:
        return body
    for name, count in ((match[2], 2), (match[5], 4)):
        if len(re.findall(r"\b" + name + r"\b", body[start:stop])) != count:
            return body
    tail = body[match.start() : match.start(4)].partition("\n")[2]
    tail = tail.replace("if (" + match[2] + " > 0", "if (" + match[3] + " > 0", 1)
    return (
        body[: decl.start()]
        + body[decl.end() : match.start()]
        + tail
        + match[4]
        + "var "
        + match[5]
        + ": Int;\n"
        + body[match.start(4) :]
    )


def _inline_copies(body):
    if "rtCopy" not in body:
        return body
    # A loop-local iterator result does not require a temporary Mov.
    loop = re.search(
        r"^( +)while \((\w+)\.hasNext\(\)\) \{\n\1    (\w+) = \2\.next\(\);\n(?:\1    [^\n]+\n)+\1}$",
        body,
        re.M,
    )
    if loop and "rtCopy" in loop[0]:
        elem = loop[3]
        decl = re.search(r"^" + loop[1] + r"var (" + elem + r": [\w.]+);\n", body[: loop.start()], re.M)
        if decl and not re.search(r"\b" + elem + r"\b", body[decl.end() : loop.start()] + body[loop.end() :]):
            body = (
                body[: decl.start()]
                + body[decl.end() : loop.start(3)]
                + "var "
                + decl[1]
                + body[loop.end(3) :]
            )
    # Avoid materializing repeated field reads before a checked call.
    body = re.sub(
        r"^( +)var (\w+): [\w.]+ = this;\n\1var (\w+): \{[^\n]+} = (\w+);\n\1var \w+: Dynamic = \3\.(\w+);\n\1(var \w+: [\w.]+ = [\w.]+\()\2, \3\.\5,",
        r"\1\6this, \4.\5,",
        body,
        flags=re.M,
    )
    body = re.sub(
        r"^( +)(\w+) = this;\n\1var \w+: Int = \2\.(\w+);\n\1var (\w+): Float = \2\.\3;\n\1(\w+) = (\w+);\n\1\w+ = \5\.(\w+);\n\1(\w+\.\w+\()\4 \* cast\(\5\.\7\.",
        r"\1\8this.\3 * cast(\6.\7.",
        body,
        flags=re.M,
    )
    body = re.sub(
        r"^( +)(\w+) = (\w+);\n\1\w+ = \2\.(\w+);\n\1(\w+\.\w+\(\d+, cast\()\2\.\4\.",
        r"\1\5\3.\4.",
        body,
        flags=re.M,
    )
    body = re.sub(
        r"^( +)(\w+) = (\w+\.\w+);\n\1(\w+) = \3;\n\1if \(\4 != ",
        r"\1\2 = \3;\n\1\4 = \2;\n\1if (\2 != ",
        body,
        flags=re.M,
    )
    body = re.sub(
        r"^( +)var (\w+): Int = (\w+\.\w+);\n\1var (\w+): Int = (this\.\w+);\n\1\w+ = (\d+);\n\1(\w+) = \2 - \4 \* \6;",
        r"\1\7 = \3 - \5 * \6;",
        body,
        flags=re.M,
    )
    body = re.sub(
        r"^( +)var (\w+): Int = (this\.\w+);\n\1if \(\2 == -1\) \{\n\1    (\w+) = (\w+\.\w+);\n\1} else \{\n\1    \4 = (\5 \+ \w+\.\w+ - 1);\n\1}\n\1(\w+) = (\w+)\(\4, \7\);",
        r"\1\7 = \8(\3 == -1 ? \5 : \6, \7);",
        body,
        flags=re.M,
    )
    return body


def recover(body: str, original: dict, trial: dict, signatures=None) -> str:
    """Recover callback defaults, bounds, conversions and receiver order."""
    if not re.search(r"\w+\.\w+ = (?:function\(|\([^()\n]*\) -> )", body):
        return body
    if (
        original.get("ops") != trial.get("ops")
        or original.get("children", {}).keys() != trial.get("children", {}).keys()
    ):
        return body
    left, right = [list(_children(node)) for node in (original, trial)]
    if not left or len(left) != len(right) or any("ops" not in child for child in left + right):
        return body
    # Include unchanged sibling calls as well. The default-argument rule
    # requires every use of the same method to align with a source site.
    a, b = [[op for child in side for op in child["ops"]] for side in (left, right)]
    if a == b:
        return body
    body = construction.recover(body, a, b, "", _optional(signatures or {}, optional_sites(original, trial)))
    src, dst = "\n".join(a), "\n".join(b)
    body = _unsigned(body, src, dst)
    body = _guard(body, src, dst)
    body = _ordering(body, src, dst)
    body = _receiver(body, src, dst)
    body = _mixed_defaults(body, original, trial, signatures)
    body = _sight(body, src, dst)
    if "rtCopy" not in body:
        body = _inline_copies(_repeat_traversal(body, original))
        if "rtCopy" in body and "Ref." in src:
            body = _narrow_locals(body)
    if re.search(r"JNotLt\. r\d+\. r\d+\. 2\nNeg\..+\nJAlways\. 1\nMov\.", src):
        from ..roundtrip import relocate

        def scope(m):
            chunk = m[2]
            if "rtLimit" in chunk:
                return m[0]
            if "GetMem." in src and "||" in chunk and "rtCopy" not in chunk:
                chunk = _grid(chunk)
                if re.search(
                    r"JFalse\. r\d+\. 4\nMov\. r\d+\. (r\d+)\nDecr\. \1\nInt\. r\d+\. 0\nJSLt\.", src
                ):
                    chunk = re.sub(
                        r"^( +)if \(!(\w+)\) \{\n\1    break;\n\1}\n\1var (\w+): Int = (\w+);\n\1\4--;\n\1if \(\3 <= 0\) \{",
                        r"\1if (!(\2 && \4-- > 0)) {",
                        chunk,
                        flags=re.M,
                    )
            if chunk == m[2] and not re.search(r" = \(\w+ < 0\.0 \? -\w+ : \w+\);", chunk):
                return m[0]
            return m[1] + relocate(chunk)

        body = re.sub(
            r"^( +\w+\.\w+ = \(\w*\) -> \{\n)((?: +[^ \n][^\n]*\n)* +[^ \n][^\n]*)(?=\n^};)",
            scope,
            body,
            flags=re.MULTILINE,
        )
    if ".loadCache(" in body:
        body = motion.recover(body, a, b, "")
    return body
