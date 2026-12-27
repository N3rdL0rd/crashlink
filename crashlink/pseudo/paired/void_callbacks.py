"""Recover statement callbacks where Haxe added a second closure to discard a value."""

import re
from collections import defaultdict

from .construction import _args


def _sites(lines):
    result = defaultdict(list)
    for i, line in enumerate(lines):
        if not re.match(r"Call[234]\. ", line):
            continue
        op, _, target, receiver, *args = line.split(". ")
        # Only instance API calls where callback parameters are known to be void.
        method = target.rsplit(".", 1)[-1]
        if method not in ("__add", "addS", "addF", "onEnd"):
            continue
        pos = int(method in ("addS", "addF"))
        if pos >= len(args):
            continue
        reg = args[pos]
        wrapped = False
        direct = False
        for j in range(i - 1, max(-1, i - 12), -1):
            t = lines[j].split(". ")
            if len(t) < 2 or t[1] != reg:
                continue
            if t[0] == "InstanceClosure" and len(t) == 4:
                direct = True
                if j >= 4:
                    old = t[3]
                    wrapped = lines[j - 4].startswith("InstanceClosure. " + old + ". ") and lines[
                        j - 3 : j
                    ] == [
                        "JNotNull. " + old + ". 2",
                        "Null. " + reg,
                        "JAlways. 1",
                    ]
            break
        result[(target, method, pos, len(args))].append((direct, wrapped))
    return result


def recover(src, orig, rebuilt, pseudo):
    if "() -> " not in src or "InstanceClosure." not in "\n".join(rebuilt):
        return src
    old = _sites(orig)
    edits = []
    for key, sites in _sites(rebuilt).items():
        target, method, pos, n = key
        if len(sites) != len(old[key]):
            continue
        matches = list(re.finditer(r"\." + method + r"\(", src))
        if len(sites) != len(matches):
            continue
        for m, before, after in zip(matches, old[key], sites):
            if before != (True, False) or after != (True, True):
                continue
            args, end = _args(src, m.end())
            if len(args) != n or not args[pos].startswith("() -> "):
                continue
            body = args[pos][6:]
            if not body or any(c in body for c in ("\n", "{", "}", ";")):
                continue
            args[pos] = "function(): Void { " + body + "; }"
            edits.append((m.end(), end, ", ".join(args)))
    limit = len(src)
    for start, end, replacement in sorted(edits, reverse=True):
        if end <= limit:
            src = src[:start] + replacement + src[end:]
            limit = start
    return src
