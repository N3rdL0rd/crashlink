"""Recover lexical lifetimes and lifted callbacks before register alignment.

These are source proposals, not an equivalence criterion. Recompile and compare
both the parent and its anonymous children before accepting a proposal.
"""

import re
import textwrap
from collections import defaultdict

from ..paired import construction, skills


_FACTORY = re.compile(r'^    var (\w+)(?:: [^\n]+)? = (?:this|super)\.(\w+)\("(?:\\.|[^"\\])*"\);$', re.M)
_CALL = re.compile(r"Call2\. (r\d+)\. ([\w.$]+)\. r0\. r\d+")
_LOCAL = re.compile(construction._token.pattern + r"|^    var (\w+)\b", re.M | re.S)
_WRAPPER = re.compile(
    r"^( +)([\w.]+\.\w+ = )function\((?:(\w+): ([\w.]+))?\): Void \{ (__anon_\d+)\("
    r"(__ClosureCtx_\d+\.Ctx\(\w+(?:, \w+)+\))(?:, (\w+))?\); \};$",
    re.M,
)


def _lift(body, module, original, trial):
    # The compiler assigned new IDs to the forwarding lambdas. Pair by the
    # parent closure site and require a call to the original lifted helper.
    helpers = set()
    for offset, before in original["children"].items():
        after = trial["children"][offset]
        if before.get("type") != after.get("type") or before.get("id") is None:
            continue
        name = "__anon_" + str(before["id"])
        ops = after.get("ops", ())
        if (
            len(ops) >= 5
            and all(op.startswith("EnumField. ") for op in ops[:-3])
            and ops[-3].startswith("MakeEnum. ")
            and ops[-2].startswith(("Call1. ", "Call2. "))
            and f".{name}. " in ops[-2]
            and ops[-1].startswith("Ret. ")
        ):
            helpers.add(name)
    if not helpers:
        return body

    def replace(m):
        pad, dest, arg, typ, name, ctx, forwarded = m.groups()
        if name not in helpers or arg != forwarded:
            return m[0]
        # Reuse the bind lifter's projection, shadowing and arity checks.
        bind = skills._BIND.fullmatch(f"({name}).bind({ctx}{', _' if arg else ''})")
        if not bind:
            return m[0]
        lifted = skills._lift(bind, module)
        signature = r"\w+: " + re.escape(typ) if typ else ""
        if not re.match(r"function\(" + signature + r"\): Void \{", lifted):
            return m[0]
        return pad + dest + lifted.replace("\n", "\n" + pad) + ";"

    return _WRAPPER.sub(replace, body)


def _captured(ops, index, result, closures):
    row = ops[index].split(". ")
    if len(row) != 4 or row[0] != "SetEnumField" or row[3] != result:
        return False
    index += 1
    while index < len(ops) and ops[index].startswith("SetEnumField. " + row[1] + ". "):
        index += 1
    return (
        index in closures
        and index < len(ops)
        and ops[index].startswith("InstanceClosure. ")
        and ops[index].endswith(". " + row[1])
    )


def _scopes(body, original, trial):
    # Repeated factory calls can belong to independent registration blocks.
    # The source lost the blocks if distinct locals now occupy distinct slots
    # but originally reused one slot even though a callback captured its value.
    sites = defaultdict(list)
    for m in _FACTORY.finditer(body):
        sites[m[2]].append(m.start())
    repeated = {name for name, starts in sites.items() if len(starts) > 1}
    if not repeated:
        return body
    calls = defaultdict(list)
    old, new = original["ops"], trial["ops"]
    for i, op in enumerate(old):
        a = _CALL.fullmatch(op)
        if a and (name := a[2].rsplit(".", 1)[-1]) in repeated:
            b = _CALL.fullmatch(new[i])
            if not b or a[2] != b[2]:
                return body
            calls[name].append((i, a[2], a[1], b[1]))
    for name, group in calls.items():
        starts = sites[name]
        if len(group) != len(starts) or len({(target, reg) for _, target, reg, _ in group}) != 1:
            continue
        if len({reg for _, _, _, reg in group}) != len(group):
            continue
        offsets = [i for i, *_ in group] + [len(old)]
        closures = {int(k) for k in original["children"]}
        if not all(any(lo < k < hi for k in closures) for lo, hi in zip(offsets, offsets[1:])):
            continue
        if not any(
            old[j].startswith("SetEnumField. ")
            and _captured(old, j, left, closures)
            and _captured(new, j, right, closures)
            for (_, _, left, right), lo, hi in zip(group, offsets, offsets[1:])
            for j in range(lo + 1, hi)
        ):
            continue
        return _blocks(body, starts)
    return body


# A later callback can reuse an earlier local's name as its parameter. Track
# single-parameter callbacks through nested blocks, not just to the first '}'.
_USES = re.compile(
    skills._QUOTED.pattern
    + r"|function\((\w+)(?:: [\w.]+)?\)(?:: [\w.]+)? \{"
    + r"|\((\w+)(?:: [\w.]+)?\) -> \{|[{}]|(?<![.\w])\w+"
)


def _escapes(chunk, hidden):
    if not hidden:
        return False
    args = []
    for token in _USES.finditer(chunk):
        if token[1] or token[2] or token[0] == "{":
            args.append(token[1] or token[2])
        elif token[0] == "}":
            if not args:
                return True
            args.pop()
        elif token[0] in hidden and token[0] not in args:
            return True
        elif token[0].startswith("'") and "$" in token[0]:
            return True
    return bool(args)


def _blocks(body, starts):
    end = len(body.rstrip()) - 1
    if end <= starts[-1] or body[end - 1 : end + 1] != "\n}":
        return body
    # Generated callback bodies can have the same indentation as the parent.
    # Collect only outer declarations, not locals shadowed in sibling lambdas.
    depth = 0
    top = {}
    for token in _LOCAL.finditer(body):
        if token[1]:
            if depth == 1:
                top[token.start()] = token[1]
        elif token[0] == "{":
            depth += 1
        elif token[0] == "}":
            depth -= 1
        elif token[0].startswith(("//", "/*")) or "\n" in token[0]:
            return body
    if depth or not set(starts) <= top.keys():
        return body
    parts = [body[: starts[0]]]
    hidden = set()
    for start, stop in zip(starts, starts[1:] + [end]):
        chunk = body[start:stop]
        if _escapes(chunk, hidden):
            return body
        hidden.update(name for pos, name in top.items() if start <= pos < stop)
        parts.append("    {\n" + textwrap.indent(chunk, "    ") + "    }\n")
    return "".join(parts) + body[end:]


_FILTER = re.compile(
    r"^( +)var (\w+): (Array<[\w.]+>) = \(\[\] : \3\);\n"
    r"\1for \((\w+) in (this\.\w+)\) \{\n"
    r"\1    if \((\4\.\w+ == this\.\w+)\) \{\n"
    r"\1        \2\.push\(\4\);\n\1    }\n\1}",
    re.M,
)


def _narrow_callback(body):
    # A hoisted declaration can capture the callback before the implicit
    # receiver. Delay it to its only assignment if the value cannot escape.
    declarations = list(re.finditer(r"^    var (\w+): (\(Void -> \w+\));\n", body, re.M))
    if len(declarations) != 1:
        return body
    decl = declarations[0]
    name, typ = decl.groups()
    use = re.compile(r"(?<![.\w])" + name + r"\b")
    first = use.search(body, decl.end())
    if not first or not re.match(
        name + r" = \w+\.\w+;\n +if \(" + name + r" != null\)", body[first.start() :]
    ):
        return body
    depth = 0
    for token in construction._token.finditer(body, first.end()):
        if token[0] == "{":
            depth += 1
        elif token[0] == "}":
            if not depth:
                if use.search(body, token.end()):
                    return body
                return (
                    body[: decl.start()]
                    + body[decl.end() : first.start()]
                    + f"var {name}: {typ}"
                    + body[first.end() :]
                )
            depth -= 1
    return body


def _filter(body, original, trial, module):
    # An inlined Array.filter reads an outer field through captured `this`.
    # Spelling it as a push loop instead emits one shorter GetThis access.
    matches = list(_FILTER.finditer(body))
    if len(matches) != 1:
        return body
    old, new = original["ops"], trial["ops"]
    i = next((i for i, (a, b) in enumerate(zip(old, new)) if a.partition(".")[0] != b.partition(".")[0]), -1)
    if i < 1 or i + 2 >= len(old):
        return body
    load = re.fullmatch(r"GetThis\. (r\d+)\. (\d+)", new[i])
    check = re.fullmatch(r"NullCheck\. (r\d+)", old[i])
    if (
        not load
        or not check
        or old[i + 1] != f"Field. {load[1]}. {check[1]}. {load[2]}"
        or not old[i + 2].startswith("JNotEq. ")
        or f"Mov. {check[1]}. r0" not in old[:i]
        or any(a.partition(".")[0] != b.partition(".")[0] for a, b in zip(old[i + 2 :], new[i + 1 :]))
    ):
        return body
    aligned = {str(int(k) + (int(k) > i)): v for k, v in trial["children"].items()}
    if aligned.keys() != original["children"].keys():
        return body
    m = matches[0]
    pad, dest, _, arg, items, predicate = m.groups()
    replacement = f"{pad}var {dest} = {items}.filter(function({arg}) return {predicate});"
    body = body[: m.start()] + replacement + body[m.end() :]
    if module and "__ClosureCtx_" in body:
        body = _lift(body, module, original, {"children": aligned})
    for k in aligned:
        offset = int(k)
        if offset <= i + 3:
            continue
        before = [op.split(". ") for op in old[offset - 2 : offset]]
        after = [op.split(". ") for op in new[offset - 3 : offset - 1]]
        if (
            all(row[0] == "SetEnumField" for row in before + after)
            and before[0][-1] == after[1][-1] == check[1]
            and before[1][-1] == after[0][-1] != check[1]
        ):
            return _narrow_callback(body)
    return body


def recover(body: str, original: dict, trial: dict, module: str = "") -> str:
    """Propose scopes or direct callbacks for corresponding parent instructions."""
    old, new = original.get("ops", ()), trial.get("ops", ())
    if not original.get("children") or not trial.get("children") or old == new:
        return body
    if len(old) == len(new) + 1 and ".push(" in body:
        return _filter(body, original, trial, module)
    if len(old) != len(new) or not old or original["children"].keys() != trial["children"].keys():
        return body
    if any(a.partition(".")[0] != b.partition(".")[0] for a, b in zip(old, new)):
        return body
    if module and "__ClosureCtx_" in body:
        body = _lift(body, module, original, trial)
    return _scopes(body, original, trial)
