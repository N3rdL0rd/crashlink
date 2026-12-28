"""Restore staging of generated Haxe expressions from paired HashLink operations."""

import re
from collections import Counter

from .skills import _QUOTED

_ID = r"[A-Za-z_]\w*"
_R = r"r\d+"
_FN = r"[\w.$]+"
_COMMENT = re.compile(_QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/")


def _fresh(src):
    used = None

    def fresh(stem):
        nonlocal used
        if used is None:
            used = set(re.findall(_ID, src))
        i, name = 1, stem
        while name in used:
            name = f"{stem}{i}"
            i += 1
        # The generated names are block-local; other sites can reuse them.
        return name

    return fresh


def _sites(pattern, staged, inline, src, a, b, render):
    matches = list(pattern.finditer(src))
    if not matches or len(staged.findall(a)) != len(matches) or len(inline.findall(b)) != len(matches):
        return src
    if staged.search(b) or inline.search(a):
        return src
    return pattern.sub(render, src)


_ITER_PUSH = re.compile(
    rf"^(?P<pad> +)while \((?P<it>{_ID})\.hasNext\(\)\) \{{\n"
    rf"(?P=pad)    (?P<array>{_ID})\.push\((?P=it)\.next\(\)\);\n(?P=pad)\}}$",
    re.M,
)


def _iterator_ops(staged):
    next_value = rf"CallMethod\. (?P<value>{_R})\. 1\. \[(?P=it)\]\n"
    check = rf"NullCheck\. (?P<array>{_R})\n"
    return re.compile(
        rf"Label\nNullCheck\. r(?P<it>\d+)\nCallMethod\. (?P<test>{_R})\. 0\. \[(?P=it)\]\n"
        rf"JFalse\. (?P=test)\. 4\n"
        + (next_value + check if staged else check + next_value)
        + rf"Call2\. {_R}\. hl\.types\.Array\w+\.push\. (?P=array)\. (?P=value)\nJAlways\. -8\b"
    )


_ITER_STAGED, _ITER_INLINE = map(_iterator_ops, (True, False))


def _iterator(src, a, b, fresh):
    def stage(m):
        pad, it, array = m.groups()
        value = fresh("sequenceValue")
        return (
            f"{pad}while ({it}.hasNext()) {{\n{pad}    var {value} = {it}.next();\n"
            f"{pad}    {array}.push({value});\n{pad}}}"
        )

    return _sites(_ITER_PUSH, _ITER_STAGED, _ITER_INLINE, src, a, b, stage)


_NUMBER = r"\d+\.\d+"
_RANDOM = rf"Call0\. (?P<rand>{_R})\. \$Math\.random\n"


def _coordinate_ops(staged, height):
    read = rf"Field\. (?P<scale>{_R})\. (?P=owner)\. (?P<slot>\d+)\n"
    if staged:
        read = read.replace("(?P=owner)", rf"(?P<owner>{_R})")
    cx_read = (
        rf"Field\. (?P<coord>{_R})\. " + (r"(?P=owner)" if staged else rf"(?P<owner>{_R})") + r"\. \d+\n"
    )
    return re.compile(
        (read + (rf"(?:NullCheck\. {_R}\n)?" if height else "") if staged else "")
        + cx_read
        + rf"ToSFloat\. (?P<base>{_R})\. (?P=coord)\nField\. (?P<frac>{_R})\. (?P=owner)\. \d+\n"
        rf"Add\. (?P=base)\. (?P=base)\. (?P=frac)\nFloat\. (?P<grid>{_R})\. 24\.0\n"
        r"Mul\. (?P=base)\. (?P=base)\. (?P=grid)\n"
        + _RANDOM
        + ("" if staged else read)
        + rf"Mul\. (?P<delta>{_R})\. (?P=rand)\. (?P=scale)\n"
        + (
            rf"Sub\. {_R}\. (?P=base)\. (?P=delta)"
            if height
            else rf"Int\. (?P<n>{_R})\. 2\nCall1\. {_R}\. \$Std\.random\. (?P=n)"
        )
    )


_HEIGHT = re.compile(
    rf", (?P<expr>\((?P<owner>{_ID})\.cy \+ (?P=owner)\.yr\) \* 24\.0 - Math\.random\(\) \* (?P=owner)\.hei)(?=\);$)",
    re.M,
)
_RADIUS = re.compile(
    rf", (?P<expr>\((?P<owner>{_ID})\.cx \+ (?P=owner)\.xr\) \* 24\.0 \+ Math\.random\(\) \* "
    r"(?P=owner)\.radius \* \(Std\.random\(2\) \* 2 - 1\))(?=, )"
)
_COORDINATES = [
    (pattern, field, name, _coordinate_ops(True, height), _coordinate_ops(False, height))
    for pattern, field, name, height in (
        (_HEIGHT, "hei", "sequenceHeight", True),
        (_RADIUS, "radius", "sequenceRadius", False),
    )
]


def _coordinates(src, a, b, fresh):
    for pattern, field, stem, staged, inline in _COORDINATES:
        if not pattern.search(src):
            continue
        left, right = [m["slot"] for m in staged.finditer(a)], [m["slot"] for m in inline.finditer(b)]
        if left != right or len(set(left)) != 1:
            continue
        name = fresh(stem)

        def stage(m):
            read = f"{m['owner']}.{field}"
            return f", {{ var {name} = {read}; {m['expr'].replace(read, name)}; }}"

        src = _sites(pattern, staged, inline, src, a, b, stage)
    return src


_COOLDOWN = re.compile(
    rf"^(?P<pad> +)(?P<call>{_ID}\._setCd\({_ID}, "
    rf"\((?P<offset>{_NUMBER}) \+ Math\.random\(\) \* (?P<width>{_NUMBER})\) \* )"
    r"(?P<owner>this\.cd)\.baseFps(?=, false, null\);$)",
    re.M,
)


def _cooldown_ops(staged):
    read = rf"GetThis\. (?P<owner>{_R})\. (?P<slot>\d+)\n"
    return re.compile(
        rf"Or\. (?P<key>{_R})\. (?P=key)\. {_R}\n"
        + (read if staged else "")
        + rf"Float\. (?P<sum>{_R})\. (?P<offset>{_NUMBER})\n"
        + _RANDOM
        + rf"Float\. (?P<spread>{_R})\. (?P<width>{_NUMBER})\nMul\. (?P=rand)\. (?P=rand)\. (?P=spread)\n"
        r"Add\. (?P=sum)\. (?P=sum)\. (?P=rand)\n"
        + ("" if staged else read)
        + rf"NullCheck\. (?P=owner)\nField\. (?P<fps>{_R})\. (?P=owner)\. \d+\n"
        rf"Mul\. (?P=sum)\. (?P=sum)\. (?P=fps)\nNull\. {_R}\nFloat\. {_R}\. 1000\.0\n"
        rf"Mul\. {_R}\. (?P=sum)\. {_R}\nCall1\. {_R}\. std\.math_ffloor\. {_R}\n"
        rf"[^\n]+\n[^\n]+\n(?:Mov\. [^\n]+\n)?NullCheck\. (?P<cd>{_R})\n"
        rf"Call2\. {_R}\. libs\.Cooldown\._getCdObject\. (?P=cd)\. (?P=key)"
    )


_CD_STAGED, _CD_INLINE = map(_cooldown_ops, (True, False))


def _cooldown(src, a, b, fresh):
    if "._setCd(" not in src:
        return src
    left, right = (_CD_STAGED.search(a), _CD_INLINE.search(b))
    if not left or not right or any(left[k] != right[k] for k in ("slot", "offset", "width")):
        return src

    def stage(m):
        if any(m[k] != left[k] for k in ("offset", "width")):
            return m[0]
        name = fresh("sequenceOwner")
        return f"{m['pad']}var {name} = {m['owner']};\n{m['pad']}{m['call']}{name}.baseFps"

    return _sites(_COOLDOWN, _CD_STAGED, _CD_INLINE, src, a, b, stage)


_STRING_SET = re.compile(
    rf"^(?P<pad> +)if \((?P<read>{_ID}\.{_ID}) != (?P<value>\"(?:[^\"\\\n]|\\.)*\")\) \{{\n"
    rf"(?:(?P=pad)    {_ID} = true;\n)?(?P=pad)    (?P=read) = (?P=value);",
    re.M,
)


def _string_ops(staged):
    read = rf"NullCheck\. (?P<owner>{_R})\nField\. (?P<field>{_R})\. (?P=owner)\. (?P<slot>\d+)\n"
    literal = rf"GetGlobal\. (?P<literal>{_R})\. global\[String\]\n"
    return re.compile(
        (
            literal + read + r"JEq\. (?P=literal)\. (?P=field)"
            if staged
            else read + literal + r"JEq\. (?P=field)\. (?P=literal)"
        )
        + rf"\. (?:2|4)\n(?:Bool\. {_R}\. True\nMov\. {_R}\. {_R}\n)?"
        + rf"GetGlobal\. (?P<value>{_R})\. global\[String\]\nSetField\. (?P=owner)\. (?P=slot)\. (?P=value)"
    )


_STRING_STAGED, _STRING_INLINE = map(_string_ops, (True, False))


def _string_compare(src, a, b):
    left, right = (_STRING_STAGED.search(a), _STRING_INLINE.search(b))
    if not left or not right or left["slot"] != right["slot"]:
        return src

    def swap(m):
        return m[0].replace(f"{m['read']} != {m['value']}", f"{m['value']} != {m['read']}", 1)

    return _sites(_STRING_SET, _STRING_STAGED, _STRING_INLINE, src, a, b, swap)


_SETTER = re.compile(
    rf"^(?P<pad> +)(?P<call>super\.(?P<factory>{_ID})\(\"[^\"\n]*\"(?:, null)+\)\."
    rf"(?P<setter>{_ID})\()(?P<field>this\.{_ID})\);$",
    re.M,
)


def _setter_ops(staged):
    load = rf"GetThis\. (?P<field>{_R})\. (?P<slot>\d+)\n"
    return re.compile(
        (load + rf"GetGlobal\. {_R}\. global\[String\]\n(?:Null\. {_R}\n)+" if staged else "")
        + rf"CallN\. (?P<obj>{_R})\. (?P<factory>{_FN})\. \[[^\n]+\]\nNullCheck\. (?P=obj)\n"
        + ("" if staged else load)
        + rf"Call2\. {_R}\. (?P<setter>{_FN})\. (?P=obj)\. (?P=field)"
    )


_SETTER_STAGED, _SETTER_INLINE = map(_setter_ops, (True, False))


def _setter(src, a, b, fresh):
    def sites(ops, pattern):
        return Counter((m["factory"], m["setter"], m["slot"]) for m in pattern.finditer(ops))

    staged, inline = sites(a, _SETTER_STAGED), sites(b, _SETTER_INLINE)
    if not staged or staged != inline:
        return src
    pairs = Counter(
        (factory.rsplit(".", 1)[1], setter.rsplit(".", 1)[1]) for factory, setter, _ in staged.elements()
    )
    matches = list(_SETTER.finditer(src))
    if pairs != Counter((m["factory"], m["setter"]) for m in matches):
        return src

    def stage(m):
        name = fresh("sequenceParent")
        return f"{m['pad']}var {name} = {m['field']};\n{m['pad']}{m['call']}{name});"

    return _SETTER.sub(stage, src)


_PUSH_CTOR = re.compile(
    rf"^(?P<pad> +)var (?P<x>{_ID}): Int;\n(?P=pad)(?P=x) = (?P<owner>{_ID})\.(?P<xfield>{_ID});\n"
    rf"(?P=pad)var (?P<y>{_ID}): Int;\n(?P=pad)(?P=y) = (?P=owner)\.(?P<yfield>{_ID});\n"
    rf"(?P=pad)var (?P<local>{_ID}): (?P<type>{_FN});\n"
    r"(?P=pad)(?P=local) = new (?P=type)\((?P=x), (?P=owner)\.(?P=yfield)\);\n"
    rf"(?P=pad)(?P<array>{_ID})\.push\((?P=local)\);$",
    re.M,
)


def _push_ctor_ops(staged):
    read = rf"Field\. (?P<x>{_R})\. (?P<owner>{_R})\. \d+\n"
    new = rf"New\. (?P<obj>{_R})\n"
    check = rf"NullCheck\. (?P<array>{_R})\n"
    return re.compile(
        (check + new + read if staged else read + rf"Field\. {_R}\. (?P=owner)\. (?P<slot>\d+)\n" + new)
        + rf"Field\. (?P<y>{_R})\. (?P=owner)\. "
        + (r"\d+\n" if staged else r"(?P=slot)\n")
        + rf"Call3\. {_R}\. (?P<ctor>{_FN}\.__constructor__)\. (?P=obj)\. (?P=x)\. (?P=y)\n"
        + ("" if staged else check)
        + rf"Call2\. {_R}\. hl\.types\.ArrayObj\.push\. (?P=array)\. (?P=obj)"
    )


_PUSH_CTOR_STAGED, _PUSH_CTOR_INLINE = map(_push_ctor_ops, (True, False))


def _constructor_name(name):
    return name.removesuffix(".__constructor__").replace("$", "")


def _push_constructor(src, a, b):
    left, right = (_PUSH_CTOR_STAGED.search(a), _PUSH_CTOR_INLINE.search(b))
    if not left or not right or left["ctor"] != right["ctor"]:
        return src
    matches = list(_PUSH_CTOR.finditer(src))
    if len(matches) != 1:
        return src
    m = matches[0]
    if m["type"] != _constructor_name(left["ctor"]):
        return src
    for dead in ("x", "y", "local"):
        if _uses(src, m[dead]) != _uses(m[0], m[dead]):
            return src
    replacement = f"{m['pad']}{m['array']}.push(new {m['type']}({m['owner']}.{m['xfield']}, {m['owner']}.{m['yfield']}));"
    return _sites(_PUSH_CTOR, _PUSH_CTOR_STAGED, _PUSH_CTOR_INLINE, src, a, b, lambda _: replacement)


def _uses(src, name):
    return len(re.findall(r"(?<![\w.])" + re.escape(name) + r"\b", src))


_DELAY = re.compile(
    rf"^(?P<pad> +)(?P<value>{_ID}) = (?P<read>{_ID}\.{_ID}\[{_ID}\]);\n"
    rf"(?P<body>(?:(?P=pad)var {_ID}: [^;\n]+;\n){{3}})"
    rf"(?P=pad)(?P<call>this\.{_ID}\.addS\(null, )(?P<lambda>\(\) -> {_ID}\({_ID}, {_ID}\)), "
    rf"(?P<delay>(?:{_NUMBER} \+ )?(?P=value) \* {_NUMBER})\);$",
    re.M,
)


def _delay_ops(staged):
    closure = (
        rf"EnumAlloc\. (?P<env>{_R})\. 0\n"
        + "".join(rf"SetEnumField\. (?P=env)\. {i}\. {_R}\n" for i in range(3))
        + rf"InstanceClosure\. (?P<lambda>{_R})\. <none>\. (?P=env)\n"
    )
    check = rf"GetThis\. (?P<obj>{_R})\. \d+\nNullCheck\. (?P=obj)\nNull\. (?P<empty>{_R})\n"
    return re.compile(
        (closure + check if staged else check + closure)
        + r"(?:Float\. [^\n]+\n){1,2}Mul\. [^\n]+\n(?:Add\. [^\n]+\n)?"
        + rf"Call4\. {_R}\. libs\.Delayer\.addS\. (?P=obj)\. (?P=empty)\. (?P=lambda)\. {_R}"
    )


_DELAY_STAGED, _DELAY_INLINE = map(_delay_ops, (True, False))


def _delay(src, a, b, fresh):
    def stage(m):
        callback = fresh("sequenceCallback")
        pad = m["pad"]
        return (
            f"{pad}var {m['value']} = {m['read']};\n{m['body']}"
            f"{pad}var {callback} = {m['lambda']};\n{pad}{m['call']}{callback}, {m['delay']});"
        )

    matches = list(_DELAY.finditer(src))
    if not matches or len({m["value"] for m in matches}) != 1:
        return src
    name = matches[0]["value"]
    if _uses(src, name) != 1 + sum(_uses(m[0], name) for m in matches):
        return src
    decl = re.compile(rf"^ +var {name}: Float;\n", re.M)
    if len(decl.findall(src)) != 1:
        return src
    changed = _sites(_DELAY, _DELAY_STAGED, _DELAY_INLINE, src, a, b, stage)
    return decl.sub("", changed) if changed != src else src


_HEADING_CTOR = re.compile(
    rf"^(?P<pad> +)var (?P<level>{_ID}): pr\.Level;\n(?P=pad)(?P=level) = (?P<owner>this\.{_ID});\n"
    rf"(?P=pad)var (?P<dir>{_ID}): Int = \((?P<target>{_ID}) == null \? this\.dir : "
    r"\((?:\((?P=target)\.cx \+ (?P=target)\.xr\) \* 24\.0 < \(this\.cx \+ this\.xr\) \* 24\.0"
    r"|\(this\.cx \+ this\.xr\) \* 24\.0 > \((?P=target)\.cx \+ (?P=target)\.xr\) \* 24\.0)"
    r" \? -1 : 1\)\);\n"
    rf"(?P=pad)\(new (?P<type>{_FN})\((?P=level), (?P<x>{_ID}), (?P<y>{_ID}), (?P=dir)\)\)\.init\(\);$",
    re.M,
)


def _heading_ops(staged):
    new = r"New\. r(?P<obj>\d+)\n"
    read = rf"GetThis\. (?P<level>{_R})\. \d+\nJNotNull\. (?P<target>{_R})\. 2\nGetThis\. {_R}\. \d+\nJAlways\. 17\n"
    coordinate_this = rf"GetThis\. (?P<cx>{_R})\. \d+\nToSFloat\. (?P<tx>{_R})\. (?P=cx)\nGetThis\. (?P<frac>{_R})\. \d+\nAdd\. (?P=tx)\. (?P=tx)\. (?P=frac)\nFloat\. (?P<grid>{_R})\. 24\.0\nMul\. (?P=tx)\. (?P=tx)\. (?P=grid)\n"
    coordinate_target = rf"NullCheck\. (?P=target)\nField\. (?P<othercx>{_R})\. (?P=target)\. \d+\nToSFloat\. (?P<ox>{_R})\. (?P=othercx)\nField\. (?P<otherfrac>{_R})\. (?P=target)\. \d+\nAdd\. (?P=ox)\. (?P=ox)\. (?P=otherfrac)\nFloat\. (?P<othergrid>{_R})\. 24\.0\nMul\. (?P=ox)\. (?P=ox)\. (?P=othergrid)\n"
    return re.compile(
        (new if staged else "")
        + read
        + (coordinate_this + coordinate_target if staged else coordinate_target + coordinate_this)
        + r"JNotLt\. (?P=ox)\. (?P=tx)\. 2\nInt\. r(?P<dir>\d+)\. (?:-1|4294967295)\nJAlways\. 1\nInt\. r(?P=dir)\. 1\n"
        + ("" if staged else new)
        + rf"CallN\. {_R}\. (?P<ctor>{_FN}\.__constructor__)\. \[(?P=obj), \d+, \d+, \d+, (?P=dir)\]"
    )


_HEAD_STAGED, _HEAD_INLINE = map(_heading_ops, (True, False))


def _heading(src, a, b):
    left, right = (_HEAD_STAGED.search(a), _HEAD_INLINE.search(b))
    if not left or not right or left["ctor"] != right["ctor"]:
        return src

    def inline(m):
        if (
            m["type"] != _constructor_name(left["ctor"])
            or _uses(src, m["dir"]) != 2
            or _uses(src, m["level"]) != 3
        ):
            return m[0]
        other = m["target"]
        direction = f"({other} == null ? this.dir : ((this.cx + this.xr) * 24.0 > ({other}.cx + {other}.xr) * 24.0 ? -1 : 1))"
        return f"{m['pad']}(new {m['type']}({m['owner']}, {m['x']}, {m['y']}, {direction})).init();"

    return _sites(_HEADING_CTOR, _HEAD_STAGED, _HEAD_INLINE, src, a, b, inline)


_LEVEL_READ = re.compile(rf"^(?P<pad> +)var {_ID}: SpriteLib = (?P<read>this\.{_ID}\.slib);$", re.M)
_LEVEL_THIS = re.compile(
    rf"GetThis\. (?P<level>{_R})\. (?P<slot>\d+)\nNullCheck\. (?P=level)\n"
    rf"Field\. {_R}\. (?P=level)\. (?P<slib>\d+)",
)
_LEVEL_ALIAS = re.compile(
    rf"(?:NullCheck\. r0\n)?Field\. (?P<level>{_R})\. r0\. (?P<slot>\d+)\nNullCheck\. (?P=level)\n"
    rf"Field\. {_R}\. (?P=level)\. (?P<slib>\d+)",
)


def _level_alias(src, a, b, fresh):
    matches = list(_LEVEL_READ.finditer(src))
    if len(matches) < 2 or len({m["read"] for m in matches}) != 1:
        return src
    first = matches[0]
    pad = first["pad"]
    if any(m["pad"] != pad for m in matches) or any(
        line.lstrip(" ").startswith("}") and len(line) - len(line.lstrip(" ")) < len(pad)
        for line in src[first.end() : matches[-1].start()].splitlines()
    ):
        return src
    left = [m.groups()[1:] for m in _LEVEL_ALIAS.finditer(a)]
    if not left or len(set(left)) != 1 or len(left) != len(matches):
        return src
    slot, slib = left[0]
    if sum((m["slot"], m["slib"]) == (slot, slib) for m in _LEVEL_THIS.finditer(b)) != len(
        matches
    ) or not re.search(rf"NullCheck\. r0\nField\. {_R}\. r0\. {slot}\n", a):
        return src
    # Use a method-wide name without colliding with a staged cooldown owner.
    name = fresh("sequenceLevelOwner" if "var sequenceOwner" in src else "sequenceOwner")
    for m in reversed(matches):
        start = m.start("read")
        src = src[:start] + name + src[start + len("this") :]
    return src[: first.start()] + f"{first['pad']}var {name} = this;\n" + src[first.start() :]


_RANGE = re.compile(
    rf"^(?P<pad> +)for \((?P<i>{_ID}) in 0\.\.\.(?P<bound>{_ID})\) \{{\n"
    rf"(?P=pad)    var (?P<item>{_ID}): (?P<type>Array<\w+>);\n"
    r"(?P=pad)    (?P=item) = \(\[\] : (?P=type)\);\n"
    rf"(?P=pad)    (?P<array>{_ID})\[(?P=i)\] = (?P=item);\n(?P=pad)\}}\n"
    rf"(?P=pad)this\.{_ID} = (?P=array);$",
    re.M,
)
_RANGE_LOOP = re.compile(
    rf"(?m)^Int\. (?P<index>{_R})\. 0\nMov\. (?P<limit>{_R})\. (?P<source>{_R})\n"
    rf"Label\nJSGte\. (?P=index)\. (?P=limit)\. \d+\nMov\. {_R}\. (?P=index)\nIncr\. (?P=index)$"
)


def _zero_limit(src, a, b, fresh):
    signature = re.search(rf"\bfunction new\((?P<count>{_ID}): Int\) \{{", src)
    if not signature:
        return src
    sites = list(_RANGE.finditer(src))
    am, bm = list(_RANGE_LOOP.finditer(a)), list(_RANGE_LOOP.finditer(b))
    if len(sites) != 1 or len(am) != 1 or len(bm) != 1 or bm[0]["source"] != "r1":
        return src
    left = am[0]
    site = sites[0]
    if site["bound"] != signature["count"]:
        return src
    # The limit is a literal initialized before the native backing array.
    # Prove there is no intervening definition, including on either branch.
    reg = left["source"]
    if not re.search(
        rf"(?m)^Int\. {reg}\. 0\nType\. {_R}\. hl\.types\.ArrayBytes_\w+\n"
        rf"(?:\w+\. (?!{reg}(?:\.|$))[^\n]+\n){{4,25}}\Z",
        a[: left.start()],
    ):
        return src
    limit = fresh("sequenceLimit")
    start, end = site.span("bound")
    return (
        src[: site.start()]
        + f"{site['pad']}var {limit}: Int = 0;\n"
        + src[site.start() : start]
        + limit
        + src[end:]
    )


_FX_ALIAS = re.compile(rf"(?m)^(?P<pad> +)var (?P<alias>{_ID}): Fx = this;$")
_FX_FIRST = re.compile(
    rf"(?m)^(?P<pad> +)var (?P<value>{_ID}): HParticle = this\.(?P<call>{_ID})\([^\n;]+\);$"
)
_FX_CALL = re.compile(rf"^CallN\. {_R}\. Fx\.(?P<call>{_ID})\. \[0, [^\n]+\]$")
_CHECK_ARGS = re.compile(rf"^(?:Int|Float|Bool|Null|ToDyn|Mul|Sub)\. (?!r0(?:\.|$)){_R}(?:\. [^\n]+)?$")


def _first_fx_check(src, a, b):
    aliases, first = list(_FX_ALIAS.finditer(src)), list(_FX_FIRST.finditer(src))
    if len(aliases) != 1 or len(first) != 1:
        return src
    alias, first = aliases[0], first[0]
    if alias.start() >= first.start() or alias["pad"] != first["pad"]:
        return src
    if re.search(rf"(?<![\w.]){alias['alias']}\s*=(?!=)", src[alias.end() :]):
        return src
    second = re.search(
        rf"(?m)^{first['pad']}{first['value']} = {alias['alias']}\.(?P<call>{_ID})\([^\n;]+\);$",
        src[first.end() :],
    )
    if not second:
        # A compound indexed argument can lower before the allocation check
        # unless the implicit receiver is made explicit at the call site.
        read = re.fullmatch(
            rf"{_ID}\(({_ID})\.({_ID})\[Std\.random\(\1\.\2\.length\)\](?:, {_ID})+\);",
            first[0].split(" = this.", 1)[1],
        )
        if read:
            gate = rf"NullCheck\. (?P<tiles>{_R})\nField\. (?P<array>{_R})\. (?P=tiles)\. (?P<slot>\d+)\n"
            gate += rf"NullCheck\. (?P=array)\nField\. (?P<copy>{_R})\. (?P=tiles)\. (?P=slot)\n"
            gate += rf"NullCheck\. (?P=copy)\nField\. (?P<len>{_R})\. (?P=copy)\. 0\nCall1\. {_R}\. \$Std\.random\. (?P=len)\n"
            gate += rf"(?:[^\n]+\n){{10}}CallN\. {_R}\. Fx\.{first['call']}\. \[0, "
            left = re.search(r"(?m)^NullCheck\. r0\n" + gate, a)
            right = re.search(r"(?m)^" + gate, b)
            if (
                left
                and right
                and left["slot"] == right["slot"]
                and not re.search(r"(?m)^NullCheck\. r0\n" + gate, b)
            ):
                return (
                    src[: first.start()]
                    + first[0].replace(" = this.", f" = {alias['alias']}.", 1)
                    + src[first.end() :]
                )
        return src
    start = first.end() + second.start()
    between = src[first.end() : start]
    if not all(
        not line or line.startswith(first["pad"]) and not line.endswith(("{", "}"))
        for line in between.splitlines()
    ):
        return src

    def calls(ops):
        rows = ops.splitlines()
        result = []
        for i, line in enumerate(rows):
            if match := _FX_CALL.fullmatch(line):
                j = i - 1
                while j >= 0 and _CHECK_ARGS.fullmatch(rows[j]):
                    j -= 1
                result.append((match["call"], j >= 0 and rows[j] == "NullCheck. r0"))
        return result[:2]

    f, s = first["call"], second["call"]
    if calls(a) != [(f, True), (s, False)] or calls(b) != [(f, False), (s, True)]:
        return src
    last = first.end() + second.end()
    return (
        src[: first.start()]
        + first[0].replace(" = this.", f" = {alias['alias']}.", 1)
        + between
        + src[start:last].replace(f" = {alias['alias']}.", " = this.", 1)
        + src[last:]
    )


_DISTANCE = re.compile(
    rf"^(?P<pad> +)if \((?P<other>{_ID}) == null\) \{{\n"
    rf"(?P=pad)    (?P<out>{_ID}) = (?P<default>{_NUMBER});\n(?P=pad)\}} else \{{\n"
    rf"(?:(?P=pad)    var (?P<xdecl>{_ID}): Float;\n)?"
    rf"(?P=pad)    (?P<x>{_ID}) = (?P<dx>this\.cx \+ this\.xr - \((?P=other)\.cx \+ (?P=other)\.xr\));\n"
    rf"(?:(?P=pad)    var (?P<ydecl>{_ID}): Float;\n)?"
    rf"(?P=pad)    (?P<y>{_ID}) = (?P<dy>this\.cy \+ this\.yr - (?P<scale>{_NUMBER}) \* this\.hei - "
    r"\((?P=other)\.cy \+ (?P=other)\.yr - (?P=scale) \* (?P=other)\.hei\));\n"
    r"(?P=pad)    (?P=out) = (?P=x) \* (?P=x) \+ (?P=y) \* (?P=y);\n(?P=pad)\}",
    re.M,
)


def _distance(src, a, b, fresh):
    matches = list(_DISTANCE.finditer(src))
    if len(matches) != 1:
        return src
    m = matches[0]
    value = re.escape(m["scale"])
    if (
        len(re.findall(rf"(?m)^Float\. {_R}\. {value}$", a)) != 1
        or len(re.findall(rf"(?m)^Float\. {_R}\. {value}$", b)) != 2
        or not re.search(
            rf"(?m)^Float\. (?P<scale>{_R})\. {value}\nGetThis\. [^\n]+\n"
            rf"(?:[^\n]+\n){{12,15}}GetThis\. (?P<h1>{_R})\. (?P<height>\d+)\n"
            rf"Mul\. {_R}\. (?P=scale)\. (?P=h1)\n(?:[^\n]+\n){{5}}"
            rf"Field\. (?P<h2>{_R})\. {_R}\. (?P=height)\nMul\. {_R}\. (?P=scale)\. (?P=h2)",
            a,
        )
        or not re.search(
            rf"(?m)^Float\. (?P<s1>{_R})\. {value}\nGetThis\. (?P<h1>{_R})\. (?P<height>\d+)\n"
            rf"Mul\. {_R}\. (?P=s1)\. (?P=h1)\n(?:[^\n]+\n){{5}}"
            rf"Float\. (?P<s2>{_R})\. {value}\nField\. (?P<h2>{_R})\. {_R}\. (?P=height)\nMul\. {_R}\. (?P=s2)\. (?P=h2)",
            b,
        )
    ):
        return src

    def declaration(name):
        return re.compile(rf"^ +var {name}: Float;\n", re.M)

    before = src[: m.start()]
    for axis in ("x", "y"):
        if m[axis + "decl"] not in (None, m[axis]):
            return src
        expected = _uses(m[0], m[axis]) + (m[axis + "decl"] is None)
        if _uses(src, m[axis]) != expected:
            return src
        if m[axis + "decl"] is None:
            decl = declaration(m[axis])
            if len(decl.findall(before)) != 1:
                return src
            before = decl.sub("", before)
    out = m["out"]
    decl = declaration(out)
    if len(decl.findall(before)) != 1:
        return src
    # Keep the result local to the distance test, ending its lifetime before
    # the subsequent call can use the scratch Float register as an HL ref.
    after = src[m.end() :]
    result = re.match(rf"\n{m['pad']}{_ID} = {out} <= (?:{_ID}|{_NUMBER});", after)
    if not result or _uses(src, out) != 4:
        return src
    pad, scale = m["pad"], fresh("sequenceScale")
    head = m[0][: m[0].index(f"{pad}}} else {{") + len(f"{pad}}} else {{")]
    dy = m["dy"].replace(m["scale"], scale)
    return (
        decl.sub("", before)
        + f"{pad}var {out}: Float;\n"
        + head
        + f"\n{pad}    var {scale}: Float = {m['scale']};\n{pad}    var {m['x']}: Float = {m['dx']};\n"
        + f"{pad}    var {m['y']}: Float = {dy};\n"
        + f"{pad}    {out} = {m['x']} * {m['x']} + {m['y']} * {m['y']};\n{pad}}}"
        + after
    )


_RECORD = re.compile(
    rf"^(?P<pad> +)(?P<out>{_ID}) = \{{ (?P<field>{_ID}): (?P<value>{_ID}), "
    rf"(?P<flag>{_ID}): (?P<read>(?P<io>{_ID})\.input\.get\((?P=io)\.inPos\+\+\) != 0) \}};$",
    re.M,
)
_RECORD_ALLOC = rf"New\. (?P<record>{_R})\nSetField\. (?P=record)\. 0\. {_R}\n"


def _record_ops(staged):
    return re.compile(
        ("" if staged else _RECORD_ALLOC)
        + rf"Field\. (?P<buf>{_R})\. (?P<ctx>{_R})\. \d+\nNullCheck\. (?P=buf)\n"
        rf"Field\. (?P<pos>{_R})\. (?P=ctx)\. (?P<slot>\d+)\nMov\. (?P<old>{_R})\. (?P=pos)\n"
        rf"Incr\. (?P=pos)\nSetField\. (?P=ctx)\. (?P=slot)\. (?P=pos)\n"
        rf"Call2\. (?P<read>{_R})\. haxe\.io\.Bytes\.get\. (?P=buf)\. (?P=old)\nInt\. (?P<zero>{_R})\. 0\n"
        rf"JNotEq\. (?P=read)\. (?P=zero)\. 2\nBool\. (?P<flag>{_R})\. False\nJAlways\. 1\nBool\. (?P=flag)\. True\n"
        + (_RECORD_ALLOC if staged else "")
        + r"SetField\. (?P=record)\. 1\. (?P=flag)"
    )


_RECORD_STAGED, _RECORD_INLINE = map(_record_ops, (True, False))


def _record(src, a, b, fresh):
    def stage(m):
        tmp = fresh("sequenceTrigger")
        return (
            f"{m['pad']}var {tmp}: Bool = {m['read']};\n"
            f"{m['pad']}{m['out']} = {{ {m['field']}: {m['value']}, {m['flag']}: {tmp} }};"
        )

    return _sites(_RECORD, _RECORD_STAGED, _RECORD_INLINE, src, a, b, stage)


def _step_source(axis, prefix):
    direction = f"(?P<{axis}v>{_ID})"
    target = rf"(?P<{axis}target>{_ID})" if axis == "x" else r"(?P=xtarget)"
    return (
        rf"{prefix}var {direction}: Int;\n"
        rf"{prefix}if \({target}\.c{axis} == this\.parent\.c{axis}\) \{{\n"
        rf"{prefix}    (?P={axis}v) = this\.parent\.c{axis};\n"
        rf"{prefix}\}} else \{{\n"
        rf"{prefix}    if \(this\.parent\.c{axis} < (?P=xtarget)\.c{axis}\) \{{\n"
        rf"{prefix}        (?P={axis}v) = this\.parent\.c{axis} \+ 1;\n"
        rf"{prefix}    \}} else \{{\n"
        rf"{prefix}        (?P={axis}v) = this\.parent\.c{axis} - 1;\n"
        rf"{prefix}    \}}\n{prefix}\}}\n"
    )


_POINT = re.compile(
    rf"^(?P<pad> +)if \((?P<point>{_ID})\.cy == this\.parent\.cy\) \{{\n"
    + _step_source("x", r"(?P=pad)    ")
    + rf"(?P=pad)    return new (?P<type>{_FN})\((?P=xv), this\.parent\.cy\);\n(?P=pad)\}}\n"
    + rf"(?P=pad)var (?P<parent>{_ID}): Int = this\.parent\.cx;\n"
    + _step_source("y", r"(?P=pad)")
    + r"(?P=pad)return new (?P=type)\((?P=parent), (?P=yv)\);$",
    re.M,
)


def _point_constructor(src, a, b):
    m = _POINT.search(src)
    if (
        not m
        or m["point"] != m["xtarget"]
        or any(_uses(src, m[k]) != _uses(m[0], m[k]) for k in ("xv", "yv", "parent"))
    ):
        return src
    name = m["type"].rsplit(".", 1)[-1]
    package = m["type"][: -len(name)]
    ctor = re.escape(f"{package}${name}.__constructor__")
    # Before both allocations the decompiled source has moved field reads out
    # of the arguments. Match the allocated register through the return.
    call = rf"Call3\. {_R}\. {ctor}\. (?P=obj)\. {_R}\. {_R}\nRet\. (?P=obj)"
    early = re.compile(
        rf"New\. (?P<obj>{_R})\n(?:Field|GetThis)\. [^\n]+\n"
        rf"(?:[^\n]+\n){{19,40}}?" + call
    )
    late = re.compile(rf"New\. (?P<obj>{_R})\n(?:(?:GetThis|NullCheck|Field)\. [^\n]+\n){{0,3}}" + call)
    if len(early.findall(a)) != 2 or len(late.findall(b)) != 2 or late.search(a):
        return src
    pad, point, type_ = m["pad"], m["point"], m["type"]

    def step(axis):
        own, other = f"this.parent.c{axis}", f"{point}.c{axis}"
        return f"{other} == {own} ? {own} : ({other} > {own} ? {own} + 1 : {own} - 1)"

    return (
        src[: m.start()] + f"{pad}if ({point}.cy == this.parent.cy) {{\n"
        f"{pad}    return new {type_}({step('x')}, this.parent.cy);\n{pad}}}\n"
        f"{pad}return new {type_}(this.parent.cx, {step('y')});" + src[m.end() :]
    )


_MARKERS = (
    ".push(",
    "Math.random()",
    ' != "',
    ").set_",
    "new ",
    ".addS(",
    ".slib;",
    "0...",
    "HParticle = this.",
    ".hei - (",
    ".inPos++) != 0",
    "return new ",
)


def recover(src, orig, rebuilt, pseudo):
    if not orig or not rebuilt or orig == rebuilt or not any(marker in src for marker in _MARKERS):
        return src
    # These line-shaped proposals do not parse block comments or interpolation.
    if any(m[0].startswith("/*") and "\n" in m[0] for m in _COMMENT.finditer(src)):
        return src
    a, b = "\n".join(orig), "\n".join(rebuilt)
    fresh = _fresh(src)
    src = _iterator(src, a, b, fresh)
    src = _coordinates(src, a, b, fresh)
    src = _cooldown(src, a, b, fresh)
    src = _string_compare(src, a, b)
    src = _setter(src, a, b, fresh)
    src = _push_constructor(src, a, b)
    src = _delay(src, a, b, fresh)
    src = _heading(src, a, b)
    src = _level_alias(src, a, b, fresh)
    src = _zero_limit(src, a, b, fresh)
    src = _first_fx_check(src, a, b)
    src = _distance(src, a, b, fresh)
    src = _record(src, a, b, fresh)
    return _point_constructor(src, a, b)
