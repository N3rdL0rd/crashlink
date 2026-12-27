"""Recover erased object-array storage from matched HL virtual record layouts."""

import re
from collections import defaultdict

from ..paired.locations import record_fields


def schemas(original, baseline):
    def rows(seq, storage):
        m = defaultdict(set)
        for row in seq:
            key = tuple(sorted(k for k, v in row))
            if len(key) < 15 or "levelSettings" in key:
                continue
            m[key].add(frozenset(k for k, v in row if v == storage))
        return m

    orig = rows(original, "obj:hl.types.ArrayObj")
    rebuilt = rows(baseline, "obj:hl.types.ArrayDyn")
    result = {}
    for key in orig.keys() & rebuilt.keys():
        if len(orig[key]) == len(rebuilt[key]) == 1:
            erased = next(iter(orig[key])) & next(iter(rebuilt[key]))
            if erased:
                result[key] = erased
    return result


def revise(line, schemas):
    if "Array<Dynamic>" not in line or "{ " not in line:
        return line
    changes = []
    for fields in record_fields(line):
        for k in schemas.get(tuple(sorted(fields)), ()):
            p = fields[k]
            if line.startswith("Array<Dynamic>;", p):
                changes.append(p)
    for i in sorted(changes, reverse=True):
        line = line[:i] + "RtObjectArray" + line[i + len("Array<Dynamic>") :]
    return line


SUPPORT = """@:forward
abstract RtObjectArray(hl.types.ArrayObj<Dynamic>) {
    @:arrayAccess public inline function read(i:Int):Dynamic return this.getDyn(i);
    @:arrayAccess public inline function write(i:Int,value:Dynamic):Dynamic {
        this.setDyn(i,value);
        return value;
    }
    @:from public static inline function ofArray(a:Array<Dynamic>):RtObjectArray return cast a;
    @:to public inline function asArray():Array<Dynamic> return cast this;
}
"""


def apply(root, schemas):
    if not schemas:
        return {}
    files = {}
    fields = set().union(*schemas.values())
    for f in sorted(root.rglob("*.hx")):
        src = f.read_text(encoding="utf-8")
        if "Array<Dynamic>" not in src and "for (" not in src:
            continue
        out = "".join(revise(left, schemas) for left in src.splitlines(True))

        out = forwarded(out, fields)

        # Preserve the element type of dynamically accessed records in for bodies.
        def iteration(m, src=src):
            indent, var, expression, field = m.groups()
            if field not in fields or ("_rt_" + var) in src:
                return m[0]
            body = m.string[m.end() :].split("\n" + indent + "}", 1)[0]
            if not re.search(r"\(" + var + r" : Data\.\w+_" + field + r"\)", body):
                return m[0]
            return f"{indent}for (_rt_{var} in {expression}) {{\n{indent}    var {var}:Dynamic = _rt_{var};"

        out = re.sub(
            r"^( +)for \((\w+) in ([\w.]+\.(\w+))\) \{$",
            iteration,
            out,
            flags=re.MULTILINE,
        )
        if out != src:
            if not files:
                support = root / "RtObjectArray.hx"
                if support.exists():
                    if support.read_text(encoding="utf-8") != SUPPORT:
                        raise FileExistsError(support)
                else:
                    with support.open("x", encoding="utf-8") as stream:
                        stream.write(SUPPORT)
            f.write_text(out, encoding="utf-8")
            files[str(f.relative_to(root))] = out.count("RtObjectArray")
    return files


def forwarded(text, fields):
    """Propagate repaired field storage through unmodified argument forwarding."""

    def replace(m):
        param = m[1]
        if param.rstrip("_") not in fields:
            return m[0]
        if not re.search(r"^        super\([\w., ]*cast " + param + r"\);", m[2], re.MULTILINE):
            return m[0]
        if len(re.findall(r"\b" + param + r"\b", m[2])) != 1:
            return m[0]
        return m[0].replace(param + ": Array<Dynamic>", param + ": RtObjectArray", 1)

    return re.sub(
        r"^    public function new\([^\n]*\b(\w+_): Array<Dynamic>\) \{\n(.*?)^    }$",
        replace,
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
