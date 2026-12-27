"""Apply paired source rules inside anonymous callbacks with literal trailing arguments.

The names of closure operands are lost in a normalized listing. Only descend
when the parent still aligns and the closure register feeds the expected call.
Recompile and compare every proposal independently, including its children.
"""

from collections import defaultdict
import re

from crashlink.pseudo.paired import paired
from crashlink.pseudo.paired.construction import _args
from crashlink.pseudo.refine import motion, motion2, tween
from crashlink.pseudo.refine.callbacks import _CALL, _adapters

from . import void_adapters


# A conditional argument was lifted out of a call. A staged arithmetic
# temporary can also move the last multiplication past the other operand.
_SCALED = re.compile(
    r"^( +)var (\w+): Float = ([\w.]+ \+ [\w.]+);\n"
    r"\1(\w+) = \((\([\w.]+ \+ [\w.]+\) \* [\d.]+) < \2 \* ([\d.]+) \? -1 : 1\);$",
    re.M,
)


def _order(s, a, b):
    x, y = (" ".join(op.partition(".")[0] for op in ops) for ops in (a, b))
    if x.count("NullCheck") != y.count("NullCheck") or x == y:
        return s
    if "Field Add Float Mul EnumField" in x and "Field Add Float Mul Float Mul JNotLt" in y:
        m = _SCALED.search(s)
        if m and len(re.findall(r"\b" + m[2] + r"\b", s)) == 2:
            s = s[: m.start()] + f"{m[1]}{m[4]} = (({m[3]}) * {m[6]} > {m[5]} ? -1 : 1);" + s[m.end() :]
    if (
        "rtTypedNull" in s
        or not re.match(r"EnumField NullCheck Field (?:EnumField )?NullCheck EnumField", x)
        or not re.search(r"JAlways (?:\w+ ){1,2}NullCheck ", y)
    ):
        return s
    # Preserve the typed null argument when folding single-use temporaries.
    typ = "(null : (Void -> Void))"
    folded = motion2._fold(s.replace(typ, "rtTypedNull"), True, False)
    # In a nullable slot Haxe implicitly boxes each branch. If the
    # reference boxes after the join, preserve the original Int context.
    if "JNotLt Int JAlways Int ToDyn Null Null CallN" in x:
        for branch in motion2._BRANCH.finditer(s):
            _, cond, name, yes, no = branch.groups()
            value = f"({cond} ? {yes} : {no})"
            if s.count(f"var {name}: Int;") == 1 and folded.count(value + ", rtTypedNull)") == 1:
                folded = folded.replace(value + ", rtTypedNull)", f"({value} : Int), rtTypedNull)")
    return folded.replace("rtTypedNull", typ)


def _dispatch(s, a, b):
    """Recover virtual dispatch from an earlier direct call on the same receiver."""
    if sum(op.startswith("CallMethod. ") for op in a) != 1 or any(op.startswith("CallMethod. ") for op in b):
        return s
    for before, after in zip(reversed(a), reversed(b)):
        if not before.startswith("CallMethod. "):
            continue
        virtual = re.fullmatch(r"CallMethod\. r\d+\. \d+\. \[(\d+), \d+, \d+, \d+\]", before)
        direct = re.fullmatch(r"Call4\. r\d+\. ([\w.]+)\.(\w+)\. (r\d+)\. r\d+\. r\d+\. r\d+", after)
        if not virtual or not direct:
            return s
        bases = {
            m[1] for op in a if (m := re.fullmatch(r"Call1\. r\d+\. ([\w.]+)\.\w+\. r" + virtual[1], op))
        }
        observed = {
            m[1] for op in b if (m := re.fullmatch(r"Call1\. r\d+\. ([\w.]+)\.\w+\. " + direct[3], op))
        }
        if len(bases) != 1 or bases != observed:
            return s
        declared = re.findall(r"\bvar (\w+): " + re.escape(direct[1]) + r" = ", s)
        if len(declared) != 1:
            return s
        name = declared[0]
        call = re.compile(r"^( +)" + name + r"\." + direct[2] + r"\(", re.M)
        if len(call.findall(s)) == 1:
            return call.sub(r"\1(" + name + " : " + bases.pop() + ")." + direct[2] + "(", s)
    return s


# Optional final callback stored directly in a field. The source contains
# bound static helpers around the getter and setter. Require both pairs of
# adapters to be visible in the child image before inlining them.
_BOUND = re.compile(
    r"^( +)if \((\w+) == null\) \{\n\1    (\w+) = null;\n\1} else \{\n"
    r"\1    \3 = \((__anon_\d+)\)\.bind\(\2(, _)?\);\n\1}$",
    re.M,
)


def _tail(s, original, trial):
    ops = original["ops"]
    if len(ops) < 3 or not ops[-2].startswith("SetThis. ") or not ops[-1].startswith("Ret. "):
        return s
    key = str(len(ops) - 3)
    x, y = (node["children"].get(key, {}) for node in (original, trial))
    if not x.get("digest") or not y.get("digest") or x["digest"] == y["digest"]:
        return s
    if not ops[-3].startswith("InstanceClosure. " + ops[-2].split(". ")[-1] + ". <none>. "):
        return s
    sites = list(re.finditer(r"^ +this\.\w+ = \(\) -> \{\n", s, re.M))
    if len(sites) != 1 or not s.rstrip().endswith("};\n}"):
        return s
    prefix, tail = s[: sites[0].end()], s[sites[0].end() :]
    bind = list(_BOUND.finditer(tail))
    if len(bind) != 2 or bind[0][5] or not bind[1][5] or len(x["children"]) != 4 or len(y["children"]) != 6:
        return s
    children = [y["children"][k] for k in sorted(y["children"], key=int)]
    for m, child in zip(bind, (children[2], children[5])):
        if not any("." + m[4] + ". " in op for op in child.get("ops", ())):
            return s
    g, h = bind
    adj = (
        tail[: g.start()]
        + g[0].replace("(" + g[4] + ").bind(" + g[2] + ")", "() -> cast(" + g[2] + "(), Float)")
        + tail[g.end() : h.start()]
        + f"{h[1]}{h[3]} = {h[2]};"
        + tail[h.end() :]
    )
    proposal = tween.recover(adj, x["ops"], y["ops"])
    return s if proposal == adj else prefix + proposal


def _unwrapped(s, left, right, signatures):
    """An adapter can hide another call-order difference in its target."""
    a, b = left["ops"], right["ops"]
    if len(left.get("children", {})) != 1 or len(right.get("children", {})) != 2:
        return s
    i = int(next(iter(left["children"])))
    if i + 4 not in _adapters(b) or a[: i + 1] != b[: i + 1]:
        return s
    raw = left["children"][str(i)]
    fn = right["children"].get(str(i), {})
    if not fn.get("digest") or not raw.get("digest") or fn["digest"] == raw["digest"]:
        return s
    for name, sites in _sites(a).items():
        if len(sites) != 1 or not sites[0] or sites[0][0] != str(i):
            continue
        matches = [m for m in _CALL.finditer(s) if m[2] and m[2].endswith("." + name)]
        if len(matches) != 1:
            continue
        start = matches[0].end()
        args, end = _args(s, start)
        if (
            len(args) != 3
            or args[1:] != [sites[0][1], "null"]
            or not args[0].startswith("function(): Void { ")
        ):
            continue
        callback = args[0]
        lo = s.index(callback, start, end)
        replacement = _repair(callback, raw, fn, signatures)
        return s[:lo] + replacement + s[lo + len(callback) :]
    return s


def _repair(arg: str, left: dict, right: dict, signatures) -> str:
    a, b = left["ops"], right["ops"]
    # An earlier pass may have emitted a one-line statement. Present it
    # to the line-oriented rules on a separate line, preserving its scope.
    text = (
        arg.replace("function(): Void { ", "function(): Void {\n    ", 1)
        if "\n" not in arg and arg.startswith("function(): Void { ")
        else arg
    )
    candidate = tween.recover(text, a, b)
    candidate, _ = paired.propose(candidate, a, b, "", signatures)
    for rule in (motion, motion2):
        candidate = rule.recover(candidate, a, b, "")
    candidate = void_adapters.transform(candidate, a, b, left["regs"], right["regs"])
    if candidate != text:
        candidate = _unwrapped(candidate, left, right, signatures)
    candidate = _dispatch(_order(candidate, a, b), a, b)
    return candidate if candidate != text else arg


def _sites(ops):
    # Match by method name AND ordinal across all calls, even when another
    # invocation passes an existing callback instead of an anonymous literal.
    calls = defaultdict(list)
    for i, op in enumerate(ops):
        if not op.startswith("Call4. "):
            continue
        row = op.split(". ")
        if len(row) != 7:
            continue
        sites = calls[row[2].rsplit(".", 1)[-1]]
        sites.append(None)
        if i < 3:
            continue
        closure, num, empty = ops[i - 3 : i]
        c = closure.split(". ")
        if (
            c[0] in {"StaticClosure", "InstanceClosure"}
            and c[1:3] == [row[4], "<none>"]
            and num.startswith("Int. " + row[5] + ". ")
            and empty == "Null. " + row[6]
            and len(set(row[3:])) == 4
        ):
            sites[-1] = (str(i - 3), num.split(". ")[-1])
    return calls


_SETTER = re.compile(
    r"^( +)var (\w+): \(Void -> Dynamic\) = \(\) -> ((\w+)\.\w+\.\w+);\n"
    r"\1if \(\2 == null\) \{\n\1    (\w+) = null;\n\1} else \{\n"
    r"\1    \5 = \(\) -> cast\(\2\(\), Float\);\n\1}\n"
    r"\1var \w+: \(\(Dynamic\) -> Void\) = (\(__anon_\d+\)\.bind\(\4, _\));$",
    re.M,
)


def _witnessed_setter(a, b, helper):
    if len(a["children"]) != 4 or len(b["children"]) != 5:
        return False
    children = [a["children"][k]["ops"] for k in sorted(a["children"], key=int)]
    getter, _, setter, _ = children
    # Require a discarded float write and a boxed read on the same fields.
    if not any("." + helper + ". " in op for child in b["children"].values() for op in child["ops"]):
        return False
    if [x.partition(".")[0] for x in getter] != ["NullCheck", "Field", "NullCheck", "Field", "ToDyn", "Ret"]:
        return False
    if [x.partition(".")[0] for x in setter] != [
        "NullCheck",
        "Field",
        "NullCheck",
        "SafeCast",
        "SetField",
        "Ret",
    ]:
        return False
    return getter[:3] == setter[:3] and getter[3].split(". ")[2:] == setter[4].split(". ")[1:3]


def _stage_receiver(text, groups):
    """Preserve a captured receiver read that originally followed its argument."""
    if "rtCapturedArg" in text:
        return text
    matches = list(re.finditer(r'^( +)this\.(\w+)\(\((this\.(\w+)\("[^"\\\n]+"\)\.\w+)\)\);$', text, re.M))
    if len(matches) != 1:
        return text
    m = matches[0]
    field = r"EnumField\. (r\d+)\. r0\. 0\. (\d+)\nNullCheck\. \1\n"
    call = (
        r"GetGlobal\. r\d+\. global\[String\]\nCall2\. (r\d+)\. [\w.$]+\."
        + m[4]
        + r"\. r\d+\. r\d+\nNullCheck\. \3\nField\. (r\d+)\. \3\. \d+\n"
    )
    invoke = r"Call2\. r\d+\. [\w.$]+\." + m[2] + r"\. \1\. \4"
    expected = field + call + r"EnumField\. \1\. r0\. 0\. \2\nNullCheck\. \1\n" + invoke
    actual = field + r"EnumField\. r\d+\. r0\. 0\. \2\nNullCheck\. r\d+\n" + call + invoke
    if not any(
        re.search(expected, "\n".join(a["ops"])) and re.search(actual, "\n".join(b["ops"])) for a, b in groups
    ):
        return text
    return (
        text[: m.start()]
        + f"{m[1]}var rtCapturedArg = {m[3]};\n{m[1]}this.{m[2]}(rtCapturedArg);"
        + text[m.end() :]
    )


def _nested_tweens(s, original, trial):
    """Restore adapter pairs inside event handlers and their nested callbacks."""
    if "Void -> Dynamic" not in s or "rtSetterValue" in s:
        return s
    groups = []
    for key, ref in original["children"].items():
        built = trial["children"][key]
        if ref.get("digest") == built.get("digest"):
            continue
        pairs = [(ref, built)]
        pairs.extend(
            (child, built.get("children", {}).get(i, {})) for i, child in ref.get("children", {}).items()
        )
        for a, b in pairs:
            if not a.get("digest") or not b.get("digest") or a["digest"] == b["digest"]:
                continue
            if not any(".create_." in op for op in a["ops"]):
                continue
            if sum(1 for _ in _adapters(b["ops"])) > sum(1 for _ in _adapters(a["ops"])):
                groups.append((a, b))
    if not groups:
        return s
    text = s
    for match in reversed(list(_SETTER.finditer(s))):
        helper = match[6].split(")", 1)[0][1:]
        if sum(_witnessed_setter(a, b, helper) for a, b in groups) != 1:
            return s
        text = (
            text[: match.start(6)]
            + f"(rtSetterValue) -> {match[3]} = cast(rtSetterValue, Float)"
            + text[match.end(6) :]
        )
    x, y = ([op for pair in groups for op in pair[j]["ops"]] for j in range(2))
    if len(tween._PAIR.findall(text)) != sum(".create_." in op for op in x):
        return s
    result = tween.recover(text, x, y)
    return _stage_receiver(result, groups) if result != text and "(rtSetterValue) ->" not in result else s


# Join callback-local evidence for a loop where loading the iterator
# value into a function-wide temporary introduced extra null checks.
_ITERATOR = re.compile(r"^( +)while \((\w+)\.hasNext\(\)\) \{\n\1    (\w+) = \2\.next\(\);$", re.M)
_SCALE = re.compile(
    r"^( +)var \w+: Float = [\w.]+ \+ [\w.]+ - \([\w.]+ \+ [\w.]+\);\n"
    r"\1var \w+: Float = [\w.]+ \+ [\w.]+ - (\d+\.\d+) \* [\w.]+ - \([\w.]+ \+ [\w.]+ - \2 \* [\w.]+\);$",
    re.M,
)
_OPPOSITE = re.compile(
    r"^( +)if \(((\w+)\.\w+) > 0 && !(\3\.\w+)\) \{\n"
    r"((?:\1    [^\n]*\n)+)\1} else \{\n\1    (\w+) = false;\n\1}\n\1if \(\6\) \{",
    re.M,
)


def _narrow(s, loop, suffix):
    """Declare callback-local values at the only assignment dominating their uses."""
    direct = re.compile(
        r"^( +)(\w+) = (?:\([\w.]+ \+ [\w.]+\) \* [\d.]+(?: - [\w.]+ \* [\d.]+)?|this(?:\.\w+(?: \* \d+)?)?|\([\w.]+\(\) \? [\d.]+ : [\d.]+\));$",
        re.M,
    )
    for name in sorted({m[2] for m in direct.finditer(loop)}):
        rows = [m for m in direct.finditer(s) if m[2] == name]
        if len(rows) != 1:
            continue
        row = rows[0]
        if row[0] not in loop:
            continue
        pad, name = row.groups()
        decl = list(re.finditer(r"^ +var " + name + r": ([\w.]+);\n", s[: row.start()], re.M))
        if len(decl) != 1:
            continue
        old = decl[0]
        end = re.search(r"\n {0," + str(len(pad) - 1) + r"}\S", s[row.end() :])
        if not end or re.search(
            r"\b" + name + r"\b", s[old.end() : row.start()] + s[row.end() + end.start() :] + suffix
        ):
            continue
        s = (
            s[: row.start()]
            + pad
            + "var "
            + name
            + ": "
            + old[1]
            + row[0][len(pad) + len(name) :]
            + s[row.end() :]
        )
        s = s[: old.start()] + s[old.end() :]
    return s


def _iterator_branch(s, original, trial):
    """Restore the local lifetime, shared multiplier and false-first branch."""
    if "rtLoopFactor" in s or ".hasNext()" not in s:
        return s
    evidence = []
    for k, ref in original["children"].items():
        built = trial["children"][k]
        if not ref.get("digest") or not built.get("digest") or ref["digest"] == built["digest"]:
            continue
        a, b = ("\n".join(node["ops"]) for node in (ref, built))
        if not re.search(r"Call1\. (r\d+)\. [\w.]+\.next\. r\d+\nNullCheck\. \1\n", a):
            continue
        if not re.search(r"Call1\. (r\d+)\. [\w.]+\.next\. r\d+\nMov\. r\d+\. \1\n", b):
            continue
        # A separate early false result is materialized before the long arm.
        if not re.search(
            r"Int\. (r\d+)\. 0\nJSGte\. \1\. r\d+\. 2\nField\. (r\d+)\. r\d+\. \d+\nJFalse\. \2\. 3\nBool\. (r\d+)\. False\nMov\. \2\. \3\nJAlways\.",
            a,
        ):
            continue
        if not re.search(
            r"Int\. (r\d+)\. 0\nJSGte\. \1\. r\d+\. \d+\nField\. (r\d+)\. r\d+\. \d+\nJTrue\. \2\.", b
        ):
            continue
        evidence.append((a, b))
    if len(evidence) != 1:
        return s
    a, b = evidence[0]
    edits = []
    for m in _ITERATOR.finditer(s):
        space, iterator, name = m.groups()
        end = s.find("\n" + space + "}", m.end())
        if end < 0:
            continue
        block = s[m.start() : end]
        scale = _SCALE.search(block)
        cond = _OPPOSITE.search(block)
        if not scale or not cond or cond[3] != name or scale.end() > cond.start():
            continue
        literal = r"^Float\. r\d+\. " + re.escape(scale[2]) + "$"
        if len(re.findall(literal, a, re.M)) != 1 or len(re.findall(literal, b, re.M)) != 2:
            continue
        decls = list(re.finditer(r"^" + space + r"var " + name + r": ([\w.]+);\n", s[: m.start()], re.M))
        if len(decls) != 1:
            continue
        decl = decls[0]
        if re.search(r"\b" + name + r"\b", s[decl.end() : m.start()] + s[end:]):
            continue
        p = cond[1]
        flipped = f"{p}if ({cond[2]} <= 0 || {cond[4]}) {{\n{p}    {cond[6]} = false;\n{p}}} else {{\n{cond[5]}{p}}}\n{p}if ({cond[6]}) {{"
        replacement = f"{scale[1]}var rtLoopFactor: Float = {scale[2]};\n" + scale[0].replace(
            scale[2] + " * ", "rtLoopFactor * "
        )
        block = (
            block[: scale.start()]
            + replacement
            + block[scale.end() : cond.start()]
            + flipped
            + block[cond.end() :]
        )
        block = block.replace(
            f"{name} = {iterator}.next();", f"var {name}: {decl[1]} = {iterator}.next();", 1
        )
        edits.append(_narrow(s[: decl.start()] + s[decl.end() : m.start()] + block, block, s[end:]) + s[end:])
    return edits[0] if len(edits) == 1 else s


def recover(body: str, original: dict, trial: dict, signatures=None) -> str:
    """Recover callbacks supplied as the first argument to instance methods."""
    if original["ops"] != trial["ops"] or original["children"].keys() != trial["children"].keys():
        return body
    sites = _sites(trial["ops"])
    matches = defaultdict(list)
    for m in _CALL.finditer(body):
        if m[2] and not m[1]:
            matches[m[2].rsplit(".", 1)[-1]].append(m)
    edits = []
    for method, group in sites.items():
        if len(group) != len(matches[method]):
            continue
        for site, m in zip(group, matches[method]):
            if site is None:
                continue
            key, number = site
            x = original["children"].get(key, {})
            y = trial["children"].get(key, {})
            if not x.get("digest") or not y.get("digest") or x["digest"] == y["digest"]:
                continue
            args, end = _args(body, m.end())
            if (
                len(args) != 3
                or args[1:] != [number, "null"]
                or not args[0].startswith(("function()", "() -> "))
            ):
                continue
            arg = args[0]
            replacement = _repair(arg, x, y, signatures or {})
            if replacement != arg:
                lo = body.index(arg, m.end(), end)
                edits.append((lo, lo + len(arg), replacement))
    limit = len(body)
    for lo, hi, value in sorted(edits, reverse=True):
        if hi > limit:
            return body
        body = body[:lo] + value + body[hi:]
        limit = lo
    body = _nested_tweens(_tail(body, original, trial), original, trial)
    return _iterator_branch(body, original, trial)
