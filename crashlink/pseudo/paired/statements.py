"""A line-based statement tree for decompiled Haxe, shared by the folding rules.

Decompiled sources put one statement or block header on each line, so braces at
the ends of lines are enough to find the tree. Rendering an untouched tree gives
the text back unchanged.
"""

import re


class Block:
    """A header line, its statements, any `} else {` continuations and the closer."""

    def __init__(self, head):
        self.head = head
        self.body = []
        self.rest = []
        self.close = None

    def lines(self):
        yield self.head
        for node in self.body:
            yield from node.lines() if isinstance(node, Block) else (node,)
        for head, body in self.rest:
            yield head
            for node in body:
                yield from node.lines() if isinstance(node, Block) else (node,)
        if self.close is not None:
            yield self.close


def parse(src):
    """The statement tree of decompiled source: one statement or block header per line."""
    root, stack = [], []
    target = root
    for line in src.split("\n"):
        text = line.strip()
        if text.startswith("}") and stack:
            block, outer = stack[-1]
            if text.endswith("{"):
                body = []
                block.rest.append((line, body))
                target = body
            else:
                block.close = line
                stack.pop()
                target = outer
        elif text.endswith("{"):
            block = Block(line)
            target.append(block)
            stack.append((block, target))
            target = block.body
        else:
            target.append(line)
    return root


def render(nodes):
    out = []
    for node in nodes:
        out.extend(node.lines() if isinstance(node, Block) else (node,))
    return "\n".join(out)


def uses(src, name):
    """Occurrences of the local `name`, ignoring fields that share it."""
    return len(re.findall(rf"(?:(?<=\.\.\.)|(?<![\w.])){name}(?!\w)", src))
