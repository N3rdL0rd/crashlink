"""Compact generated source idioms with distinct HashLink lowering.

All functions operate on a single method and paired assembly listings. The
result is for a disposable build. In particular, narrowing an override must
also be valid for its parent and for every caller in the same project.
"""

import re
import textwrap


def _vector(src, left, right):
    # A direct comparison of two UInt expressions can materialize a Bool
    # before the branch. Inlining the Vector constructor preserves the
    # unsigned operand and branches directly over the allocation's last write.
    if (
        "rtLength" in src
        or "hl.types.$ArrayDyn.alloc." not in left
        or left.count("JUGte.") != 1
        or left.replace("JUGte.", "JSGte.") != right
        or not re.search(r"Int\. (r\d+)\. 0\nJUGte\. \1\. r\d+\. 5\nNullCheck\.", left)
    ):
        return src
    pattern = re.compile(
        r"^( +)var (\w+): Array<Dynamic> = \[\];\n"
        r"\1if \((\w+) > 0\) \{\n\1    \2\[\3 - 1\] = null;\n"
        r"\1\}\n\1(this\.\w+) = \2;$",
        re.MULTILINE,
    )
    m = pattern.search(src)
    if not m or not re.search(rf"\b{m[3]}: Int\b", src.splitlines()[0]):
        return src
    if len(re.findall(rf"\b{m[2]}\b", src)) != 3:
        return src
    return pattern.sub(
        r"\1var rtLength: UInt = \3;\n\1\4 = cast new haxe.ds.Vector<Dynamic>(rtLength);", src, count=1
    )


def _flag(src, left, right):
    # A captured Bool stored by the compiler in an ArrayObj is not an
    # explicit Array<Dynamic>. The latter dispatches through ArrayDyn.
    if (
        "std.alloc_array." not in left
        or "SetArray." not in left
        or "hl.types.$ArrayDyn.alloc." in left
        or "hl.types.$ArrayDyn.alloc." not in right
        or "GetArray." not in left
    ):
        return src
    box = re.search(r"(?m)^    var (\w+): Array<Dynamic> = \[(\w+)\];\n", src)
    if not box:
        return src
    name, flag = box.groups()
    if not re.search(rf"\b{flag}: Bool\b", src.splitlines()[0]) or len(re.findall(rf"\b{flag}\b", src)) != 2:
        return src
    write = re.search(
        rf"(?m)^( +)var (\w+): Bool = (\w+\(\));\n\1var (\w+): Array<Dynamic> = {name};\n\1\4\[0\] = \2;$",
        src,
    )
    if not write or any(len(re.findall(rf"\b{key}\b", src)) != 2 for key in (write[2], write[4])):
        return src
    q = src[: write.start()] + f"{write[1]}{flag} = {write[3]};" + src[write.end() :]
    q = q.replace(box[0], "", 1)
    sprite = re.search(
        rf'(?m)^    var (\w+): HSprite = new HSprite\(([\w.]+), \({name}\[0\] \? "[\w-]+" : "[\w-]+"\)\);$', q
    )
    if not sprite or q.count(name + "[0]") != 2:
        return src
    smooth = re.search(
        rf"(?m)^    var (\w+): Null<Bool> = null;\n(?=    if \(\1 != null\) \{{\n        {sprite[1]}\.smooth = \1;)",
        q,
    )
    if not smooth or smooth.start() <= sprite.end() or re.search(rf"\b{smooth[1]}\b", q[: smooth.start()]):
        return src
    q = q.replace(smooth[0], "", 1).replace(sprite[0], smooth[0] + sprite[0][:-2] + ", 0);", 1)
    q = q.replace(name + "[0]", flag)
    return src if re.search(rf"\b{name}\b", q) else q


def _entity_guard(src, left, right):
    # The original continues on a failed coordinate test. Haxe can also
    # write the successful branch's value directly if the other arm returns.
    if (
        not right.startswith("SafeCast.")
        or left.count("SafeCast.") != 0
        or right.count("SafeCast.") != 2
        or not re.search(r"JSGte\. r\d+\. r\d+\. 1\nJAlways\. -\d+", left)
    ):
        return src
    header = re.fullmatch(
        r"public override function \w+\((\w+): Array<Dynamic>\): Void \{", src.splitlines()[0]
    )
    if not header:
        return src
    key = header[1]
    loop = re.search(
        rf"(?m)^    for \((\w+) in \(cast {key} : Array<Entity>\)\) \{{\n"
        r"        if \(\1\.cx == this\.cx && \1\.cy >= this\.cy - (\w+) && this\.cy >= \1\.cy\) \{\n",
        src,
    )
    end = "        }\n    }\n}"
    if not loop or not src.endswith(end) or len(re.findall(rf"\b{key}\b", src)) != 2:
        return src
    obj, extent = loop.groups()
    body = src[loop.end() : -len(end)]
    # Require a local with one assignment and one final use, and a
    # terminating alternate branch. Never move writes across other work.
    joint = re.search(
        rf"(?m)^                var (\w+): Float;\n(                if \([^\n]+\) \{{\n"
        rf"                    {obj}\.cx -= {obj}\.dir;\n)"
        rf"                    \1 = (\({obj}\.dir == 1 \? [0-9.]+ : [0-9.]+\));\n"
        rf"(                \}} else \{{\n[\s\S]*?^                    return;\n                \}}\n)"
        rf"                {obj}\.xr = \1;\n            \}}\n\Z",
        body,
    )
    if not joint or len(re.findall(rf"\b{joint[1]}\b", src)) != 3:
        return src
    body = (
        body[: joint.start()]
        + joint[2]
        + f"                    {obj}.xr = {joint[3]};\n"
        + joint[4]
        + "            }\n"
    )
    if any(line and not line.startswith("            ") for line in body.splitlines()):
        return src
    return (
        # The loop only reads the input array. Haxe arrays are invariant.
        # Preserve callers passing arrays of concrete subclasses without
        # introducing a dynamic array conversion at the call site.
        f"@:overload(function<T:Entity>({key}: Array<T>): Void {{}}) "
        + src[: loop.start()].replace("Array<Dynamic>", "Array<Entity>", 1)
        + f"    for ({obj} in {key}) {{\n"
        + f"        if ({obj}.cx != this.cx || {obj}.cy < this.cy - {extent} || this.cy < {obj}.cy) {{\n"
        + "            continue;\n        }\n"
        + textwrap.indent(textwrap.dedent(body), "        ")
        + "    }\n}"
    )


def _area(src, left, right):
    # Check the original receiver before evaluating the item and power
    # arguments. The later coordinate temporary has its own, inner scope.
    if (
        "tryToKickGrenades" not in src
        or not re.search(r"GetThis\. (r\d+)\. \d+\nNullCheck\. \1\nGetThis\.", left)
        or not re.search(
            r"JSGte\. r\d+\. r\d+\. 2\nField\. (r\d+)\. [^\n]+\nJFalse\. \1\. 3\nBool\. r\d+\. False\nMov\.[^\n]+\nJAlways\.",
            left,
        )
        or not re.search(r"JSGte\.[^\n]+\nField\. (r\d+)\. [^\n]+\nJTrue\. \1\.", right)
    ):
        return src
    call = re.search(
        r"(?m)^        var (\w+): en\.Hero = (this\.\w+);\n"
        r"        var (\w+): tool\.InventItem = (this\.\w+);\n"
        r"        (\w+) = ([\d.]+ \+ Math\.random\(\) \* [\d.]+);\n"
        r"        \5 \*= (cast\([\w.]+, Float\));\n"
        r"        \1\.tryToKickGrenades\((\w+), \3, \5, ([^;\n]+)\);$",
        src,
    )
    if not call or any(len(re.findall(rf"\b{v}\b", src)) != 2 for v in [call[1], call[3]]):
        return src
    _, receiver, _, item, tmp, power, mul, area, tail = call.groups()
    declaration = f"    var {tmp}: Float;\n"
    if not src.split("\n", 1)[1].startswith(declaration):
        return src
    guard = re.search(
        r"(?m)^            var (\w+): Bool;\n            if \((\w+)\.life > 0 && !\2\.destroyed\) \{\n", src
    )
    if not guard or guard.start() <= call.end():
        return src
    flag, target = guard.groups()
    done = (
        f"            }} else {{\n                {flag} = false;\n            }}\n            if ({flag} && "
    )
    if src.count(done) != 1:
        return src
    block = src[guard.end() : src.index(done)]
    anchor = f"                    if ({area}.isCircle) {{\n                        if ({area}.relativeTo == null) {{\n                            {tmp} = {area}.x;"
    if block.count(anchor) != 1:
        return src
    # The declaration moves inside the last arm, so all remaining uses
    # must sit in this same scope.
    suffix = block[block.index(anchor) :]
    if len(re.findall(rf"\b{tmp}\b", src)) != 4 + len(re.findall(rf"\b{tmp}\b", suffix)):
        return src
    prefix = src[: call.start()].replace(declaration, "", 1)
    return (
        prefix
        + f"        {receiver}.tryToKickGrenades({area}, {item}, ({power}) * {mul}, {tail});"
        + src[call.end() : guard.start()]
        + f"            var {flag}: Bool;\n            if ({target}.life <= 0 || {target}.destroyed) {{\n"
        + f"                {flag} = false;\n            }} else {{\n"
        + block.replace(anchor, "                    var " + tmp + ": Float;\n" + anchor, 1)
        + src[src.index(done) :].replace(done, f"            }}\n            if ({flag} && ", 1)
    )


def _parts(src, left, right):
    # A folded upper bound has left an empty loop in the source. Check
    # that both the guard and the divisor read the same original register.
    if (
        "rtGroupFrame" in src
        or "rtParent" in src
        or "rtSmooth" in src
        or ".frames.length <= 0)" not in src
        or not right.startswith("Null.")
        or not re.search(r"Int\. (r\d+)\. 0\nInt\. (r\d+)\. 0\nJSLt\. \1\. \2\.", left)
    ):
        return src
    init = re.search(
        r"(?m)^    var (\w+): Null<h2d\.Object<Dynamic>> = null;\n"
        r"    var (\w+): Null<Bool> = null;\n    var (\w+): Int = 0;\n",
        src,
    )
    if not init:
        return src
    parent, smooth, count = init.groups()
    loop = re.search(rf"(?m)^( +)for \((\w+) in 0\.\.\.{count}\) \{{\n", src)
    if not loop or len(re.findall(rf"\b{count}\b", src)) != 2:
        return src
    bound = re.findall(
        r"Int\. (r\d+)\. ([1-9]\d*)\nInt\. (r\d+)\. 0\nMov\. (r\d+)\. \1\nLabel\n"
        r"JSGte\. \3\. \4\. \d+\nMov\. r\d+\. \3\nIncr\. \3\n",
        left,
    )
    if len(bound) != 1:
        return src
    reg, value, _, _ = bound[0]
    divisor = f"* {loop[2]} / ({value} - 1)"
    if (
        int(value) < 2
        or src.count(divisor) != 1
        or divisor not in src[loop.end() :]
        or not re.search(rf"Int\. (r\d+)\. 1\nSub\. (r\d+)\. {reg}\. \1\nToSFloat\. r\d+\. \2\b", left)
    ):
        return src
    q = src.replace(init[0], "", 1).replace(loop[0], f"{loop[1]}var {count}: Int = {value};\n" + loop[0], 1)
    q = q.replace(divisor, f"* {loop[2]} / ({count} - 1)")
    frame = re.search(
        r'(?m)^    if \(0 < 0 \|\| !(\w+)\.groups\.exists\(("[\w-]+")\) \|\| '
        r"\(\1\.groups\.get\(\2\) : LibGroup\)\.frames\.length <= 0\) \{$",
        q,
    )
    if not frame:
        return src
    q = q.replace(
        frame[0],
        "    var rtGroupFrame: Int = 0;\n"
        + frame[0].replace("0 < 0", "rtGroupFrame < 0").replace("<= 0", "<= rtGroupFrame"),
        1,
    )
    q, n = re.subn(
        r"(?m)^( +)(\w+) = (\w+\._infos);\n\1var (\w+): Int;\n\1\4 = cast\(\3\.(\w+), Int\);$",
        r"\1\2 = \3;\n\1var \4: Int;\n\1\4 = cast(\2.\5, Int);",
        q,
    )
    if n != 1:
        return src
    sites = list(re.finditer(rf"(?m)^( +)if \({parent} != null\) \{{\n\1    {parent}\.addChild\((\w+)\);", q))
    if len(sites) < 2 or any(len(re.findall(rf"\b{k}\b", q)) != 2 * len(sites) for k in (parent, smooth)):
        return src
    end = len(q)
    for i, site in reversed(list(enumerate(sites))):
        pad, sprite = site.groups()
        stop = q.find(f"{sprite}.smooth = {smooth};", site.end(), end)
        if stop < 0:
            return src
        stop = q.index(";", stop) + 1
        before = q[: site.start()]
        boundary = list(
            re.finditer(
                r"(?m)^" + pad + r"if \((\w+) == null\) \{\n" + pad + r"    \1 = 0\.0;\n" + pad + r"\}",
                before,
            )
        )
        if len(boundary) < 2:
            return src
        start = boundary[-2].start()
        block = q[start:stop]
        if block.count("new HSprite(") != 1 or len(re.findall(rf"\b{smooth}\b", block)) != 2:
            return src
        locals_ = f"{pad}var rtParent{i}: Null<h2d.Object<Dynamic>> = null;\n{pad}var rtSmooth{i}: Null<Bool> = null;\n"
        block = re.sub(rf"\b{parent}\b", f"rtParent{i}", block)
        block = re.sub(rf"\b{smooth}\b", f"rtSmooth{i}", block)
        q = q[:start] + locals_ + block + q[stop:]
        end = start
    return q


RULES = {"vector": _vector, "flag": _flag, "entity-guard": _entity_guard, "area": _area, "parts": _parts}
