"""Recover void-returning callbacks followed by literal call arguments.

A value-returning arrow in a Void context can allocate an extra adapter.
Use the aligned direct call to identify the affected argument. Only emit
proposals when source occurrences agree with both bytecode builds.
"""

import re
from collections import defaultdict

from crashlink.pseudo.paired.construction import _args
from crashlink.pseudo.refine.callbacks import _adapters, _CALL, _ARROW


def _calls(ops, types):
    grouped = defaultdict(list)
    adapters = set(_adapters(ops))
    for i, op in enumerate(ops):
        if not re.match(r"Call[1-4]\. ", op):
            continue
        row = op.split(". ")
        key = (row[0], row[2])
        args = row[3:]
        grouped[key].append(None)
        for j in range(i - 1, max(-1, i - 10), -1):
            t = ops[j].split(". ")
            if t[0] in ("Int", "Float", "Null", "GetGlobal", "Bool", "ToDyn"):
                continue
            if t[0] in ("InstanceClosure", "StaticClosure") and t[2] == "<none>" and args.count(t[1]) == 1:
                index = int(t[1][1:])
                if (
                    index < len(types)
                    and types[index].startswith("fun(")
                    and types[index].endswith(")->Void")
                ):
                    grouped[key][-1] = (args.index(t[1]), types[index], j in adapters)
            break
    return grouped


def transform(body, orig, rebuilt, orig_types, rebuilt_types):
    if " -> " not in body or not any(_adapters(rebuilt)):
        return body
    a = _calls(orig, orig_types)
    b = _calls(rebuilt, rebuilt_types)
    sites = defaultdict(list)
    for m in _CALL.finditer(body):
        if m[2] and not m[1]:
            sites[m[2].rsplit(".", 1)[-1]].append(m)
    edits = []
    for key, current in b.items():
        method = key[1].rsplit(".", 1)[-1]
        old = a[key]
        if len(old) != len(current) or len(current) != len(sites[method]):
            continue
        for x, y, m in zip(old, current, sites[method]):
            if not x or not y or x[2] or not y[2] or x[:2] != y[:2]:
                continue
            args, end = _args(body, m.end())
            skip = int(key[0][-1]) - len(args)
            if not args or skip not in (0, 1) or y[0] < skip:
                continue
            arg = args[y[0] - skip]
            arrow = _ARROW.fullmatch(arg)
            if not arrow or "->" in arrow[2] or "/*" in arg or "//" in arg:
                continue
            if body.count(arg, m.end(), end) != 1:
                continue
            lo = body.index(arg, m.end(), end)
            edits.append((lo, lo + len(arg), f"function({arrow[1]}): Void {{ {arrow[2]}; }}"))
    limit = len(body)
    for lo, hi, edit in sorted(edits, reverse=True):
        if hi > limit:
            continue
        body = body[:lo] + edit + body[hi:]
        limit = lo
    return body
