"""Index project modules once, including secondary classes and abstract implementations."""

import re
import shutil
from collections import defaultdict
from pathlib import Path

from .skills import _QUOTED

_BRACE = re.compile(_QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/|~/(?:\\.|[^/\\\n])*/|[{}]")


def _method_end(body, header, limit):
    # Lifted callbacks may close at the method's indentation. Start after
    # the signature so structural parameter and return types don't count.
    depth = 1
    for token in _BRACE.finditer(body, header, limit):
        if token[0] == "{":
            depth += 1
        elif token[0] == "}":
            depth -= 1
            if not depth:
                return token.start()
    return None


def copy_project(base, destination):
    """Keep source packages named bin, but start with a clean build directory."""

    def ignore(directory, names):
        return (".git", "bin") if Path(directory) == base else (".git",)

    shutil.copytree(base, destination, ignore=ignore)
    (destination / "bin").mkdir()


def _methods(root, names, paths):
    wanted = defaultdict(list)
    for n in names:
        owner, short = n.rsplit(".", 1)
        pkg, _, name = owner.replace("$", "").rpartition(".")
        if pkg.rsplit(".", 1)[-1].startswith("_"):
            internal = pkg.rpartition(".")[2][1:]
            if name == "Entry" and internal == "AnimationStateMap":
                name += "_" + internal
            pkg = pkg.rpartition(".")[0]
        if name.endswith("_Impl_") and short == "_new":
            short = "new"
        name = name.removesuffix("_Impl_")
        wanted[(pkg, name)].append((short.replace("__constructor__", "new"), n))
    if not wanted:
        return
    seen = set()
    cls = re.compile(
        r"^(?:@[^\n]*? +)?(?:(?:private|final|extern) )*(?:class|abstract) +(\w+)\b",
        re.M,
    )
    method = re.compile(r"^    (?:@[^\n]*? +)?(?:\w+ +)*function +(\w+)(?:<[^()\n]*>)?\s*\(", re.M)
    end = re.compile(r"}[ \t]*$", re.M)
    for path in paths:
        body = path.read_text(encoding="utf-8")
        rel = path.relative_to(root)
        pkg = ".".join(rel.parts[:-1])
        classes = list(cls.finditer(body))
        for i, c in enumerate(classes):
            req = dict(wanted.get((pkg, c[1]), ()))
            if not req:
                continue
            b = classes[i + 1].start() if i + 1 < len(classes) else len(body)
            for m in method.finditer(body, c.end(), b):
                n = req.get(m[1])
                if not n:
                    continue
                header = body.find("\n", m.end(), b)
                if header < 0 or not body[m.end() : header].rstrip().endswith("{"):
                    raise ValueError(("Method boundary", n))
                close = _method_end(body, header, b)
                # _method_end has already identified the balanced closing brace.
                # Generated methods can close at column zero.
                u = end.match(body, close, b) if close is not None else None
                if not u or method.search(body, header, u.start()):
                    raise ValueError(("Method boundary", n))
                if n in seen:
                    raise ValueError(("Ambiguous method", n))
                seen.add(n)
                yield n, rel, body, m.start(), u.end()


def index(root, names):
    return {n: [str(rel), a, b] for n, rel, _, a, b in _methods(root, names, root.rglob("*.hx"))}


def lookup(root, edits):
    """Locate proposed methods after shared rewrites have moved or changed them."""
    names = (name for changes in edits.values() for _, _, name, _ in changes)
    paths = (root / rel for rel, changes in edits.items() if changes)
    result = {}
    for name, rel, body, a, b in _methods(root, names, paths):
        first = body.count("\n", 0, a) + 1
        last = first + body.count("\n", a, b)
        result.setdefault("src/game/" + rel.as_posix(), []).append([first, last, name])
    return result


_RECORD = re.compile(_QUOTED.pattern + r"|//[^\n]*|/\*.*?\*/|\{ |\}|\bvar (\w+): ")


def record_fields(line):
    """Yield type offsets for nested generated records, ignoring quoted text and comments."""
    stack = []
    for m in _RECORD.finditer(line):
        if m[0] == "{ ":
            stack.append({})
        elif stack and m[0] == "}":
            yield stack.pop()
        elif stack and m[1]:
            stack[-1][m[1]] = m.end()
