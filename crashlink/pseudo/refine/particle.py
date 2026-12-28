"""Reconstruct inline particle helpers from paired HashLink instruction traces.

These edits are candidates. As with other paired rules they must be validated
after compilation, including in the presence of multiple possible sites.
"""

import re
from collections import Counter

# The first array is null checked before the second access. Restoring the
# indexing expression also puts the receiver check before the call to random.
_PICK_OPS = re.compile(
    r"^Field\. (r\d+)\. (r\d+)\. (\d+)\nNullCheck\. \1\n"
    r"Field\. (r\d+)\. \2\. \3\nNullCheck\. \4\n"
    r"Field\. (r\d+)\. \4\. 0\nCall1\. r\d+\. \$Std\.random\. \5\nField\. r\d+\. \1\. 0$",
    re.MULTILINE,
)
_PICK = re.compile(
    r"^( +)(?:var )?(\w+)(?:: Array<[\w.]+>)? = (?:cast )?(\w+\.\w+);\n"
    r"\1(?:var )?(\w+)(?:: Array<[\w.]+>)? = (?:cast )?\3;\n"
    r"\1(?:var )?(\w+)(?:: Int)? = Std\.random\(\3\.length\);\n"
    r"\1((?:(?:var )?[\w.]+(?:: [\w.]+)? = )?(?:[\w.]+\()?)\2\[\5\]",
    re.MULTILINE,
)
_BOUND = re.compile(
    r"^Int\. (r\d+)\. 0\nMov\. (r\d+)\. r\d+\nLabel\n"
    r"JSGte\. \1\. \2\. \d+\nIncr\. \1$",
    re.MULTILINE,
)
_COUNTER = re.compile(
    r"^( +)var (\w+): Int = 0;\n\1while \(\2 < ([A-Za-z_]\w*)\) \{\n\1    \2\+\+;",
    re.MULTILINE,
)


def _picks_and_loops(s, orig, rebuilt):
    tokens = Counter(re.findall(r"\w+", s))
    for name in re.findall(r"^ +var (\w+): [\w.<>]+;$", s, re.MULTILINE):
        tokens[name] -= 1
    picks = len(_PICK_OPS.findall(orig)) - len(_PICK_OPS.findall(rebuilt))
    loops = len(_BOUND.findall(orig)) - len(_BOUND.findall(rebuilt))

    def pick(m):
        nonlocal picks
        indent, arr, path, unused, idx, prefix = m.groups()
        if picks <= 0 or [tokens[var] for var in (arr, unused, idx)] != [2, 1, 2]:
            return m[0]
        picks -= 1
        return f"{indent}{prefix}{path}[Std.random({path}.length)]"

    def loop(m):
        nonlocal loops
        indent, name, limit = m.groups()
        if loops <= 0 or tokens[name] != 3:
            return m[0]
        loops -= 1
        return f"{indent}for ({name} in 0...{limit}) {{"

    return _COUNTER.sub(loop, _PICK.sub(pick, s))


_ADAPTER = re.compile(
    r"^StaticClosure\. (r\d+)\. [\w.]*\$(\w+\.\w+)\nJNotNull\. \1\. 2\n"
    r"Null\. (r\d+)\nJAlways\. 1\nInstanceClosure\. \3\. <none>\. \1$",
    re.MULTILINE,
)


def _closures(s, orig, rebuilt):
    # ?Null<Bool> introduces a second layer of optionality. Check the
    # complete adapter sequence and static target before removing the wrapper.
    for _, target, _ in _ADAPTER.findall(rebuilt):
        if not re.search(
            r"^StaticClosure\. r\d+\. [\w.]*\$" + re.escape(target) + r"\nStaticClosure\.",
            orig,
            re.MULTILINE,
        ):
            continue
        decl = r"^( +var \w+: \(\([\w, ]+\?)Null<Bool>(\) -> \w+\) = " + re.escape(target) + r";)$"
        s = re.sub(decl, r"\1Bool\2", s, count=1, flags=re.MULTILINE)

    # The inlined math table can lose an unused native closure entirely.
    if (
        "std.math_pow" not in rebuilt
        and "rtParticlePow" not in s
        and re.search(
            r"\$MLib\.toRad\nStaticClosure\. r\d+\. std\.math_pow\nStaticClosure\. r\d+\. [\w.]*\$MLib\.sMod",
            orig,
        )
    ):
        s = re.sub(
            r"( = MLib\.toRad;\n)( +)(var \w+: [^\n]+ = MLib\.sMod;)$",
            r"\1\2var rtParticlePow = Math.pow;\n\2\3",
            s,
            count=1,
            flags=re.MULTILINE,
        )
    # Retain an inlined receiver binding when its null check survived.
    if (
        "rtParticleThis" not in s
        and orig.count("NullCheck. r0\n") > rebuilt.count("NullCheck. r0\n")
        and re.search(r"^Int\. r\d+\. \d+\nNullCheck\. r0\n", orig, re.MULTILINE)
    ):
        s = re.sub(
            r"^( +var \w+: Int = \d+;\n)( +)(var \w+: \w+ = )this\.(alloc\w+\()",
            r"\1\2var rtParticleThis = this;\n\2\3rtParticleThis.\4",
            s,
            count=1,
            flags=re.MULTILINE,
        )
    return s


_ALLOCATOR = re.compile(
    r"^ +var (\w+): \(\([\w.]+, Float, Float, \?Null<Bool>, "
    r"\{ var __alloc: Int; \}, \?Null<Bool>\) -> HParticle\);$",
    re.MULTILINE,
)
_NULLS = r"^Null\. r(\d+)\nNull\. r(\d+)\nNull\. r(\d+)\n"
_TYPED_NULL = "(null : { var __alloc: Int; })"


def _allocations(s, orig, rebuilt, module):
    # Disambiguate the required anonymous object parameter between two
    # optional booleans. This lets Haxe insert nulls for both omitted flags.
    calls = re.findall(
        _NULLS + r"CallN\. r\d+\. [\w.]+\.(alloc\w+)\. \[0, [\d, ]+, \1, \2, \3\]$",
        orig,
        re.MULTILINE,
    )
    targets = Counter(m[-1] for m in calls)
    boxed = set(
        re.findall(
            r"^Bool\. (r\d+)\. False\nRef\. r\d+\. \1\nNull\. r\d+\nNull\. r\d+\n"
            r"CallN\. r\d+\. [\w.]+\.(alloc\w+)\. ",
            rebuilt,
            re.MULTILINE,
        )
    )
    for target, count in targets.items():
        if not any(name == target for _, name in boxed):
            continue
        pat = r"(\bthis\." + target + r"\([^\n]*), false, null\);$"
        signature = (
            r"\bfunction "
            + target
            + r"\(.*: Bool = false, \w+: \{ var __alloc: Int; \}, \w+: Bool = false\): HParticle"
        )
        if len(re.findall(pat, s, re.MULTILINE)) == count and re.search(signature, module):
            s = re.sub(pat, r"\1, " + _TYPED_NULL + ");", s, flags=re.MULTILINE)

    if "InstanceClosure." not in orig or "JNotNull." not in rebuilt:
        return s
    # The same optional parameters on an extracted method otherwise
    # cause an adapter closure to be created on each side of the branch.
    budget = len(
        re.findall(
            _NULLS + r"CallClosure\. r\d+\. r\d+\. \[[\d, ]+, \1, \2, \3\]$",
            orig,
            re.MULTILINE,
        )
    )
    for match in list(_ALLOCATOR.finditer(s)):
        name = match[1]
        methods = re.findall(r"\b" + name + r" = this\.(alloc\w+);", s)
        if len(methods) != 2 or not all(
            re.search(
                r"^InstanceClosure\. (r\d+)\. [\w.]+\." + method + r"\. r0\nJNotNull\. \1\. 2",
                rebuilt,
                re.MULTILINE,
            )
            and re.search(
                r"^InstanceClosure\. r\d+\. [\w.]+\." + method + r"\. r0$",
                orig,
                re.MULTILINE,
            )
            for method in methods
        ):
            continue
        pat = r"(\b" + name + r"\([^;\n]+), null, null\);$"
        count = len(re.findall(pat, s, re.MULTILINE))
        if count and count <= budget and len(re.findall(r"\b" + name + r"\b", s)) == 3 + count:
            s = s.replace(match[0], match[0].replace("?Null<Bool>", "?Bool"), 1)
            s = re.sub(pat, r"\1, " + _TYPED_NULL + ");", s, flags=re.MULTILINE)
            budget -= count
    return s


def _scales(s, orig):
    # Delay a one-shot random product until after loading its base value.
    tokens = Counter(re.findall(r"\w+", s))
    products = re.findall(
        r"^Float\. (r\d+)\. ([\d.]+)\nCall0\. (r\d+)\. \$Math\.random\n"
        r"Float\. (r\d+)\. ([\d.]+)\nMul\. (r\d+)\. \3\. \4\nAdd\. r\d+\. \1\. \6$",
        orig,
        re.MULTILINE,
    )
    budget = Counter((x[1], x[4]) for x in products)

    def inline(m):
        _, tmp, value, factor, stmt, start = m.groups()
        if tokens[tmp] != 2 or not budget[start, factor]:
            return m[0]
        budget[start, factor] -= 1
        return stmt + value + ";"

    return re.sub(
        r"^( +)var (\w+): Float = (Math\.random\(\) \* ([\d.]+));\n"
        r"(\1\w+\.\w+ = \w+\.\w+ = ([\d.]+) \+ )\2;$",
        inline,
        s,
        flags=re.MULTILINE,
    )


_FIELD_BINDING = re.compile(r"( +)(var )?(\w+)(?:: [\w.<>]+)? = (?:cast )?(\w+\.\w+);")


def _unused_reads(s, budget):
    """Drop dead aliases when the same field is read again immediately."""
    if budget <= 0:
        return s
    lines = s.split("\n")
    tokens = Counter(re.findall(r"\w+", s))
    declarations = {}
    for i, line in enumerate(lines):
        decl = re.fullmatch(r" +var (\w+): [\w.<>]+;", line)
        if decl:
            declarations[decl[1]] = i
    for i, line in enumerate(lines):
        m = _FIELD_BINDING.fullmatch(line)
        if not m:
            continue
        pad, local, name, path = m.groups()
        if local:
            if tokens[name] != 1:
                continue
        elif tokens[name] != 2 or declarations.get(name, i) >= i:
            continue
        for following in lines[i + 1 : i + 4]:
            if not following.startswith(pad) or following[len(pad) :].startswith(
                (" ", "}", "if ", "for ", "while ")
            ):
                break
            if re.search(r"\b" + re.escape(path) + r"\b(?!\s*[+*/-]?=)", following):
                lines[i] = None
                if not local:
                    lines[declarations[name]] = None
                budget -= 1
                break
            if not _FIELD_BINDING.fullmatch(following):
                break
        if budget == 0:
            break
    return "\n".join(line for line in lines if line is not None)


def recover(s, a, b, module=""):
    if not a or a == b or not any(x in s for x in ("HParticle", "FxTile", "rtRgbMix", "?Null<Bool>) ->")):
        return s
    orig, rebuilt = "\n".join(a), "\n".join(b)
    if "HParticle" in s:
        s = _allocations(s, orig, rebuilt, module)
        if "Math.random() *" in s:
            s = _scales(s, orig)
    if "StaticClosure." in orig and "InstanceClosure." in rebuilt:
        s = _closures(s, orig, rebuilt)
    if "Std.random(" in s or "while (" in s or "HParticle" in s:
        staged = len(_PICK.findall(s))
        s = _picks_and_loops(s, orig, rebuilt)
        consumed = staged - len(_PICK.findall(s))
        if "HParticle" in s:
            s = _unused_reads(
                s,
                sum(x.startswith("Field.") for x in b) - sum(x.startswith("Field.") for x in a) - consumed,
            )
    # Preserve the shifted operand as well as the unsigned result. Haxe
    # otherwise folds the entire channel expression before emitting UShr.
    if "rtRgbMix" in s and orig.count("UShr.") > rebuilt.count("UShr."):
        colors = set(
            re.findall(
                r"^Int\. (r\d+)\. (\d+)\nInt\. (r\d+)\. 16\nUShr\. r\d+\. \1\. \3$",
                orig,
                re.MULTILINE,
            )
        )
        for color in {v for _, v, _ in colors}:
            s = re.sub(
                r"\(\(" + color + r"( >>> 16| >>> 8 & 255| & 255)\) : UInt\)",
                r"(((" + color + r" : UInt)\1) : UInt)",
                s,
            )
    return s
