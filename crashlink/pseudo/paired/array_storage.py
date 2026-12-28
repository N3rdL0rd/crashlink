"""Recover storage lost at generated Haxe array container boundaries."""

import re
from collections.abc import Sequence


_ARRAY = r"(?:std\.)?Array<(?!Dynamic>)[^\n]+>"
_NAME = r"[A-Za-z_]\w*"
_PATH = rf"{_NAME}(?:\.{_NAME})*"
_LOOKUP = rf"(?P<receiver>{_PATH})\.get\((?P<key>[^;\n]+)\)"
_LOCAL_LOOKUP = re.compile(rf"^(?P<prefix> +var {_NAME}: )(?P<type>{_ARRAY}) = cast {_LOOKUP};$", re.M)
_INFERRED_LOOKUP = re.compile(
    rf"^(?P<prefix> +var {_NAME} = )\(cast {_LOOKUP} : (?P<type>{_ARRAY})\);$",
    re.M,
)
_ASSIGNED_LOOKUP = re.compile(rf"^(?P<prefix> +(?P<local>{_NAME}) = )cast {_LOOKUP};$", re.M)
_ERASED_INDEX = re.compile(rf"\({_LOOKUP} : (?:std\.)?Array<Dynamic>\)(?=\[)")

_MAP_GET = re.compile(r"^Call2\. (r\d+)\. (haxe\.ds\.(?:IntMap|StringMap|ObjectMap))\.get\. r\d+\. r\d+$")
_CAST = re.compile(r"^SafeCast\. (r\d+)\. (r\d+)$")
_ARRAY_READ = re.compile(
    r"^NullCheck\. (?P<array>r\d+)\n(?:Int\. r\d+\. -?\d+\n)?"
    r"Field\. (?P<length>r\d+)\. (?P=array)\. 0\n"
    r"JULt\. (?P<index>r\d+)\. (?P=length)\. 2\nNull\. r\d+\nJAlways\. 3\n"
    r"Field\. (?P<data>r\d+)\. (?P=array)\. 1\nGetArray\. r\d+\. (?P=data)\. (?P=index)$",
    re.M,
)
_DYNAMIC_READ = re.compile(
    r"^NullCheck\. r(?P<array>\d+)\n(?:Int\. r\d+\. -?\d+\n)?"
    r"CallMethod\. (?P<result>r\d+)\. 0\. \[(?P=array), \d+\]\nSafeCast\. r\d+\. (?P=result)$",
    re.M,
)


def _local_uses(src, name):
    return len(re.findall(rf"(?<!\.)\b{name}\b", src))


def _map_reads(ops):
    """Collect immediately consumed result casts, in call order per map kind."""
    reads = {}
    for pc, op in enumerate(ops):
        call = _MAP_GET.fullmatch(op)
        if call is None:
            continue
        result, kind = call.groups()
        end = pc + 1
        while end < len(ops) and (cast := _CAST.fullmatch(ops[end])) and cast[2] == result:
            result = cast[1]
            end += 1
        count = end - pc - 1
        tail = "\n".join(ops[end : end + 8]) if count == 1 else ""
        reads.setdefault(kind, []).append((count, result, tail))
    return reads


_BREAK_ELSE = re.compile(
    rf"^(?P<indent> +)if \((?P<left>{_NAME}) == (?P<right>{_NAME})\) \{{\n"
    r"(?P=indent)    break;\n(?P=indent)} else \{\n"
    rf"(?P=indent)    (?P<counter>{_NAME})\+\+;\n(?P=indent)}}$",
    re.M,
)
_BREAK_ORIGINAL = re.compile(
    r"^JEq\. r\d+\. r\d+\. 2\nIncr\. r\d+\nJAlways\. 1\nJAlways\. 1\nJAlways\. -\d+$", re.M
)
_BREAK_REBUILT = re.compile(r"^JNotEq\. r\d+\. r\d+\. 1\nJAlways\. 2\nIncr\. r\d+\nJAlways\. -\d+$", re.M)

# One field fetch per owner in the original; the rebuilt temporarily saves
# each field and then fetches it again instead of using the saved value.
_FIELDS_ORIGINAL = re.compile(
    r"^GetThis\. (?P<second>r\d+)\. \d+\n"
    r"NullCheck\. (?P<first>r\d+)\nField\. (?P<value>r\d+)\. (?P=first)\. \d+\n"
    r"Int\. (?P<one>r\d+)\. 1\nSub\. r\d+\. (?P=value)\. (?P=one)\n"
    r"NullCheck\. (?P=second)\nField\. r\d+\. (?P=second)\. \d+\nFloat\.",
    re.M,
)
_FIELDS_REBUILT = re.compile(
    r"^GetThis\. (?P<second>r\d+)\. \d+\n"
    r"NullCheck\. (?P<first>r\d+)\n"
    r"Field\. r\d+\. (?P=first)\. (?P<field1>\d+)\n"
    r"Field\. (?P<value>r\d+)\. (?P=first)\. (?P=field1)\n"
    r"Int\. (?P<one>r\d+)\. 1\nSub\. (?P<sub>r\d+)\. (?P=value)\. (?P=one)\nMov\. r\d+\. (?P=sub)\n"
    r"NullCheck\. (?P=second)\n"
    r"Field\. r\d+\. (?P=second)\. (?P<field2>\d+)\nField\. r\d+\. (?P=second)\. (?P=field2)\nFloat\.",
    re.M,
)
_FIELD_TEMP = re.compile(rf"^ +(?P<local>{_NAME}) = (?P<member>{_NAME}\.{_NAME});\n", re.M)


def _map_loop_cleanup(src, orig, rebuilt, indexed):
    old = "\n".join(orig)
    new = "\n".join(rebuilt)
    if not indexed:
        branches = list(_BREAK_ELSE.finditer(src))
        if len(branches) == 1 and len(_BREAK_ORIGINAL.findall(old)) == len(_BREAK_REBUILT.findall(new)) == 1:
            m = branches[0]
            indent = m["indent"]
            block = (
                f"{indent}if ({m['left']} != {m['right']}) {{\n"
                f"{indent}    {m['counter']}++;\n{indent}}} else {{\n{indent}    break;\n{indent}}}"
            )
            return src[: m.start()] + block + src[m.end() :]
        return src

    if len(_FIELDS_ORIGINAL.findall(old)) != 1 or len(_FIELDS_REBUILT.findall(new)) != 1:
        return src
    dead = []
    for m in _FIELD_TEMP.finditer(src):
        name, member = m["local"], m["member"]
        if _local_uses(src, name) != 2:
            continue
        decl = list(re.finditer(rf"^ +var {name}: (?:Int|Float);\n", src[: m.start()], re.M))
        reads = list(re.finditer(rf"\b{re.escape(member)}\b(?!\s*=)", src[m.end() :]))
        if len(decl) == len(reads) == 1:
            dead.extend((m, decl[0]))
    if len(dead) != 4:
        return src
    for m in sorted(dead, key=lambda m: m.start(), reverse=True):
        src = src[: m.start()] + src[m.end() :]
    return src


def _map_values(src, orig, rebuilt):
    sites = [(m, m["type"]) for rule in (_LOCAL_LOOKUP, _INFERRED_LOOKUP) for m in rule.finditer(src)]
    for m in _ASSIGNED_LOOKUP.finditer(src):
        decls = re.findall(rf"^ +var {m['local']}: ({_ARRAY});$", src[: m.start()], re.M)
        if len(decls) == 1:
            sites.append((m, decls[0]))
    types = {(m["receiver"], typ) for m, typ in sites}
    if len(types) != 1:
        return src
    receiver, typ = types.pop()
    indices = [m for m in _ERASED_INDEX.finditer(src) if m["receiver"] == receiver]
    expected = (len(sites), len(indices))
    old = _map_reads(orig)
    new = _map_reads(rebuilt)
    kinds = []
    for kind in old.keys() & new.keys():
        if len(old[kind]) != len(new[kind]):
            continue
        extra_casts = erased_reads = 0
        for (before, orig_reg, orig_tail), (after, new_reg, new_tail) in zip(old[kind], new[kind]):
            if before == 1 and after == 2:
                extra_casts += 1
                continue
            if before != 1 or after != 1:
                continue
            array_read = _ARRAY_READ.match(orig_tail)
            dynamic_read = _DYNAMIC_READ.match(new_tail)
            erased_reads += (
                array_read is not None
                and array_read["array"] == orig_reg
                and dynamic_read is not None
                and "r" + dynamic_read["array"] == new_reg
            )
        if (extra_casts, erased_reads) == expected:
            kinds.append(kind)
    if len(kinds) != 1:
        return src
    # Type the map value before get() so its erased result needs only one cast.
    replacement = f"(cast {receiver} : {kinds[0]}<{typ}>).get"
    edits = []
    for m, array_type in sites:
        prefix = m["prefix"]
        if prefix.endswith(": "):
            prefix += f"{array_type} = "
        edits.append((m, f"{prefix}{replacement}({m['key']});"))
    edits.extend((m, f"{replacement}({m['key']})") for m in indices)
    for m, text in sorted(edits, key=lambda item: item[0].start(), reverse=True):
        src = src[: m.start()] + text + src[m.end() :]
    return _map_loop_cleanup(src, orig, rebuilt, bool(indices))


_ITERATOR_SOURCE = re.compile(
    rf"^(?P<indent> +)var (?P<iter>{_NAME}): \{{ function hasNext\(\): Bool; "
    r"function next\(\): (?P<erased>(?:std\.)?Array<Dynamic>); \} = "
    rf"(?P<receiver>{_PATH})\.iterator\(\);\n"
    r"(?P=indent)while \((?P=iter)\.hasNext\(\)\) \{\n"
    rf"(?P<inner> +)var (?P<row>{_NAME}): (?P<type>{_ARRAY}) = cast (?P=iter)\.next\(\);\n"
    rf"(?P=inner)for \((?P<element>{_NAME}) in (?P=row)\) \{{$",
    re.M,
)
_ITERATOR_OPS = (
    r"^Call1\. (?P<raw>r\d+)\. (?P<kind>haxe\.ds\.(?:IntMap|StringMap|ObjectMap))\.iterator\. r\d+\n"
    r"ToVirtual\. r(?P<iter>\d+)\. (?P=raw)\nLabel\nNullCheck\. r(?P=iter)\n"
    r"CallMethod\. (?P<has>r\d+)\. 0\. \[(?P=iter)\]\nJFalse\. (?P=has)\. \d+\n"
    r"CallMethod\. (?P<row>r\d+)\. 1\. \[(?P=iter)\]\n"
)
_ORIGINAL_ITERATOR = re.compile(
    _ITERATOR_OPS + r"Int\. r\d+\. 0\nMov\. (?P<array>r\d+)\. (?P=row)\nLabel\nNullCheck\. (?P=array)$",
    re.M,
)
_REBUILT_ITERATOR = re.compile(
    _ITERATOR_OPS + r"SafeCast\. (?P<array>r\d+)\. (?P=row)\nInt\. r\d+\. 0\nLabel\nNullCheck\. (?P=array)$",
    re.M,
)


def _iterator_values(src, orig, rebuilt):
    sites = list(_ITERATOR_SOURCE.finditer(src))
    if len(sites) != 1:
        return src
    old = list(_ORIGINAL_ITERATOR.finditer("\n".join(orig)))
    new = list(_REBUILT_ITERATOR.finditer("\n".join(rebuilt)))
    if len(old) != 1 or len(new) != 1 or old[0]["kind"] != new[0]["kind"]:
        return src
    m = sites[0]
    offset = m.start("erased") - m.start()
    part = m[0][:offset] + m["type"] + m[0][offset + len(m["erased"]) :]
    receiver = f"(cast {m['receiver']} : {old[0]['kind']}<{m['type']}>)"
    part = part.replace(f"{m['receiver']}.iterator()", f"{receiver}.iterator()")
    part = part.replace(f"cast {m['iter']}.next()", f"{m['iter']}.next()")
    return src[: m.start()] + part + src[m.end() :]


_FIELD_ALIAS = re.compile(
    rf"^(?P<indent> +)var (?P<array>{_NAME}): (?:std\.)?Array<Dynamic> = (?P<rhs>{_PATH}\.{_NAME});\n"
    rf"(?P=indent)var (?P<length>{_NAME}): Int = (?P=array)\.length;\n",
    re.M,
)
_FIELD_LOAD = re.compile(r"^Field\. (?P<result>r\d+)\. r\d+\. (?P<field>\d+)$")
_ERASED_LENGTH = re.compile(r"^Call1\. r\d+\. hl\.types\.ArrayDyn\.get_length\. (r\d+)$")


def _field_array_indices(ops, erased):
    fields = []
    for i, op in enumerate(ops):
        field = _FIELD_LOAD.fullmatch(op)
        if field is None:
            continue
        array = field["result"]
        tail = ops[i + 1 : i + 9]
        if erased:
            if len(tail) < 6 or (cast := _CAST.fullmatch(tail[0])) is None or cast[2] != array:
                continue
            array = cast[1]
            if tail[1] != f"NullCheck. {array}":
                continue
            length = _ERASED_LENGTH.fullmatch(tail[2])
            if length is None or length[1] != array:
                continue
            match = _DYNAMIC_READ.fullmatch("\n".join([tail[1], *tail[3:6]]))
            if match and "r" + match["array"] == array:
                fields.append(field["field"])
        else:
            match = _ARRAY_READ.match("\n".join(tail))
            if match and match["array"] == array:
                fields.append(field["field"])
    return fields


def _field_values(src, orig, rebuilt):
    sites = list(_FIELD_ALIAS.finditer(src))
    if len(sites) != 1:
        return src
    m = sites[0]
    length = m["length"]
    # The decompiler may reuse the name in a subsequent for-loop, whose
    # binder shadows the length temp only inside that loop's body.
    suffix = re.sub(
        rf"^(?P<i> +)for \({length} in (?P<range>[^\n]+)\) \{{\n[\s\S]*?^(?P=i)}}$",
        r"\g<range>",
        src[m.end() :],
        flags=re.M,
    )
    if _local_uses(src[: m.start()] + suffix, length):
        return src
    array = m["array"]
    if _local_uses(src, array) != 3 or not re.search(rf"(?<!\.)\b{array}\[\d+\]", src[m.end() :]):
        return src
    new = _field_array_indices(rebuilt, erased=True)
    if len(new) != 1 or new[0] not in _field_array_indices(orig, erased=False):
        return src
    return src[: m.start()] + f"{m['indent']}var {m['array']} = {m['rhs']};\n" + src[m.end() :]


_CALL_N = re.compile(r"^CallN\. r\d+\. ([\w.$]+)\. \[(\d+(?:, \d+)*)\]$")
_OVERRIDE = re.compile(rf"\boverride function (?P<method>{_NAME})\((?P<params>[^\n]+)\)")


def _forwarded_parameter(src, orig, rebuilt):
    signature = _OVERRIDE.search(src)
    if signature is None or len(rebuilt) < 3:
        return src
    old = _CALL_N.fullmatch(orig[0])
    new = _CALL_N.fullmatch(rebuilt[2])
    first = _CAST.fullmatch(rebuilt[0])
    second = _CAST.fullmatch(rebuilt[1])
    if not (old and new and first and second) or old[1] != new[1] or second[2] != first[1]:
        return src
    method = signature["method"]
    if old[1].rsplit(".", 1)[-1] != method:
        return src
    call = re.search(rf"\bsuper\.{method}\((?P<args>[\w, ]+)\)", src[signature.end() :])
    if call is None:
        return src
    args = call["args"].split(", ")
    before = old[2].split(", ")
    after = new[2].split(", ")
    if len(before) != len(after) or len(before) != len(args) + 1:
        return src
    changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
    if len(changed) != 1:
        return src
    i = changed[0]
    if i == 0 or before[i] != first[2][1:] or after[i] != second[1][1:]:
        return src
    name = re.fullmatch(rf"cast ({_NAME})", args[i - 1])
    if name is None:
        return src
    name = name[1]
    position = re.search(rf"\b{name}: (?:std\.)?Array<Dynamic>", signature["params"])
    if position is None:
        return src
    if i != int(before[i]) or signature["params"][: position.start()].count(",") != i - 1:
        return src
    # Haxe takes an unannotated override argument's type from the parent.
    base = signature.end()
    src = src[: base + call.start()] + call[0].replace(f"cast {name}", name, 1) + src[base + call.end() :]
    base = signature.start("params")
    return src[: base + position.start()] + name + src[base + position.end() :]


_SPLICE = r"^Call3\. r(?P<rows>\d+)\. hl\.types\.ArrayDyn\.splice\. r\d+\. r\d+\. r\d+\n"
_ORIGINAL_SPLICE = re.compile(
    _SPLICE + r"NullCheck\. r(?P<callback>\d+)\nCallClosure\. r\d+\. r(?P=callback)\. \[\d+, (?P=rows)\]$",
    re.M,
)
_REBUILT_SPLICE = re.compile(
    _SPLICE + r"SafeCast\. (?P<cast>r\d+)\. r(?P=rows)\n"
    r"NullCheck\. r(?P<callback>\d+)\nSafeCast\. r(?P<first>\d+)\. r\d+\n"
    r"SafeCast\. r(?P<second>\d+)\. (?P=cast)\n"
    r"CallClosure\. r\d+\. r(?P=callback)\. \[(?P=first), (?P=second)\]$",
    re.M,
)
_SPLICE_CALLBACK = re.compile(
    rf"\b(?P<first>{_NAME}): (?P<first_type>(?:std\.)?Array<{_PATH}>), "
    rf"(?P<array>{_NAME}): (?P<array_type>(?:std\.)?Array<{_PATH}>), "
    rf"(?P<callback>{_NAME}): (?P<type>\(\(Array<Dynamic>, Array<Dynamic>\) -> Void\))"
)
_SPLICE_RANGE = re.compile(
    rf"^(?P<indent> +)var (?P<index>{_NAME}): Int = 0;\n"
    rf"(?P=indent)while \((?P=index) < (?P<end>{_NAME})\) \{{\n(?P=indent)    (?P=index)\+\+;\n",
    re.M,
)
_MERGED_LENGTH = re.compile(
    rf"^(?P<indent> +)var (?P<count>{_NAME}): Int;\n"
    rf"(?P=indent)if \((?P<value>{_PATH}\.length) < (?P<limit>{_NAME})\) \{{\n"
    r"(?P=indent)    (?P=count) = (?P=value);\n(?P=indent)} else \{\n"
    r"(?P=indent)    (?P=count) = (?P=limit);\n(?P=indent)}$",
    re.M,
)
_RANGE_MOV = re.compile(
    r"^Int\. (?P<index>r\d+)\. 0\nMov\. (?P<end>r\d+)\. r\d+\nLabel\n"
    r"JSGte\. (?P=index)\. (?P=end)\. \d+\nIncr\. (?P=index)$",
    re.M,
)
_WHILE_INC = re.compile(
    r"^Int\. (?P<index>r\d+)\. 0\nLabel\nJSGte\. (?P=index)\. r\d+\. \d+\nIncr\. (?P=index)$", re.M
)
_LENGTH_RESULT = r"Call1\. (?P<value>r\d+)\. hl\.types\.ArrayDyn\.get_length\. r\d+\n"
_DIRECT_LENGTH = re.compile(_LENGTH_RESULT + r"JAlways\. 1\nMov\. (?P=value)\. r\d+$", re.M)
_COPIED_LENGTH = re.compile(
    _LENGTH_RESULT + r"Mov\. (?P<dest>r\d+)\. (?P=value)\nJAlways\. 1\nMov\. (?P=dest)\. r\d+$",
    re.M,
)


def _splice_callback(src, orig, rebuilt):
    if ".splice(" not in src:
        return src
    old = "\n".join(orig)
    new = "\n".join(rebuilt)
    signatures = list(_SPLICE_CALLBACK.finditer(src))
    if len(signatures) != 1 or len(_ORIGINAL_SPLICE.findall(old)) != 1:
        return src
    if len(_REBUILT_SPLICE.findall(new)) != 1:
        return src
    sig = signatures[0]
    array = sig["array"]
    sites = list(
        re.finditer(
            rf"^(?P<indent> +)var (?P<rows>{_NAME}): {_ARRAY} = cast (?P<call>{array}\.splice\([^;\n]+\));\n"
            rf"(?P=indent){sig['callback']}\({sig['first']}, (?P=rows)\);$",
            src[sig.end() :],
            re.M,
        )
    )
    if len(sites) != 1:
        return src
    m = sites[0]
    if _local_uses(src, m["rows"]) != 2:
        return src
    base = sig.end()
    body = f"{m['indent']}var {m['rows']} = {m['call']};\n{m[0].splitlines()[-1]}"
    src = src[: base + m.start()] + body + src[base + m.end() :]
    signature_type = f"(({sig['first_type']}, {sig['array_type']}) -> Void)"
    src = src[: sig.start("type")] + signature_type + src[sig.end("type") :]
    if len(_RANGE_MOV.findall(old)) == len(_WHILE_INC.findall(new)) == 1:
        ranges = list(_SPLICE_RANGE.finditer(src))
        if len(ranges) == 1 and _local_uses(src, ranges[0]["index"]) == 3:
            src = _SPLICE_RANGE.sub(r"\g<indent>for (\g<index> in 0...\g<end>) {\n", src)
    if len(_DIRECT_LENGTH.findall(old)) == len(_COPIED_LENGTH.findall(new)) == 1:
        src = _MERGED_LENGTH.sub(
            r"\g<indent>var \g<count> = \g<value> < \g<limit> ? \g<value> : \g<limit>;", src, count=1
        )
    return src


_CONSTRUCTOR = re.compile(r"\bfunction new\((?P<params>[^\n]+)\) \{")
_ARRAY_PARAMETER = re.compile(rf"\b(?P<name>{_NAME}): (?:std\.)?Array<Dynamic>(?=,|$)")
_FIELD_ASSIGNMENT = re.compile(rf"^(?P<lhs> +this\.{_NAME} = )cast (?P<name>{_NAME});$", re.M)
_DIRECT_STORE = re.compile(r"^SetThis\. (?P<field>\d+)\. (?P<value>r\d+)$")
_CAST_STORE = re.compile(
    r"^SafeCast\. (?P<cast>r\d+)\. (?P<value>r\d+)\nSetThis\. (?P<field>\d+)\. (?P=cast)$",
    re.M,
)
_DECIMAL = r"-?\d+\.\d+"
_RANDOM_TEMP = re.compile(
    rf"^(?P<i> +)var (?P<local>{_NAME}): Float = (?P<rhs>Math\.random\(\) \* (?P<scale>{_DECIMAL}));\n"
    rf"(?P=i)(?P<lhs>(?:this\.{_NAME} = )+)(?P<start>{_DECIMAL}) \+ (?P=local);$",
    re.M,
)
_RANDOM_OP = r"Call0\. (?P<random>r\d+)\. \$Math\.random\n"
_LATE_FLOAT = rf"Float\. (?P<scale>r\d+)\. (?P<scale_value>{_DECIMAL})\n"
_MUL = r"Mul\. (?P<mul>r\d+)\. (?P=random)\. (?P=scale)\n"
_ADDED_FLOAT = rf"Float\. (?P<start>r\d+)\. (?P<start_value>{_DECIMAL})\n"
_ADD = r"Add\. (?P<result>r\d+)\. (?P=start)\. (?P=mul)\nSetThis\. \d+\. (?P=result)$"
_ORIGINAL_RANDOM = re.compile("^" + _ADDED_FLOAT + _RANDOM_OP + _LATE_FLOAT + _MUL + _ADD, re.M)
_REBUILT_RANDOM = re.compile("^" + _RANDOM_OP + _LATE_FLOAT + _MUL + _ADDED_FLOAT + _ADD, re.M)


def _stored_parameter(src, orig, rebuilt):
    signature = _CONSTRUCTOR.search(src)
    if signature is None:
        return src
    params = list(_ARRAY_PARAMETER.finditer(signature["params"]))
    if len(params) != 1:
        return src
    param = params[0]
    name = param["name"]
    sites = [m for m in _FIELD_ASSIGNMENT.finditer(src, signature.end()) if m["name"] == name]
    if len(sites) != 1 or _local_uses(src, name) != 2:
        return src
    reg = f"r{signature['params'][: param.start()].count(',') + 1}"
    direct = {m["field"] for op in orig if (m := _DIRECT_STORE.fullmatch(op)) and m["value"] == reg}
    new = "\n".join(rebuilt)
    cast = {m["field"] for m in _CAST_STORE.finditer(new) if m["value"] == reg}
    if len(direct & cast) != 1:
        return src

    # A bare constructor argument takes its type from the field assignment.
    m = sites[0]
    src = src[: m.start()] + f"{m['lhs']}{name};" + src[m.end() :]
    base = signature.start("params")
    src = src[: base + param.start()] + name + src[base + param.end() :]

    # Keep leading-constant evaluation ahead of a staged random draw, but
    # only when both disassemblies associate those same literals with the draw.
    temps = list(_RANDOM_TEMP.finditer(src))
    if len(temps) != 1:
        return src
    m = temps[0]
    literals = (m["start"], m["scale"])
    if _local_uses(src, m["local"]) != 2:
        return src
    variants = ((_ORIGINAL_RANDOM, "\n".join(orig)), (_REBUILT_RANDOM, new))
    if any(
        sum((op["start_value"], op["scale_value"]) == literals for op in rule.finditer(ops)) != 1
        for rule, ops in variants
    ):
        return src
    line = f"{m['i']}{m['lhs']}{m['start']} + {m['rhs']};"
    return src[: m.start()] + line + src[m.end() :]


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str | None = None) -> str:
    """Propose array storage from paired producers; require recompilation to accept."""
    if not orig or not rebuilt or orig == rebuilt or "Array<" not in src:
        return src
    src = _map_values(src, orig, rebuilt)
    src = _iterator_values(src, orig, rebuilt)
    src = _field_values(src, orig, rebuilt)
    src = _forwarded_parameter(src, orig, rebuilt)
    src = _splice_callback(src, orig, rebuilt)
    return _stored_parameter(src, orig, rebuilt)
