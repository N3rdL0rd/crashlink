"""Recover omitted default arguments from paired HashLink disassembly and Haxe signatures."""

import re
from collections import defaultdict

# Keep nested arguments and function/structure literals intact. Declared types
# additionally have generic arguments. Ignore punctuation in strings/comments.
_token = re.compile(r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[(){}\[\],<>]""", re.S)


def _args(s, start, declaration=False):
    stack = []
    out = []
    pairs = {"(": ")", "[": "]", "{": "}"}
    if declaration:
        pairs["<"] = ">"
    for m in _token.finditer(s, start):
        t = m[0]
        if t in pairs:
            stack.append(pairs[t])
        elif t == ">" and s[m.start() - 1] == "-":
            continue
        elif stack and t == stack[-1]:
            stack.pop()
        elif not stack and t in [",", ")"]:
            out.append(s[start : m.start()].strip())
            if t == ")":
                return out, m.start()
            start = m.end()
    return [], None


def index(root_game):
    """Index primitive defaults and following parameter types in generated Haxe."""
    result = {}
    for path in root_game.rglob("*.hx"):
        body = path.read_text(encoding="utf-8")
        package = ".".join(path.relative_to(root_game).parts[:-1])
        imports = {k.split(".")[-1]: k for k in re.findall(r"^import ([\w.]+);", body, re.M)}
        owner = None
        for m in re.finditer(
            r"^(?:(?:private|final|extern) )*class (\w+)|^    (?:\w+ +)*function (\w+)\(",
            body,
            re.M,
        ):
            if m[1]:
                owner = ".".join(filter(None, [package, m[1]]))
                continue
            if not owner or " = " not in body[m.end() : body.find("\n", m.end())]:
                continue
            args, _ = _args(body, m.end(), True)
            defaults = {}
            types = []
            for i, a in enumerate(args):
                typ, _, value = a.partition(":")[2].strip().partition(" = ")
                if value:
                    defaults[i] = value
                types.append(re.sub(r"(?<![\w.])\w+\b", lambda m: imports.get(m[0], m[0]), typ))
            if defaults:
                key = owner + "." + ("__constructor__" if m[2] == "new" else m[2])
                result[key] = (len(args), defaults, types, "static " in m[0])
    return result


def _calls(lines):
    """Record nulls and address-taken literals used by each direct or virtual call."""
    result = defaultdict(list)
    defs = {}
    for i, line in enumerate(lines):
        t = line.split(". ")
        op = t[0]
        if op.startswith("Call") and len(t) > 3 and op not in ("CallClosure",):
            name = t[2].replace("$", "")
            if t[3].startswith("["):
                regs = ["r" + x for x in re.findall(r"\d+", t[3])]
            else:
                regs = t[3:]
            values = [defs.get(r) for r in regs]
            if name.endswith(".__constructor__") and regs and regs[0] == "r0":
                name = "super:" + name
            result[(op, name, len(regs))].append(values)
        if len(t) < 2 or not t[1].startswith("r"):
            continue
        value = None
        if op == "Null":
            value = "null"
        elif op == "Ref" and len(t) == 3 and i:
            prev = lines[i - 1].split(". ")
            if len(prev) == 3 and prev[1] == t[2] and prev[0] in ("Int", "Bool", "Float"):
                value = prev[2].lower()
        defs[t[1]] = value
    return result


def _rewrite(args, mask, info):
    total, defaults, types, _ = info
    if (
        len(args) > total
        or not mask
        or not all(
            i < len(args) and types[i] in ("Int", "Bool", "Float") and defaults.get(i) == v == args[i]
            for i, v in mask.items()
        )
    ):
        return
    if not all(i in defaults for i in range(len(args), total)):
        return
    # Haxe can consume a typed null in an earlier compatible optional
    # slot. Do not shift a nullable scalar over the same primitive.
    while args and len(args) - 1 in defaults and (args[-1] == "null" or len(args) - 1 in mask):
        args.pop()
    out = []
    for i, a in enumerate(args):
        if i in mask:
            continue
        if i - 1 in mask:
            if a == "null":
                typ = types[i]
                if not typ or typ in ("Dynamic", "Bool", "Float", "Int"):
                    return
                for j in range(i - 1, -1, -1):
                    if j not in mask:
                        break
                    if typ == "Null<" + types[j] + ">" or (typ == "Null<Int>" and types[j] == "Float"):
                        return
                a = "(null : " + typ + ")"
            elif types[i] in ("Int", "Float", "Bool"):
                return
        out.append(a)
    return ", ".join(out)


def recover(src, orig, rebuilt, pseudo, signatures=None):
    """Propose omitted arguments only where a boxed default replaced a null."""
    if not signatures or not any(x.startswith("Ref.") for x in rebuilt):
        return src
    a = _calls(orig)
    b = _calls(rebuilt)
    changes = {}
    conflicts = set()
    for key, rows in b.items():
        op, name, n = key
        if len(rows) != len(a[key]):
            continue
        if not any(v and v != "null" and u == "null" for p, q in zip(a[key], rows) for u, v in zip(p, q)):
            continue
        base = name.removeprefix("super:")
        if name.isdigit():
            count = n - (op == "CallMethod")
            items = [
                (k, item)
                for k, item in signatures.items()
                if not item[3]
                and item[0] == count
                and k.rsplit(".", 1)[1] + "(" in src
                and not k.endswith(".__constructor__")
            ]
        elif base in signatures:
            items = [(base, signatures[base])]
        else:
            continue
        for callee, info in items:
            total, defaults, types, static = info
            skip = n - total
            if skip != int(not static and op != "CallThis"):
                continue
            method = callee.rsplit(".", 1)[1]
            if name.startswith("super:"):
                pat = r"\bsuper\("
            elif method == "__constructor__":
                pat = r"\bnew (?:\w+\.)*" + re.escape(callee.split(".")[-2]) + r"\("
            else:
                pat = r"\b" + re.escape(method) + r"\("
            matches = [m for m in re.finditer(pat, src) if not src[: m.start()].endswith("function ")]
            if len(matches) != len(rows):
                continue
            for m, p, q in zip(matches, a[key], rows):
                mask = {
                    i: v
                    for i, (u, v) in enumerate(zip(p[skip:], q[skip:]))
                    if v and v != "null" and u == "null"
                }
                if not mask:
                    continue
                args, end = _args(src, m.end())
                if not args:
                    continue
                text = _rewrite(args, mask, info)
                if text is None:
                    continue
                span = (m.end(), end)
                if span in changes and text != changes[span]:
                    conflicts.add(span)
                changes[span] = text
    limit = len(src)
    for i, j in sorted(changes, reverse=True):
        if (i, j) not in conflicts and j <= limit:
            src = src[:i] + changes[i, j] + src[j:]
            limit = i
    return src
