"""Paired callback recovery for traversal and coordinate expressions."""

import re
import textwrap

from . import skills, traversal
from .site_callbacks import _boxes, _room


def _forward(src, module):
    """Invert a one-argument adapter through the existing context decoder."""
    wrapper = re.compile(
        r"(?:function\((\w+): Float\): Void \{ |"
        r"\((\w+): Float\) -> )(__anon_\d+)\((__ClosureCtx_\d+\.Ctx\(\w+(?:, \w+)*\)), (\w+)\)(; })?"
    )

    def repl(m):
        void = m[1] is not None
        if (m[1] or m[2]) != m[5] or bool(m[6]) != void:
            return m[0]
        bind = f"({m[3]}).bind({m[4]}, _)"
        lifted = skills._lift(skills._BIND.fullmatch(bind), module)
        if not re.match(r"function\(\w+: Float\): " + ("Void" if void else "Bool") + r" \{", lifted):
            return m[0]
        pad = src[src.rfind("\n", 0, m.start()) + 1 : m.start()]
        return lifted.replace("\n", "\n" + pad[: len(pad) - len(pad.lstrip(" "))])

    return wrapper.sub(repl, src)


def coordinates(src, original, rebuilt, module):
    if "__ClosureCtx_" not in src or "new tool.CPoint(" not in src:
        return src
    left = "\n".join(original["ops"])
    right = "\n".join(rebuilt["ops"])
    if (
        left.count("LevelMap.getRoomAt.") != 4
        or right.count("LevelMap.getRoomAt.") != 4
        or right.count("ToVirtual.") != left.count("ToVirtual.") + 1
    ):
        return src
    # Keep the x computations and the receiver loads in place. The constructor
    # allocation and the record's first field store both precede the y read.
    room = (
        r"var (?P<room>\w+): Room;\s+if \((?P<recv>\w+)\._level == null\) \{\s+(?P=room) = null;\s+} else \{\s+"
        r"var (?P<map>\w+): LevelMap = \((?P=recv)\._level == null \? null : (?P=recv)\._level\.map\);\s+"
        r"(?P=room) = (?P=map)\.getRoomAt\((?P=recv)\.cx, (?P=recv)\.cy\);\s+}\s+"
    )
    point = re.compile(room + r"(this\.\w+ = new tool\.CPoint\(\w+, )(?P=room)(\.y \+ \w+\.cy\);)")
    record = re.compile(
        r"var (?P<obj>\w+): \{ var x: Int; var y: Int; };\s+(?P=obj) = cast \{};\s+(?P=obj)\.x = (?P<x>\w+);\s+"
        + room
        + r"(?P=obj)\.y = (?P=room)(\.y \+ \w+\.cy);\s+return (?P=obj);"
    )
    a = point.search(src)
    b = record.search(src)
    if not a or not b or a.end() > b.start():
        return src
    q = src[: a.start()] + a[4] + _room(a["recv"]) + a[5] + src[a.end() : b.start()]
    q += f"return {{ x: {b['x']}, y: {_room(b['recv'])}{b[6]} }};" + src[b.end() :]
    lifted = _forward(q, module)
    return _boxes(lifted) if lifted != q else src


def learn_disc(method):
    """Adapt a verified two-endpoint sight check to an expression context."""
    if not re.match(
        r"public function sightCheckCase\(tx: Int, ty: Int, ignoreOneWay: Bool = false, ignoreSpotType: Null<Int>\): Bool \{",
        method,
    ):
        return None
    body = textwrap.dedent("\n".join(method.splitlines()[1:-1]))
    if (
        not body.startswith("var self = this;\n")
        or body.count("this.") != 2
        or "this.cx;" not in body
        or "this.cy;" not in body
    ):
        return None
    if (
        body.count("if (ignoreSpotType != null)") != 4
        or body.count("ignoreOneWay &&") != 4
        or body.count("return ") != 2
    ):
        return None
    if any(x in body for x in ('"', "'", "//", "/*", "super.", "rtWalk")):
        return None
    gate = re.search(r"(?m)^if \((\w+)\) \{\n    return false;\n}\n", body)
    result = re.search(r"\nreturn (\w+);$", body)
    if not gate or not result or gate.end() > result.start():
        return None
    rest = body[gate.end() : result.start()]
    # A return in the helper only finishes the inlined test, not the callback.
    return (
        body[: gate.start()]
        + "var rtWalk: Bool;\n"
        + gate[0].replace("return false;", "rtWalk = false;").rstrip()
        + " else {\n"
        + textwrap.indent(rest, "    ")
        + f"\n    rtWalk = {result[1]};\n"
        + "}"
    )


def disc(src, original, rebuilt, template):
    if not template or "Bresenham.iterateDisc(" not in src or "rtWalk" in src:
        return src
    if src.count("if (false) {") != 8 or src.count("if (null != null) {") != 4:
        return src

    def has_inputs(z):
        ops = z["ops"]
        if (
            len(ops) < 2
            or not ops[0].endswith(". False")
            or not ops[0].startswith("Bool. ")
            or not ops[1].startswith("Null. ")
        ):
            return False
        slot = ops[1].split(". ")[1]
        return (
            sum(op.startswith("JNull. " + slot + ". ") for op in ops) == 4
            and sum(op.startswith("SafeCast.") and op.endswith(". " + slot) for op in ops) == 4
        )

    if sum(map(has_inputs, original.get("children", {}).values())) != 1 or any(
        map(has_inputs, rebuilt.get("children", {}).values())
    ):
        return src
    call = re.search(
        r"(?m)^( +)Bresenham\.iterateDisc\((\w+)\.cx, \2\.cy, [^;\n]+, \((\w+), (\w+)\) -> \{\n", src
    )
    if not call:
        return src
    indent = call[1]
    arg, x, y = call[2], call[3], call[4]
    decls = re.match(r"(?: +var \w+: (?:Bool|Int|SpotFlags|LevelMap);\n)+", src[call.end() :])
    if not decls:
        return src
    keep = call.end() + decls.end()
    pattern = re.compile(
        r"(?m)^"
        + indent
        + r"var (\w+): Entity = "
        + arg
        + r";\s+var \w+: Int = "
        + arg
        + r"\.lastStablePt\.cx;\s+var \w+: Int = "
        + arg
        + r"\.lastStablePt\.cy;\s+var \w+: Int = "
        + x
        + r";\s+var \w+: Int = "
        + y
        + r";\s+var \w+: LevelMap = \(\1\._level == null \? null : \1\._level\.map\);"
    )
    begin = pattern.search(src, keep)
    if not begin or any(
        not line.strip().startswith("var ") for line in src[keep : begin.start()].splitlines()
    ):
        return src
    end = re.search(
        r"(?m)^"
        + indent
        + r"    (\w+) = \w+;\n"
        + indent
        + r"}\n"
        + indent
        + r"if \(\1\) \{(?=\s+var \w+: pr\.Level = "
        + arg
        + r"\._level;)",
        src[begin.end() :],
    )
    if not end:
        return src
    removed = src[begin.start() : begin.end() + end.start()]
    if (
        removed.count(".fastSpots.length") != 4
        or removed.count("cast(null, Int)") != 4
        or removed.count("if (false) {") != 8
    ):
        return src
    if any(t in removed for t in ("return ", "throw ", "++", "--", "function(")):
        return src
    suffix = src[begin.end() + end.end() :]
    names = set(re.findall(r"\bvar (\w+)", template)) | {"ignoreOneWay", "ignoreSpotType"}
    if names.intersection(re.findall(r"\b\w+\b", src[: call.end()] + src[keep : begin.start()] + suffix)):
        return src
    body = template.replace("var self = this;", f"var self: Entity = {arg};")
    body = body.replace("this.cx;", arg + ".lastStablePt.cx;").replace("this.cy;", arg + ".lastStablePt.cy;")
    body = re.sub(r"\b(tx|ty)\b", lambda m: x if m[1] == "tx" else y, body)
    head = "var ignoreOneWay: Bool = false;\nvar ignoreSpotType: Null<Int> = null;\n"
    return (
        src[: call.end()]
        + src[keep : begin.start()]
        + textwrap.indent(head + body + "\nif (rtWalk) {", indent)
        + suffix
    )


def _charge(src):
    # Restore the field receiver check before allocating either closure.
    pattern = re.compile(
        r"(?m)^( +)var (\w+): \(Void -> AnimManager\) = \(\) -> \{\n"
        r"((?:\1.*\n)+?) *};\s+var (\w+): \(Void -> Void\);\s+\4 = \2;\s+(\w+\.dynOnChargeStart) = \4;"
    )
    m = pattern.search(src)
    if not m or not m[3].strip().endswith(";") or "return " not in m[3]:
        return src
    return (
        src[: m.start()]
        + m[1]
        + m[5]
        + " = function(): AnimManager {\n"
        + m[3]
        + m[1]
        + "};"
        + src[m.end() :]
    )


def _bump(src):
    # Restore receiver check before the two random draws. Only consume
    # staged reads of plain coordinates, preserving the scale constants.
    head = re.search(
        r"(?m)^( +)var (\w+): Int;\n\1if \((\w+) == null\) \{\n\1    \2 = this\.dir;\n\1} else \{\n", src
    )
    if not head:
        return src
    pad, xd, obj = head.groups()
    tail = re.search(
        r"(?m)^" + pad + obj + r"\.bump\((\w+), (\w+) \* \((\d+\.\d+) \+ (\w+) \* (\d+\.\d+)\), null\);",
        src[head.end() :],
    )
    if not tail:
        return src
    fragment = src[head.end() : head.end() + tail.start()]
    fields = {}

    def simplify(s):
        return re.sub(r"(?<![.\w])\w+\b", lambda m: fields.get(m[0], m[0]), s)

    closed = False
    for raw in fragment.splitlines():
        line = raw.strip()
        if line == "}":
            if closed:
                return src
            closed = True
            continue
        if re.fullmatch(r"var \w+: [\w.]+;", line):
            continue
        m = re.fullmatch(r"(?:var )?(\w+)(?:: [\w.]+)? = ([^;]+);", line)
        if not m or m[1] in fields:
            return src
        dest, rhs = m.groups()
        expr = simplify(rhs)
        if expr in ("this", "Math.random()") or re.fullmatch(
            r"(?:this|" + obj + r")\.(?:cx|cy|xr|yr|hei)", expr
        ):
            fields[dest] = expr
        elif re.fullmatch(r"[\w.]+ \+ [\w.]+", expr):
            fields[dest] = "(" + expr + ")"
        elif dest == xd and not closed:
            test = re.fullmatch(r"\((.+) < (.+) \? (-?1) : (-?1)\)", expr)
            if (
                not test
                or test[1] != f"({obj}.cx + {obj}.xr) * 24.0"
                or test[2] != "(this.cx + this.xr) * 24.0"
            ):
                return src
            fields[xd] = f"({obj} == null ? this.dir : ({test[2]} > {test[1]} ? {test[3]} : {test[4]}))"
        elif closed and (expr.startswith(("(", "this.")) or rhs in fields):
            fields[dest] = expr
        else:
            return src
    if not closed or fields.get(tail[4]) != "Math.random()" or fragment.count("Math.random()") != 2:
        return src
    x = fields.get(tail[1], "")
    y = fields.get(tail[2], "")
    if xd not in fields or not x.startswith(fields[xd] + " * (") or x.count("Math.random()") != 1:
        return src
    if (
        not y.startswith("((this.cy + this.yr) * ")
        or f" < ({obj}.cy + {obj}.yr) * " not in y
        or y.count("?") != 1
    ):
        return src
    if re.findall(r"[\w.]+\(", x + y) != ["Math.random("]:
        return src
    rest = src[head.end() + tail.end() :]
    if any(re.search(r"(?<!\.)\b" + name + r"\b", rest) for name in fields):
        return src
    return (
        src[: head.start()]
        + pad
        + f"{obj}.bump({x}, {y} * ({tail[3]} + Math.random() * {tail[5]}), null);"
        + rest
    )


def skill_walk(src, original, rebuilt, module, pattern):
    """A lifted skill body can itself contain a folded grid walk."""
    if not pattern or ".dynOnChargeStart" not in src or "__ClosureCtx_" not in src:
        return src
    if not list(traversal.guards(original)) or any(traversal.guards(rebuilt)):
        return src
    q = _forward(src, module)
    if q == src:
        return src
    q, blocks = traversal.restore(q, original, rebuilt, pattern)
    if not blocks:
        return src
    attack = _bump(q)
    if attack == q:
        return src
    ready = _charge(attack)
    return ready if ready != attack else src
