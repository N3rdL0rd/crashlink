"""Propose source corrections for values inside lifted callbacks.

The producer and consumer shapes are evidence for a proposal, not proof.
Recompile the containing method and compare its complete callback tree.
"""

from collections import Counter, defaultdict
import re

from ..paired.construction import _args, _token


# Assignment form emitted when a short-circuit expression is split into
# multiple control-flow regions. Capture both copies of the fallback and
# require them to be identical before folding them into one branch.
_GUARD = re.compile(
    r"^(?P<p> +)if \((?P<level>\w+(?:\.\w+)+) != null\) \{\n"
    r"(?P=p)    if \((?P=level) == null\) \{\n"
    r"(?P=p)        (?P<m1>\w+) = null;\n"
    r"(?P=p)    \} else \{\n"
    r"(?P=p)        (?P=m1) = (?P=level)\.(?P<map>\w+);\n"
    r"(?P=p)    \}\n"
    r"(?P=p)    if \((?P=m1) != null\) \{\n"
    r"(?P=p)        if \((?P=level) == null\) \{\n"
    r"(?P=p)            (?P<m2>\w+) = null;\n"
    r"(?P=p)        \} else \{\n"
    r"(?P=p)            (?P=m2) = (?P=level)\.(?P=map);\n"
    r"(?P=p)        \}\n"
    r"(?P=p)        (?P<x>\w+) = (?P<cx>\w+\.\w+);\n"
    r"(?P=p)        (?P<y>\w+) = (?P<cy>\w+\.\w+) \+ 1;\n"
    r"(?P=p)        if \((?P=m2)\.hasColl\((?P=x), (?P=y)\)\) \{\n"
    r"(?P=p)            (?P<yr>\w+) = (?P<yfrac>\w+\.\w+);\n"
    r"(?P=p)            if \((?P=level) == null\) \{\n"
    r"(?P=p)                (?P<m3>\w+) = null;\n"
    r"(?P=p)            \} else \{\n"
    r"(?P=p)                (?P=m3) = (?P=level)\.(?P=map);\n"
    r"(?P=p)            \}\n"
    r"(?P=p)            (?P<ground>\w+) = (?P=m3)\.getGroundYr"
    r"\((?P=cx), (?P=cy), (?P<xfrac>\w+\.\w+), (?P=yfrac)\);\n"
    r"(?P=p)            if \((?P=yr) >= (?P=ground) && (?P<still>\w+\.\w+ == 0\.0)\) \{\n"
    r"(?P=p)                (?P<result>\w+) = true;\n"
    r"(?P=p)            \} else \{\n"
    r"(?P<slow>(?:(?P=p)                [^\n]*\n)+)"
    r"(?P=p)            \}\n"
    r"(?P=p)        \} else \{\n"
    r"(?P<slow_copy>(?:(?P=p)            [^\n]*\n)+)"
    r"(?P=p)        \}\n"
    r"(?P=p)    \} else \{\n"
    r"(?P=p)        (?P=result) = false;\n"
    r"(?P=p)    \}\n"
    r"(?P=p)\} else \{\n"
    r"(?P=p)    (?P=result) = false;\n"
    r"(?P=p)\}",
    re.M,
)

_FALLBACK = re.compile(
    r"^(?P<p> +)if \((?P<guard>!\w+\.\w+ && Math\.abs\(\w+\.\w+\) < [\d.]+)\) \{\n"
    r"(?P=p)    if \((?P<level>\w+(?:\.\w+)+) == null\) \{\n"
    r"(?P=p)        (?P<m>\w+) = null;\n"
    r"(?P=p)    \} else \{\n"
    r"(?P=p)        (?P=m) = (?P=level)\.(?P<map>\w+);\n"
    r"(?P=p)    \}\n"
    r"(?P=p)    (?P<x>\w+) = (?P<cx>\w+\.\w+);\n"
    r"(?P=p)    (?P<y>\w+) = (?P<cy>\w+\.\w+);\n"
    r"(?P=p)    (?P<result>\w+) = "
    r"(?P<bounds>(?P=x) >= 0 && (?P=x) < (?P=m)\.(?P<w>\w+) && (?P=y) >= 0 && (?P=y) < (?P=m)\.\w+) && "
    r"(?P<read>(?P=m)\.\w+\[(?P=x) \+ (?P=y) \* (?P=m)\.(?P=w)\] & \d+ != 0);\n"
    r"(?P=p)\} else \{\n"
    r"(?P=p)    (?P=result) = false;\n"
    r"(?P=p)\}\n$"
)

_BLOCK_TOKEN = re.compile(
    r"(?P<callback>(?:\bfunction\s*\([^()\n]*\)(?:\s*:\s*[\w.]+)?|->)\s*\{)|" + _token.pattern, re.S
)

_RETURN = re.compile(
    r"\n(?P<p> +)if \(!(?P<guard>\w+)\) \{\n"
    r"(?P=p)    (?P<temp>\w+) = (?P<value>[^;\n]+);\n"
    r"(?P=p)\} else \{\n"
    r"(?P=p)    return false;\n"
    r"(?P=p)\}\n"
    r"(?P=p)return !(?P=temp);"
)


def _child_pairs(original, trial):
    """Pair bytecode sites only while the enclosing bodies still align."""
    if not original.get("type") or original["type"] != trial.get("type") or original["ops"] != trial["ops"]:
        return
    left, right = original["children"], trial["children"]
    if left.keys() != right.keys():
        return
    for site in sorted(left, key=int):
        a, b = left[site], right[site]
        if a is not None and b is not None and a["type"] == b["type"]:
            yield a, b
            yield from _child_pairs(a, b)


def _duplicated_probe(a, b):
    old, new = (Counter(row.partition(". ")[0] for row in ops) for ops in (a["ops"], b["ops"]))
    return (
        old["GetMem"] >= 2
        and new["GetMem"] == old["GetMem"] + 1
        and old["JSLt"] >= 4
        and new["JSLt"] == old["JSLt"] + 2
        and new["Mov"] > old["Mov"]
        and sum(". level.LevelMap.getGroundYr. " in row for row in a["ops"]) == 1
        and sum(". level.LevelMap.getGroundYr. " in row for row in b["ops"]) == 1
    )


def _callback_spans(source):
    stack = []
    for token in _BLOCK_TOKEN.finditer(source):
        if token["callback"]:
            stack.append(token.end())
        elif token[0] == "{":
            stack.append(None)
        elif token[0] == "}" and stack:
            start = stack.pop()
            if start is not None:
                yield start, token.start()


def _guard_proposal(source, match, scopes):
    d = match.groupdict()
    slow = _FALLBACK.fullmatch(d["slow"])
    if slow is None or "\n".join(line[4:] for line in d["slow"].split("\n")[:-1]) + "\n" != d["slow_copy"]:
        return
    if any(slow[name] != d[name] for name in ("level", "map", "cx", "cy", "result")):
        return
    discarded = [d[name] for name in ("m1", "m2", "m3", "x", "y", "yr", "ground")]
    discarded.extend(slow[name] for name in ("m", "x", "y"))
    if len(set(discarded)) != len(discarded) or d["result"] in discarded:
        return
    # All removed assignments are to compiler temporaries. Any later use
    # before this callback returns rules out the fold.
    # Spans are inner-first because callbacks are recorded at their closing brace.
    scope = next(((lo, hi) for lo, hi in scopes if lo <= match.start() < match.end() <= hi), None)
    if scope is None:
        return
    prefix, suffix = source[scope[0] : match.start()], source[match.end() : scope[1]]
    declarations = re.findall(r"^ +var (\w+): [\w.]+;$", prefix, re.M)
    names = re.compile(r"\b(?:" + "|".join(discarded) + r")\b")
    if not set(discarded).issubset(declarations) or len(names.findall(prefix)) != len(discarded):
        return
    if names.search(suffix):
        return
    level, pad, result = d["level"], d["p"], d["result"]
    map_read = f"({level} == null ? null : {level}.{d['map']})"
    cx, cy = d["cx"], d["cy"]
    fast = (
        f"{map_read}.hasColl({cx}, {cy} + 1) && "
        f"{d['yfrac']} >= {map_read}.getGroundYr({cx}, {cy}, {d['xfrac']}, {d['yfrac']}) && {d['still']}"
    )
    # Keep the receiver and coordinate evaluation before each bounds test.
    probe = (
        f"{{ var {slow['m']} = {map_read}; var {slow['x']} = {cx}; var {slow['y']} = {cy}; "
        f"{slow['bounds']} && {slow['read']}; }}"
    )
    replacement = (
        f"{pad}{result} = {level} != null && {map_read} != null && ({fast} || {slow['guard']} && {probe});"
    )
    tail = _RETURN.match(source, match.end())
    if tail is not None and tail["guard"] == result and tail["p"] == pad and tail["temp"] in declarations:
        replacement += (
            f"\n{pad}if ({result}) {{\n{pad}    return false;\n{pad}}}\n{pad}return !({tail['value']});"
        )
        return match.start(), tail.end(), replacement
    return match.start(), match.end(), replacement


def _recover_guard(src, original, trial):
    witnessed = sum(_duplicated_probe(a, b) for a, b in _child_pairs(original, trial))
    if not witnessed:
        return src
    scopes = list(_callback_spans(src))
    edits = [_guard_proposal(src, m, scopes) for m in _GUARD.finditer(src)]
    if len(edits) != witnessed or None in edits:
        return src
    for start, end, text in reversed(edits):
        src = src[:start] + text + src[end:]
    return src


_CALLS = frozenset(("Call1", "Call2", "Call3", "Call4", "CallN"))
_NULL_TYPES = {
    "Null(I32)": "Null<Int>",
    "Null(Bool)": "Null<Bool>",
    "Null(F64)": "Null<Float>",
    "fun()->Void": "(Void -> Void)",
    "obj:String": "String",
}
_REF_TYPES = {"Int": "Ref(I32)", "Bool": "Ref(Bool)", "Float": "Ref(F64)"}
_COMPATIBLE_NULLS = {
    "Null(I32)": {"Ref(I32)", "Ref(F64)"},
    "Null(F64)": {"Ref(F64)"},
    "Null(Bool)": {"Ref(Bool)"},
}
_SITE = re.compile(r"\.(\w+)\(")


def _direct_calls(node):
    """Collect consecutive local argument producers at named call sites."""
    values = {}
    prev = ()
    for offset, line in enumerate(node["ops"]):
        op, *args = line.split(". ")
        if op.startswith("J") or op in ("Label", "Switch", "Trap", "EndTrap"):
            values.clear()
        if op in _CALLS:
            dest, name, *regs = args
            if op == "CallN":
                regs = ["r" + i for i in re.findall(r"\d+", regs[0])]
            typed = [(node["regs"][int(r[1:])], values.get(r)) for r in regs]
            yield offset, name, typed
        if args and re.fullmatch(r"r\d+", args[0]) and op != "NullCheck":
            value = None
            if op == "Null":
                value = ("null", "null")
            elif op == "Ref" and len(prev) == 3 and prev[0] in _REF_TYPES and prev[1] == args[1]:
                value = (_REF_TYPES[prev[0]], prev[2].lower())
            values[args[0]] = value
        prev = (op, *args)


def _collect_calls(original, trial, table, is_child=False):
    trial_calls = list(_direct_calls(trial))
    original_calls = defaultdict(list)
    observed = Counter(name for _, name, _ in trial_calls)
    if is_child and original is not None:
        for _, name, arguments in _direct_calls(original):
            original_calls[name].append(arguments)
    paired = {}
    if (
        original is not None
        and original["type"] == trial["type"]
        and len(original["ops"]) == len(trial["ops"])
    ):
        old, new = original["children"], trial["children"]
        if old.keys() == new.keys():
            paired = {
                site: c
                for site, c in old.items()
                if c is not None
                and new[site] is not None
                and c["type"] == new[site]["type"]
                and original["ops"][int(site)].partition(". ")[0]
                == trial["ops"][int(site)].partition(". ")[0]
            }
    sites = trial_calls
    sites.extend((int(k), None, (paired.get(k), c)) for k, c in trial["children"].items() if c is not None)
    ordinal = Counter()
    for _, name, row in sorted(sites, key=lambda site: site[0]):
        if name is None:
            left, right = row
            _collect_calls(left, right, table, is_child=True)
            continue
        candidates = original_calls.get(name, ())
        witness = candidates[ordinal[name]] if len(candidates) == observed[name] else ()
        ordinal[name] += 1
        table[name].append((witness, row))


def _omit(args, original, trial):
    if len(original) != len(trial) or len(trial) - len(args) != 1:
        return
    # The first bytecode operand is the method receiver, not a source argument.
    old, new = original[1:], trial[1:]
    if any(a[0] != b[0] for a, b in zip(old, new)):
        return
    mask = {
        i
        for i, ((typ, a), (_, b)) in enumerate(zip(old, new))
        if a == ("null", "null") and b == (typ, args[i])
    }
    if not mask:
        return
    result = []
    skipped = set()
    for i, arg in enumerate(args):
        typ, value = new[i]
        if i in mask:
            skipped.add(typ)
            continue
        if skipped:
            if (
                arg != "null"
                or value != ("null", "null")
                or typ not in _NULL_TYPES
                or skipped.intersection(_COMPATIBLE_NULLS.get(typ, ()))
            ):
                return
            arg = f"(null : {_NULL_TYPES[typ]})"
            skipped.clear()
        result.append(arg)
    return ", ".join(result)


def _recover_optional(src, original, trial):
    table = defaultdict(list)
    _collect_calls(original, trial, table)
    wanted = defaultdict(list)
    for callee, rows in table.items():
        owner, _, method = callee.rpartition(".")
        if owner:
            wanted[method].append((owner, rows))
    possible = {
        name: owners[0][1]
        for name, owners in wanted.items()
        if len(owners) == 1
        and not owners[0][0].rsplit(".", 1)[-1].startswith("$")
        and any(
            left
            and any(
                a[1] == ("null", "null") and b[1] and b[1][0] in _REF_TYPES.values()
                for a, b in zip(left, right)
            )
            for left, right in owners[0][1]
        )
    }
    if not possible:
        return src
    # Preserve offsets while excluding method-like text in strings and comments.
    code = _token.sub(lambda m: " " * len(m[0]) if len(m[0]) > 1 else m[0], src)
    occurrences = defaultdict(list)
    for site in _SITE.finditer(code):
        if site[1] in possible:
            occurrences[site[1]].append(site.end())
    edits = []
    for name, rows in possible.items():
        starts = occurrences[name]
        if len(starts) != len(rows):
            continue
        calls = [_args(src, start) for start in starts]
        if any(end is None for _, end in calls) or any(
            end > start for (_, end), start in zip(calls, starts[1:])
        ):
            # A nested call with the same name reverses source vs. bytecode order.
            continue
        for start, (args, end), (left, right) in zip(starts, calls, rows):
            text = _omit(args, left, right)
            if text is not None:
                edits.append((start, end, text))
    limit = len(src)
    for start, end, text in sorted(edits, reverse=True):
        if end <= limit:
            src = src[:start] + text + src[end:]
            limit = start
    return src


def recover(src, original, trial):
    """Recover callback-local values from nested anonymous.capture snapshots."""
    if not original.get("type") or original["type"] != trial.get("type"):
        return src
    if not original["children"] or not trial["children"]:
        return src
    return _recover_optional(_recover_guard(src, original, trial), original, trial)
