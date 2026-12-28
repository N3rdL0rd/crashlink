"""Fold inlined input queries back into calls on their access object.

An action query tests a lock, three pad bindings and three key bindings, and an
axis query repeats that for two directions before it sums the analog sticks.
Haxe expands each one at its call site. The original keeps two traces that the
expanded source loses: the action number stays in a register, and all key tests
are nested inside the failed pad tests.

The target project must declare the queries as `inline`. Rebuild and compare
every proposal.
"""

import re

from .skills import _QUOTED

_ID = r"[A-Za-z_]\w*"
_PATH = rf"{_ID}(?:\.{_ID})*"
_BINDINGS = ("padA", "padB", "padC", "primary", "secondary", "third")
_LOCK = re.compile(
    rf"^(?P<i> +)if \(!(?P<a>{_PATH})\.manualLock && !(?P=a)\.parent\.isLocked && "
    rf"\((?P=a)\.parent\.exclusiveId == null \|\| (?P=a)\.parent\.exclusiveId == (?P=a)\.id\) && "
    rf"!\(Sys\.time\(\) < (?P=a)\.parent\.suspendTimer\)\) \{{\n",
    re.M,
)


def _mask(src):
    return _QUOTED.sub(lambda m: '"' + "_" * (len(m[0]) - 2) + '"', src)


def _block_end(masked, start):
    depth = 0
    for m in re.compile(r"[{}]").finditer(masked, start):
        depth += 1 if m[0] == "{" else -1
        if depth < 0:
            return m.start()
    return None


def _constant(name, *scopes):
    """The literal a local was declared with, so the call can take it directly."""
    if re.fullmatch(r"-?\d+", name):
        return name
    for scope in scopes:
        if declared := re.search(rf"\bvar {name}: Int = (-?\d+);", scope):
            return declared[1]
    return name if re.fullmatch(_PATH, name) else None


def _count(body, name):
    return len(re.findall(rf"\.{name}\b(?=\[)", body))


def _button(body, before):
    """`isDown(action)` or `isPressed(action)`, optionally with the direction defaults."""
    actions = set(re.findall(rf"\.(?:{'|'.join(_BINDINGS)})\[([^\]]+)\]", body))
    tests = set(re.findall(r"\.padIs(\w+)\(", body)) | set(re.findall(r"\bhxd\.Key\.is(\w+)\(", body))
    defaults = len(re.findall(r"\bdefaultInputsForDir\(", body))
    if len(actions) != 1 or len(tests) != 1 or defaults not in (0, 2):
        return None
    if any(_count(body, name) != 1 for name in _BINDINGS):
        return None
    action = _constant(actions.pop(), body, before)
    return action and f"is{tests.pop()}{'Dir' if defaults else ''}({action})"


def _axis(body, result):
    """`axisValue(negative, positive, sticks, deadZone, scale)`."""
    if any(_count(body, name) != 2 for name in _BINDINGS):
        return None
    target = re.escape(result)
    actions = re.findall(r"\.primary\[([^\]]+)\]", body)
    back = re.search(rf"^ +{target} = -1\.0 \* ({_PATH});", body, re.M)
    forward = back and re.compile(rf"^ +{target} = (?:1\.0 \* )?({_PATH});", re.M).search(body, back.end())
    sticks = re.findall(rf"\bfor \({_ID} in ({_PATH})\) \{{", body)
    limits = re.findall(rf"\bif \(({_PATH}) == null\) \{{\n +{_ID} = -1\.0;", body)
    limits += re.findall(rf"\(({_PATH}) == null \? -1\.0", body)
    if not back or not forward or back[1] != forward[1] or len(sticks) != 1 or len(limits) != 1:
        return None
    numbers = [_constant(a, body) for a in actions]
    if len(numbers) != 2 or not all(n and re.fullmatch(r"-?\d+", n) for n in numbers):
        return None
    return f"axisValue({numbers[0]}, {numbers[1]}, {sticks[0]}, {limits[0]}, {back[1]})"


def fold(src):
    at = 0
    while m := _LOCK.search(src, at):
        at = m.end()
        masked = _mask(src)
        end = _block_end(masked, m.end())
        if end is None:
            break
        pad = m["i"]
        locked = re.compile(rf"\}} else \{{\n +(?P<r>{_PATH}) = (?P<v>false|0\.0);\n{pad}\}}").match(src, end)
        if not locked:
            continue
        body, before, result = src[m.end() : end], src[: m.start()], locked["r"]
        call = _button(body, before) if locked["v"] == "false" else _axis(body, result)
        if not call:
            continue
        kind = "Bool" if locked["v"] == "false" else "Float"
        declared = None
        for declared in re.finditer(rf"^{pad}var {re.escape(result)}: {kind};\n", before, re.M):
            pass
        # Joining the declaration is only possible while nothing reads it in between.
        if declared and not re.search(
            rf"(?<![\w.]){re.escape(result)}\b", masked[declared.end() : m.start()]
        ):
            before = before[: declared.start()] + before[declared.end() :]
            text = f"{pad}var {result}: {kind} = {m['a']}.{call};"
        else:
            text = f"{pad}{result} = {m['a']}.{call};"
        src = before + text + src[locked.end() :]
        at = len(before) + len(text)
    return src


def recover(src, orig, rebuilt, pseudo):
    """Propose input queries while the rebuilt method still differs."""
    if ".manualLock" not in src or not orig or orig == rebuilt:
        return src
    return fold(src)
