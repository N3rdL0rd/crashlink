"""Source-assisted proposals from paired, resolved HashLink instructions.

Use only on generated Haxe and recompile before accepting any change. All
candidate inputs are relative to one unchanged snapshot, including offsets.
"""

import re

from . import (
    animation_calls,
    area_calls,
    arguments,
    array_storage,
    array_types,
    branches,
    callback_types,
    capture_cells,
    cell_inputs,
    channel_inputs,
    checked_reads,
    collection_inputs,
    collision_reads,
    condition_tests,
    construction,
    controller,
    cooldown_calls,
    folded,
    geometry_calls,
    ground_inputs,
    group_inputs,
    helper_loops,
    indexed,
    input_calls,
    layout_values,
    level_inputs,
    library_calls,
    range_calls,
    range_inputs,
    reference_inputs,
    sequence_inputs,
    serialization,
    shared,
    sight_calls,
    skills,
    sprite_calls,
    sprite_inputs,
    switches,
    value_reads,
    visuals,
    void_callbacks,
)


def guards(s, a, b):
    """Preserve negated floating comparison and short-circuit literal polarity."""
    if "JNotLt." not in a or "JSGte." not in b:
        return s
    pattern = r"if \((\w+) == null \|\| (\w+) >= \1\.(\w+) \|\| !false\) \{"
    matches = re.findall(pattern, s)
    if matches and len(matches) <= len(
        re.findall(r"JNotLt\. r\d+\. r\d+\. 2\nBool\. (r\d+)\. False\nJTrue\. \1\.", a)
    ):
        return re.sub(pattern, r"if (!(\1 != null && \2 < \1.\3 && false)) {", s)
    return s


def receivers(s, a, b):
    """Stage receiver before loader, delaying receiver null check until both are available."""
    if "rtPaired" in s or not re.search(r"Call0\. r\d+\. [\w.$]+get_loader\nNullCheck\.", a):
        return s

    def stage(m):
        space, obj, method, loader = m.groups()
        if obj in ("super", "this") or obj.split(".")[-1][0].isupper() and "." not in obj:
            return m[0]
        root = "rtPaired" + str(m.start())
        return (
            f"{space}var {root}Obj = {obj};\n{space}var {root}Loader = {loader};\n"
            f"{space}{root}Obj.{method}((cast {root}Loader.loadCache("
        )

    return re.sub(
        r"^( +)([\w.]+)\.(\w+)\(\(cast ([\w.]+\.get_loader\(\))\.loadCache\(",
        stage,
        s,
        flags=re.M,
    )


_GETTER = re.compile(
    r"^( +)var (\w+): \(Void -> Dynamic\) = \(\) -> ([\w.]+);\n"
    r"\1if \(\2 == null\) \{\n\1    (\w+) = null;\n\1} else \{\n"
    r"\1    \4 = \(\) -> cast\(\2\(\), Float\);\n\1}\n"
    r"\1var (\w+): \(\(Dynamic\) -> Void\) = \((\w+)\) -> ([^;\n]+);\n"
    r"\1(\w+) = \5;\n\1((?:var \w+: [\w.]+ = )?)([\w.]+)\((\w+, )?\4, \8, (.*)\);$",
    re.M,
)


def adapters(s, a, b):
    """Inline dynamic getter/setter pairs to leave a single HL adapter per closure."""
    if "Void -> Dynamic" not in s or a.count("InstanceClosure.") >= b.count("InstanceClosure."):
        return s

    def inline(m):
        space, get, field, rd, setter, arg, rhs, dest, prefix, call, owner, args = m.groups()
        if any(re.search(r"\b" + name + r"\b", s[m.end() :]) for name in (get, setter, rd, dest)):
            return m[0]
        if call.endswith(".inlineL357") and owner and "Tweenie.create_" in a:
            items = args.split(", ")
            if len(items) != 3:
                return m[0]
            call = owner[:-2] + ".create_"
            args = ", ".join(items[:2] + ["null", items[2]])
        elif owner or not call.endswith((".create_", ".terminate_")):
            return m[0]
        return f"{space}{prefix}{call}(function():Dynamic {{ return {field}; }}, function({arg}:Dynamic) {{ {rhs}; }}, {args});"

    return _GETTER.sub(inline, s)


def lifetimes(s, a, b):
    from .lifetimes import recover

    return recover(s, a, b)


def channels(s, a, b):
    from .channels import recover

    return recover(s, a, b)


def propose(s, orig, rebuilt, pseudo, index, module=""):
    if not rebuilt or orig == rebuilt:
        return s, []
    a, b = "\n".join(orig), "\n".join(rebuilt)
    rules = []
    for fn in (
        serialization,
        construction,
        array_types,
        array_storage,
        collection_inputs,
        callback_types,
        reference_inputs,
        range_inputs,
        sprite_inputs,
        channel_inputs,
        visuals,
        folded,
        switches,
        void_callbacks,
        shared,
        helper_loops,
        library_calls,
        input_calls,
        animation_calls,
        area_calls,
        collision_reads,
        ground_inputs,
        condition_tests,
        group_inputs,
        checked_reads,
        cooldown_calls,
        sight_calls,
        range_calls,
        sprite_calls,
        geometry_calls,
        cell_inputs,
        sequence_inputs,
        layout_values,
        level_inputs,
        controller,
        value_reads,
        capture_cells,
    ):
        if fn is construction:
            new = construction.recover(s, orig, rebuilt, pseudo, index)
        elif fn is reference_inputs:
            new = reference_inputs.recover(s, orig, rebuilt, pseudo, index)
        else:
            new = fn.recover(s, orig, rebuilt, pseudo)
        if new != s:
            rules.append(fn.__name__.split(".")[-1])
            s = new
    if module:
        new = array_types.recover_nested_literals(s, orig, rebuilt, module)
        if new != s:
            rules.append("nested_literals")
            s = new
    for fn in (indexed, skills, arguments, branches):
        new = fn.recover(s, orig, rebuilt, pseudo, *([module] if fn in (indexed, skills) else []))
        if new != s:
            rules.append(fn.__name__.split(".")[-1])
            s = new
    for fn in (guards, receivers, adapters, channels, lifetimes):
        new = fn(s, a, b)
        if new != s:
            rules.append(fn.__name__)
            s = new
    return s, rules


def qualify(module, qualified):
    """Keep secondary classes public but recover their original private HL names."""
    if not re.fullmatch(r"(?:\w+\.)*_\w+\.\w+", qualified):
        raise ValueError(qualified)
    module_name, name = qualified.split(".")[-2:]
    for alias in (name, name + module_name):
        pat = r"^(?:private )?class " + re.escape(alias) + r"\b"
        matches = list(re.finditer(pat, module, re.M))
        if len(matches) != 1:
            continue
        start = matches[0].start()
        if re.search(r"@:native\([^\n]*\)\s*$", module[:start]):
            return module
        return module[:start] + '@:native("' + qualified + '")\n' + module[start:]
    return module


def generic_loader(module):
    """Retain a constrained type parameter for a class-token based resource loader."""
    pattern = r"public function loadCache\(path: String, c: Class<Dynamic>\): ([\w.]+) \{(.*?\n        return )(\w+);\n    }"

    def typed(m):
        if "Type.createInstance(c," not in m[2]:
            return m[0]
        return (
            f"public function loadCache<T:{m[1]}>(path: String, c: Class<T>): T {{"
            + m[2]
            + "cast "
            + m[3]
            + ";\n    }"
        )

    return re.sub(pattern, typed, module, count=1, flags=re.S)


def nested_arrays(module):
    """Infer the nested array type from the allocation that populates each slot."""
    pat = (
        r"var (\w+): Array<Array<Dynamic>> = \[\];(?P<body>.{1,400}?)this\.(\w+) = \1;"
        r"(.{1,500}?)var (\w+): Array<Dynamic> = this\.\3;\s+var (\w+): (Array<\{ [^\n]+? \}>) = [^\n]+;\s+\5\[\w+\] = \6;"
    )
    for m in list(re.finditer(pat, module, re.S)):
        decl = f"public var {m[3]}: Array<Dynamic>;"
        if module.count(decl) != 1:
            continue
        shape = "Array<" + m[7] + ">"
        module = module.replace(decl, f"public var {m[3]}: {shape};").replace(
            m[0], m[0].replace("Array<Array<Dynamic>>", shape)
        )
        getter = (
            r"^(    public function \w+\(\): )Array<Dynamic>( \{\n        return this\."
            + re.escape(m[3])
            + r";\n    \})$"
        )
        module = re.sub(getter, lambda found: found[1] + shape + found[2], module, flags=re.M)
        for rhs in re.findall(r"this\." + m[3] + r" = (\w+);", module):
            if "var " + rhs + ": Array<Array<Dynamic>>;" in module:
                module = module.replace(f"this.{m[3]} = {rhs};", f"this.{m[3]} = cast {rhs};")
    return module


def static_layout(module, original, rebuilt):
    """Recover interleaved static methods when Haxe has grouped them after the fields."""
    if not original or sorted(original) != sorted(rebuilt) or original == rebuilt:
        return module
    if len(set(original)) != len(original):
        return module
    pattern = r"^    public static (?:var (\w+): [^\n]+;|function (\w+)\([^\n]* \{\n.*?^    })$"
    matches = list(re.finditer(pattern, module, re.M | re.S))
    if not matches or [m[1] or m[2] for m in matches] != rebuilt:
        return module
    if any(module[left.end() : r.start()].strip() for left, r in zip(matches, matches[1:])):
        return module
    fields = [m[1] for m in matches if m[1]]
    if [n for n in original if n in fields] != fields:
        return module
    blocks = {m[1] or m[2]: m[0] for m in matches}
    return module[: matches[0].start()] + "\n".join(blocks[n] for n in original) + module[matches[-1].end() :]


def dynamic_layout(module, owner, original, rebuilt):
    """Recover the storage position of dynamic method fields while preserving var order."""
    if original == rebuilt or sorted(original) != sorted(rebuilt) or len(set(original)) != len(original):
        return module
    header = re.search(r"^class " + re.escape(owner) + r"\b[^\n]*\{\n(.*?)^}", module, re.S | re.M)
    if not header:
        return module
    body = header[1]
    pattern = r"^    public (?:var (\w+): [^\n]+;|dynamic function (\w+)\([^\n]* \{\n.*?^    })$"
    matches = list(re.finditer(pattern, body, re.S | re.M))
    if [m[1] or m[2] for m in matches] != rebuilt:
        return module
    if any(body[: m.start()].rstrip().split("\n")[-1].lstrip().startswith("@") for m in matches):
        return module
    fields = [m[1] for m in matches if m[1]]
    if [n for n in original if n in fields] != fields:
        return module
    methods = {m[2]: m[0] for m in matches if m[2]}
    if not methods or not fields:
        return module
    # Keep every data field in place. Attach its preceding method group.
    pieces = {}
    pending = []
    for n in original:
        if n in methods:
            pending.append(methods[n])
        else:
            pieces[n] = pending
            pending = []
    for m in reversed(matches):
        text = ""
        if m[1]:
            text = "\n".join(pieces[m[1]] + [m[0]] + (pending if m[1] == fields[-1] else []))
        body = body[: m.start()] + text + body[m.end() :]
    return module[: header.start(1)] + body + module[header.end(1) :]
