"""Reconcile decompiled method bodies with the class paths of a Haxe project."""

import re
from pathlib import Path

from .construction import _args
from .skills import _QUOTED

_TRIVIA = _QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/"
_DECL = re.compile(
    _TRIVIA
    + r"|^(?:@[^\n]*? +)?(?:(?:final|extern) )*(?:class|abstract|interface|typedef|enum(?: abstract)?)"
    + r" +(\w+)\b(?:<([\w, ]+)>)?",
    re.M,
)
_REFERENCE = re.compile(_TRIVIA + r"|(?<![\w.])((?:[a-z_]\w*\.)+[A-Z]\w*)\b")
_ARGUMENTS = re.compile(r"\bfunction +\w+(?:<[^()]*>)?\(")


def index(*roots: Path) -> dict[str, tuple[str, int]]:
    """Map bytecode names to unique public declarations, excluding shadowed names."""
    found = {}
    ambiguous = set()
    for root in roots:
        for path in root.rglob("*.hx"):
            package = ".".join(path.relative_to(root).parts[:-1])
            if not package:
                continue
            body = path.read_text(encoding="utf-8")
            for match in _DECL.finditer(body):
                name, params = match.groups()
                if not name:
                    continue
                key = f"{package}.{name}"
                qualified = key if path.stem == name else f"{package}.{path.stem}.{name}"
                value = (qualified, len(params.split(",")) if params else 0)
                if found.setdefault(key, value) != value:
                    ambiguous.add(key)
    return {k: v for k, v in found.items() if k not in ambiguous and v != (k, 0)}


def _parameters(header):
    match = _ARGUMENTS.search(header)
    if not match or not header.endswith("{"):
        raise ValueError("Expected a single-line method declaration")
    args, end = _args(header, match.end(), declaration=True)
    if end is None:
        raise ValueError("Incomplete method declaration")
    return [arg.partition(":")[0].strip().lstrip("?") for arg in args]


def body(source: str, rendered: str, types: dict[str, tuple[str, int]]) -> str:
    """Keep the project signature. Only restore erased generics in type positions."""
    header, _, _ = source.partition("\n")
    signature, _, text = rendered.strip().partition("\n")
    if _parameters(header) != _parameters(signature):
        raise ValueError("Method parameter names differ")
    if not text.endswith("}") or re.search(r"^\s*#(?:if|else|end)\b", source, re.M):
        raise ValueError("Cannot replace a partial or conditional method")

    def qualify(match):
        entry = types.get(match[1])
        if not entry:
            return match[0]
        path, arity = entry
        if (
            arity
            and not text.startswith(("<", "."), match.end())
            and text.endswith(("new ", ": ", "<"), 0, match.start())
        ):
            path += "<" + ", ".join(["Dynamic"] * arity) + ">"
        return path

    return header + "\n" + _REFERENCE.sub(qualify, text)
