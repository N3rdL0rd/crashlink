"""Recover collection types and aliases from paired HashLink lowering."""

import re
from collections import defaultdict
from collections.abc import Sequence


_ID = r"[A-Za-z_]\w*"
_PATH = rf"{_ID}(?:\.{_ID})*"
_REG = r"r\d+"
_OBJECT_ARRAY = "hl.types.ArrayObj<Dynamic>"
_MAP_GET = re.compile(
    rf"^GetThis\. (?P<map>{_REG})\. (?P<field>\d+)\nNullCheck\. (?P=map)\n"
    rf"(?:GetGlobal\. {_REG}\. [^\n]+\n)?"
    rf"Call2\. (?P<raw>{_REG})\. haxe\.ds\.BalancedTree\.get\. (?P=map)\. {_REG}\n"
    rf"SafeCast\. (?P<array>{_REG})\. (?P=raw)\n"
    rf"(?:(?P<cast>SafeCast\. {_REG}\. (?P=array))|"
    rf"NullCheck\. (?P=array)\n(?:(?P<obj>Field\. {_REG}\. (?P=array)\. 0)$|"
    rf"(?P<dyn>Call1\. {_REG}\. hl\.types\.ArrayDyn\.get_length\. (?P=array))$)?)?",
    re.M,
)
_LOOKUP = re.compile(
    rf"\((?P<cast>cast )?(?P<map>this\.{_ID})\.get\((?P<key>{_PATH})\) : Array<Dynamic>\)"
    r"(?P<op>\.(?:length|slice|concat)\b)?"
)


def _map_gets(ops):
    by_field = defaultdict(list)
    for m in _MAP_GET.finditer(ops):
        by_field[m["field"]].append(
            "cast" if m["cast"] else "obj" if m["obj"] else "dyn" if m["dyn"] else "plain"
        )
    return by_field


def _map_operations(src, orig, rebuilt):
    sites = list(_LOOKUP.finditer(src))
    if not sites or not any(m["op"] == ".length" for m in sites):
        return src
    receivers = {m["map"] for m in sites}
    if len(receivers) != 1 or any(bool(m["cast"]) == bool(m["op"]) for m in sites):
        return src
    receiver = re.escape(receivers.pop())
    if len(re.findall(rf"\b{receiver}\.get\(", src)) != len(sites):
        return src
    # The setter alias identifies the actual EnumValueMap without guessing from its name.
    alias = re.search(rf"var ({_ID}): haxe\.Constraints\.IMap<Dynamic, Dynamic> = {receiver};", src)
    if not alias or not re.search(
        rf"\(cast {alias[1]} : haxe\.ds\.EnumValueMap<Dynamic, *Dynamic>\)\.set\(", src
    ):
        return src
    old_kinds = ["cast" if m["cast"] else "obj" if m["op"] == ".length" else "plain" for m in sites]
    new_kinds = ["dyn" if m["op"] == ".length" else "plain" for m in sites]
    before, after = _map_gets(orig), _map_gets(rebuilt)
    if sum(before[field] == old_kinds and after.get(field) == new_kinds for field in before) != 1:
        return src
    for op in ("slice", "concat"):
        count = sum(m["op"] == f".{op}" for m in sites)
        prefix = rf"^Call[23]\. {_REG}\. hl\.types\.Array"
        old, new = (f"{prefix}{kind}\\.{op}\\. " for kind in ("Obj", "Dyn"))
        if len(re.findall(old, orig, re.M)) != count or len(re.findall(new, rebuilt, re.M)) != count:
            return src
        if re.search(old, rebuilt, re.M) or re.search(new, orig, re.M):
            return src

    def typed(m):
        # Keep the runtime storage class without guessing a Haxe element type.
        get = f"(cast {m['map']} : haxe.ds.EnumValueMap<Dynamic, {_OBJECT_ARRAY}>).get({m['key']})"
        return f"(cast ({get}) : Array<Dynamic>)" if m["cast"] else get + m["op"]

    result = _LOOKUP.sub(typed, src)
    return re.sub(
        rf"^( +var {_ID}: )Array<Dynamic>( = \(cast {receiver} : haxe\.ds\.EnumValueMap<Dynamic, "
        rf"{re.escape(_OBJECT_ARRAY)}>\)\.get\({_PATH}\)\.(?:slice|concat)\()",
        rf"\g<1>{_OBJECT_ARRAY}\2",
        result,
        flags=re.M,
    )


_RANGE_COPY = re.compile(
    rf"^(?P<indent> +)var (?P<result>{_ID}): (?P<type>Array<(?P<bucket_type>Array<{_PATH}>)>) = \[\];\n"
    rf"(?P=indent)var (?P<i>{_ID}): Int = 0;\n"
    rf"(?P=indent)while \((?P=i) < (?P<outer_bound>{_ID})\) \{{\n"
    rf"(?P=indent)    (?P=i)\+\+;\n"
    rf"(?P=indent)    var (?P<bucket>{_ID}): (?P=bucket_type) = \(\[\] : (?P=bucket_type)\);\n"
    rf"(?P=indent)    var (?P<j>{_ID}): Int = 0;\n"
    rf"(?P=indent)    while \((?P=j) < (?P<inner_bound>{_ID})\) \{{\n"
    rf"(?P=indent)        if \(1 << (?P=j) & (?P<mask>{_ID}) != 0\) \{{\n"
    rf"(?P=indent)            (?P=bucket)\.push\((?P<array>{_ID})\[(?P=j)\]\);\n"
    rf"(?P=indent)        }}\n(?P=indent)        (?P=j)\+\+;\n(?P=indent)    }}\n"
    rf"(?P=indent)    (?P=result)\.push\((?P=bucket)\);\n"
    rf"(?P=indent)    if \((?P=bucket)\.length >= 2\) \{{\n"
    rf"(?P=indent)        var (?P<copy>{_ID}): (?P=bucket_type) = cast (?P=bucket)\.copy\(\);\n"
    rf"(?P=indent)        (?P=copy)\.reverse\(\);\n"
    rf"(?P=indent)        (?P=result)\.push\((?P=bucket)\);\n(?P=indent)    }}$",
    re.M,
)
_COPY_OPS = rf"^Call1\. (?P<copy>{_REG})\. hl\.types\.ArrayObj\.copy\. (?P<bucket>{_REG})\n"
_REVERSE_PUSH = (
    rf"NullCheck\. (?P=copy)\nCall1\. {_REG}\. hl\.types\.ArrayObj\.reverse\. (?P=copy)\n"
    rf"Call2\. {_REG}\. hl\.types\.ArrayObj\.push\. (?P<result>{_REG})\. (?P=bucket)$"
)
_RANGE_OPS = rf"^Int\. (?P<index>{_REG})\. 0\n"


def _range_ops(old):
    saved = rf"Mov\. (?P<bound>{_REG})\. {_REG}\n" if old else ""
    bound = "(?P=bound)" if old else _REG
    return _RANGE_OPS + saved + rf"Label\nJSGte\. (?P=index)\. {bound}\. \d+\n"


def _copy_ranges(src, orig, rebuilt):
    sites = list(_RANGE_COPY.finditer(src))
    if len(sites) != 1:
        return src
    m = sites[0]
    for name, count in ((m["i"], 3), (m["j"], 5), (m["copy"], 2)):
        if len(re.findall(rf"\b{re.escape(name)}\b", src)) != count:
            return src
    if any(re.search(rf"\b{m[bound]}\b", src[m.end() :]) for bound in ("outer_bound", "inner_bound")):
        return src
    sig = re.match(r"[^\n]+\): (?P<type>Array<Dynamic>) \{", src)
    ret = re.search(rf"^ +return \(cast {m['result']} : Array<Dynamic>\);(?=\n *}}\s*$)", src, re.M)
    if not sig or not ret or len(re.findall(r"\breturn\b", src)) != 1:
        return src
    old = re.search(_COPY_OPS + r"Mov\. (?P=bucket)\. (?P=copy)\n" + _REVERSE_PUSH, orig, re.M)
    new = re.search(_COPY_OPS + _REVERSE_PUSH, rebuilt, re.M)
    if not old or not new or not orig.endswith(f"\nRet. {old['result']}"):
        return src
    if not re.search(rf"\nSafeCast\. (?P<out>{_REG})\. {new['result']}\nRet\. (?P=out)$", rebuilt):
        return src
    for ops, restored in ((orig, True), (rebuilt, False)):
        start = _range_ops(restored)
        outer = start + r"Incr\. (?P=index)$"
        inner = start + (rf"Mov\. (?P<item>{_REG})\. (?P=index)\nIncr\. (?P=index)\n" if restored else "")
        index = "(?P=item)" if restored else "(?P=index)"
        inner += (
            rf"Int\. (?P<one>{_REG})\. 1\nShl\. (?P<shift>{_REG})\. (?P=one)\. {index}\n"
            rf"And\. (?P<bit>{_REG})\. (?P=shift)\. {_REG}\nInt\. (?P<zero>{_REG})\. 0\n"
        )
        compare = r"\. (?P=bit)\. (?P=zero)\. "
        inner += (r"JNotEq" + compare + r"1\nJAlways\. -\d+$") if restored else (r"JEq" + compare + r"\d+$")
        if not re.search(outer, ops, re.M) or not re.search(inner, ops, re.M):
            return src
    d, bucket, result = m["indent"], m["bucket"], m["result"]
    lines = (
        f"var {result}: {m['type']} = [];",
        f"for ({m['i']} in 0...{m['outer_bound']}) {{",
        f"    var {bucket}: {m['bucket_type']} = ([] : {m['bucket_type']});",
        f"    for ({m['j']} in 0...{m['inner_bound']}) {{",
        f"        if (1 << {m['j']} & {m['mask']} == 0) {{",
        "            continue;",
        "        }",
        f"        {bucket}.push({m['array']}[{m['j']}]);",
        "    }",
        f"    {result}.push({bucket});",
        f"    if ({bucket}.length >= 2) {{",
        f"        {bucket} = cast {bucket}.copy();",
        f"        {bucket}.reverse();",
        f"        {result}.push({bucket});",
        "    }",
    )
    return (
        src[: sig.start("type")]
        + m["type"]
        + src[sig.end("type") : m.start()]
        + "\n".join(d + line for line in lines)
        + src[m.end() : ret.start()]
        + f"{d}return {result};"
        + src[ret.end() :]
    )


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str | None = None) -> str:
    """Propose collection input and return types witnessed by original operations."""
    if "Array<Dynamic>" not in src or not (".get(" in src or ".copy()" in src):
        return src
    before, after = "\n".join(orig), "\n".join(rebuilt)
    proposal = _map_operations(src, before, after)
    return proposal if proposal != src else _copy_ranges(src, before, after)
