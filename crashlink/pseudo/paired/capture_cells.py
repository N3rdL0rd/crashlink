"""Declare captured variables the way the compiler expects before it boxes them.

A local that a closure captures and any code reassigns lives in a one-element
array. Writing that array out by hand boxes it twice, and separating a
declaration from its only assignment boxes a variable that never changes.
"""

import re
from bisect import bisect_left

from .skills import _QUOTED

_ID = r"[A-Za-z_]\w*"
_TRIVIA = re.compile(_QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/")
_CELL = re.compile(rf"^( *)var ({_ID}): Array<([^\n]+?)> = (.+);$", re.M)
_BARE = re.compile(rf"^( *)var ({_ID}): ([^=;\n]+);\n", re.M)
_DEFAULT = {"Int": "0", "Float": "0.0", "Bool": "false"}


def _blank(src):
    return _TRIVIA.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), src)


class _Text:
    """Source with strings and comments blanked, and the span of every block."""

    def __init__(self, src):
        self.masked = _blank(src)
        self.opens, self.closes = [], {}
        stack = []
        for m in re.finditer(r"[{}]", self.masked):
            if m[0] == "{":
                stack.append(m.start())
                self.opens.append(m.start())
            elif stack:
                self.closes[stack.pop()] = m.start()

    def end(self, at):
        """Offset of the brace closing the innermost block around ``at``."""
        for i in range(bisect_left(self.opens, at) - 1, -1, -1):
            close = self.closes.get(self.opens[i], len(self.masked))
            if close >= at:
                return close
        return len(self.masked)


def _uses(masked, name, lo, hi):
    # `0...name` is a use, `a.name` and an object key `name:` are not.
    return [m.start() for m in re.compile(rf"(?<![\w])(?<!(?<!\.)\.){name}\b").finditer(masked, lo, hi)]


def _captured(text, name, lo, hi):
    """Whether a closure opened after the declaration mentions ``name``."""
    masked = text.masked
    for m in re.compile(r"\bfunction\b[^{;\n]*\{|->\s*\{").finditer(masked, lo, hi):
        if _uses(masked, name, m.end(), text.end(m.end())):
            return True
    return bool(re.search(rf"->[^\n]*(?<![\w.]){name}\b", masked[lo:hi]))


def cells(src):
    """Turn arrays only ever read and written at index 0 back into captured scalars."""
    text = None
    for m in reversed(list(_CELL.finditer(src))):
        pad, name, kind, value = m.groups()
        if value.startswith("[") and value.endswith("]"):
            value = value[1:-1]
            if not value or re.search(r"[\[\],]", value):
                continue
        elif value == f"([] : Array<{kind}>)" and kind in _DEFAULT:
            value = _DEFAULT[kind]
        else:
            continue
        text = text or _Text(src)
        masked = text.masked
        lo, hi = m.end(), text.end(m.start())
        uses = _uses(masked, name, lo, hi)
        if not uses or any(not src.startswith("[0]", at + len(name)) for at in uses):
            continue
        if not _captured(text, name, lo, hi):
            continue
        for at in reversed(uses):
            src = src[: at + len(name)] + src[at + len(name) + 3 :]
        src = src[: m.start()] + f"{pad}var {name}: {kind} = {value};" + src[m.end() :]
        text = None
    return src


def declarations(src):
    """Declare a captured variable at each assignment that no other one can reach."""
    text = None
    for m in reversed(list(_BARE.finditer(src))):
        pad, name, kind = m.groups()
        text = text or _Text(src)
        masked = text.masked
        lo, hi = m.end(), text.end(m.start())
        if not _captured(text, name, lo, hi):
            continue
        writes = list(re.compile(rf"^( *){name} = ", re.M).finditer(masked, lo, hi))
        other = re.search(
            rf"(?<![\w.]){name} (?:[-+*/%&|^]|<<|>>)?= |(?<![\w.]){name}(?:\+\+|--)", masked[lo:hi]
        )
        spans = []
        for w in writes:
            spans.append((w.start(), text.end(w.start())))
        if not spans or any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
            continue
        assigned = len(
            re.findall(
                rf"(?<![\w.]){name} (?:[-+*/%&|^]|<<|>>)?= |(?<![\w.]){name}(?:\+\+|--)", masked[lo:hi]
            )
        )
        if not other or assigned != len(writes):
            continue
        if any(not any(a <= at < b for a, b in spans) for at in _uses(masked, name, lo, hi)):
            continue
        for w in reversed(writes):
            at = w.start() + len(w[1])
            src = src[:at] + f"var {name}: {kind} = " + src[at + len(name) + 3 :]
        src = src[: m.start()] + src[m.end() :]
        text = None
    return src


def recover(src, orig, rebuilt, pseudo):
    """Propose capture declarations while the rebuilt method still differs."""
    if not orig or not rebuilt or orig == rebuilt:
        return src
    return declarations(cells(src))
