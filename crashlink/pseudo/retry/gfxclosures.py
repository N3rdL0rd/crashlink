"""Recover a shared failure branch inside a generated bounds-check callback."""

import re
from collections import Counter

from ..refine import motion


_BOUNDS = re.compile(
    r"^( +)if \((\w+) < 0 \|\| \2 >= (\w+)\.(\w+) \|\| (\w+) < 0 \|\| \5 >= \3\.(\w+) "
    r"\|\| (\3\.\w+\[[^;{}\n]+\] & \d+ != 0)\) \{$"
)
_GUARD = re.compile(
    r"(\w+) = (\w+\.\w+);\n"
    r"if \(((\w+\.\w+) == null)\) \{\n(\w+) = null;\n\} else \{\n\5 = (\4\.\w+);\n\}\n"
    r"(\w+) = \5\.(\w+\([\w., ]+\));\nif \(\1 >= \7 && (\w+\.\w+ == [\d.]+)\) \{\n"
    r"(\w+ = true;)\n\} else \{"
)


def _fold(body: str) -> str:
    """Recreate a short-circuit guard where two failures share one body.

    The emitter uses fixed indentation. Recognize the local declarations and
    both identical failure bodies before moving reads into the guard. Keep
    the second comparison negated as a whole, including on NaN.
    """
    lines = body.split("\n")
    for i in reversed(range(len(lines))):
        m = _BOUNDS.fullmatch(lines[i])
        if not m:
            continue
        pad, x, owner, w, y, h, read = m.groups()
        g = _GUARD.fullmatch("\n".join(row.strip() for row in lines[i + 1 : i + 11]))
        if not g:
            continue
        try:
            split = lines.index(pad + "} else {", i + 11)
            end = lines.index(pad + "}", split + 1)
        except ValueError:
            continue
        fallback = lines[split + 1 : end]
        if (
            not fallback
            or lines[split - 1] != pad + "    }"
            or lines[i + 11 : split - 1] != ["    " + row for row in fallback]
        ):
            continue
        # Elided assignments must have local targets that are dead on exit.
        start = next((j for j in range(i - 1, -1, -1) if "function(" in lines[j] or " -> {" in lines[j]), -1)
        stop = next((j for j in range(end + 1, len(lines)) if lines[j].startswith("}")), len(lines))
        pre = "\n".join(lines[start + 1 : i])
        post = "\n".join(lines[i + 11 : stop])
        temps = (g[1], g[5], g[7])
        if any(f"var {name}: Int;" not in pre for name in (x, y)):
            continue
        if len(set(temps)) != 3 or any(
            not re.search(r"^ +var " + name + r": [\w.]+;$", pre, re.M)
            or re.search(r"(?<![.\w])" + name + r"\b", post)
            for name in temps
        ):
            continue
        bounds = f"{x} >= 0 && {x} < {owner}.{w} && {y} >= 0 && {y} < {owner}.{h}"
        call = f"{g[2]} >= ({g[3]} ? null : {g[6]}).{g[8]}"
        guard = f"{pad}if (!({bounds} ? {read} : true) || !({call} && {g[9]})) {{"
        lines[i:end] = [guard, *fallback, pad + "} else {", pad + "    " + g[10]]
    return "\n".join(lines)


# Reading through an Array<Dynamic> temporary inserts an extra cast
# and a dynamic length call. Keep the receiver's element type instead.
_TAIL = re.compile(
    r"^( +)if \(([^;\n{}]+)\) \{\n\1    (\w+) = (\w+(?:\.\w+)+\[\d+\]);\n"
    r"\1} else \{\n\1    return (false|true);\n\1}\n\1return \3(\.length [^;\n{}]+);",
    re.M,
)


def _tail(m):
    pad, guard, name, rhs, other, suffix = m.groups()
    if f"var {name}: Array<Dynamic>;" not in m.string[: m.start()]:
        return m[0]
    return f"{pad}if ({guard}) {{\n{pad}    return {rhs}{suffix};\n{pad}}}\n{pad}return {other};"


# Recover the original order of receiver check, fixed arguments and
# expression evaluation in a call with a conditional product argument.
_SPEED = re.compile(
    r"^( +)(\w+) = (\d+\.\d+);\n\1(\w+) = (\w+\.\w+);\n"
    r"\1if \(([^;{}\n]+)\) \{\n\1    (\w+) = ([^;{}\n]+);\n\1} else \{\n\1    \7 = (\d+\.\d+);\n\1}\n"
    r'(\1\w+\.\w+\(this, "[^"\n]+", null, )\2, \4 \* \7\);',
    re.M,
)
_RESULT = re.compile(
    r"^( +)var (\w+): \(Void -> Array<Dynamic>\) = function\(\): Array<Dynamic> \{\n"
    r"\1var (\w+): (Array<[\w.]+>) = \(\[\] : \4\);\n"
    r"((?:\1[^\n]+\n){1,18})\1return \3;\n};",
    re.M,
)


def recover(body: str, original: dict, trial: dict) -> str:
    """Propose edits only when closure evidence indicates the corresponding difference."""

    for key, child in original.get("children", {}).items():
        other = trial.get("children", {}).get(key)
        if (
            not child.get("digest")
            or not other
            or not other.get("digest")
            or child["digest"] == other["digest"]
        ):
            continue
        a = child.get("ops", [])
        b = other.get("ops", [])
        expected = Counter(row.partition(".")[0] for row in a)
        observed = Counter(row.partition(".")[0] for row in b)
        if observed["GetMem"] > expected["GetMem"] and expected["JSLt"] >= 2 and expected["JSGte"] >= 2:
            body = _fold(body)
        if any(".get_length." in row for row in b) and observed["SafeCast"] > expected["SafeCast"]:
            body = _TAIL.sub(_tail, body)
        if any(".get_loader" in row for row in a):
            # Avoid rewriting casts in unrelated, already staged calls.
            body = "\n".join(
                motion._loaders(line, "\n".join(a), expected, observed)
                if ".get_loader().loadCache(" in line
                else line
                for line in body.split("\n")
            )
        if (
            "NullCheck GetGlobal Null Float ToDyn" in " ".join(row.partition(".")[0] for row in a)
            and observed["Mov"] > expected["Mov"]
        ):
            body = _SPEED.sub(r"\10\3, \5 * (\6 ? \8 : \9));", body)
        if (
            child.get("type", "").endswith("->obj:hl.types.ArrayObj")
            and other.get("type", "").endswith("->obj:hl.types.ArrayDyn")
            and observed["SafeCast"] > expected["SafeCast"]
        ):
            body = _RESULT.sub(lambda m: m[0].replace("Array<Dynamic>", m[4], 2), body)
    return body


# The consumer needs the same result type. Otherwise Haxe adds a wrapper
# closure at the call site to convert ArrayObj back into ArrayDyn.
_ARRAY_CALLBACK = re.compile(
    r"^( +)var (\w+): \(Void -> (Array<[\w.]+>)\) = function\(\): \3 \{\n"
    r"\1var (\w+): (Array<[\w.]+>) = \(\[\] : \5\);\n"
    r"(?:\1[^\n]+\n){1,18}\1return \4;\n *};\n"
    r"\1[\w.]+ = new ([\w.]+)\([^;\n]*, \2, [^;\n]*\);",
    re.M,
)


def companions(
    modules: dict[str, str],
    ref_classes: dict,
    after_classes: dict,
    ref_types: dict,
    after_types: dict,
    *,
    dynamic: bool = True,
) -> dict[str, str]:
    """Propagate a witnessed callback result through a constructor and every known caller.

    Require one changed field, one corresponding constructor parameter,
    a typed producer, and the same returned array type at every call site.
    Keys are source paths relative to the package root.
    """
    original = "fun()->obj:hl.types.ArrayObj"
    rebuilt = "fun()->obj:hl.types.ArrayDyn"
    calls: dict[str, list[tuple[str, re.Match[str]]]] = {}
    for path, text in modules.items():
        if "Void -> Array<" in text:
            for m in _ARRAY_CALLBACK.finditer(text):
                calls.setdefault(m[6], []).append((path, m))
    changes = {}
    for owner, sites in calls.items():
        path = owner.replace(".", "/") + ".hx"
        if path not in modules or path in changes:
            continue
        result = sites[0][1][5]
        if result == "Array<Dynamic>" or any(
            m[5] != result or m[3] not in (result, "Array<Dynamic>") for _, m in sites
        ):
            continue
        if not any(m[3] == result for _, m in sites):
            continue
        prev = dict(after_classes.get(owner, []))
        fields = [k for k, v in ref_classes.get(owner, []) if v == original and prev.get(k) == rebuilt]
        if len(fields) != 1:
            continue
        field = fields[0]
        pkg, sep, name = owner.rpartition(".")
        ctor = pkg + sep + "$" + name + ".__constructor__"
        if ctor not in ref_types or ctor not in after_types:
            continue
        sig = ref_types[ctor][0]
        if sig.count(original) != 1 or sig.replace(original, rebuilt) != after_types[ctor][0]:
            continue
        typed = field + ": (Void -> Array<Dynamic>)"
        module = modules[path]
        if (
            module.count(typed) != 2
            or f"this.{field} = {field};" not in module
            or f"var {typed};" not in module
        ):
            continue
        if not re.search(r"function new\([^\n]*\b" + re.escape(typed) + r"[,)]", module):
            continue
        if sum(t.count("new " + owner + "(") for t in modules.values()) != len(sites):
            continue
        changes[path] = module.replace(typed, typed.replace("Array<Dynamic>", result))
        for caller, m in sites:
            if m[3] != result:
                updated = changes.get(caller, modules[caller])
                changes[caller] = updated.replace(m[0], m[0].replace("Array<Dynamic>", result, 2))
    if dynamic:
        _propagate_dynamic(modules, changes, ref_classes, after_classes, original, rebuilt)
    return changes


def _propagate_dynamic(modules, changes, ref_classes, after_classes, original, rebuilt):
    """Infer a dynamic method's array result from its consistent typed producers."""
    for owner, fields in ref_classes.items():
        path = owner.replace(".", "/") + ".hx"
        if path not in modules:
            continue
        for method, signature in fields:
            if signature != original or dict(after_classes.get(owner, [])).get(method) != rebuilt:
                continue
            declaration = f"dynamic function {method}(): Array<Dynamic>"
            if declaration not in modules[path] or not re.fullmatch(r"\w+", method):
                continue
            target = f".{method} = "
            sites = {p: t for p, t in modules.items() if target in t}
            if not sites:
                continue
            evidence = set()
            for p, mod in sites.items():
                if mod.count(target) != 1:
                    break
                block = mod.split(target, 1)[1]
                value = re.match(
                    r"function\(\): Array<Dynamic> \{\n +var (\w+): (Array<[\w.]+>) = \(\[\] : \2\);\n(?: [^\n]*\n){1,12} +return \1;\n *};",
                    block,
                )
                empty = re.match(r"\(\) -> \(\[\] : (Array<[\w.]+>)\);", block)
                if value:
                    evidence.add(value[2])
                elif empty:
                    evidence.add(empty[1])
                else:
                    break
            else:
                if len(evidence) != 1 or "Array<Dynamic>" in evidence:
                    continue
                typ = evidence.pop()
                changes[path] = changes.get(path, modules[path]).replace(
                    declaration, declaration.replace("Array<Dynamic>", typ)
                )
                for p, mod in sites.items():
                    a = target + "function(): Array<Dynamic>"
                    if a not in mod:
                        continue
                    s = changes.get(p, mod).replace(a, target + "function(): " + typ)
                    for key, value in re.findall(r"^ +public var (\w+): (Array<[\w.]+>);", s, re.M):
                        if value == "Array<Dynamic>":
                            continue
                        local = (
                            r"var (\w+): Array<Dynamic> = this\." + key + r";\n +\1\.splice\(0, \1\.length\);"
                        )
                        if len(re.findall(local, s)) != 2:
                            continue
                        cb = re.search(
                            r"var \w+: \(Void -> Array<Dynamic>\) = \(\) -> \{\n(?: [^\n]*\n){1,16} +"
                            + local
                            + r"\n +return \1;",
                            s,
                        )
                        if cb:
                            s = s[: cb.start()] + cb[0].replace("Array<Dynamic>", value) + s[cb.end() :]
                            s = re.sub(local, lambda m: m[0].replace("Array<Dynamic>", value), s)
                    changes[p] = s
