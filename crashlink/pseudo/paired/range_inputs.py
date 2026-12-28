"""Recover staged range inputs and locals folded out of RNG branches."""

import re
from collections import Counter
from collections.abc import Sequence

_ID = r"[A-Za-z_]\w*"
_RANDOM = "Math.random()"
_CALL = re.compile(r"Call0\. (r\d+)\. \$Math\.random")
_MIX = re.compile(
    rf"(?P<left>(?:var )?{_ID}(?:: Float)? = )(?P<lo>{_ID}) \+ Math\.random\(\)"
    rf" \* \((?P<hi>{_ID}(?:\[1\])?) - (?P=lo)\);"
)
_LOAD = re.compile(rf"(?P<var>(?:var )?)(?P<name>{_ID})(?:: Float)? = (?P<array>{_ID})\[(?P<index>[01])\];")
_NULL_TEST = re.compile(rf"if \((?P<name>{_ID}) == null\) \{{")
_SIMPLE_IF = re.compile(rf"if \((?P<name>{_ID})\) \{{")
_OPTIONAL = re.compile(rf"if \((?P<bool>{_ID}) \|\| (?P<flag>{_ID}(?:\.{_ID})+)\) \{{")
_DIRECTION = re.compile(
    rf"var (?P<temp>{_ID}): Int = \((?P<receiver>{_ID}) == null \? (?P<fallback>[^?:]+) : "
    r"\((?P<right>[^<>?:]+) < (?P<left>[^<>?:]+) \? (?P<yes>-?\d+) : (?P<no>-?\d+)\)\);"
)
_CALL_OMISSION = re.compile(
    rf"(?P<receiver>{_ID})\.(?P<method>{_ID})\((?P<factor>-?\d+\.\d+)"
    rf" \* (?P<temp>{_ID}) \* (?P<scale>{_ID}), (?P<second>[^,]+), null\);"
)


def _array_read(ops, start, index):
    if start < 0 or start + 9 > len(ops):
        return None
    # HashLink's Float array read: the two paths join in the same Float register.
    match = re.fullmatch(
        rf"Int\. (?P<index>r\d+)\. {index}\n"
        r"Field\. (?P<size>r\d+)\. (?P<array>r\d+)\. 0\n"
        r"JULt\. (?P=index)\. (?P=size)\. 2\n"
        r"Float\. (?P<out>r\d+)\. 0\.0\nJAlways\. 4\n"
        r"Field\. (?P<data>r\d+)\. (?P=array)\. 1\n"
        r"Int\. (?P<shift>r\d+)\. 3\n"
        r"Shl\. (?P=shift)\. (?P=index)\. (?P=shift)\n"
        r"GetMem\. (?P=out)\. (?P=data)\. (?P=shift)",
        "\n".join(ops[start : start + 9]),
    )
    return (match["array"], match["out"]) if match else None


def _order(ops, at, random_reg):
    for staged in (True, False):
        lo = _array_read(ops, at - (18 if staged else 9), 0)
        hi = _array_read(ops, at - 9 if staged else at + 1, 1)
        if not lo or not hi or lo[0] != hi[0] or len({lo[1], hi[1], random_reg}) != 3:
            continue
        tail = at + (1 if staged else 10)
        if re.fullmatch(
            rf"Sub\. (r\d+)\. {hi[1]}\. {lo[1]}\n"
            rf"Mul\. (r\d+)\. {random_reg}\. \1\nAdd\. r\d+\. {lo[1]}\. \2",
            "\n".join(ops[tail : tail + 3]),
        ):
            return staged
    return None


def _sites(ops):
    return [_order(ops, i, call[1]) for i, op in enumerate(ops) if (call := _CALL.fullmatch(op))]


def _source_sites(lines):
    return [i for i, line in enumerate(lines) for _ in range(line.count(_RANDOM))]


def _indent(line):
    return line[: len(line) - len(line.lstrip())]


def _block_end(lines, start):
    # All blocks being matched here use the emitted source's brace/indent convention.
    return next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith(_indent(lines[start]) + "}")), None
    )


def _two_arms(lines, start):
    end = _block_end(lines, start)
    if end is not None and lines[end].strip() == "} else {":
        stop = _block_end(lines, end)
        if stop is not None and lines[stop].strip() == "}":
            return end, stop
    return None


def _enclosing_range(lines, at, array):
    for i in range(at - 1, -1, -1):
        if lines[i].strip() == f"if ({array}.length == 1) {{":
            if (arms := _two_arms(lines, i)) and arms[0] < at < arms[1]:
                return i, *arms
    return None


def _local(lines, before, name, default):
    for i in range(before - 1, -1, -1):
        decl = re.fullmatch(
            rf"var {name}: (?P<type>{_ID}(?:\.{_ID})*)(?: = (?P<value>{default}))?;", lines[i].strip()
        )
        if decl:
            if decl["value"] is not None:
                return i, [lines[i].strip()]
            if lines[i + 1].strip() == f"{name} = {default};":
                return i, [lines[i].strip(), lines[i + 1].strip()]
            break
    return None


def _anchor(src, pseudo, decl, scope, start):
    indent = _indent(pseudo[decl])
    # Match a following statement whose scope still encloses the source range.
    for line in pseudo[decl + 1 : scope + 1]:
        if not line.strip():
            continue
        if _indent(line) != indent:
            break
        matches = [i for i in range(start + 1) if src[i].strip() == line.strip()]
        if len(matches) == 1:
            at = matches[0]
            depth = len(_indent(src[at]))
            if all(not row.strip() or len(_indent(row)) >= depth for row in src[at + 1 : start + 1]):
                return at
        if line.rstrip().endswith("{"):
            break
    return None


def _fields_in_else(lines, start, receiver):
    if arms := _two_arms(lines, start):
        middle, end = arms
        return [
            field.group(1)
            for row in lines[middle + 1 : end]
            for field in re.finditer(rf"\b{receiver}\.({_ID})\b", row)
        ]
    return []


def _guards(src, pseudo, source_range, pseudo_range, source_call, pseudo_call, reserved):
    s_start, s_middle, s_end = source_range
    p_start, p_middle, p_end = pseudo_range
    p_tests = [
        (i, test["name"])
        for i in range(p_start + 1, p_end)
        if (test := _NULL_TEST.fullmatch(pseudo[i].strip()))
    ]
    s_tests = [i for i in range(s_start + 1, s_end) if src[i].strip() == "if (null == null) {"]
    if len(p_tests) != 2 or len(s_tests) != 2:
        return {}, {}
    (p_first, name), (p_last, last_name) = p_tests
    if (
        name != last_name
        or name in reserved
        or not (
            p_first < p_middle < p_last < pseudo_call and s_tests[0] < s_middle < s_tests[1] < source_call
        )
    ):
        return {}, {}
    # Require the two dead arms to be precisely the lost local's field access,
    # not an unrelated null guard nested in the same length branch.
    fields = _fields_in_else(pseudo, p_first, name)
    if (
        len(fields) != 2
        or fields[0] != fields[1]
        or any(
            matches != fields
            for matches in (
                _fields_in_else(pseudo, p_last, name),
                *(_fields_in_else(src, i, "null") for i in s_tests),
            )
        )
    ):
        return {}, {}
    field = fields[0]
    local = _local(pseudo, p_start, name, "null")
    if not local or (anchor := _anchor(src, pseudo, local[0], p_start, s_start)) is None:
        return {}, {}
    before = {anchor: local[1]}
    edits = {}
    for start in s_tests:
        edits[start] = _indent(src[start]) + f"if ({name} == null) {{"
        middle, end = _two_arms(src, start)
        for i in range(middle + 1, end):
            if f"null.{field}" in src[i]:
                edits[i] = re.sub(rf"\bnull\.(?={field}\b)", f"{name}.", src[i])
    reserved.add(name)

    # The optional Boolean is emitted both as a singleton guard and a direct
    # test for the average of the two endpoints. Confirm both uses before
    # restoring it or reversing the singleton branch's polarity.
    test = _OPTIONAL.fullmatch(pseudo[p_start + 1].strip())
    avg = _SIMPLE_IF.fullmatch(pseudo[p_middle + 1].strip())
    if not test or not avg or avg["name"] != test["bool"]:
        return edits, before
    flag, optional = test["flag"], test["bool"]
    if (
        optional in reserved
        or src[s_start + 1].strip() != f"if (!false && !{flag}) {{"
        or src[s_middle + 1].strip() != "if (false) {"
    ):
        return edits, before
    local_bool = _local(pseudo, p_start, optional, "false")
    arms = _two_arms(src, s_start + 1)
    if (
        not local_bool
        or not arms
        or (bool_anchor := _anchor(src, pseudo, local_bool[0], p_start, s_start)) is None
    ):
        return edits, before
    head, (mid, end) = s_start + 1, arms
    before.setdefault(bool_anchor, []).extend(local_bool[1])
    edits[s_middle + 1] = _indent(src[s_middle + 1]) + f"if ({optional}) {{"
    # Group the swapped source rows at the head; the outer pass still works
    # with original line indices and only then materializes the replacements.
    first = [edits.pop(i, src[i]) for i in range(head + 1, mid)]
    other = [edits.pop(i, src[i]) for i in range(mid + 1, end)]
    edits.update(dict.fromkeys(range(head + 1, end + 1), ""))
    edits[head] = "\n".join(
        [_indent(src[head]) + f"if ({optional} || {flag}) {{", *other, src[mid], *first, src[end]]
    )
    reserved.add(optional)
    return edits, before


def _optional_call_order(ops, literal, yes, no):
    """Require the original receiver check before the lifted direction operand."""
    pref = re.compile(
        rf"NullCheck\. (r\d+)\nFloat\. r\d+\. {re.escape(literal)}\n"
        r"JNotNull\. \1\. 2\n[^\n]+\nJAlways\. (\d+)"
    )
    tail = re.compile(
        rf"JNotLt\. r\d+\. r\d+\. 2\nInt\. r\d+\. {yes & 0xFFFFFFFF}\nJAlways\. 1\n"
        rf"Int\. r\d+\. {no & 0xFFFFFFFF}\n"
        r"ToSFloat\. r\d+\. r\d+\nMul\. r\d+\. r\d+\. r\d+\nMul\. r\d+\. r\d+\. r\d+\n"
        r"Float\. r\d+\. [^\n]+\nMul\. r\d+\. r\d+\. r\d+\nNull\. r(\d+)\n"
        r"CallMethod\. r\d+\. \d+\. \[(\d+), \d+, \d+, \1\]"
    )
    matched = 0
    for i, op in enumerate(ops):
        if not op.startswith("NullCheck.") or not (header := pref.fullmatch("\n".join(ops[i : i + 5]))):
            continue
        # The unconditional jump at i + 4 lands after the four-op
        # comparison arm, immediately before conversion of the chosen Int.
        comparison = i + 1 + int(header[2])
        if comparison < i + 5:
            continue
        trailer = tail.fullmatch("\n".join(ops[comparison : comparison + 11]))
        if trailer and "r" + trailer[2] == header[1]:
            matched += 1
    return matched == 1


def _recover_optional_call(lines, pseudo, orig, edits):
    # A lifted one-use direction temporary can move both the receiver check
    # and the constant in the first argument. Reuse the unlifted comparison
    # order and omitted argument only when both are independently witnessed.
    source_names = None
    for i in range(len(lines) - 1):
        direction = _DIRECTION.fullmatch(lines[i].strip())
        if not direction or _indent(lines[i]) != _indent(lines[i + 1]):
            continue
        call = _CALL_OMISSION.fullmatch(lines[i + 1].strip())
        if not call or (direction["receiver"], direction["temp"]) != (call["receiver"], call["temp"]):
            continue
        receiver, name = call["receiver"], call["temp"]
        first_arg = f"{call['factor']} * {name} * {call['scale']}"
        method = f"{receiver}.{call['method']}"
        choice = f"{direction['left']} > {direction['right']} ? {direction['yes']} : {direction['no']}"
        raw_shape = [
            f"if ({receiver} == null) {{",
            f"{name} = {direction['fallback']};",
            "} else {",
            f"{name} = ({choice});",
            "}",
            f"{method}({first_arg}, {call['second']});",
        ]
        if source_names is None:
            # A field like this.side is independent of the local named side.
            source_names = Counter(re.findall(rf"(?<!\.)\b{_ID}", "\n".join(lines)))
        if source_names[name] != 2 or not any(
            pseudo[j : j + len(raw_shape)] == raw_shape for j, row in enumerate(pseudo) if row == raw_shape[0]
        ):
            continue
        if not _optional_call_order(orig, call["factor"], int(direction["yes"]), int(direction["no"])):
            continue
        cond = f"({receiver} == null ? {direction['fallback']} : ({choice}))"
        edits[i] = ""
        first = f"{call['factor']} * {cond} * {call['scale']}"
        edits[i + 1] = f"{_indent(lines[i + 1])}{method}({first}, {call['second']});"


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str) -> str:
    """Restore explicit range inputs only when bytecode and raw pseudo agree."""
    old, new = _sites(orig), _sites(rebuilt)
    if True not in old:
        return src
    source_lines, raw_lines = src.splitlines(), pseudo.splitlines()
    source_calls, raw_calls = _source_sites(source_lines), _source_sites(raw_lines)
    if not len(old) == len(new) == len(source_calls) == len(raw_calls):
        return src
    reserved = set(re.findall(_ID, src))
    edits, insertions = {}, {}
    for i, (line, raw) in enumerate(zip(source_calls, raw_calls)):
        if old[i] is not True or new[i] is not False or min(line, raw) < 2:
            continue
        expression = _MIX.fullmatch(source_lines[line].strip())
        evidence = _MIX.fullmatch(raw_lines[raw].strip())
        source_lower = _LOAD.fullmatch(source_lines[line - 1].strip())
        raw_upper = _LOAD.fullmatch(raw_lines[raw - 1].strip())
        if not expression or not evidence or not source_lower or not raw_upper:
            continue
        array, name = source_lower["array"], raw_upper["name"]
        if not (
            source_lower["name"] == expression["lo"] == evidence["lo"]
            and source_lower["index"] == "0"
            and expression["hi"] == f"{array}[1]"
            and raw_upper["array"] == array
            and raw_upper["index"] == "1"
            and evidence["hi"] == name
            and name not in reserved
        ):
            continue
        # Keep declaration/assignment form from the original pseudo; an
        # initialized Haxe local can add a move that the split form avoids.
        if raw_upper["var"]:
            staging = [raw_lines[raw - 1].strip()]
        elif raw_lines[raw - 2].strip() == f"var {name}: Float;":
            staging = [raw_lines[raw - 2].strip(), raw_lines[raw - 1].strip()]
        else:
            continue
        indent = _indent(source_lines[line])
        if _indent(source_lines[line - 1]) != indent:
            continue
        if (source_range := _enclosing_range(source_lines, line, array)) and (
            pseudo_range := _enclosing_range(raw_lines, raw, array)
        ):
            guards, locals_ = _guards(
                source_lines, raw_lines, source_range, pseudo_range, line, raw, reserved
            )
            edits.update(guards)
            for anchor, declarations in locals_.items():
                insertions.setdefault(anchor, []).extend(declarations)
        insertions.setdefault(line, []).extend(staging)
        edits[line] = (
            f"{indent}{expression['left']}{expression['lo']} + {_RANDOM} * ({name} - {expression['lo']});"
        )
        reserved.add(name)
    if not edits:
        return src
    _recover_optional_call(source_lines, [line.strip() for line in raw_lines], orig, edits)
    out = []
    for i, line in enumerate(source_lines):
        out.extend(_indent(line) + statement for statement in insertions.get(i, ()))
        if i not in edits or edits[i]:
            out.append(edits.get(i, line))
    return "\n".join(out) + ("\n" if src.endswith("\n") else "")
