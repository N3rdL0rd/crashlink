"""Recover byte stream reads and inline schema literals in generated Haxe.

This is an opt-in source recovery pass. Its proposals must be recompiled
and checked with the unmodified comparison routine before accepting them.
"""

import re
from collections import Counter

_BYTE = re.compile(
    r"^(?P<i> +)(?:var )?(?P<buf>\w+)(?:: haxe\.io\.Bytes)? = (?P<obj>\w+)\.(?P<input>\w+);\n"
    r"(?P=i)(?:var )?(?P<pos>\w+)(?:: Int)? = (?P=obj)\.(?P<field>\w+);\n"
    r"(?:(?P=i)(?:var )?(?P<old>\w+)(?:: Int)? = (?P=pos);\n)?"
    r"(?P=i)(?P=obj)\.(?P=field) = (?P=pos) \+ 1;\n"
    r"(?P=i)(?P<dest>(?:var )?(?:this\.)?\w+(?:: (?:Int|Bool))? = |if \(|this\.set_\w+\()"
    r"(?P=buf)\.get\((?P=pos)\)",
    re.M,
)
_LENGTH = re.compile(
    r"^(?P<i> +)if \((?P<n>\w+) == 0\) \{\n"
    r"(?P=i)    (?P<out>\w+) = null;\n"
    r"(?P=i)\} else \{\n"
    r"(?P=i)    (?P=out) = (?P<obj>\w+)\.(?P<input>\w+)\.getString\((?P=obj)\.(?P<field>\w+), (?P=n) - 1, null\);\n"
    r"(?P=i)    (?P=obj)\.(?P=field) \+= (?P=n) - 1;\n"
    r"(?P=i)\}",
    re.M,
)
_INC = re.compile(
    r"^Field\. (r\d+)\. (r\d+)\. (\d+)\nMov\. (r\d+)\. \1\n"
    r"Incr\. \1\nSetField\. \2\. \3\. \1\n"
    r"Call2\. r\d+\. haxe\.io\.Bytes\.get\. r\d+\. \4$",
    re.M,
)


_COLLECTION = re.compile(
    r"^(?P<i> +)if \((?P<n>\w+) == 0\) \{\n"
    r"(?P=i)    (?P<out>\w+) = null;\n"
    r"(?P=i)\} else \{\n"
    r"(?P=i)    (?P=out) = (?P<init>\(\[\] : Array<.+>\)|new haxe\.ds\.(?:Int|String)Map<.+>\(\));\n"
    r"(?:"
    r"(?P=i)    var (?P<bound>\w+): Int = (?P=n) - 1;\n"
    r"(?P=i)    for \((?P<idx>\w+) in 0\.\.\.(?P=bound)\) \{\n"
    r"|"
    r"(?P=i)    while \(true\) \{\n"
    r"(?P=i)        (?P<remaining>\w+)--;\n"
    r"(?P=i)        if \((?P=remaining) <= 0\) \{\n"
    r"(?P=i)            break;\n"
    r"(?P=i)        \}\n"
    r")"
    r"(?P<body>(?:(?P=i)        .+\n)+)"
    r"(?P=i)    \}\n"
    r"(?P=i)\}\n"
    r"(?P=i)(?P<field>this\.\w+) = (?P=out);$",
    re.M,
)


def _collections(src):
    """Build an expression yielding a nullable array/map, with loop-local reads."""
    counts = Counter(re.findall(r"\b\w+\b", src))
    locals_ = set(re.findall(r"^ +var (\w+): .+;$", src, re.M))

    def restore(m):
        i, n, out = m["i"], m["n"], m["out"]
        if out not in locals_ or counts[out] != 5:
            return m[0]
        head = f"{i}{m['field']} = if ({n} == 0) null else {{\n"
        alloc = f"{i}    var {out} = {m['init']};\n"
        if m["bound"]:
            tmp = "_itemCount_" + n
            if tmp in counts or counts[m["bound"]] != 2 or not m["init"].startswith("([]"):
                return m[0]
            head = f"{i}var {tmp}: Int = {n};\n" + head + f"{i}    {tmp}--;\n"
            loop = f"for ({m['idx']} in 0...{tmp})"
        else:
            if not m["init"].startswith("new ") or m["remaining"] not in locals_:
                return m[0]
            loop = f"while (--{m['remaining']} > 0)"
        body = m["body"]
        # Introduce locals at the first byte read when their lifetime is
        # confined to this loop. Leave outer variables live otherwise.
        for name in re.findall(r"^" + i + r"        (\w+) = \w+\.\w+\.get\(\w+\.\w+\+\+\);$", body, re.M):
            pattern = r"\b" + name + r"\b"
            if (
                name in locals_
                and counts[name] == len(re.findall(pattern, body)) + 1
                and re.search(pattern, body).start() == body.index(name + " = ")
            ):
                body = body.replace(i + "        " + name + " = ", i + "        var " + name + " = ", 1)
        return head + alloc + f"{i}    {loop} {{\n" + body + f"{i}    }}\n{i}    {out};\n{i}}};"

    return _COLLECTION.sub(restore, src)


def _reads(src, ops):
    if ".get(" not in src or not _INC.search(ops):
        return src
    # Removing only private temporaries leaves any surviving references
    # intact. A declaration hoisted out of a loop has no initializer.
    counts = Counter(re.findall(r"\b\w+\b", src))
    declared = set(re.findall(r"^ +var (\w+): (?:Int|haxe\.io\.Bytes);$", src, re.M))

    def collapse(m):
        d = m.groupdict()
        matched = Counter(re.findall(r"\b\w+\b", m[0]))
        for key in ("buf", "pos", "old"):
            name = d[key]
            if name and counts[name] > matched[name] + (name in declared):
                return m[0]
        return f"{d['i']}{d['dest']}{d['obj']}.{d['input']}.get({d['obj']}.{d['field']}++)"

    folded = _BYTE.sub(collapse, src)
    if folded == src or "Decr. " not in ops:
        return folded

    def length(m):
        i, n = m["i"], m["n"]
        tmp = "_byteLength_" + n
        if tmp in counts:
            return m[0]
        body = m[0].replace(f"{n} - 1", tmp).replace("} else {", "} else {\n" + i + "    " + tmp + "--;")
        return f"{i}var {tmp}: Int = {n};\n" + body

    return _collections(_LENGTH.sub(length, folded))


# A typed Haxe array literal emits a type token, allocation, consecutive
# SetArray operations, then a single ArrayObj constructor. A native array
# temporary changes both register allocation and the receiver null check.
_ALIAS = re.compile(r"^( +)var (\w+): Array<hxbit\.PropTypeDesc> = cast (\w+\.fieldsTypes);$")
_RECORD = r"\{ var name: String; var opt: Bool; var type: hxbit\.PropTypeDesc; \}"
_ARRAY = re.compile(
    r"var (\w+): hl\.NativeArray<" + _RECORD + r"> = new hl\.NativeArray<" + _RECORD + r">\((\d+)\);"
)
_NEW = re.compile(r"var (\w+): " + _RECORD + r" = cast \{\};")
_ALLOC = re.compile(r"cast hl\.types\.ArrayObj\.alloc\((\w+)\)")
_LITERAL = re.compile(r'\{ name: "\w+", opt: (?:true|false), type: hxbit\.PropTypeDesc\.P\w+[^;]* \}')


def _inline(lines, start, alias, counts):
    indent, receiver, field = alias.groups()
    values = {}
    arrays = {}
    objects = {}
    if counts[receiver] != 2:
        return
    for at in range(start + 1, len(lines)):
        if not lines[at].startswith(indent):
            return
        line = lines[at][len(indent) :]
        for name, value in list(values.items()):
            if re.search(r"\b" + name + r"\b", line):
                line = re.sub(r"\b" + name + r"\b", lambda m: value, line)
                del values[name]
        alloc = _ALLOC.search(line)
        if alloc:
            name = alloc[1]
            if name not in arrays:
                return
            size, items = arrays.pop(name)
            if len(items) != size:
                return
            line = line[: alloc.start()] + "[" + ", ".join(items) + "]" + line[alloc.end() :]
        if line.startswith(receiver + ".push(hxbit.PropTypeDesc.P") and line.endswith(");"):
            if not arrays and not values and not objects and not _ALLOC.search(line):
                return at, indent + field + line[len(receiver) :]
            return
        if m := _ARRAY.fullmatch(line):
            size = int(m[2])
            if not size or counts[m[1]] != size + 2:
                return
            arrays[m[1]] = size, []
        elif m := _NEW.fullmatch(line):
            if counts[m[1]] != 5:
                return
            objects[m[1]] = []
        elif m := re.fullmatch(r"(\w+)\.(name|opt|type) = ([^;]+);", line):
            if m[1] not in objects:
                return
            parts = objects[m[1]]
            if m[2] != ("name", "opt", "type")[len(parts)]:
                return
            parts.append(m[2] + ": " + m[3])
            if len(parts) == 3:
                values[m[1]] = "{ " + ", ".join(objects.pop(m[1])) + " }"
        elif m := re.fullmatch(r"(\w+)\[(\d+)\] = (?:cast )?(.+);", line):
            if m[1] not in arrays or not _LITERAL.fullmatch(m[3]):
                return
            size, items = arrays[m[1]]
            if int(m[2]) != len(items):
                return
            items.append(m[3])
        elif m := re.fullmatch(r"var (\w+): hxbit\.PropTypeDesc = (hxbit\.PropTypeDesc\.P\w+);", line):
            if counts[m[1]] != 2:
                return
            values[m[1]] = m[2]
        else:
            return


def _schemas(src, ops):
    if ".fieldsTypes;" not in src or not re.search(
        r"^NullCheck\. r\d+\n(?:GetGlobal\. r\d+\. global\[hxbit\.PropTypeDesc\]\n)?"
        r"Type\. r\d+\. Virtual\[name, opt, type\]\nInt\. r\d+\. \d+\nCall2\. r\d+\. std\.alloc_array\.",
        ops,
        re.M,
    ):
        return src
    counts = Counter(re.findall(r"\b\w+\b", src))
    lines = src.split("\n")
    for i in reversed(range(len(lines))):
        if m := _ALIAS.fullmatch(lines[i]):
            result = _inline(lines, i, m, counts)
            if result:
                end, literal = result
                lines[i : end + 1] = [literal]
    return "\n".join(lines)


def recover(src, orig, rebuilt, pseudo):
    """Return a candidate for verified recovery, or the original method."""
    if not rebuilt or orig == rebuilt or (".get(" not in src and ".fieldsTypes;" not in src):
        return src
    ops = "\n".join(orig)
    return _schemas(_reads(src, ops), ops)
