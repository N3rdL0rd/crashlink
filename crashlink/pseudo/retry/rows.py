"""Infer an erased record-array element from a directly indexed, typed return."""

import re
from collections import defaultdict


def witnesses(src, orig, types):
    m = re.search(
        r"\): (\{ var [^\n]+|\{ @:optional var [^\n]+) \{\n    return [\w.]+\.(\w+)\[[^;\n]+\];\n\}$", src
    )
    if not m or len(orig) < 6:
        return
    tail = "\n".join(orig[-5:])
    p = re.fullmatch(
        r"JAlways\. 3\nField\. (r\d+)\. r\d+\. 1\nGetArray\. (r\d+)\. \1\. r\d+\nToVirtual\. r(\d+)\. \2\nRet\. r\3",
        tail,
    )
    if p and types[int(p[3])].startswith("virt{"):
        return m[2], m[1]


def candidates(original, rebuilt):
    def groups(rows):
        g = defaultdict(set)
        for row in rows:
            g[tuple(sorted(f for f, t in row))].add(frozenset(map(tuple, row)))
        return g

    left, right = groups(original), groups(rebuilt)
    for key in left.keys() & right.keys():
        if len(key) < 3 or len(left[key]) != 1 or len(right[key]) != 1:
            continue
        a, b = (dict(next(iter(group[key]))) for group in (left, right))
        diff = [k for k in key if a[k] != b[k]]
        if len(diff) == 1:
            k = diff[0]
            if a[k] == "obj:hl.types.ArrayObj" and b[k] == "obj:hl.types.ArrayDyn":
                yield key, k


def replacements(original, rebuilt, examples):
    types = defaultdict(set)
    for field, typ in examples:
        types[field].add(typ)
    byname = defaultdict(list)
    for key, k in candidates(original, rebuilt):
        byname[k].append(key)
    edits = {}
    for k, keys in byname.items():
        if len(keys) == 1 and len(types[k]) == 1:
            edits[keys[0]] = (k, next(iter(types[k])))
    return edits


def update(line, edits):
    if "Array<Dynamic>" not in line:
        return line
    stack = []
    changes = []
    for m in re.finditer(r"\{ |\}|\bvar (\w+): ", line):
        if m[0] == "{ ":
            stack.append({})
        elif m[0] == "}":
            if not stack:
                continue
            fields = stack.pop()
            item = edits.get(tuple(sorted(fields)))
            if item:
                k, t = item
                i = fields[k]
                if line.startswith("Array<Dynamic>;", i):
                    changes.append((i, t))
        elif stack:
            stack[-1][m[1]] = m.end()
    for i, t in sorted(changes, reverse=True):
        line = line[:i] + "Array<" + t + ">" + line[i + len("Array<Dynamic>") :]
    return line
