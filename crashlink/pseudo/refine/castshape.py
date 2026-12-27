"""Restore erased subtype parameters on generated Haxe instance methods.

The HashLink backend emits UnsafeCast after a subtype-preserving *instance*
call. The same expression with a base-class signature emits SafeCast or
drops the conversion on a discarded return. Recheck the entire build after
these shared signature edits, including callers outside the target list.
"""

import re
from collections import defaultdict

_CLASS = re.compile(r"^(?:private )?class (\w+)(?:<[^\n]+?>)?(?: extends ([\w.]+))?", re.MULTILINE)
_METHOD = re.compile(
    r"^    public (override )?function (\w+)\((\w+): (Class<Dynamic>|[\w.]+)\): ([\w.]+) \{\n"
    r"(.*?)^    }$",
    re.MULTILINE | re.DOTALL,
)
_OVERRIDE = re.compile(r"^    (?:public )?override function (\w+)\b", re.MULTILINE)


def _resolve(text):
    package = re.search(r"^package ([\w.]+);", text, re.MULTILINE)
    prefix = package[1] + "." if package else ""
    imports = {
        alias or name.rsplit(".", 1)[-1]: name
        for name, alias in re.findall(r"^import ([\w.]+)(?: as (\w+))?;", text, re.MULTILINE)
    }

    def resolve(name):
        return name if "." in name else imports.get(name, prefix + name)

    return prefix, resolve


def _extends(classes, child, base):
    seen = set()
    while child and child not in seen:
        seen.add(child)
        child = classes.get(child)
        if child == base:
            return True
    return False


def _lookup(m):
    """A tested element or a fresh instance of that class is returned."""
    override, _, arg, param, _, body = m.groups()
    if override or param != "Class<Dynamic>":
        return False
    values = set(re.findall(r"\breturn ([^;]+);", body)) - {"null"}
    if len(values) != 1:
        return False
    value = values.pop()
    if not re.fullmatch(r"\w+", value):
        return False
    test = f"Std.is({value}, {arg})"
    direct = re.search(
        r"if \(" + re.escape(test) + r"(?: && [\w.]+\(\))?\) \{\s+return " + value + r";\s+\}",
        body,
    )
    filtered = re.search(
        r"(\w+) = "
        + re.escape(test)
        + r";\s+if \(!\1\) \{\s+"
        + value
        + r" = null;\s+\}\s+if \("
        + value
        + r" != null\) \{\s+return "
        + value
        + r";",
        body,
    )
    if not (direct or filtered):
        return False
    count = body.count(f"return {value};")
    if count == 1:
        return True
    # The class-token lookup may construct a new value on a cache miss.
    return (
        count == 2
        and f"{value} = (cast Type.createInstance({arg}, []) : {m[5]});" in body
        and bool(re.search(r"\.push\(" + value + r"\);\s+return " + value + r";\s*$", body))
    )


def _rewrite(m):
    override, name, arg, param, base, body = m.groups()
    if param == "Class<Dynamic>":
        argtype = "Class<RtSubtype>"
        # The positive Std.is guard or Type.createInstance established the
        # subtype. Its erased representation is still the same base class.
        body = re.sub(r"\breturn (?!null;)(\w+);", r"return cast \1;", body)
    else:
        argtype = "RtSubtype"
    return f"    public {override or ''}function {name}<RtSubtype:{base}>({arg}: {argtype}): RtSubtype {{\n{body}    }}"


def apply(game, vendor):
    """Update a fresh generated tree only. Return the changed declaration names."""
    paths = sorted([*game.rglob("*.hx"), *vendor.rglob("*.hx")])
    classes = {}
    locations = {}
    lookups = []
    methods = {}
    overrides = defaultdict(set)
    for path in paths:
        text = path.read_text(encoding="utf-8")
        prefix, resolve = _resolve(text)
        owners = list(_CLASS.finditer(text))
        for i, owner in enumerate(owners):
            key = prefix + ("" if owner[1] == path.stem else path.stem + ".") + owner[1]
            classes[key] = resolve(owner[2]) if owner[2] else None
            end = owners[i + 1].start() if i + 1 < len(owners) else len(text)
            for override in _OVERRIDE.finditer(text, owner.end(), end):
                overrides[override[1]].add(key)
            for m in _METHOD.finditer(text, owner.end(), end):
                if "RtSubtype" in m[0]:
                    continue
                method = (key, m[2])
                locations[method] = path
                methods[method] = m
                if _lookup(m):
                    lookups.append((method, resolve(m[5])))
    if not lookups:
        return []
    # Require a use where the same class token and downcast target occur,
    # and independently check that the target extends the declared result.
    names = "|".join(re.escape(k[1]) for k, _ in lookups)
    calls = re.compile(r"\.(" + names + r")\(([\w.]+)\) : \2\)")
    evidence = defaultdict(set)
    for path in paths:
        text = path.read_text(encoding="utf-8")
        matches = list(calls.finditer(text))
        if not matches:
            continue
        _, resolve = _resolve(text)
        for m in matches:
            evidence[m[1]].add(resolve(m[2]))
    edits = set()
    for method, base in lookups:
        owner, name = method
        if (
            overrides[name]
            or not evidence[name]
            or not all(_extends(classes, t, base) for t in evidence[name])
        ):
            continue
        edits.add(method)
        typ = methods[method][5]
        for pair, m in methods.items():
            if pair[0] != owner or m[1] or m[4] != typ or m[5] != typ:
                continue
            arg = m[3]
            if re.findall(r"\breturn ([^;]+);", m[6]) != [arg] or re.search(r"\b" + arg + r"\s*=(?!=)", m[6]):
                continue
            # Identity-returning methods on this same owner preserve the
            # input subtype. Overrides must forward it unchanged as a group.
            chain = {pair}
            for sub in overrides[pair[1]]:
                if not _extends(classes, sub, owner):
                    continue
                other = methods.get((sub, pair[1]))
                if (
                    not other
                    or other[4] != typ
                    or other[5] != typ
                    or other[6].strip() != f"return super.{pair[1]}({other[3]});"
                ):
                    break
                chain.add((sub, pair[1]))
            else:
                edits.update(chain)
    changed = defaultdict(list)
    for key in edits:
        changed[locations[key]].append(methods[key])
    for path, decls in changed.items():
        text = path.read_text(encoding="utf-8")
        for m in sorted(decls, key=lambda match: -match.start()):
            text = text[: m.start()] + _rewrite(m) + text[m.end() :]
        path.write_text(text, encoding="utf-8")
    return sorted(owner + "." + name for owner, name in edits)


# HL erases both map levels to StringMap. Telling Haxe the element type
# before the first call lets its instance-method lowering recover UnsafeCast.
_NESTED = re.compile(r'\((this\.\w+)\.get\((["\w. ]+)\) : haxe\.ds\.StringMap<Dynamic>\)\.get\(')


def _map_reads(ops):
    result = []
    for i, op in enumerate(ops[:-2]):
        if ". haxe.ds.StringMap.get. " not in op or not op.startswith("Call2. "):
            continue
        cast = ops[i + 1].split(". ")
        if len(cast) == 3 and cast[2] == op.split(". ")[1] and ops[i + 2] == "NullCheck. " + cast[1]:
            result.append(cast[0])
    return result


def recover(s, a, b, module):
    """Restore the outer map type without changing the final element check."""
    if ": haxe.ds.StringMap<Dynamic>).get(" not in s:
        return s
    sites = list(_NESTED.finditer(s))
    old, new = _map_reads(a), _map_reads(b)
    if not sites or not len(old) == len(new) == len(sites):
        return s
    for match, left, right in reversed(list(zip(sites, old, new))):
        if left == "UnsafeCast" and right == "SafeCast":
            replacement = (
                f"(cast {match[1]} : haxe.ds.StringMap<haxe.ds.StringMap<Dynamic>>).get({match[2]}).get("
            )
            s = s[: match.start()] + replacement + s[match.end() :]
    return s
