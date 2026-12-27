"""Recover erased object-array storage from matched HL virtual record layouts."""

import re
from collections import defaultdict

BRACES = re.compile(r"\{ |\}|\bvar (\w+): ")


def schemas(original, baseline):
    def rows(seq):
        m = defaultdict(set)
        for row in seq:
            key = tuple(sorted(k for k, v in row))
            if len(key) < 15 or "levelSettings" in key:
                continue
            m[key].add(frozenset(k for k, v in row if v == "obj:hl.types.ArrayObj"))
        return m

    orig = rows(original)
    rebuilt = rows(baseline)
    return {
        k: next(iter(v))
        for k, v in orig.items()
        if len(v) == 1 and k in rebuilt and next(iter(v)) and v != rebuilt[k]
    }


def revise(line, schemas):
    if "Array<Dynamic>" not in line or "{ " not in line:
        return line
    stack = []
    changes = []
    for m in BRACES.finditer(line):
        if m[0] == "{ ":
            stack.append({})
        elif m[0] == "}":
            if not stack:
                continue
            fields = stack.pop()
            for k in schemas.get(tuple(sorted(fields)), ()):
                p = fields[k]
                if line.startswith("Array<Dynamic>;", p):
                    changes.append(p)
        elif stack:
            stack[-1][m[1]] = m.end()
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
    files = {}
    fields = set().union(*schemas.values())
    for f in sorted(root.rglob("*.hx")):
        src = f.read_text()
        if "Array<Dynamic>" not in src and "for (" not in src:
            continue
        out = "".join(revise(left, schemas) for left in src.splitlines(True))

        out = forwarded(out, set().union(*schemas.values()))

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
            f.write_text(out)
            files[str(f.relative_to(root))] = out.count("RtObjectArray")
    if files:
        with (root / "RtObjectArray.hx").open("x") as stream:
            stream.write(SUPPORT)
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
