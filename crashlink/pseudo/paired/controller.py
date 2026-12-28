"""Recover the lowering of inlined controller input checks."""

import re
from collections import Counter
from typing import NamedTuple


_IDENT = r"[A-Za-z_]\w*"
_REG = r"r\d+"
_GATE = rf"(?P<parent>{_IDENT})\.mode & tool\.Controller\.ENABLE_KEY != 0 && (?P<key>{_IDENT}) >= 0"
_CALL = r"(?P<call>hxd\.Key\.(?P<kind>isDown|isPressed|isReleased)\((?P=key)\))"
_STATEMENT = re.compile(
    rf"^(?P<indent> +)if \({_GATE}\) {{\n"
    rf"(?P=indent)    (?P<out>{_IDENT}) = {_CALL};\n"
    r"(?P=indent)} else {\n(?P=indent)    (?P=out) = false;\n(?P=indent)}$",
    re.M,
)
_EXPRESSION = re.compile(
    rf"^(?P<indent> +)(?P<prefix>(?:var )?{_IDENT}(?:: Bool)? = )\({_GATE} \? {_CALL} : false\);$",
    re.M,
)
_RETURN = re.compile(
    rf"^(?P<indent> +)if \({_GATE}\) {{\n(?P=indent)    return {_CALL};\n"
    r"(?P=indent)}\n(?P=indent)return false;$",
    re.M,
)
_KEY_OPS = re.compile(
    rf"^GetGlobal\. (?P<cls>{_REG})\. global\[tool\.\$Controller\]\n"
    rf"Field\. (?P<mask>{_REG})\. (?P=cls)\. 6\n"
    rf"And\. (?P<mode>{_REG})\. (?P=mode)\. (?P=mask)\n"
    r"Int\. (?P=mask)\. 0\nJEq\. (?P=mode)\. (?P=mask)\. (?P<skip>[246])\n"
    r"Int\. (?P=mask)\. 0\n"
    rf"(?P<sign>JSGte|JSLt)\. (?P<key>{_REG})\. (?P=mask)\. (?P<sign_skip>[24])\n"
    rf"(?:(?P<false_first>Bool\. {_REG}\. False\n(?:JAlways\. 1|Ret\. {_REG})\n))?"
    rf"Call1\. (?P<out>{_REG})\. hxd\.\$Key\.(?P<kind>isDown|isPressed|isReleased)\. (?P=key)$",
    re.M,
)
_LOCK = re.compile(
    rf"^(?P<indent> +)if \(!(?P<access>{_IDENT})\.manualLock && !(?P=access)\.parent\.isLocked && "
    r"\((?P=access)\.parent\.exclusiveId == null \|\| (?P=access)\.parent\.exclusiveId == (?P=access)\.id\) && "
    r"!\(Sys\.time\(\) < (?P=access)\.parent\.suspendTimer\)\) {$",
    re.M,
)
# Follow the literal's register through the lock to the first binding bounds check.
_ACTION_OPS = re.compile(
    rf"^Int\. (?P<action>{_REG})\. (?P<number>\d+)\nNullCheck\. (?P<access>{_REG})\n"
    rf"Field\. (?P<flag>{_REG})\. (?P=access)\. 2\nJTrue\. (?P=flag)\. \d+\n"
    rf"Field\. (?P<parent>{_REG})\. (?P=access)\. 0\nNullCheck\. (?P=parent)\n"
    r"Field\. (?P=flag)\. (?P=parent)\. 7\nJTrue\. (?P=flag)\. \d+\n"
    r"Field\. (?P=parent)\. (?P=access)\. 0\nNullCheck\. (?P=parent)\n"
    rf"Field\. (?P<exclusive>{_REG})\. (?P=parent)\. 2\nJNull\. (?P=exclusive)\. 5\n"
    r"Field\. (?P=parent)\. (?P=access)\. 0\nNullCheck\. (?P=parent)\n"
    rf"Field\. (?P=exclusive)\. (?P=parent)\. 2\nField\. (?P<id>{_REG})\. (?P=access)\. 1\n"
    r"JNotEq\. (?P=exclusive)\. (?P=id)\. \d+\n"
    rf"Call0\. (?P<time>{_REG})\. std\.sys_time\n"
    r"Field\. (?P=parent)\. (?P=access)\. 0\nNullCheck\. (?P=parent)\n"
    rf"Field\. (?P<timer>{_REG})\. (?P=parent)\. 6\nJSLt\. (?P=time)\. (?P=timer)\. \d+\n"
    r"Field\. (?P=parent)\. (?P=access)\. 0\nNullCheck\. (?P=parent)\n"
    rf"Call1\. (?P<bindings>{_REG})\. tool\.Controller\.get_bindings\. (?P=parent)\n"
    rf"NullCheck\. (?P=bindings)\nField\. (?P<array>{_REG})\. (?P=bindings)\. [0-5]\n"
    rf"NullCheck\. (?P=array)\nField\. (?P<length>{_REG})\. (?P=array)\. 0\n"
    r"JULt\. (?P=action)\. (?P=length)\. 2$",
    re.M,
)
_MOVE_OUT = re.compile(rf"\nMov\. ({_REG})\. ({_REG})\n")
_SECONDARY = re.compile(
    rf"^(?P<indent> +)if \(!{_IDENT}\) {{\n"
    rf"(?P=indent)    (?:var )?{_IDENT}(?:: Int)? = {_IDENT}\.get_bindings\(\)\.secondary\[\w+\];\n"
    rf"(?P=indent)    if \([^\n]+\) {{\n(?P=indent)        (?P<out>{_IDENT}) = false;\n"
    r"(?P=indent)    } else {\n"
    r"(?P=indent)        (?P=out) = hxd\.Key\.\w+\(\w+\);\n(?P=indent)    }\n"
    r"(?P=indent)} else {\n(?P=indent)    (?P=out) = true;\n(?P=indent)}\n"
    r"(?P=indent)if \(!(?P=out)\) {",
    re.M,
)


class _KeyBranch(NamedTuple):
    kind: str
    disabled_first: bool
    output: str
    joined_into: str | None


def _keys(text):
    for m in _KEY_OPS.finditer(text):
        flipped = m["false_first"] is not None
        jumps = m["sign"], m["skip"], m["sign_skip"]
        if flipped and jumps != ("JSGte", "2", "2"):
            continue
        if not flipped and jumps not in (("JSLt", "4", "2"), ("JSLt", "6", "4")):
            continue
        move = _MOVE_OUT.match(text, m.end()) if flipped else None
        yield _KeyBranch(m["kind"], flipped, m["out"], move[1] if move and move[2] == m["out"] else None)


def _word(name):
    return re.compile(rf"\b{name}\b")


def _narrow(src, name, typ, init_pattern):
    decl = re.compile(rf"^ +var {name}: {re.escape(typ)};\n", re.M)
    assign = re.compile(rf"^( +){name} = ({init_pattern});$", re.M)
    d, a = list(decl.finditer(src)), list(assign.finditer(src))
    if len(d) != 1 or len(a) != 1 or d[0].end() > a[0].start():
        return src
    d, a = d[0], a[0]
    # A field such as access.parent does not read the local named parent.
    token = re.compile(rf"(?<!\.)\b{name}\b")
    if token.search(src, 0, d.start()) or token.search(src, d.end(), a.start()):
        return src
    end = re.compile(rf"^ {{0,{len(a[1]) - 1}}}[^ \n]", re.M).search(src, a.end())
    if end and token.search(src, end.start()):
        return src
    return src[: d.start()] + src[d.end() : a.start()] + f"{a[1]}var {name}: {typ} = {a[2]};" + src[a.end() :]


def _keyboard(src, old, new):
    original, rebuilt = list(_keys(old)), list(_keys(new))
    if [branch.kind for branch in original] != [branch.kind for branch in rebuilt]:
        return src, set()
    # Pair only when the ordered key calls and the enabled-first source sites agree.
    positive = [i for i, branch in enumerate(rebuilt) if not branch.disabled_first]
    if not any(original[i].disabled_first for i in positive):
        return src, set()
    matches = sorted(
        (m for pattern in (_STATEMENT, _EXPRESSION, _RETURN) for m in pattern.finditer(src)),
        key=lambda m: m.start(),
    )
    if [m["kind"] for m in matches] != [rebuilt[i].kind for i in positive]:
        return src, set()

    # A shared join can reuse the secondary test's register in one arm but use
    # a different register in another. Scope both tests around their own arm.
    shared_joins = {
        b.joined_into
        for a, b in zip(original, original[1:])
        if a.kind == b.kind and a.output == b.output and b.joined_into not in (None, a.output)
    }
    parents, locals_, drops, secondary = set(), set(), set(), set()
    for m, i in reversed(list(zip(matches, positive))):
        branch = original[i]
        if not branch.disabled_first:
            continue
        parent, key, call = m["parent"], m["key"], m["call"]
        disabled = f"{parent}.mode & tool.Controller.ENABLE_KEY == 0 || {key} < 0"
        expr = f"({disabled} ? false : {call})"
        start, end = m.span()
        if m.re is _RETURN:
            pad = m["indent"]
            replacement = f"{pad}if ({disabled}) {{\n{pad}    return false;\n{pad}}}\n{pad}return {call};"
        elif m.re is _STATEMENT:
            pad, out = m["indent"], m["out"]
            copy = re.compile(rf"\n{pad}({_IDENT}) = {out};").match(src, end)
            single_use = len(_word(out).findall(src)) == 4 and re.search(
                rf"^ +var {out}: Bool;$", src[:start], re.M
            )
            key_binding = re.compile(
                rf"(?:var )?{key}(?:: Int)? = {parent}\.get_bindings\(\)\.primary\[\w+\];"
            )
            prior_line = src[src.rfind("\n", 0, start - 1) + 1 : start].strip()
            immediate_test = src.startswith(f"\n{pad}if (!{out}) {{", end)
            # A value expression keeps the branch result separate from its destination.
            if branch.joined_into and copy and single_use:
                replacement = f"{pad}{copy[1]} = {expr};"
                end = copy.end()
                drops.add(out)
            elif single_use and immediate_test and key_binding.fullmatch(prior_line):
                replacement = f"{pad}var {out}: Bool = {expr};"
                drops.add(out)
            else:
                next_branch = original[i + 1] if i + 1 < len(original) else None
                if (
                    next_branch
                    and next_branch.kind == branch.kind
                    and next_branch.joined_into in shared_joins
                ):
                    secondary.add(out)
                replacement = (
                    f"{pad}if ({disabled}) {{\n{pad}    {out} = false;\n"
                    f"{pad}}} else {{\n{pad}    {out} = {call};\n{pad}}}"
                )
        else:
            pad, prefix = m["indent"], m["prefix"]
            local = re.fullmatch(rf"var ({_IDENT}): Bool = ", prefix)
            copy = re.compile(rf"\n{pad}({_IDENT}) = {local[1]};").match(src, end) if local else None
            if branch.joined_into and local and copy and len(_word(local[1]).findall(src)) == 2:
                replacement = f"{pad}{copy[1]} = {expr};"
                end = copy.end()
            else:
                replacement = pad + prefix + expr + ";"
        src = src[:start] + replacement + src[end:]
        if m.re is not _RETURN:
            locals_.add(key)
        parents.add(parent)
    for out in drops:
        src = re.sub(rf"^ +var {out}: Bool;\n", "", src, count=1, flags=re.M)
    for key in locals_:
        # Only the initializer and the two reads in the gate may use the slot.
        if len(_word(key).findall(src)) == 4:
            src = _narrow(src, key, "Int", rf"{_IDENT}\.get_bindings\(\)\.(?:primary|secondary|third)\[\w+\]")
    # A secondary and tertiary test can share one temporary while their join
    # lives in a different register. Don't keep the secondary live across arms.
    scoped = set()
    for m in reversed(list(_SECONDARY.finditer(src))):
        out = m["out"]
        if out not in secondary or len(_word(out).findall(src)) != 5:
            continue
        decl = re.search(rf"^ +var {out}: Bool;\n", src[: m.start()], re.M)
        if decl:
            src = src[: m.start()] + f"{m['indent']}var {out}: Bool;\n" + src[m.start() :]
            scoped.add(out)
    for out in scoped:
        src = re.sub(rf"^ +var {out}: Bool;\n", "", src, count=1, flags=re.M)
    return src, parents


def _actions(src, old, new):
    wanted = Counter(m["number"] for m in _ACTION_OPS.finditer(old))
    wanted.subtract(m["number"] for m in _ACTION_OPS.finditer(new))
    if not any(n > 0 for n in wanted.values()):
        return src
    candidates = []
    for lock in _LOCK.finditer(src):
        pad = lock["indent"]
        end = re.compile(rf"^{pad}}}", re.M).search(src, lock.end())
        if not end:
            continue
        body = src[lock.end() : end.start()]
        parent = re.search(
            rf"^{pad}    (?:var )?({_IDENT})(?:: tool\.Controller)? = {lock['access']}\.parent;$", body, re.M
        )
        if not parent or _LOCK.search(body):
            continue
        refs = re.compile(
            rf"(?<![\w.]){parent[1]}\.(?:get_bindings\(\)\.(?P<field>pad[ABC]|primary|secondary|third)\[(?P<index>\d+)\]"
            rf"|defaultInputsForDir\((?P<direction>\d+)\))"
        )
        refs_found = list(refs.finditer(body))
        numbers = {r["index"] or r["direction"] for r in refs_found}
        fields = {r["field"] for r in refs_found}
        if len(numbers) == 1 and {"padA", "padB", "padC", "primary", "secondary", "third"} <= fields:
            candidates.append((lock, end.start(), refs, numbers.pop()))
    counts = Counter(row[3] for row in candidates)
    for lock, end, refs, number in reversed(candidates):
        if counts[number] != wanted[number]:
            continue
        name = f"rtInputAction{lock.start()}"
        if _word(name).search(src):
            continue
        body = refs.sub(lambda ref: ref[0][: -len(number) - 1] + name + ref[0][-1], src[lock.end() : end])
        decl = f"{lock['indent']}var {name}: Int = {number};\n"
        src = src[: lock.start()] + decl + lock[0] + body + src[end:]
    return src


def recover(src, orig, rebuilt, pseudo):
    if not orig or not rebuilt or "tool.Controller.ENABLE_KEY" not in src:
        return src
    old, new = "\n".join(orig), "\n".join(rebuilt)
    src = _actions(src, old, new)
    src, parents = _keyboard(src, old, new)
    for name in parents:
        if name != "this":
            src = _narrow(src, name, "tool.Controller", rf"{_IDENT}\.parent")
    return src
