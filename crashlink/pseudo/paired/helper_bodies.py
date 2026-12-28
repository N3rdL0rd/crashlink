"""Propose lexical bodies for generated delegates; acceptance requires a rebuild."""

import re
import textwrap
from collections import Counter

from .construction import _args
from .skills import _QUOTED

_LITERAL = _QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/"
_SITE = re.compile(
    _LITERAL
    + r"|(?<![\w.])(?:function(?=\()|(?=\([^()\n]*\) -> __anon_\d+\())"
    + r"\((?P<formals>[^()\n]*)\)(?:(?P<arrow> -> )|: (?P<ret>[^\n]+?) \{ (?P<returns>return )?)"
    + r"(?P<name>__anon_\d+)\("
)
_DECL = re.compile(
    r"^    public static function (__anon_\d+)\(([^\n]*)\): ([^\n]+) \{\n(.*?)^    }$", re.M | re.S
)
_NAME = re.compile(r"[A-Za-z_]\w*")
_PARAM = re.compile(r"\??([A-Za-z_]\w*): .+")
_CTX = re.compile(r"(__ClosureCtx_\d+)\.Ctx\(")
_CALL = re.compile(r"Call(?:[0-4]|N)\. r\d+\. [\w.$]+\.(__anon_\d+)(?:\. .+)?")
_SETUP = {
    "EnumField",
    "MakeEnum",
    "Mov",
    "NullCheck",
    "SafeCast",
    "UnsafeCast",
    "ToDyn",
    "Field",
    "GetThis",
    "InstanceClosure",
    "StaticClosure",
}


def _list(source, start, declaration=False):
    items, end = _args(source, start, declaration)
    return ([] if items == [""] else items), end


def _formals(text):
    items, end = _list(text + ")", 0, True)
    if end != len(text):
        return None
    names = []
    for part in items:
        match = _PARAM.fullmatch(part)
        if not match:
            return None
        names.append(match[1])
    return names


def _delegate(ops):
    if len(ops) < 2 or not ops[-1].startswith("Ret. "):
        return None
    call = _CALL.fullmatch(ops[-2])
    if call and all(op.partition(". ")[0] in _SETUP for op in ops[:-2]):
        return call[1]
    return None


def _evidence(orig, rebuilt):
    """Pair delegates by closure ordinal, since recompilation shifts offsets."""

    def children(node):
        return [child for _, child in sorted(node["children"].items(), key=lambda pair: int(pair[0]))]

    before, after = children(orig), children(rebuilt)
    if len(before) != len(after):
        return Counter()
    return Counter(
        name
        for old, new in zip(before, after)
        if old is not None
        and new is not None
        and old["type"] == new["type"]
        and (name := _delegate(new["ops"]))
        and not _delegate(old["ops"])
    )


def _expand(decl, names, args, wrapper_return):
    _, params, returns, body = decl.groups()
    formals = _formals(params)
    if formals is None or len(formals) != len(args) or wrapper_return not in (None, returns):
        return None
    if len(set(formals)) != len(formals) or any(formal in ("this", "super") for formal in formals):
        return None
    mapping = dict(zip(formals, args))
    captures = args[: len(args) - len(names)]
    project = None
    if args and (ctx := _CTX.match(args[0])):
        captures, end = _list(args[0], ctx.end())
        if end != len(args[0]) - 1 or not re.match(r"\w+: " + ctx[1] + r"(?:,|$)", params):
            return None
        env = formals[0]
        del mapping[env]
        project = re.compile(
            rf"\(switch \({env}\) \{{ case {ctx[1]}\.Ctx\((?P<slots>[_a-z, ]+)\): __param; \}}\)"
        )
    else:
        env = None
    if not all(_NAME.fullmatch(value) for value in captures) or len(set(captures)) != len(captures):
        return None
    if set(captures) & set(names):
        return None
    # Substitute reads in one pass, never rewriting quoted text, member names,
    # or introduced captures. Refuse shadowing inside nested lexical scopes.
    masked = re.sub(_LITERAL, lambda m: " " * len(m[0]), body)
    bindings = set(re.findall(r"\b(?:var|final|for\s*\(|catch\s*\()\s*(\w+)", masked))
    for nested in re.finditer(r"\bfunction(?:\s+(\w+))?\s*\(|\((?=[^()\n]*\)\s*->)", masked):
        if nested[1]:
            bindings.add(nested[1])
        params, _ = _list(masked, nested.end(), True)
        bindings.update(m[1] for param in params if (m := re.match(r"\??(\w+)\s*(?:[:=]|$)", param)))
    if bindings & (set(formals) | set(mapping.values()) | set(captures)):
        return None
    if any("$" in m[0] and m[0].startswith("'") for m in re.finditer(_LITERAL, body)):
        return None
    checked = project.sub("", masked) if project else masked
    if re.search(r"(?<!\.)\b(?:this|super" + ("|" + env if env else "") + r")\b", checked):
        return None
    if not project and captures:
        # Rebinding a helper parameter must not start writing to a capture.
        bound = r"\b(?:" + "|".join(formals[: len(captures)]) + r")\b"
        assignment = r"(?:[-+*/%&|^]|<<|>>|>>>)?=(?![=>])"
        if re.search(rf"(?<!\.){bound}\s*(?:{assignment}|\+\+|--)|(?:\+\+|--)\s*{bound}", checked):
            return None
    shadows = [name for name, value in mapping.items() if name != value]
    if shadows and re.search(r"(?<![.\w])(?:" + "|".join(shadows) + r")\s*:", checked):
        return None
    tokens = re.compile(
        _LITERAL + ("|" + project.pattern if project else "") + r"|(?<![.\w])\b(?P<word>\w+)\b"
    )
    used = set()
    valid = True

    def replace(m):
        nonlocal valid
        if project and m["slots"] is not None:
            slots = m["slots"].split(", ")
            if (
                len(slots) == len(captures)
                and slots.count("__param") == 1
                and all(s in ("__param", "_") for s in slots)
            ):
                index = slots.index("__param")
                used.add(index)
                return captures[index]
            valid = False
        return mapping.get(m["word"], m[0])

    body = tokens.sub(replace, body)
    if not valid or (project and len(used) != len(captures)):
        return None
    return returns, body


def recover(src, orig, rebuilt, module):
    """Propose a source edit from two recursively captured instruction graphs."""
    if "__anon_" not in src or not module:
        return src
    evidence = _evidence(orig, rebuilt)
    if not evidence:
        return src
    declarations = {}
    for decl in _DECL.finditer(module):
        if decl[1] in evidence:
            declarations[decl[1]] = None if decl[1] in declarations else decl
    sites = [m for m in _SITE.finditer(src) if m["name"] in declarations and declarations[m["name"]]]
    counts = Counter(m["name"] for m in sites)
    edits = []
    for m in sites:
        name = m["name"]
        if counts[name] != evidence[name]:
            continue
        names = _formals(m["formals"])
        args, end = _list(src, m.end())
        if names is None or end is None or len(names) > len(args) or len(set(names)) != len(names):
            continue
        if names and args[-len(names) :] != names:
            continue
        end += 1
        if not m["arrow"]:
            if not src.startswith("; }", end) or bool(m["returns"]) != (m["ret"] != "Void"):
                continue
            end += 3
        elif not re.match(r"\s*[,;)}]", src[end:]):
            continue
        replacement = _expand(declarations[name], names, args, m["ret"])
        if replacement is None:
            continue
        returns, body = replacement
        line = src[src.rfind("\n", 0, m.start()) + 1 : m.start()]
        pad = " " * (len(line) - len(line.lstrip(" ")))
        closure = f"function({m['formals']}): {returns} {{\n"
        closure += textwrap.indent(textwrap.dedent(body), pad + "    ") + pad + "}"
        edits.append((m.start(), end, closure))
    for start, end, replacement in reversed(edits):
        src = src[:start] + replacement + src[end:]
    return src
