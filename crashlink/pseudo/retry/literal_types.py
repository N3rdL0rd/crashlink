"""Restore contextual typing for anonymous Haxe records in paired builds.

The decompiler's explicit cast can sever the expected type of a record,
forcing Haxe to insert a virtual conversion or omit a nullable box.
Proposals still require recompilation and independent verification.
"""

from collections import defaultdict
import re

_SCALARS = {"I32": "Int", "F64": "Float", "Bool": "Bool"}
_LITERAL = re.compile(
    r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|"""
    r"""\bcast (?P<lit>\{ (?:[^"'{}/\n]|"(?:\\.|[^"\\])*")*? \})""",
    re.S,
)
_FIELD = re.compile(r"(?:^|, )([A-Za-z_]\w*): (.+?)(?=, [A-Za-z_]\w*: |$)")


def _shape(t):
    if not t.startswith("virt{") or not t.endswith("}"):
        return {}
    fields = {}
    for m in re.finditer(r"(?:^|,)(\w+):([^,{}]+)", t[5:-1]):
        fields[m[1]] = m[2]
    if ",".join(f"{k}:{v}" for k, v in fields.items()) != t[5:-1]:
        return {}
    return fields


def _records(ops, types):
    """Identify record literal stores and an immediately following conversion."""
    seen = defaultdict(list)
    for i, op in enumerate(ops):
        m = re.fullmatch(r"New\. r(\d+)", op)
        if not m or int(m[1]) >= len(types):
            continue
        fields = _shape(types[int(m[1])])
        if not fields:
            continue
        target = "r" + m[1]
        keys = list(fields)
        order = []
        for j in range(i + 1, min(i + 128, len(ops))):
            parts = ops[j].split(". ")
            if parts[:2] == ["SetField", target] and len(parts) == 4:
                if not parts[2].isdigit() or int(parts[2]) >= len(keys):
                    break
                order.append(keys[int(parts[2])])
                if len(order) == len(keys):
                    nxt = ops[j + 1].split(". ") if j + 1 < len(ops) else []
                    cast = len(nxt) == 3 and nxt[0] == "ToVirtual" and nxt[2] == target
                    seen[tuple(order)].append((fields, cast))
                    break
            elif target in parts[1:] or parts[0] in ("Ret", "Throw"):
                break
    return seen


def transform(body, orig, rebuilt, orig_types, rebuilt_types):
    if "cast { " not in body:
        return body
    a, b = _records(orig, orig_types), _records(rebuilt, rebuilt_types)
    sites = defaultdict(list)
    for m in _LITERAL.finditer(body):
        if not m["lit"]:
            continue
        pairs = _FIELD.findall(m["lit"][2:-2])
        if ", ".join(f"{k}: {v}" for k, v in pairs) == m["lit"][2:-2]:
            sites[tuple(k for k, _ in pairs)].append((m, pairs))
    edits = []
    for keys, group in sites.items():
        if len(group) != len(a[keys]) or len(group) != len(b[keys]):
            continue
        for (m, pairs), (target, old_cast), (current, new_cast) in zip(group, a[keys], b[keys]):
            if not old_cast and new_cast:
                edits.append((m.start(), m.start("lit"), ""))
            elif old_cast and new_cast:
                args = []
                for key, expr in pairs:
                    if current[key] != target[key]:
                        t = _SCALARS.get(current[key])
                        if not t or target[key] != f"Null({current[key]})":
                            break
                        expr = f"({expr} : Null<{t}>)"
                    args.append(f"{key}: {expr}")
                else:
                    edits.append((m.start("lit"), m.end("lit"), "{ " + ", ".join(args) + " }"))
    for lo, hi, s in sorted(edits, reverse=True):
        body = body[:lo] + s + body[hi:]
    return body
