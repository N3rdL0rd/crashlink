"""An optional two-method proposal for a caller and its UI helper.

Keep these edits together. In the helper, an explicit dynamic array can
reuse the incoming optional reference register. That changes whether the
callee's default is recognizable in *other* methods. A successful caller
does not certify the helper. Require both results and audit the full build.
"""

import re

from . import skills


def _channels(src):
    if re.search(r"\b(?:red|green)\b", src):
        return src
    first = re.search(
        r"(?m)^( +)var (\w+): Int = (\w+) & 255;\n"
        r"\1var (\w+): Float = \(\3 >>> 16 & 255\) / 255\.0;\n"
        r"\1var (\w+): Float = \(\3 >>> 8 & 255\) / 255\.0;\n"
        r"\1var \w+: Float = \2 / 255\.0;",
        src,
    )
    if not first:
        return src
    pad, _, color, _, _ = first.groups()
    if not re.search(rf"\b{color}: Int\b", src.splitlines()[0]):
        return src
    q = first[0].replace(f"({color} >>> 16 & 255)", "red").replace(f"({color} >>> 8 & 255)", "green")
    return (
        src[: first.start()]
        + f"{pad}var red = {color} >>> 16 & 255;\n{pad}var green = {color} >>> 8 & 255;\n"
        + q
        + src[first.end() :]
    )


def _capture(src, module):
    box = re.search(r"var (\w+): Array<Dynamic> = \[false\];", src)
    if not box:
        return src
    flag = box[1]
    adapter = re.compile(
        r"(\w+\.[\w.]+\.(onMove|onPush) = )\((\w+): hxd\.Event\) -> "
        r"(__anon_\d+)\((__ClosureCtx_\d+\.Ctx\(\w+(?:, \w+)*\)), \3\);"
    )
    sites = list(adapter.finditer(src))
    if len(sites) != 2 or {m[2] for m in sites} != {"onMove", "onPush"}:
        return src
    q = src
    for m in reversed(sites):
        if not m[5].endswith(f", {flag})"):
            return src
        bind = skills._BIND.fullmatch(f"({m[4]}).bind({m[5]}, _)")
        if not bind:
            return src
        fun = skills._lift(bind, module)
        if not re.match(r"function\(\w+: hxd\.Event\): Void \{\n", fun):
            return src
        pad = src[src.rfind("\n", 0, m.start()) + 1 : m.start()]
        if pad.strip():
            return src
        q = q[: m.start()] + m[1] + fun.replace("\n", "\n" + pad) + ";" + q[m.end() :]
    write = re.search(rf"var (\w+): Array<Dynamic> = {flag};\s+\1\[0\] = true;", q)
    if not write or len(re.findall(rf"\b{write[1]}\b", q[q.index(box[0]) :])) != 2:
        return src
    if (
        len(re.findall(rf"\b{flag}\b", q)) != 4
        or q.count(flag + "[0]") != 2
        or flag + "[0] = false;" not in q
    ):
        return src
    q = q[: write.start()] + flag + " = true;" + q[write.end() :]
    return q.replace(box[0], f"var {flag}: Bool = false;", 1).replace(flag + "[0]", flag)


def _pair(caller, helper, module, name, old_call, new_call, old_helper, new_helper):
    """Return both candidates or None. Only consider direct calls to name."""
    for a, b in ((old_call, new_call), (old_helper, new_helper)):
        if (
            not a
            or not b
            or not a.get("type")
            or a["type"] != b.get("type")
            or not a.get("digest")
            or not b.get("digest")
            or a["digest"] == b["digest"]
            or a.get("reason")
            or b.get("reason")
            or not a.get("ops")
            or not b.get("ops")
        ):
            return None
    call = " " + name + ". "
    for record in (old_call, new_call):
        if sum(line_text.startswith("CallN.") and call in line_text for line_text in record["ops"]) < 2:
            return None
    if [op.partition(".")[0] for op in old_call["ops"][:10]] != [
        "Int",
        "UShr",
        "Int",
        "And",
        "Int",
        "UShr",
        "Int",
        "And",
        "Int",
        "And",
    ]:
        return None
    if not new_call["ops"][0].endswith(". 255"):
        return None
    original = "\n".join(old_helper["ops"])
    rebuilt = "\n".join(new_helper["ops"])
    allocated = re.search(
        r"Ref\. (r\d+)\. (r\d+)\nCall2\. r\d+\. hl\.types\.\$ArrayDyn\.alloc\. r\d+\. \1\b", rebuilt
    )
    if not allocated or "hl.types.$ArrayDyn.alloc." in original or "SetArray." not in original:
        return None
    default = (
        rf"JNotNull\. {allocated[1]}\. 2\nBool\. (r\d+)\. False\nJAlways\. 1\nUnref\. \1\. {allocated[1]}\b"
    )
    if not all(re.search(default, ops) for ops in (original, rebuilt)):
        return None
    a, b = _channels(caller), _capture(helper, module)
    return (a, b) if a != caller and b != helper else None


def _layout(src):
    """Inline widget arguments in allocation order and restore the frame default."""
    init = re.search(r"(?m)^    var (\w+): Int = 8;\n    var (\w+): Array<Float> = \[(\w+)\];$", src)
    if not init:
        return src
    slot = init[1]
    flow = re.search(
        r"(?m)^    var (\w+): h2d\.Object<Dynamic> = (\((\w+) == null \? this\.\w+ : \3\));\n"
        r"    (var \w+: (\w+) = new \5\(this, )\1\);$",
        src,
    )
    frame = re.search(
        rf"(?m)^    var (\w+): SpriteLib = ([\w.]+);\n    {slot} = 0;\n    new hl\.Ref\({slot}\);\n"
        rf"    var (\w+): HSprite = new HSprite\(\1, (\w+), {slot}\);$",
        src,
    )
    width = re.search(
        rf"(?m)^    var (\w+): Float = {slot};\n    var \w+: Float = [\d.]+ \* this\.get_pixelScale\(\);", src
    )
    if not (flow and width and frame and init.start() < flow.start() < width.start() < frame.start()):
        return src
    if src.count(f"UIBox.drawBoxMain({width[1]} * 0.5,") != 1 or src.count(f"var {slot}: Int = 8;") != 1:
        return src
    if any(len(re.findall(rf"\b{name}\b", src)) != 2 for name in (flow[1], frame[1], width[1])):
        return src
    first = re.search(
        r"(?m)^    var (\w+): Null<Float> = 0\.5;\n    var (\w+): Null<Float> = 0\.5;\n    if \(\2 == null\) \{",
        src,
    )
    smooth = re.search(
        rf"(?m)^    var (\w+): Null<Bool> = null;\n(?=    if \(\1 != null\) \{{\n        {frame[3]}\.smooth = \1;)",
        src,
    )
    if not first or not smooth or not width.start() < first.start() < frame.start() < smooth.start():
        return src
    if re.search(rf"\b{smooth[1]}\b", src[: smooth.start()]):
        return src
    q = src.replace(smooth[0], "", 1).replace(first[0], first[0].replace("    if", smooth[0] + "    if"), 1)
    q = q.replace(frame[0], f"    var {frame[3]}: HSprite = new HSprite({frame[2]}, {frame[4]}, 0);", 1)
    q = q.replace(flow[0], f"    {flow[4]}{flow[2]});", 1)
    q = q.replace(f"var {width[1]}: Float = {slot};", f"var {width[1]}: Float = ({slot} : Float) * 0.5;", 1)
    q = q.replace(f"UIBox.drawBoxMain({width[1]} * 0.5,", f"UIBox.drawBoxMain({width[1]},", 1)
    return q.replace(f"var {slot}: Int = 8;", f"var {slot}: Int;", 1)


def _values(src):
    """Turn the generated single-element aliases into a captured Float."""
    box = re.search(r"var (\w+): Array<Float> = \[(\w+)\];", src)
    if not box or not re.search(rf"\b{box[2]}: Float\b", src.splitlines()[0]):
        return src
    value = box[1]
    q = src.replace(box[0], f"var {value}: Float = {box[2]};", 1)
    # Replace each alias only within its immediate read / write sequence.
    clamp = re.search(
        rf"(?m)^( +)var (\w+): Float;\s+var (\w+): Array<Float> = {value};\s+var (\w+): Float = {value}\[0\];\s+"
        rf"if \(\4 < (\w+)\) \{{\s+\2 = \5;\s+}} else \{{\s+var (\w+): Float = {value}\[0\];\s+"
        rf"if \((\w+) < \6\) \{{\s+\2 = \7;\s+}} else \{{\s+\2 = {value}\[0\];\s+}}\s+}}\s+\3\[0\] = \2;\s+"
        rf"var (\w+): Int = Math\.round\({value}\[0\] / (\w+)\);\s+var (\w+): Float = \9;\s+"
        rf"var (\w+): Float = \8 \* \10;\s+var (\w+): Array<Float> = {value};\s+\12\[0\] = \11;",
        q,
    )
    if not clamp:
        return src
    pad, lo, hi, step = clamp[1], clamp[5], clamp[7], clamp[9]
    q = (
        q[: clamp.start()]
        + f"{pad}{value} = {value} < {lo} ? {lo} : ({value} > {hi} ? {hi} : {value});\n{pad}{value} = Math.round({value} / {step}) * {step};"
        + q[clamp.end() :]
    )
    sub = re.compile(
        rf"var (\w+): Array<Float> = {value};\s+var (\w+): Float = \1\[0\];\s+var (\w+): Float = {step};\s+\1\[0\] = \2 \+ -\3;"
    )
    add = re.compile(
        rf"var (\w+): Array<Float> = {value};\s+var (\w+): Float;\s+\2 = \1\[0\];\s+\1\[0\] = \2 \+ {step};"
    )
    q, n = sub.subn(f"{value} += -{step};", q)
    q, m = add.subn(f"{value} += {step};", q)
    if n != 1 or m != 1:
        return src
    q, n = re.subn(rf"var (\w+): Array<Float> = {value};\s+\1\[0\] = ", value + " = ", q)
    if n != 3 or re.search(rf"Array<Float> = {value};|\b{value}\[(?!0\])", q):
        return src
    return re.sub(rf"\b{value}\[0\]", value, q)


def _sprite_body(method, receiver):
    """Specialize a supplied inline setter with default frame and animation flags."""
    import textwrap

    if not method.startswith(
        "public inline function set(l: SpriteLib, g: String, frame: Int = 0, stopAllAnims: Bool = false): Void {\n"
    ):
        return None
    s = textwrap.dedent(method.split("\n", 1)[1].removesuffix("\n}"))
    skip = re.compile(
        r"if \(stopAllAnims && this\._animManager != null\) \{\s+this\.get_anim\(\)\.stopWithoutStateAnims\(null, null\);\s+\}\s+"
    )
    s, n = skip.subn("", s)
    if n != 1 or "stopAllAnims" in s or "rtY" in s:
        return None
    y = re.search(
        r"(?m)^( +)var (\w+): SpritePivot;\n\1\2 = this\.pivot;\n\1\2\.centerFactorX = this\.lib\.defaultCenterX;\n\1\2\.centerFactorY = this\.lib\.defaultCenterY;",
        s,
    )
    if not y:
        return None
    s = (
        s[: y.start()]
        + y[1]
        + "var rtY = this.lib.defaultCenterY;\n"
        + y[0].replace("this.lib.defaultCenterY;", "rtY;")
        + s[y.end() :]
    )
    s, n = re.subn(
        r"var (\w+): FrameData = \((\w+) == null \? null : \2\.frames\[frame\]\);\s+this\.frameData = \1;",
        r"this.frameData = \2 == null ? null : \2.frames[frame];",
        s,
    )
    if n != 1:
        return None
    return re.sub(r"\bthis\b", receiver, s)


def _events(src, setter):
    """Rebuild the repeated control reads and the sprite call in an event callback."""
    import textwrap

    from . import input_calls

    if src.count(".manualLock") != 4 or ".onUpdate = () -> {" not in src:
        return src
    q = input_calls.fold(src)
    if q.count(".isDownDir(") != 4 or ".manualLock" in q:
        return src
    pair = re.search(
        r"(?m)^( +)var (\w+): tool\.Controller\.ControllerAccess = (this\.\w+);\s+"
        r"var (\w+): Bool = \2\.isDownDir\((\d+)\);\s+if \(!\4\) \{\s+"
        r"var (\w+): tool\.Controller\.ControllerAccess = \3;\s+"
        r"(\w+) = \6\.isDownDir\((\d+)\);\s+(\w+) = !\7;\s+\} else \{\s+\9 = false;\s+\}\s+if \(\9\) \{",
        q,
    )
    if not pair:
        return src
    q = (
        q[: pair.start()]
        + f"{pair[1]}if (!{pair[3]}.isDownDir({pair[5]}) && !{pair[3]}.isDownDir({pair[8]})) {{"
        + q[pair.end() :]
    )
    q, n = re.subn(r"\((\w+)\) -> (\w+) = false;", r"function(\1: hxd.Event): Void { \2 = false; };", q)
    if n != 1:
        return src
    tail = re.search(
        r"(?m)^( +)var (\w+): [\w.]+ = (this\.\w+\[this\.\w+\]);\s+"
        r"if \(\2 != (\w+)\) \{\s+(\w+) = (\w+);\s+\} else \{\s+\5 = (\w+);\s+\}\s+"
        r"(\w+)\.set\(null, \5\);$",
        q,
    )
    if not tail:
        return src
    body = _sprite_body(setter, tail[8])
    if not body:
        return src
    pad = tail[1]
    arm = f"var l: SpriteLib = null;\nvar g: String = {tail[3]} != {tail[4]} ? {tail[6]} : {tail[7]};\nvar frame: Int = 0;\n"
    q = (
        q[: tail.start()]
        + pad
        + "@:privateAccess {\n"
        + textwrap.indent(arm + body, pad + "    ")
        + "\n"
        + pad
        + "}"
        + q[tail.end() :]
    )
    q = re.sub(rf"(?m)^ +var {tail[5]}: String;\n", "", q)
    return q


def _temps(src):
    """Keep the width and text conversions in disjoint integer live ranges."""
    import textwrap

    first = re.search(r"(?m)^    var (\w+): Int;\n    var (\w+): Float = \w+;", src)
    if not first:
        return src
    slot, value = first.groups()
    pattern = re.compile(
        rf"(?m)^( +){slot} = (\w+)\.paddingLeft;\n\1{slot} \+= (\w+);\n"
        rf"\1{slot} = \2\.set_paddingLeft\({slot}\);\n\1{slot} = (this\.\w+\.push\(\2\));$"
    )
    q, n = pattern.subn(r"\1\2.set_paddingLeft(\2.paddingLeft + \3);\n\1\4;", src)
    if n != 1:
        return src
    q, n = re.subn(
        rf"(?m)^( +){slot} = (Std\.int\([^\n;]+\));\n\1{slot} = (\w+)\.set_verticalSpacing\({slot}\);$",
        r"\1\3.set_verticalSpacing(\2);",
        q,
    )
    if n != 1:
        return src
    q, n = re.subn(
        rf"(?m)^( +){slot} = (\d+);\n\1var (\w+): Null<Int> = {slot};$", r"\1var \3: Null<Int> = \2;", q
    )
    if n != 3:
        return src
    origin = f"    {slot} = Pkg_libs_Process.CUSTOM_STAGE_WIDTH;"
    if origin not in q or len(re.findall(rf"\b{slot}\b", q[: q.index(origin)])) != 1:
        return src
    q = q.replace(f"    var {slot}: Int;\n", "", 1).replace(origin, "    var " + origin.strip(), 1)
    q, n = re.subn(
        rf"(?m)^( +)var (\w+): Float = {value};\n\1if \(\2 < (\w+)\) \{{$", rf"\1if ({value} < \3) {{", q
    )
    if n != 1:
        return src
    pos = re.search(
        r"(?m)^( +)var (\w+): Float = \w+\.x \+ \([^\n]+;\n\1(\w+)\.posChanged = true;\n\1\3\.x = \2;$", q
    )
    if not pos:
        return src
    q = (
        q[: pos.start()]
        + pos[1]
        + "{\n"
        + textwrap.indent(pos[0], "    ")
        + "\n"
        + pos[1]
        + "}"
        + q[pos.end() :]
    )
    return q


def propose(caller, helper, module, name, old_call, new_call, old_helper, new_helper, *, setter):
    """Generate the two complete edits. A verified setter and both callbacks are required."""
    pair = _pair(caller, helper, module, name, old_call, new_call, old_helper, new_helper)
    if not pair or not setter:
        return None
    a, q = pair
    for fn in (_layout, _values, _temps):
        revised = fn(q)
        if revised == q:
            return None
        q = revised
    result = _events(q, setter)
    return None if result == q else (a, result)
