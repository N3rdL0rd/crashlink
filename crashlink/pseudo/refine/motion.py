"""Recover argument evaluation order across calls and inlined sprite setup.

Only propose candidates. Class layout, argument types, opcodes and branch
targets must still be checked by recompiling the project.
"""

import re
from collections import Counter

_LOAD = re.compile(r'\(cast ((?:[\w.]+\.)?\w+\.loadCache\("[^"\\\n]+", (hxd\.res\.\w+)\)) : \2\)')
_RECEIVER = re.compile(
    r"^( +)((?:(?:var )?\w+(?:: [\w.]+)? = |this\.\w+ = |return )?)"
    r"([\w.]+)\.(\w+\(\(cast )hxd\.Res\.get_loader\(\)(?=\.loadCache\()",
    re.MULTILINE,
)


def _loaders(s, original, a, b):
    # The generic argument already gives loadCache its result type. An
    # explicit cast here makes Haxe hoist later conditional arguments.
    if ".loadCache(" not in s or not re.search(r"get_loader\nNullCheck\. r\d+\nNullCheck\. r\d+", original):
        return s
    if "loadCache." not in original or "UnsafeCast." not in original:
        return s

    def stage(m):
        indent, assignment, owner, method = m.groups()
        stem = "rtMotion" + str(m.start())
        if (
            stem in s
            or owner in ("this", "super")
            or owner.startswith("super.")
            or owner.split(".")[-1].istitle()
        ):
            return m[0]
        return (
            f"{indent}var {stem}Target = {owner};\n"
            f"{indent}var {stem}Loader = hxd.Res.get_loader();\n"
            f"{indent}{assignment}{stem}Target.{method}{stem}Loader"
        )

    s = _RECEIVER.sub(stage, s)
    s = _LOAD.sub(r"\1", s)
    # An omitted default argument was printed as a literal zero.
    if b["Float"] - a["Float"] == b["Ref"] - a["Ref"] == a["Null"] - b["Null"] == 1 and re.search(
        r"\nNull\. r\d+\nNull\. r\d+\nCallN\. r\d+\. [\w.$]+\.holdWhile\.", original
    ):
        s = re.sub(
            r"(\.holdWhile\([^;\n]+, true), 0\.0, null\);",
            r"\1, (null : ((hxd.snd.Channel) -> Void)));",
            s,
        )
    return s


_VISUAL = re.compile(
    r"^( +)((?:if \(\w+ == null\) \{\n\1    \w+ = [\d.]+;\n\1}\n\1){1,3})"
    r"(var rtVisualSmooth\d+:Null<Bool> = null;\n\1"
    r"var rtVisualParent\d+:h2d.Object<Dynamic> = null;\n\1)"
    r"(?=(?:var )?\w+(?:: [\w.]+)? = new )",
    re.MULTILINE,
)


def _visuals(s, original):
    if "rtVisualSmooth" in s and re.search(r"\nNull\. r\d+\nNull\. r\d+\nJNotNull\.", original):
        # Constructor arguments are evaluated before the inline body tests defaults.
        s = _VISUAL.sub(r"\1\3\2", s)
    return s


_BRANCH = re.compile(
    r"^( +)if \(([^;{}\n]+)\) \{\n\1    (\w+) = ([^;{}\n]+);\n"
    r"\1} else \{\n\1    \3 = ([^;{}\n]+);\n\1}$"
)
_VAR = re.compile(r"^( +)var (\w+): (?:Float|Int|Bool|String) = ([^;{}\n]+);$")
_CALL = re.compile(r"(?:(?:var )?[\w.]+(?:: [\w.]+)? = |return )?[\w.]+\.\w+\(")


def _arguments(s):
    """Fold one-use local assignments immediately followed by their caller."""
    lines = s.split("\n")
    counts = Counter(re.findall(r"\b\w+\b", s))
    decls = {}
    for i, line in enumerate(lines):
        decl = re.fullmatch(r"    var (\w+): (?:Float|Int|Bool|String);", line)
        if decl:
            decls[decl[1]] = i
    for i in reversed(range(len(lines) - 1)):
        line = lines[i]
        if not line:
            continue
        branch = None
        if line.endswith(") {") and i + 5 < len(lines):
            branch = _BRANCH.fullmatch("\n".join(x or "" for x in lines[i : i + 5]))
        if branch:
            pad, condition, name, yes, no = branch.groups()
            if counts[name] != 4 or name not in decls or decls[name] >= i:
                continue
            expr = f"{condition} ? {yes} : {no}"
            end = i + 5
        else:
            m = _VAR.fullmatch(line)
            if not m:
                continue
            pad, name, expr = m.groups()
            if counts[name] != 2 or name.startswith("rt"):
                continue
            end = i + 1
        arg = re.search(r"(?<!\.)\b" + re.escape(name) + r"\b(?=[,) ])", lines[end] or "")
        if not arg:
            continue
        before = lines[end][: arg.start()]
        call = _CALL.match(before, len(pad))
        if not call or not before.startswith(pad):
            continue
        # Only cross a simple receiver and complete preceding arguments.
        prior = before[call.end() :]
        if prior and (
            not prior.endswith(", ")
            or prior.count("(") != prior.count(")")
            or prior.count('"') % 2
            or prior.count("'") % 2
        ):
            continue
        lines[i] = before + "(" + expr + ")" + lines[end][arg.end() :]
        for j in range(i + 1, end + 1):
            lines[j] = None
        if branch:
            lines[decls[name]] = None
    return "\n".join(line for line in lines if line is not None)


_JOIN = re.compile(
    r"^( +)    (\w+) = (!(\w+)|\((\w+) < 0\.0 \? -\5 : \5\));\n"
    r"\1} else \{\n\1    \2 = (false|1\.0);",
    re.MULTILINE,
)


def _join(s, ops, built):
    """Reconstruct two distinct branch results copied into a common local."""
    if built.count("Mov") + 2 != ops.count("Mov"):
        return s
    shape = " ".join(ops)
    for m in _JOIN.finditer(s):
        pad, result, value, flag, number, fallback = m.groups()
        pad += "    "
        source = flag or number
        typ = "Bool" if flag else "Float"
        op = "Not" if flag else "Mov"
        if f"{op} Mov JAlways {typ} Mov" not in shape:
            continue
        if bool(flag) != (fallback == "false"):
            continue
        decl = f"    var {result}: {typ};\n"
        if s.count(decl) != 1 or f"    var {source}: {typ};\n" not in s:
            continue
        if source == result or re.search(r"\b" + source + r"\b", s[m.end() :]):
            continue
        if re.search(r"\b" + result + r"\b", s[: m.start()].replace(decl, "")):
            continue
        alternate = "rtMotionDefault" + str(m.start())
        if alternate in s:
            continue
        head = s[: m.start()].replace(decl, decl + f"    var {alternate}: {typ};\n")
        tail = re.sub(r"(?<!\.)\b" + result + r"\b", source, s[m.end() :])
        if tail.count(source) != 1 or tail == s[m.end() :]:
            continue
        return (
            head
            + f"{pad}{result} = {value};\n{pad}{source} = {result};\n"
            + pad[:-4]
            + "} else {\n"
            + f"{pad}{alternate} = {fallback};\n{pad}{source} = {alternate};"
            + tail
        )
    return s


def recover(s, a, b, module):
    if not a or not b or a == b:
        return s
    text = "\n".join(a)
    ops = [x.partition(".")[0] for x in a]
    built = [x.partition(".")[0] for x in b]
    s = _loaders(s, text, Counter(ops), Counter(built))
    s = _visuals(s, text)
    s = _join(s, ops, built)
    if "NullCheck" in ops and (
        built.count("Mov") > ops.count("Mov")
        or any(x == "NullCheck" and y != "NullCheck" for x, y in zip(ops, built))
    ):
        s = _arguments(s)
    return s
