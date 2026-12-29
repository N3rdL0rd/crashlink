"""Fold inlined spine animation state bodies back into calls.

`AnimationState.setAnimationByName` and the event queue it drives are inline in
the runtime, so every call site holds a copy of the whole chain: the track
lookup, the queue pushes, the new track entry and the drain loop. Written out by
hand, the copy fixes receiver reads and branch joins that the original compiler
chose itself. The call restores them.

A copy is recognised by its effects: the calls, field writes, literals and jumps
it performs, in order. Temporaries, loop spellings and casts differ between
copies and do not count. Anything else inside the region refuses the fold.

The target project must declare these methods as `inline`. Rebuild and compare
every proposal.
"""

import re

from .skills import _QUOTED

_ID = r"[A-Za-z_]\w*"
_PATH = rf"{_ID}(?:\.{_ID})*"
_QUEUE = "spine.AnimationState.EventQueue"
_ENTRY = "spine.AnimationState.TrackEntry"
_TOKEN = re.compile(
    r'"(?:[^"\\\n]|\\.)*"|(?<![\w.])-?\d+(?:\.\d+)?\b|\b(?:true|false|break|continue|return|throw)\b'
    r"|\bnew [\w.]+|\.\w+(?=\s*\()|\.\w+(?=\s*(?:\[[^\]\n]*\]\s*)?(?:[-+*/|&]?=(?!=)))"
)


def _signature(text):
    return tuple(
        re.findall(
            r'"[^"]*"|[^\s"]+', text.replace("IAE", "new:spine.support.error.IllegalArgumentException")
        )
    )


_SET_ANIMATION = _signature("""
    .findAnimation NAME throw IAE "Animation not found: " NAME throw IAE "animation cannot be null." true
    0 0 1 .splice 1 1 1 1 1
    -1.0 0 .push 1 .push .push 2 .push .animationsChanged true
    .push 3 .push .next false .push 3 .push .next
    .obtain .trackIndex 0 .animation .loop LOOP .eventThreshold 0.0 .attachmentThreshold 0.0
    .drawOrderThreshold 0.0 .animationStart 0.0 .animationEnd .getDuration .animationLast -1.0
    .nextAnimationLast -1.0 .delay 0.0 .trackTime 0.0 .trackLast -1.0 .nextTrackLast -1.0
    .trackEnd 999999999.0 .timeScale 1.0 .alpha 1.0 .interruptAlpha 1.0 .mixTime 0.0
    throw IAE "from cannot be null." throw IAE "to cannot be null."
    .a1 .a2 .get .getHashCode .equals break .mixDuration
    0 0 1 .splice 1 1 1 1 1
    0 .push 1 .push .mixingFrom .mixTime 0.0 0.0 .interruptAlpha .int .min 1.0 .int .splice 0
    .push 0 .push .animationsChanged true
""")
_DRAIN = _signature("""
    .drainDisabled true 1 true
    0 .start .start
    1 .interrupt .interrupt
    2 .end .end .dispose .dispose .free
    3 .dispose .dispose .free
    4 .complete .complete
    5 2 .event .event
    2 .splice 0 .drainDisabled false
""")


def _tokens(lines):
    text = "".join(line.strip() + "\n" for line in lines)
    # A literal pushed through a temporary.
    text = re.sub(
        rf"^(?:var )?({_ID})(?:: Int)? = (\d+);\n((?:var {_ID}: [^\n;]+;\n)*)({_PATH}\.push\()\1\)",
        r"\3\4\2)",
        text,
        flags=re.M,
    )
    text = re.sub(rf"\bvar {_ID}(?:: [^=;\n]+)?;\n", "", text)
    text = re.sub(rf"\bvar ({_ID})(?:: [^=;\n]+)? = ", r"\1 = ", text)
    text = re.sub(rf"^{_ID} = -?\d+(?:\.\d+)?;\n", "", text, flags=re.M)
    # The loop spellings.
    text = re.sub(rf"\bfor \({_ID} in [^\n]+\) \{{", "", text)
    text = re.sub(r"\bif \([\w.]+ >= [\w.]+\) \{\nbreak;\n\}", "", text)
    text = text.replace("while (true) {", "")
    # `splice` or grow, with the branches swapped.
    text = re.sub(
        rf"if \(!\((?P<n>{_ID}) > 1\)\) \{{\n(?P<grow>if \((?P=n) < 1\) \{{\n[^\n]+\n\}}\n)\}} else \{{\n"
        rf"(?P<cut>[^\n]+\n)\}}",
        r"if (\g<n> > 1) {\n\g<cut>} else {\n\g<grow>}",
        text,
    )
    return tuple(
        t.replace("new ", "new:", 1) if t.startswith("new ") else t
        for t in _TOKEN.findall(text)
        if t != ".tracks"
    )


def _mask(src):
    return _QUOTED.sub(lambda m: '"' + "_" * (len(m[0]) - 2) + '"', src)


def _dead(name, tail):
    """Whether nothing in `tail` reads the value `name` held before it."""
    found = re.search(rf"(?<![\w.]){name}\b", tail)
    if not found:
        return True
    head = tail[tail.rfind("\n", 0, found.start()) + 1 : found.start()]
    if re.fullmatch(r" *(?:var |for \()", head):
        return True
    rest = tail[found.end() : tail.find("\n", found.end())]
    return bool(re.fullmatch(r" *", head) and re.match(r" = ", rest) and not re.search(rf"\b{name}\b", rest))


def _locals(block):
    names = re.findall(rf"\bvar ({_ID})\b", block) + re.findall(rf"^ +({_ID}) = ", block, re.M)
    return set(names)


def _replace(src, start, end, text, names):
    """Replace `src[start:end]`, then drop declarations only the old text used.

    Returns the new source and the position behind the replacement in it.
    """
    src, at = src[:start] + text + src[end:], start + len(text)
    for name in sorted(names):
        declared = re.search(rf"^ +var {name}: [^=;\n]+;\n", src, re.M)
        if declared and len(re.findall(rf"(?<![\w.]){name}\b", _mask(src))) == 1:
            src = src[: declared.start()] + src[declared.end() :]
            if declared.start() < at:
                at -= len(declared[0])
    return src, at


def _close(src, opening, indent):
    """The end of the line closing the block that the line at `opening` opens."""
    closing = re.compile(rf"^{indent}\}}$", re.M).search(src, opening)
    return closing and closing.end()


_FIND = re.compile(
    rf"^(?P<i> +)(?:var {_ID}: spine\.Animation = |{_ID} = )(?P<s>{_ID})\.data\.skeletonData\."
    rf'findAnimation\((?P<name>"(?:[^"\\\n]|\\.)*")\);$',
    re.M,
)


def _receiver(src, at, state, indent):
    """Where the state local of a lookup is assigned, and the expression it holds."""
    assigned = None
    for assigned in re.finditer(
        rf"^{indent}(?:var {state}: spine\.AnimationState = |{state} = )(?P<e>[^\n]+);\n", src[:at], re.M
    ):
        pass
    if not assigned:
        return None
    # Only declarations and reads of the state may sit between the two.
    between = src[assigned.end() : at]
    plain = rf"{indent}(?:var {_ID}: [\w.]+;|(?:var {_ID}: [\w.]+ = |{_ID} = ){state}\.data;)\n"
    return assigned if re.fullmatch(rf"(?:{plain})*", between) else None


def _set_animation(src):
    at = 0
    while m := _FIND.search(src, at):
        at = m.end()
        indent, state = m["i"], m["s"]
        assigned = _receiver(src, m.start(), state, indent)
        drain = re.compile(rf"^{indent}if \(!{_ID}\.drainDisabled\) \{{$", re.M).search(src, m.end())
        end = drain and _close(src, drain.end(), indent)
        if not assigned or not end:
            continue
        block = src[m.start() : end]
        loop = re.search(r"\.loop = (true|false);", block)
        if not loop:
            continue
        expected = tuple(
            m["name"] if t == "NAME" else loop[1] if t == "LOOP" else t for t in (*_SET_ANIMATION, *_DRAIN)
        )
        if _tokens(block.split("\n")) != expected:
            continue
        names = _locals(src[assigned.start() : end])
        masked = _mask(src[end:])
        if not all(_dead(n, masked) for n in names - {state}):
            continue
        call = f"setAnimationByName(0, {m['name']}, {loop[1]});"
        if _dead(state, masked):
            text = f"{indent}{assigned['e']}.{call}"
            names.add(state)
        else:
            text = f"{assigned[0]}{indent}{state}.{call}"
        src, at = _replace(src, assigned.start(), end, text, names)
    return src


_DRAINING = re.compile(
    rf"^(?P<i> +)(?:var (?P<q>{_ID}): {_QUEUE} = |var (?P<r>{_ID}): {_QUEUE};\n +(?P=r) = )"
    rf"(?P<x>{_PATH})\.queue;\n(?P=i)if \(!(?:(?P=q)|(?P=r))\.drainDisabled\) \{{$",
    re.M,
)


def _drain(src):
    at = 0
    while m := _DRAINING.search(src, at):
        at = m.end()
        end = _close(src, m.end(), m["i"])
        if not end or _tokens(src[m.start() : end].split("\n")) != _DRAIN:
            continue
        names = _locals(src[m.start() : end])
        if not all(_dead(n, _mask(src[end:])) for n in names):
            continue
        text = f"{m['i']}{m['x']}.queue.drain();"
        src, at = _replace(src, m.start(), end, text, names)
    return src


# A read of a queue member into a temporary that nothing needs.
_COPY = rf"(?:(?P=i)(?:var {_ID}: [^\n;=]+;|(?:var {_ID}: [^\n;=]+ = |{_ID} = )(?P=q)\.{{field}});\n)*"
_PUSH = re.compile(
    rf"^(?P<i> +)(?:var (?P<q>{_ID}): {_QUEUE};\n(?P=i)(?P=q) = |var (?P<p>{_ID}): {_QUEUE} = |(?P<a>{_ID}) = )"
    rf"(?P<x>{_PATH})\.queue;\n",
    re.M,
)
_QUEUE_METHODS = {
    "0": ("start", True),
    "1": ("interrupt", False),
    "2": ("end", True),
    "3": ("dispose", False),
    "4": ("complete", False),
    "5": ("event", False),
}


def _push(src):
    at = 0
    while m := _PUSH.search(src, at):
        at = m.end()
        queue = m["q"] or m["p"] or m["a"]
        i = m["i"]
        skip = rf"(?:{i}(?:var {_ID}: [^\n;=]+;|(?:var {_ID}: [^\n;=]+ = |{_ID} = ){queue}\.objects);\n)*"
        push = rf"{i}{queue}\.objects\.push\(([^\n]+)\);\n"
        kind = re.compile(skip + push).match(src, m.end())
        if not kind or kind[1] not in _QUEUE_METHODS:
            continue
        method, changes = _QUEUE_METHODS[kind[1]]
        arguments, end = [], kind.end()
        for _ in range(2 if method == "event" else 1):
            found = re.compile(skip + push).match(src, end)
            if not found:
                break
            arguments.append(found[1])
            end = found.end()
        else:
            if changes:
                flag = re.compile(
                    rf"(?:{i}(?:var {_ID}: spine\.AnimationState;|(?:var {_ID}: spine\.AnimationState = |{_ID} = )"
                    rf"{queue}\.AnimationState_this);\n)*{i}{queue}\.AnimationState_this\.animationsChanged = true;\n"
                ).match(src, end)
                if not flag:
                    continue
                end = flag.end()
            names = _locals(src[m.start() : end])
            if not all(_dead(n, _mask(src[end:])) for n in names):
                continue
            text = f"{i}{m['x']}.queue.{method}({', '.join(arguments)});\n"
            src, at = _replace(src, m.start(), end, text, names)
    return src


_DISPOSE = re.compile(
    rf"^(?P<i> +)(?:var (?P<v>{_ID}): {_ENTRY} = |var (?P<w>{_ID}): {_ENTRY};\n +(?P=w) = )"
    rf"(?P<e>{_PATH})\.next;\n"
    rf"(?P=i)while \((?P<c>{_ID}) != null\) \{{\n"
    rf"(?P=i) +(?P<x>{_PATH})\.queue\.dispose\((?P=c)\);\n"
    rf"(?P=i) +(?P=c) = (?P=c)\.next;\n"
    rf"(?P=i)\}}\n"
    rf"(?P=i)(?P=e)\.next = null;\n",
    re.M,
)


def _dispose(src):
    at = 0
    while m := _DISPOSE.search(src, at):
        at = m.end()
        name = m["v"] or m["w"]
        if m["c"] != name or not _dead(name, _mask(src[m.end() :])):
            continue
        text = f"{m['i']}{m['x']}.disposeNext({m['e']});\n"
        src, at = _replace(src, m.start(), m.end(), text, {name})
    return src


# A statement assigning the result in both branches, or one `if` expression.
_EXPAND = re.compile(
    rf"^(?P<i> +)(?:var (?P<d>{_ID}): {_ENTRY};\n(?P=i))?(?P<value>var {_ID}: {_ENTRY} = )?"
    rf"if \((?P<index>{_PATH}|\d+) < (?P<x>{_PATH})\.tracks\.length\) \{{\n"
    rf" +(?:(?P<r>{_ID}) = )?(?P=x)\.tracks\[(?P=index)\];\n"
    rf"(?P=i)\}} else \{{\n"
    rf"(?P<body>(?:(?P=i) +[^\n]*\n)+?)"
    rf"(?P=i)\}};?\n",
    re.M,
)


def _grows(body, x, index, result):
    """Whether `body` resizes `x.tracks` to `index + 1` and yields null."""
    text = "".join(line.strip() + "\n" for line in body.split("\n") if line.strip())
    text = re.sub(rf"\bvar ({_ID}): [^=;\n]+;\n\1 = ", r"var \1 = ", text)
    size = rf"(?:var )?(?P<n>{_ID})(?:: Int)? = {re.escape(index)} \+ 1;\n"
    found = re.fullmatch(
        rf"var (?P<t>{_ID})(?:: [^=;\n]+)? = (?:cast )?{re.escape(x)}\.tracks;\n{size}"
        rf"(?:var )?(?P<l>{_ID})(?:: Int)? = (?P=t)\.length;\n"
        rf"if \((?P=n) < (?P=l)\) \{{\n(?P=t)\.splice\((?P=n), (?P=n) - (?P=l)\);\n\}} else \{{\n"
        rf"if \((?P=l) < (?P=n)\) \{{\n(?P=t)\[(?P=n) - 1\] = null;\n\}}\n\}}\n{result}null;\n",
        text,
    )
    return bool(found)


def _expand(src):
    at = 0
    while m := _EXPAND.search(src, at):
        at = m.end()
        result, head = m["r"], m["i"]
        if bool(m["value"]) == bool(result):
            continue
        if not _grows(m["body"], m["x"], m["index"], f"{result} = " if result else ""):
            continue
        names = _locals(m["body"]) - {result}
        if not all(_dead(n, _mask(src[m.end() :])) for n in names):
            continue
        call = f"{m['x']}.expandToIndex({m['index']});\n"
        if m["value"]:
            text = f"{head}{m['value']}{call}"
        elif m["d"] == result:
            text = f"{head}var {result}: {_ENTRY} = {call}"
        else:
            keep = f"var {m['d']}: {_ENTRY};\n{head}" if m["d"] else ""
            text = f"{head}{keep}{result} = {call}"
        src, at = _replace(src, m.start(), m.end(), text, names)
    return src


_SET_CURRENT = re.compile(
    rf"^(?P<i> +)(?:var (?P<from>{_ID}): {_ENTRY} = |(?P<other>{_ID}) = )(?P<x>{_PATH})\.expandToIndex"
    rf"\((?P<index>{_PATH}|\d+)\);\n"
    rf"(?P=i)(?P=x)\.tracks\[(?P=index)\] = (?P<e>{_ID});\n"
    rf"(?P=i)if \((?P<f>{_ID}) != null\) \{{\n"
    rf"(?P=i) +(?P=x)\.queue\.interrupt\((?P=f)\);\n"
    rf"(?P=i) +(?P=e)\.mixingFrom = (?P=f);\n"
    rf"(?P=i) +(?P=e)\.mixTime = 0\.0;\n"
    rf"(?P=i) +if \((?P=f)\.mixingFrom != null && (?P=f)\.mixDuration > 0\.0\) \{{\n"
    rf"(?:(?P=i) +var (?P<mix>{_ID}): Float = (?P=f)\.mixTime / (?P=f)\.mixDuration;\n)?"
    rf"(?P=i) +(?P=e)\.interruptAlpha \*= Std\.int\(Math\.min\(1\.0, Std\.int\((?(mix)(?P=mix)|(?P=f)\.mixTime / "
    rf"(?P=f)\.mixDuration)\)\)\);\n"
    rf"(?P=i) +\}}\n"
    rf"(?P<rotation>(?:(?P=i) +(?:var )?{_ID}(?:: Array<Float>)?(?: = [^\n]+)?;\n){{1,2}})"
    rf"(?P=i) +\(cast (?P<t>{_ID})\.splice\(0, (?P=t)\.length\) : Array<Float>\);\n"
    rf"(?P=i)\}}\n"
    rf"(?P=i)(?P=x)\.queue\.start\((?P=e)\);\n",
    re.M,
)


def _set_current(src):
    at = 0
    while m := _SET_CURRENT.search(src, at):
        at = m.end()
        name = m["from"] or m["other"]
        if m["f"] != name or f"{name}.timelinesRotation;" not in m["rotation"]:
            continue
        names = _locals(m[0])
        if not all(_dead(n, _mask(src[m.end() :])) for n in names):
            continue
        text = f"{m['i']}{m['x']}.setCurrent({m['index']}, {m['e']}, true);\n"
        src, at = _replace(src, m.start(), m.end(), text, names)
    return src


def fold(src):
    if ".findAnimation(" in src:
        src = _set_animation(src)
    if ".drainDisabled" in src:
        src = _drain(src)
    if ".objects.push(" in src:
        src = _dispose(_push(src))
    if ".tracks" in src:
        src = _set_current(_expand(src))
    return src


def recover(src, orig, rebuilt, pseudo):
    """Propose animation state calls while the rebuilt method still differs."""
    if ".queue" not in src and "drainDisabled" not in src or not orig or orig == rebuilt:
        return src
    return fold(src)
