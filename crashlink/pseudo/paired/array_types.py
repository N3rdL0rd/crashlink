"""Restore concrete array types at erased, method-local Haxe expressions."""

import re


_ERASED_COPY = re.compile(
    r"^([ ]+)var (\w+): (Array<(?!Dynamic>)[^\n]+>) = cast \(cast \(([\w.]+)\)\)\.copy\(\);$", re.M
)
_OBJECT_COPY = re.compile(r"Call1\. r\d+\. hl\.types\.ArrayObj\.copy\. r\d+$")
_VIRTUAL_CALL = re.compile(
    r"ToVirtual\. (r\d+)\. r\d+\n"
    r"NullCheck\. \1\n"
    r"Field\. (r\d+)\. \1\. \d+\n"
    r"NullCheck\. \2\n"
    r"CallClosure\. r\d+\. \2\. \[\]"
)
_COMPARATOR = re.compile(
    r"^(?P<indent> +)var (?P<cmp>\w+): \(\((?P<left>\{[^\n]*?\}), (?P<right>\{[^\n]*?\})\) -> Int\)"
    r" = (?:function)?\((?P<a>\w+), (?P<b>\w+)\)"
    r"(?:: Int \{\n(?P<body>.*?)^};| -> (?P<expr>[^;\n]+);)\n"
    r"(?P=indent)var (?P<adapt>\w+): \(\(Dynamic, Dynamic\) -> Int\);\n"
    r"(?P=indent)(?P=adapt) = (?P=cmp);\n"
    r"(?P=indent)(?P<array>\w+)\.sort\((?P=adapt)\);$",
    re.M | re.S,
)
_CLOSURE = r"(?:InstanceClosure|StaticClosure)\. (?P<fn>r\d+)\. [^\n]+\n"
_ADAPTER = (
    _CLOSURE + r"JNotNull\. (?P=fn)\. 2\n"
    r"Null\. (?P<adapter>r\d+)\n"
    r"JAlways\. 1\n"
    r"InstanceClosure\. (?P=adapter)\. <none>\. (?P=fn)\n"
)
_CHECK = r"NullCheck\. (?P<receiver>r\d+)\n"
_SORT = r"Call2\. r\d+\. hl\.types\.ArrayObj\.sort\. (?P=receiver)\. (?P=adapter)$"
_EARLY_SORT = re.compile(_CHECK + _ADAPTER + _SORT, re.M)
_LATE_SORT = re.compile(_ADAPTER + _CHECK + _SORT, re.M)
_DIRECT_FIELD = re.compile(_CLOSURE + r"SetField\. r\d+\. (\d+)\. (?P=fn)$", re.M)
_ADAPTED_FIELD = re.compile(_ADAPTER + r"SetField\. r\d+\. (\d+)\. (?P=adapter)$", re.M)
_CONSTRUCTOR_CALLBACK = re.compile(r"^([ ]*\w+\.\w+ = )\(\) -> (new [^\n;]+);$", re.M)


def _inline_sort(src, array, array_type, orig, rebuilt):
    if len(_EARLY_SORT.findall(orig)) != 1 or len(_LATE_SORT.findall(rebuilt)) != 1:
        return src
    if orig.count("hl.types.ArrayObj.sort.") != 1 or rebuilt.count("hl.types.ArrayObj.sort.") != 1:
        return src
    comparator = [m for m in _COMPARATOR.finditer(src) if m["array"] == array]
    if len(comparator) != 1:
        return src
    match = comparator[0]
    if match["left"] != match["right"] or array_type != f"Array<{match['left']}>":
        return src
    if any(re.search(rf"\b{name}\b", src[match.end() :]) for name in (match["cmp"], match["adapt"])):
        return src
    indent = match["indent"]
    body = match["body"] if match["body"] is not None else f"{indent}    return {match['expr']};\n"
    replacement = (
        f"{indent}{array}.sort(function({match['a']}: {match['left']}, {match['b']}: {match['right']}): Int {{\n"
        f"{body}{indent}}});"
    )
    src = src[: match.start()] + replacement + src[match.end() :]

    # A paired direct field assignment shows that its constructor callback was
    # a statement, not a value-returning closure followed by a Void adapter.
    direct = {m[2] for m in _DIRECT_FIELD.finditer(orig)}
    original_adapters = {m[3] for m in _ADAPTED_FIELD.finditer(orig)}
    rebuilt_adapters = {m[3] for m in _ADAPTED_FIELD.finditer(rebuilt)}
    candidates = list(_CONSTRUCTOR_CALLBACK.finditer(src))
    if len(direct & (rebuilt_adapters - original_adapters)) == len(candidates) == 1:
        callback = candidates[0]
        src = (
            src[: callback.start()]
            + f"{callback[1]}function(): Void {{ {callback[2]}; }};"
            + src[callback.end() :]
        )
    return src


def recover(src, orig, rebuilt, pseudo):
    """Propose receiver typing for array calls lost through Dynamic erasure."""
    if not orig or not rebuilt or ")).copy();" not in src:
        return src
    copies = list(_ERASED_COPY.finditer(src))
    if not copies:
        return src
    # Haxe turns a copy on an untyped receiver into a virtual field lookup
    # and closure call. Only change sites with a paired concrete-copy deficit.
    original_copies = sum(_OBJECT_COPY.fullmatch(op) is not None for op in orig)
    rebuilt_copies = sum(_OBJECT_COPY.fullmatch(op) is not None for op in rebuilt)
    if original_copies - rebuilt_copies != len(copies):
        return src
    rebuilt_text = "\n".join(rebuilt)
    if sum(1 for _ in _VIRTUAL_CALL.finditer(rebuilt_text)) < len(copies):
        return src
    for match in reversed(copies):
        indent, array, array_type, receiver = match.groups()
        replacement = f"{indent}var {array}: {array_type} = (cast {receiver} : {array_type}).copy();"
        src = src[: match.start()] + replacement + src[match.end() :]
    if len(copies) == 1:
        src = _inline_sort(src, copies[0][2], copies[0][3], "\n".join(orig), rebuilt_text)
    return src


_NESTED_LITERAL = re.compile(
    r"^ +var (\w+): (Array<Array<Dynamic>>) = \[(this\.\w+(?:, this\.\w+)*)\];$", re.M
)
_ARRAY_ALLOC = re.compile(
    r"Type\. (r\d+)\. hl\.types\.(Array(?:Obj|Dyn))\n"
    r"Int\. (r\d+)\. (\d+)\n"
    r"Call2\. r\d+\. std\.alloc_array\. \1\. \3$",
    re.M,
)
_STORE = (
    r"Field\. (?P<length>r\d+)\. (?P<array>r\d+)\. 0\n"
    r"JULt\. (?P<index>r\d+)\. (?P=length)\. 1\n"
    r"Call2\. r\d+\. hl\.types\.ArrayObj\.__expand\. (?P=array)\. (?P=index)\n"
    r"Field\. (?P<storage>r\d+)\. (?P=array)\. 1\n"
    r"SetArray\. (?P=storage)\. (?P=index)\. (?P=value)$"
)
_VIRTUAL_NULL_STORE = re.compile(r"Null\. (r\d+)\nToVirtual\. (?P<value>r\d+)\. \1\n" + _STORE, re.M)
_TYPED_NULL_STORE = re.compile(r"Null\. (?P<value>r\d+)\n" + _STORE, re.M)
_RANGE_BOUND = r"Label\nJSGte\. (?P=index)\. (?P=bound)\. -?\d+$"
_RANGE_INDEX = r"Int\. (?P<index>r\d+)\. 0\n"
_DIRECT_BOUND = re.compile(_RANGE_INDEX + r"Field\. (?P<bound>r\d+)\. r\d+\. 0\n" + _RANGE_BOUND, re.M)
_CACHED_BOUND = re.compile(
    r"Field\. (r\d+)\. r\d+\. 0\n" + _RANGE_INDEX + r"Mov\. (?P<bound>r\d+)\. \1\n" + _RANGE_BOUND, re.M
)


def recover_nested_literals(src, orig, rebuilt, module):
    """Use same-type module fields to recover an erased nested array literal."""
    literals = list(_NESTED_LITERAL.finditer(src))
    if len(literals) != 1:
        return src
    literal = literals[0]
    fields = literal[3].split(", ")
    types = set()
    for field in fields:
        names = re.findall(rf"^    public var {field[5:]}: (Array<[^\n]+>);$", module, re.M)
        if len(names) != 1:
            return src
        types.add(names[0])
    if len(types) != 1:
        return src
    member_type = types.pop()
    if member_type == "Array<Dynamic>":
        return src
    original, recompiled = "\n".join(orig), "\n".join(rebuilt)
    size = str(len(fields))

    def count(text, typ):
        return sum(m[2] == typ and m[4] == size for m in _ARRAY_ALLOC.finditer(text))

    if count(original, "ArrayObj") != count(recompiled, "ArrayObj") + 1:
        return src
    if count(original, "ArrayDyn") + 1 != count(recompiled, "ArrayDyn"):
        return src

    edited = src[: literal.start(2)] + f"Array<{member_type}>" + src[literal.end(2) :]
    # A virtual slot originally received a Dynamic null before array expansion.
    if (
        member_type.startswith("Array<{")
        and _VIRTUAL_NULL_STORE.search(original)
        and _TYPED_NULL_STORE.search(recompiled)
    ):
        slots = re.findall(rf"^ +var (\w+): {re.escape(member_type)}(?: = [^\n]+)?;$", edited, re.M)
        if len(slots) == 1:
            writes = re.compile(rf"(^ +{slots[0]}\[[^\n\]]+\] = )null;$", re.M)
            if len(writes.findall(edited)) == 1:
                edited = writes.sub(r"\1(null : Dynamic);", edited)

    # The range caches its bound already, so a local can change evaluation order
    # without changing the number of evaluations.
    if _DIRECT_BOUND.search(original) and _CACHED_BOUND.search(recompiled):
        value = rf"{literal[1]}\.length"
        bounds = re.compile(rf"^( +)var (\w+): Int = ({value});\n\1(for \(\w+ in 0\.\.\.)\2(\) \{{)$", re.M)
        matches = list(bounds.finditer(edited))
        if len(matches) == 1 and len(re.findall(rf"\b{matches[0][2]}\b", edited)) == 2:
            edited = bounds.sub(r"\1\4\3\5", edited)
    return edited
