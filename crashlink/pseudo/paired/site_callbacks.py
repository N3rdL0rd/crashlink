"""Pair Haxe callback sites with evidence inside lifted HashLink bodies."""

import re

from . import construction
from .locations import _method_end


def _tree(node):
    yield node
    for pc in sorted(node.get("children", {}), key=int):
        yield from _tree(node["children"][pc])


def _calls(node):
    # Use each function's own register namespace. Concatenation before
    # reaching-def analysis could confuse an earlier child's last write.
    result = {}
    for item in _tree(node):
        for key, rows in construction._calls(item["ops"]).items():
            result.setdefault(key, []).extend(rows)
    return result


def _optional_time(src, original, rebuilt, signatures):
    name = "GameCinematic.heroWalkUntil"
    key = ("CallN", name, 6)
    info = signatures.get(name)
    if not info or info[0] != 5 or info[3] or info[2][3] != "Float":
        return src
    calls = list(re.finditer(r"\bthis\.heroWalkUntil\(", src))
    a = _calls(original).get(key, [])
    b = _calls(rebuilt).get(key, [])
    if not calls or not len(calls) == len(a) == len(b):
        return src
    out = src
    for m, old, new in reversed(list(zip(calls, a, b))):
        if old[4] != "null" or new[4] in (None, "null"):
            continue
        args, end = construction._args(src, m.end())
        if len(args) != 5 or args[-1] != "null":
            continue
        text = construction._rewrite(args, {3: new[4]}, info)
        if text:
            out = out[: m.end()] + text + out[end:]
    return out


def _bounds(src):
    # Some lifted loops contained both a manual test and Haxe's own
    # checked array read. Only fold the exact null/read diamond.
    test = re.compile(
        r"if \(\((\w+) : UInt\) >= \((\w+)\.length : UInt\)\) \{\s+"
        r"(\w+) = null;\s+} else \{\s+"
        r"(?:var (\w+): hl.NativeArray<Dynamic>;\s+\4 = \(@:privateAccess \(cast \2 : hl.types.ArrayObj<Dynamic>\).array\);\s+)?"
        r"var (\w+): [\w.]+;\s+\5 = \2\[\1\];\s+\3 = \5;\s+}"
    )
    return test.sub(r"\3 = \2[\1];", src)


def _tween(src):
    # An inferred expression-bodied arrow followed by a typed assignment
    # can add two more functions for boxing and discarding a return value.
    q = re.sub(r"(\(Void -> Dynamic\) = )\(\) -> ([^;{}\n]+);", r"\1function(): Dynamic { return \2; };", src)
    return re.sub(
        r"(\(\(Dynamic\) -> Void\) = )\((\w+)\) -> ([^;{}\n]+);", r"\1function(\2: Dynamic): Void { \3; };", q
    )


_ROOM = re.compile(
    r"if \((\w+)\._level == null\) \{\s+(\w+) = null;\s+} else \{\s+"
    r"if \(\1\._level == null\) \{\s+(\w+) = null;\s+} else \{\s+"
    r"\3 = \1\._level.map;\s+}\s+\2 = \3\.getRoomAt\(\1\.cx, \1\.cy\);\s+}"
)


def _room(recv):
    return (
        f"({recv}._level == null ? null : ({recv}._level == null ? null : "
        f"{recv}._level.map).getRoomAt({recv}.cx, {recv}.cy))"
    )


def _position(src):
    def replace(m):
        return m[4] + _room(m[1]) + ".x"

    return re.sub(_ROOM.pattern + r"\s+(\w+\.setPosCase\()\2\.x", replace, src)


def _adapters(literal, module):
    # Only eliminate helpers proved to be the two type adapters. A similar
    # call through a helper with its own effects is not interchangeable.
    names = re.findall(r"\b__anon_\d+\b", literal)
    if len(names) != 2 or names[0] == names[1]:
        return False
    getter = r"\((\w+): \(Void -> Dynamic\)\): Float \{\s+return cast\(\1\(\), Float\);\s+}"
    setter = r"\((\w+): \(\(Dynamic\) -> Void\), (\w+): Float\): Void \{\s+\1\(\2\);\s+}"
    return all(
        len(re.findall(r"public static function " + name + pattern, module)) == 1
        for name, pattern in zip(names, (getter, setter))
    )


def _spawn(src, module):
    # Keep the delay receiver's check ahead of closure construction.
    # Move only a single-use local with a balanced function literal.
    head = re.search(r"(?m)^( +)var (\w+): \(Void -> Void\) = (\(\) -> \{)\n", src)
    if not head or len(re.findall(r"\b" + head[2] + r"\b", src)) != 2:
        return src
    end = _method_end(src, head.end() - 1, len(src))
    if end is None or src[end : end + 2] != "};":
        return src
    tail = src[end + 2 :]
    place = re.match(r"\s+var (\w+): Int = (\w+)\.cy;\s+var (\w+): Room;\s+", tail)
    if not place:
        return src
    room = _ROOM.match(tail, place.end())
    if not room or room[1] != place[2] or room[2] != place[3]:
        return src
    call = re.match(
        r'\s+(\w+\.addS\("", )'
        + head[2]
        + r"(, [0-9.]+ \* \()"
        + place[1]
        + r"( - \(\d+ \+ )"
        + room[2]
        + r"\.y",
        tail[room.end() :],
    )
    if not call:
        return src
    literal = src[head.start(3) : end + 1]
    cap = re.search(r"var (\w+): Array<Float> = \[([0-9.]+)\];", literal)
    if not _adapters(literal, module):
        return src
    if not cap or literal.count(cap[1] + "[0]") != 3:
        return src
    literal = literal.replace(cap[0], f"var {cap[1]}: Float = {cap[2]};")
    literal = re.sub(r"(?<![.\w])" + cap[1] + r"\[0\]", cap[1], literal)
    literal = re.sub(r"\((\w+) == null \? null : \(\) -> __anon_\d+\(\1\)\)", r"\1", literal)
    literal = re.sub(
        r"if \((\w+) == null\) \{\s+(\w+) = null;\s+} else \{\s+\2 = \((\w+): Float\) -> __anon_\d+\(\1, \3\);\s+}",
        r"\2 = \1;",
        literal,
    )
    literal = re.sub(
        r"\b(\w+) \+ \((\w+) - \1\) \* " + cap[1] + r"\b", r"\1 + (\2 - (\1 : Float)) * " + cap[1], literal
    )
    return (
        src[: head.start()]
        + head[1]
        + call[1]
        + literal
        + call[2]
        + room[1]
        + ".cy"
        + call[3]
        + _room(room[1])
        + ".y"
        + tail[room.end() + call.end() :]
    )


def _static_accessors(src):
    # A null-tested static accessor must be typed before it is adapted to
    # the tween API's Float signature. Match repeated paths and arguments.
    pair = re.compile(
        r"(?m)^( +)if \(\(\(\) -> ([\w.]+)\) == null\) \{\s+(\w+) = null;\s+} else \{\s+"
        r"\3 = function\(\): Float \{\s+return cast\(\(\(\) -> \2\)\(\), Float\);\s+};\s+}\s+"
        r"if \(\(\((\w+)\) -> \2 = cast\(\4, Float\)\) == null\) \{\s+"
        r"(\w+) = null;\s+} else \{\s+\5 = \(\4\) -> \2 = cast\(\4, Float\);\s+}"
    )
    if "rtGetter" in src or "rtSetter" in src:
        return src
    q = pair.sub(
        r"\1var rtGetter: Void -> Dynamic = function(): Dynamic { return \2; };\n"
        r"\1\3 = rtGetter;\n\1var rtSetter: Dynamic -> Void = function(\4: Dynamic): Void { \2 = cast(\4, Float); };\n\1\5 = rtSetter;",
        src,
    )
    if q == src:
        return src
    cap = re.search(r"var (\w+): Array<Dynamic> = \[false\];", q)
    if not cap:
        return q
    k = cap[1]
    # The loop closes over one mutable Boolean. Stage the new expression
    # before its arguments instead of evaluating the random calls first.
    pat = re.compile(
        r"var (\w+): Int;\s+var (\w+): pr.Level = ([\w.]+\._level);\s+var (\w+): Int = ([^;\n]+);\s+"
        rf"var (\w+): Bool = {k}\[0\];\s+var (\w+): Int = \(\6 \? ([^;\n]+) : 0\);\s+"
        r"var (\w+): Int = \4 - \7;\s+var (\w+): Int = ([\w.]+\.cy);\s+"
        rf"var (\w+): Bool = {k}\[0\];\s+if \(\12\) \{{\s+\1 = (\d+);\s+}} else \{{\s+\1 = ([^;\n]+);\s+}}\s+"
        rf"\(new ([\w.]+)\(\2, \9, \10 \+ \1, (\d+), {k}\[0\]\)\).init\(\);"
    )
    m = pat.search(q)
    write = re.compile(
        r"var (\w+): Array<Dynamic> = " + k + r";\s+(var \w+: Int = [^;\n]+;)\s+\1\[0\] = (\w+ == 0);"
    )
    if not m or not write.search(q) or q.count(k + "[0]") != 3:
        return q
    expression = (
        f"(new {m[15]}({m[3]}, {m[5]} - ({k} ? {m[8]} : 0), "
        f"{m[11]} + ({k} ? {m[13]} : {m[14]}), {m[16]}, {k})).init();"
    )
    q = q[: m.start()] + expression + q[m.end() :]
    q = write.sub(r"\2 " + k + r" = \3;", q)
    return q.replace(cap[0], f"var {k}: Bool = false;")


def cinematic(src, original, rebuilt, signatures, module=""):
    if ".create_(" not in src and "Tweenie.inline" not in src:
        return src
    if "Void -> Dynamic" not in src and "== null) {" not in src:
        return src
    a = "\n".join(op for n in _tree(original) for op in n["ops"])
    b = "\n".join(op for n in _tree(rebuilt) for op in n["ops"])
    if "Tweenie.create_." not in a or "Tweenie.create_." not in b:
        return src
    q = src
    if a.count("InstanceClosure.") < b.count("InstanceClosure."):
        q = _tween(src)
        if "__anon_" in q and "Delayer.addS." in a and "getRoomAt." in a:
            q = _spawn(q, module)
    if "StaticClosure." in a and "ArrayDyn.alloc." in b:
        q = _static_accessors(q)
    if q == src:
        return src
    if "getRoomAt." in a:
        q = _position(q)
    if a.count("JUGte.") < b.count("JUGte."):
        q = _bounds(q)
    if "HSprite.setFrame." in a:
        # The default frame is also interpolated in the inline error path.
        # Supplying a literal lets Haxe fold the suffix on that path.
        q = re.sub(r'(var (\w+): HSprite = [\w.]+;\s+\2\.set\(null, "\w+")\);', r"\1, 0, false);", q)
        q = re.sub(r"(var \w+: en\.mob\.boss\.giant\.HandBase);", r"\1 = null;", q)
        if "HSprite.__constructor__." in a and a.count("Ref. ") > b.count("Ref. "):
            q = re.sub(r'(new HSprite\([\w.]+, "\w+")\)', r"\1, 0)", q)
    return _optional_time(q, original, rebuilt, signatures)


def _boxes(src):
    # Keep one-element capture literals whole through Haxe's array lowering.
    return re.sub(
        r"(: Array<(?:Int|Float|Bool|Null<Float>)> = )(\[(?:-?\d+(?:\.\d+)?|true|false)\]);",
        r"\1(untyped \2);",
        src,
    )


def _angles(src):
    if "rtAim" in src or "rtSource" in src:
        return src
    q = re.sub(
        r"(?m)^( +)(\w+\[0\]) = (\(this\.getClampedShootAng\([^;\n]+\) : Float\));$",
        r"\1var rtAim: Float = \3;\n\1\2 = rtAim;",
        src,
    )
    if q != src:
        q = re.sub(
            r"(?m)^( +)if \((this\.\w+) && !(this\.cd\.fastCheck\.exists\(\d+\))\) \{\n"
            r"((?:\1    [^\n]*\n)+)\1} else \{\n\1    return false;\n\1}\n\1if \(!",
            r"\1if (!\2 || \3) {\n\1    return false;\n\1}\n\1{\n\4\1}\n\1if (!",
            q,
        )
    return re.sub(
        r"(?m)^( +)(\w+\[0\]) = \(\((\w+) != null \? \3 : \2\) : Null<Float>\);$",
        r"\1var rtSource: Null<Float> = \3;\n\1\2 = ((rtSource != null ? \3 : \2) : Null<Float>);",
        q,
    )


def _clamp(src):
    pat = re.compile(r"(?m)^( +)var (\w+): Array<Float> = (\w+);\n\1\2\[0\] = \(\2\[0\]\) \+ ([^;\n]+);$")
    m = pat.search(src)
    if not m:
        return src
    k = m[3]
    q = pat.sub(r"\1\3[0] += \4;", src, count=1)
    return re.sub(
        r"if \((this\.[\w.]+ \+ this\.[\w.]+) >= (\(" + k + r"\[0\] : Float\))\)", r"if (\2 <= \1)", q
    )


def capture(src, original, rebuilt, signatures, module):
    if not re.search(r": Array<(?:Int|Bool|Float|Null<Float>)> = \[(?:-?\d+(?:\.\d+)?|false|true)\];", src):
        return src
    if not original.get("children") or not rebuilt.get("children"):
        return src
    if (
        (".getClampedShootAng(" in module and "__anon_" in src)
        or ".getClampedShootAng(" in src
        or ".distAngMax" in src
        or "this.bossRoom.x + this.battleZone.cx" in src
    ):
        from ..retry import anonymous

        if anonymous.eligible(original, rebuilt):
            q, _ = anonymous.propose(src, original, rebuilt, signatures, module)
            return _angles(_clamp(_boxes(q)))
    if sum(".__expand." in op for op in original["ops"]) < sum(".__expand." in op for op in rebuilt["ops"]):
        return _boxes(src)
    return src


def input_tween(src, original, rebuilt, signatures, module):
    """Fold controller queries together with a tween's integer size argument."""
    if "CUSTOM_STAGE_HEIGHT" not in src or "manualLock" not in src:
        return src
    if not all(any("Controller.padIsPressed." in op for op in z["ops"]) for z in (original, rebuilt)):
        return src
    from . import input_calls

    q = cinematic(src, original, rebuilt, signatures, module)
    if q == src:
        return src
    folded = input_calls.fold(q)
    if folded == q:
        return src
    # Checking the tween receiver precedes the stage query. Preserve the
    # integer join so there is one Float conversion after the two arms.
    site = re.compile(
        r"var (\w+): Int = (\(([\w.]+\.CUSTOM_STAGE_HEIGHT) > 0 \? \3 : hxd\.Window\.getInstance\(\)\.get_height\(\)\));\s+"
        r"(var \w+: Tween = \w+\.create_\(\w+, \w+, )\(\1 : Float\)"
    )
    m = site.search(folded)
    if not m or len(re.findall(r"\b" + m[1] + r"\b", folded)) != 2:
        return src
    return site.sub(r"\4((\2 : Int) : Float)", folded, count=1)
