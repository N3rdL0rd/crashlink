"""Proposals for generated array filters, nested area predicates and sorts."""

import re
import textwrap
from collections import defaultdict


def sort_guard(src, original):
    """Fold duplicate fallbacks and let Array.sort synthesize its adapters."""
    if not original["ops"] or not original["ops"][0].startswith("Mov.") or "rtSelf" in src:
        return src
    m = re.search(
        r"(?m)^( +)var (\w+): Array<([\w.]+)> = (\w+);\n\1var (\w+): \(\(Dynamic, Dynamic\) -> Int\);\n"
        r"\1var (\w+): Int;\n\1if \(\2.length == 1\) \{\n\1    if \(\4\[0\] == this\) \{\n"
        r"(\1        this\.\w+ = true;\n)\1    } else \{\n(.+?)^\1    }\n\1} else \{\n(.+?)^\1}",
        src,
        re.DOTALL,
    )
    if not m or textwrap.dedent(m[8]) != textwrap.dedent(m[9]):
        return src
    pad, all_items, kind, arr, fn, bound = m.groups()[:6]
    fallback = textwrap.dedent(m[9])
    cmp = re.fullmatch(
        r"if \(\(\(a, b\) -> (Reflect\.compare\(a\.(\w+), b\.\2\))\) == null\) \{\s+"
        + fn
        + r" = null;\s+} else \{\s+"
        + fn
        + r" = \(a, b\) -> \1;\s+}\s+"
        + arr
        + r"\.sort\("
        + fn
        + r"\);\s+"
        + bound
        + r" = (\w+\.length - 1);\s+for \((\w+) in 0\.\.\."
        + bound
        + r"\) \{\n(.*)",
        fallback,
        re.DOTALL,
    )
    if not cmp:
        return src
    out = (
        src[: m.start()]
        + m[0].splitlines()[0]
        + "\n"
        + pad
        + f"if ({all_items}.length == 1 && {arr}[0] == this) "
        + "{\n"
        + m[7][4:]
        + pad
        + "} else {\n"
    )
    out += (
        textwrap.indent(
            f"{arr}.sort((a: {kind}, b: {kind}) -> {cmp[1]});\nfor ({cmp[4]} in 0...{cmp[3]}) "
            + "{\n"
            + cmp[5],
            pad + "    ",
        )
        + pad
        + "}"
        + src[m.end() :]
    )
    # The inlined predicate captures the receiver before the first super call.
    region = re.search(
        r"(?m)^ +for \(\w+ in \(cast [^\n]+\n(.+?)^" + pad + r"}\n" + pad + "var " + all_items + r":",
        out,
        re.DOTALL,
    )
    if not region or "this._level" not in region[1]:
        return src
    body = re.sub(r"\bthis\.(?=_level\b|cx\b|cy\b)", "rtSelf.", region[1])
    return (out[: region.start(1)] + body + out[region.end(1) :]).replace(
        "{\n", "{\n    var rtSelf = this;\n", 1
    )


def scope_flags(src):
    """Narrow uninitialized flags to their smallest containing indented block.

    Operate on one generated function at a time. Equal instruction names
    can still hide different joins if flags survive across sibling branches.
    """
    lines = src.splitlines()
    inserts = defaultdict(list)

    def depth(j):
        return len(lines[j]) - len(lines[j].lstrip())

    for k, line in enumerate(lines):
        found = re.fullmatch(r" +var (\w+): Bool;", line)
        if not found:
            continue
        name = re.compile(r"\b" + found[1] + r"\b")
        uses = [j for j in range(k + 1, len(lines)) if name.search(lines[j])]
        if not uses:
            continue
        h = uses[0]
        common = min(depth(j) for j in range(h, uses[-1] + 1) if lines[j].strip())
        while h > k and depth(h) > common:
            h -= 1
        if h <= k or depth(h) <= depth(k):
            continue
        inserts[h].append(" " * depth(h) + line.strip())
        lines[k] = ""
    return "\n".join(line for j, s in enumerate(lines) for line in inserts[j] + [s])


def _centers(src, entity):
    for t in re.findall(
        r"(\w+) = \("
        + entity
        + r"\.c[xy] \+ "
        + entity
        + r"\.[xy]r\) \* 24.0(?: - "
        + entity
        + r"\.hei \* 0.5)?;",
        src,
    ):
        if src.count("var " + t + ": Float;") == 1 and src.count("    " + t + " = ") == 1:
            src = src.replace("var " + t + ": Float;", "").replace("    " + t + " = ", "    var " + t + " = ")
    return src


def _early(src):
    """Order the failed liveness check before the two hitbox branches."""
    check = re.compile(
        r"(?m)^( +)if \((\w+)\.life > 0 && !\2\.destroyed\) \{\n(?= +if \(\2.useRectHitbox\) \{)"
    )
    for m in reversed(list(check.finditer(src))):
        pad, name = m.groups()
        neg = f"if ({name}.life <= 0 || {name}.destroyed)"
        tail = re.search(
            r"(?m)^"
            + pad
            + r"}(?: else \{\n"
            + pad
            + r"    (\w+) = false;\n"
            + pad
            + r"}|\n"
            + pad
            + "return false;)",
            src[m.end() :],
        )
        if not tail:
            continue
        block = src[m.end() : m.end() + tail.start()]
        if tail[1]:
            if tail[1] + " = " not in block:
                continue
            value = neg + " { " + tail[1] + " = false; } else {\n" + block + pad + "}"
        else:
            value = neg + " return false;\n" + textwrap.indent(textwrap.dedent(block), pad).rstrip()
        src = src[: m.start()] + pad + value + src[m.end() + tail.end() :]
    return src


def cooldown(src):
    return re.sub(
        r"this\.cd\._setS\((-?\d+), (cast\([\w.]+, Float\)|[0-9.]+), false\);",
        r"this.cd._setF(\1, \2 * this.cd.baseFps, false);",
        src,
    )


def flag_area(src):
    """Unbox a shared Bool and narrow scratch lifetimes in a hit test."""
    decl = re.search(r"var (\w+): Array<Bool> = \[(false|true)\];", src)
    loop = re.search(r"while \((\w+)\.hasNext\(\)\) \{\s+(\w+) = \1\.next\(\);\s+var \w+: tool\.Area", src)
    if not decl or not loop or ".useRectHitbox)" not in src or "._setS(" not in src:
        return src
    flag = decl[1]
    out = re.sub(
        r"var (\w+): Array<Dynamic> = " + flag + r";\s+\1\[0\] = (true|false);", flag + r" = \2;", src
    )
    out = out.replace(decl[0], f"var {flag} = {decl[2]};").replace(flag + "[0]", flag)
    out = re.sub(
        r"var (\w+): Float = (this\.cx \+ this\.xr);(\s+var \w+: Int = [^;\n]+;\s+[^\n]+\b\1) \* (24\.0),",
        r"var \1: Float = (\2) * \4;\3,",
        out,
    )
    out = re.sub(r"(\.playDynamicAtlasAnim\([^\n]+this\.dir), false, (\d+, )", r"\1, \2", out)
    out = cooldown(out)
    obj = loop[2]
    a = out.rfind("-> {", 0, out.index(loop[0]))
    b = out.find("\n};", out.index(loop[0]))
    if a < 0 or b < 0:
        return src
    sub = (
        out[a:b]
        .replace("var " + obj + ": Entity;", "")
        .replace("    " + obj + " = " + loop[1] + ".next();", "    var " + obj + " = " + loop[1] + ".next();")
    )
    return out[:a] + scope_flags(_early(_centers(sub, obj))) + out[b:]


def targets(src, original, old):
    """Reconstruct the shared receiver and typed score comparator for keepIf."""
    if (
        "th.keepIf(function(e: Entity): Bool {" not in src
        or "th.scoreDistance(" not in src
        or "rtThis" in src
        or not original["ops"]
        or not original["ops"][0].startswith("Mov.")
        or len(old) < 2
        or "virt{e:obj:Entity,out:Bool,score:F64}" not in old[1]["type"]
    ):
        return src
    sort = re.search(
        r"var (\w+): Array<(\{ var e: Entity; var out: Bool; var score: Float; \})> = cast th.currents;\s+"
        r"var (\w+): \(\(Dynamic, Dynamic\) -> Int\)([^{}]{1,300}(?:\{[\w\s=;]+} else \{[^{}]+})?)\s+\1\.sort\(\3\);",
        src,
    )
    if not sort or sort[4].count("(var0, var1) -> -Reflect.compare(var0.score, var1.score)") != 2:
        return src
    # The iterator index is initialized before the sort and consumed after
    # collecting the unfiltered results. Preserve that allocation order.
    ty = sort[2]
    out = src.replace(
        sort[0],
        "var rtIndex = 0;\n        th.currents.sort((var0: "
        + ty
        + ", var1: "
        + ty
        + ") -> -Reflect.compare(var0.score, var1.score));",
    )
    a = out.index("th.keepIf(")
    b = out.index("th.scoreDistance(")
    sub = _centers(out[a:b], "e")
    sub = re.sub(
        r"(?m)^( +)\} else \{\n\1    return false;\n\1\}\n\1return (.+);",
        r"\1    return \2;\n\1} else {\n\1    return false;\n\1}",
        sub,
    )
    sub = _early(
        scope_flags(
            sub.replace("this.tpArea;", "rtThis.tpArea;").replace("this.tpAreaUp;", "rtThis.tpAreaUp;")
        )
    )
    prefix = (
        _early(out[:a])
        .replace("this.areas", "rtThis.areas")
        .replace("[super.get_cycle()]", "[rtThis.get_cycle()]")
    )
    prefix = prefix.replace("{\n", "{\n    var rtThis = this;\n", 1)
    prefix = prefix.replace("owner4 = this.owner", "owner4 = rtThis.owner").replace(
        "cast(this.itemInf.props.distance,", "cast(rtThis.itemInf.props.distance,"
    )
    prefix = prefix.replace("var ownerDir: Int = this.owner.dir;", "var ownerDir: Float = this.owner.dir;")
    x = re.search(
        r"(?m)^( +)var (\w+): Float;\s+\2 = \w+\.cx [^\n]+;\s+var \w+: Float;\s+\w+ = \w+\.cy [^\n]+?([0-9]+\.\d+) \* \w+\.hei [^\n]+?\3 \* \w+\.hei\);",
        prefix,
    )
    if x:
        prefix = prefix.replace(
            x[0], x[1] + "var rtFactor = " + x[3] + ";\n" + x[0].replace(x[3] + " *", "rtFactor *")
        )
    prefix = re.sub(
        r"var (\w+): Float;(?=([^;]*;\s+)?\s*for \()([\s\S]+?)\b\1 = (\(\w+\.cx \+ \w+\.xr\) \* 24.0;)",
        r"\3var \1 = \4",
        prefix,
    )
    return (
        prefix
        + sub
        + "\n        "
        + out[b:].replace("super.set_cycle(super.get_cycle()", "rtThis.set_cycle(rtThis.get_cycle()")
    )


def _typed_sorts(src, module, old, new):
    """Let the typed sort emit one closure and one adapter per branch."""
    if len(old) != 4 or len(new) != 6:
        return src
    for i in (0, 1):
        cmp, adapter = old[2 * i : 2 * i + 2]
        chunk = new[3 * i : 3 * i + 3]
        if (
            not cmp.get("digest")
            or not adapter.get("digest")
            or [e.get("digest") for e in chunk] != [cmp["digest"], cmp["digest"], adapter["digest"]]
            or [op.partition(".")[0] for op in adapter["ops"]]
            != ["SafeCast", "SafeCast", "CallClosure", "Ret"]
        ):
            return src
    pattern = re.compile(
        r"(?m)^( +)var (\w+): Array<([\w.]+)>;\n\1\2 = cast (this\.\w+);\n"
        r"\1var (\w+): \(\(Dynamic, Dynamic\) -> Int\) = \((__anon_\d+) == null \? null : \6\);\n"
        r"\1\2\.sort\(\5\);$"
    )
    matches = list(pattern.finditer(src))
    if len(matches) != 2 or matches[0][4] != matches[1][4] or matches[0][3] != matches[1][3]:
        return src
    out = src
    for m in reversed(matches):
        pad, array, kind, member, scratch, helper = m.groups()
        if any(
            len(re.findall(r"\b" + name + r"\b", src)) != count
            for name, count in [(array, 3), (scratch, 2), (helper, 2)]
        ):
            return src
        t = re.escape(kind)
        impl = re.findall(
            r"(?m)^( +)public static function " + helper + r"(\(\w+: " + t + r", \w+: " + t + r"\): Int) \{\n"
            r"([\s\S]+?)^\1}$",
            module,
        )
        if len(impl) != 1:
            return src
        _, args, body = impl[0]
        if "return " not in body or re.search(r"\b(?:super|this)\b", body):
            return src
        local = textwrap.indent(textwrap.dedent(body), pad + "    ")
        value = pad + member + ".sort(function" + args + " {\n" + local + pad + "});"
        out = out[: m.start()] + value + out[m.end() :]
    return out


def paired_sorts(src, original, old, new, module):
    """Repair paired sort branches together with their enclosing effect and damage expressions."""
    ops = original["ops"]
    if sum(". hl.types.ArrayObj.sort. " in op for op in ops) != 2 or not any(
        ". en.Hero.bump. " in op for op in ops
    ):
        return src
    out = _typed_sorts(src, module, old, new)
    if out == src:
        return src
    # Omitting optional defaults emits a null reference. An explicitly typed
    # offset lets Haxe skip the speed argument in the middle of the call.
    for method in ("playHitSfx", "playReleaseSfx", "playWeaponFx"):
        pos = [i for i, op in enumerate(ops) if "." + method + ". " in op]
        count = 4 if method == "playWeaponFx" else 5
        if (
            len(pos) != 1
            or pos[0] < count
            or any(not v.startswith("Null.") for v in ops[pos[0] - count : pos[0]])
        ):
            return src
    out, n = re.subn(
        r"(super\.play(?:Release|Hit)Sfx)\(null, null, false, null, null\)", r"\1(null, null)", out
    )
    if n != 2:
        return src
    out, n = re.subn(
        r'(\.playWeaponFx\(this\.owner, "\w+", )1\.0, null, null, null\)',
        r"\1(null : Array<Int>), null, null)",
        out,
    )
    if n != 1:
        return src
    out, n = re.subn(
        r"var (\w+): en\.Hero = this\.owner;\s+var (\w+): Int = this\.owner\.dir;\s+"
        r"var (\w+): Float = (cast\(super\.get_curSkillInf\(\)\.props\.bump, Float\));\s+"
        r"\(cast \1 : Entity\)\.bump\(\2 \* \3, 0\.0, null\);",
        r"this.owner.bump(this.owner.dir * \4, 0.0, null);",
        out,
    )
    if n != 1:
        return src
    # Keep the receiver check ahead of all four argument reads.
    out, n = re.subn(
        r"var (\w+): Fx;\s+\1 = (this\.owner\._level\.fx);\s+"
        r"var (\w+): Float;\s+\3 = ([^;\n]+);\s+var (\w+): Float;\s+\5 = ([^;\n]+);\s+"
        r"var (\w+): Int;\s+\7 = (this\.owner\.dir);\s+var (\w+): Float = ([^;\n]+);\s+"
        r"\1\.(\w+)\(\3, \5, \7, \9\);",
        r"\2.\g<11>(\4, \6, \8, \g<10>);",
        out,
    )
    if n != 1:
        return src
    # The field read must stay before the call in the right operand.
    out, n = re.subn(
        r"var (\w+): Float;\s+\1 = (this\.\w+);\s+var (\w+): Float;\s+\3 = ([^;\n]+);\s+"
        r"\2 = \1 \+ (\(\3 < 0\.0 \? 0\.0 : \(\3 > 1\.0 \? 1\.0 : \3\)\));",
        r"\2 += { var \3 = \4; \5; };",
        out,
    )
    return out if n == 1 else src
