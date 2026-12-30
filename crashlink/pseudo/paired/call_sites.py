"""Recover source-level argument and field evaluation in generated Haxe.

These suggestions require fresh compilation and signature comparison.
"""

import re
from collections import defaultdict

from .construction import _args
from .skills import _QUOTED

_ID = r"[a-zA-Z_]\w*"
_PATH = rf"{_ID}(?:\.{_ID})+"
_ASSIGN = re.compile(rf"\(({_ID})\) -> ({_ID}(?:\.{_ID}|\[{_PATH}\])+ = (\1(?: / \d+(?:\.\d+)?)?))")
_WRAPPER = re.compile(
    r"^StaticClosure\. (r\d+)\. <none>\nJNotNull\. \1\. 2\nNull\. (r\d+)\nJAlways\. 1\nInstanceClosure\. \2\. <none>\. \1$",
    re.MULTILINE,
)


def _mask(text):
    return re.sub(_QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/", lambda m: " " * len(m[0]), text)


def _calls(lines):
    calls = defaultdict(list)
    for i, t in enumerate(lines):
        if not t.startswith("CallN. ") or len(t.split(". ")) != 4:
            continue
        _, _, callee, regs = t.split(". ", 3)
        calls[callee].append((i, ["r" + s for s in re.findall(r"\d+", regs)]))
    return calls


def _kind(lines, at, reg):
    for i in range(at - 1, max(-1, at - 110), -1):
        v = lines[i].split(". ")
        if len(v) < 2 or v[1] != reg:
            continue
        if v[0] == "StaticClosure" and len(v) == 3:
            return "static" if v[2] == "<none>" else v[2].rsplit(".", 1)[-1]
        if v[0] == "InstanceClosure" and i >= 4 and _WRAPPER.fullmatch("\n".join(lines[i - 4 : i + 1])):
            return "adapter"
        break
    return ""


def _setters(src, a, b, module):
    if " -> " not in src or not _WRAPPER.search("\n".join(b)):
        return src
    left, right = _calls(a), _calls(b)
    changes = []
    masked = _mask(src)
    for callee, calls in right.items():
        short = callee.split(".")[-1]
        if not short.isidentifier() or len(left[callee]) != len(calls):
            continue
        if sum(k.split(".")[-1] == short for k in right) != 1:
            continue
        sites = list(re.finditer(r"\b(?:super|this)\." + re.escape(short) + r"\(", masked))
        if len(sites) != len(calls):
            continue
        for m, (i, x), (j, y) in zip(sites, left[callee], calls):
            if len(x) != len(y) or x[0:1] != ["r0"] or y[0:1] != ["r0"]:
                continue
            args, end = _args(src, m.end())
            if not args or len(args) >= len(x):
                continue
            changed = False
            for pos, value in enumerate(args, 1):
                arrow = _ASSIGN.fullmatch(value)
                if _kind(a, i, x[pos]) != "static":
                    continue
                kind = _kind(b, j, y[pos])
                if re.fullmatch(r"__anon_\d+", value) and kind == value:
                    new = _toggle(value, module)
                    if new:
                        args[pos - 1] = new
                        changed = True
                    continue
                if not arrow or kind != "adapter":
                    continue
                args[pos - 1] = f"function({arrow[1]}): Void {{ {arrow[2]}; }}"
                changed = True
            if changed:
                changes.append((m.end(), end, ", ".join(args)))
    limit = len(src)
    for start, end, text in sorted(changes, reverse=True):
        if end <= limit:
            src = src[:start] + text + src[end:]
            limit = start
    return src


_RECEIVER = re.compile(rf"^( +)this\.({_ID})\.({_ID})\(({_ID})\.({_ID})\(\)\);$", re.MULTILINE)


def _receiver(src, a, b):
    if "rtReceiver" in src or "rtArgument" in src:
        return src

    def sub(m):
        pad, field, outer, arg, inner = m.groups()

        def check(lines, original):
            rows = [
                i
                for i, line_text in enumerate(lines)
                if line_text.startswith("Call2. ")
                and len(line_text.split(". ")) == 5
                and line_text.split(". ")[2].endswith("." + outer)
            ]
            if len(rows) != 1:
                return False
            i = rows[0]
            if i < 4:
                return False
            get, c, d, e, call = [t.split(". ") for t in lines[i - 4 : i + 1]]
            check1, read, check2 = (c, d, e) if original else (d, e, c)
            return (
                get[0] == "GetThis"
                and len(get) == 3
                and len(read) == 4
                and read[0] == "Call1"
                and read[2].endswith("." + inner)
                and check1 == ["NullCheck", read[3]]
                and check2 == ["NullCheck", get[1]]
                and call[3:] == [get[1], read[1]]
            )

        if not check(a, True) or not check(b, False):
            return m[0]
        return f"{pad}var rtReceiver = this.{field};\n{pad}var rtArgument = {arg}.{inner}();\n{pad}rtReceiver.{outer}(rtArgument);"

    matches = list(_RECEIVER.finditer(src))
    if len(matches) == 1 and _mask(src)[matches[0].start() : matches[0].end()] == matches[0][0]:
        return _RECEIVER.sub(sub, src)
    return src


def _toggle(name, module):
    # A lifted getter/setter pair can become one returning assignment. Only
    # substitute a reference at this site, never change a shared helper.
    if not module:
        return None
    matches = list(
        re.finditer(
            rf"^    public static function {name}\(\): Bool \{{\s+"
            rf"var ({_ID}): [\w.]+ = ({_PATH});\s+"
            rf"var ({_ID}): Bool = \2\.({_ID});\s+"
            r"\1\.\4 = !\3;\s+return !\3;\s+\}$",
            module,
            re.MULTILINE,
        )
    )
    if len(matches) != 1:
        return None
    m = matches[0]
    if _mask(module)[m.start() : m.end()] != m[0]:
        return None
    return f"function(): Bool {{ return {m[2]}.{m[4]} = !{m[2]}.{m[4]}; }}"


_SCALE = re.compile(
    rf"^( +)({_ID}\.(set_{_ID})\({_ID}\.(set_{_ID})\(Std.int\()({_ID} \* (\d+\.\d+))(\)\)\);)$", re.MULTILINE
)


def _scale(src, a, b):
    """Stage a pure scale before evaluating two checked receivers."""
    if "rtScale" in src or "Std.int(" not in src:
        return src
    matches = list(_SCALE.finditer(_mask(src)))
    if len(matches) != 1:
        return src
    m = matches[0]
    if src[m.start() : m.end()] != m[0]:
        return src

    def matches_order(lines, before):
        targets = [
            i
            for i, line_text in enumerate(lines)
            if line_text.startswith("Call2. ")
            and len(line_text.split(". ")) == 5
            and line_text.split(". ")[2].endswith("." + m[3])
        ]
        if len(targets) != 1 or targets[0] < 8:
            return False
        i = targets[0]
        rows = [line_text.split(". ") for line_text in lines[i - 8 : i + 1]]
        expected = ["ToSFloat", "Float", "Mul"]
        checks = ["NullCheck", "NullCheck"]
        if [r[0] for r in rows] != (expected + checks if before else checks + expected) + [
            "ToInt",
            "ToDyn",
            "Call2",
            "Call2",
        ]:
            return False
        if any(len(r) < 2 for r in rows):
            return False
        conv, lit, mul = rows[:3] if before else rows[2:5]
        first, second = rows[3:5] if before else rows[:2]
        cast, box, inner, outer = rows[5:]
        return (
            lit[2:] == [m[6]]
            and mul[2:] == [conv[1], lit[1]]
            and cast[2:] == [mul[1]]
            and box[2:] == [cast[1]]
            and len(inner) == 5
            and inner[2].endswith("." + m[4])
            and inner[3:] == [second[1], box[1]]
            and outer[3:] == [first[1], inner[1]]
        )

    if not (matches_order(a, True) and matches_order(b, False)):
        return src
    return src[: m.start()] + f"{m[1]}var rtScale = {m[5]};\n{m[1]}{m[2]}rtScale{m[7]}" + src[m.end() :]


def recover(src, orig, rebuilt, module=""):
    src = _setters(src, orig, rebuilt, module)
    src = _receiver(src, orig, rebuilt)
    return _scale(src, orig, rebuilt)
