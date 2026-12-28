"""Recover inputs of inlined HSprite factories from paired instructions."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Sequence


_IDENT = r"[A-Za-z_]\w*"
_SPRITE = re.compile(rf"( +)(?:var )?((?:this\.)?{_IDENT})(?:: [\w.]+)? = new (?:[\w.]+\.)?HSprite\((.*)\);")
_CTOR = re.compile(
    r"CallN\. r\d+\. libs\.heaps\.slib\.\$HSprite\.__constructor__\. "
    r"\[(\d+), \d+, \d+, (\d+), \d+\]"
)
_PARENT = re.compile(rf"if \(({_IDENT}) != null\) \{{")
_PIVOT = re.compile(rf"(?:var )?({_IDENT})(?:: (?:[\w.]+\.)?SpritePivot)? = ((?:this\.)?{_IDENT})\.pivot;")
_RANDOM = re.compile(r"\((null|Std\.random) == null \? Std\.random : \1\)")
_RANDOM_BRANCH = re.compile(r"JNotNull\. (r\d+)\. 2")
_NON_WRITE = ("J", "Set", "NullCheck.", "Ret.", "Throw.", "Incr.", "Decr.", "Trap.")
_LABEL = re.compile(rf"( +)(this\.{_IDENT})\.set_text\((Std\.string\(Std\.string\({_IDENT}\)\))\);")
_LABEL_OPS = re.compile(
    r"^GetThis\. (?P<receiver>r\d+)\. (?P<field>\d+)\n"
    r"(?P<early>NullCheck\. (?P=receiver)\n)?"
    r"ToDyn\. (?P<boxed>r\d+)\. r\d+\n"
    r"Call1\. (?P<inner>r\d+)\. \$Std\.string\. (?P=boxed)\n"
    r"Call1\. (?P<text>r\d+)\. \$Std\.string\. (?P=inner)\n"
    r"(?P<late>NullCheck\. (?P=receiver)\n)?"
    r"Call2\. r\d+\. ui\.Text\.set_text\. (?P=receiver)\. (?P=text)$",
    re.M,
)


@dataclass(frozen=True)
class _Tail:
    pivot: tuple[str, ...]
    parent: str | None
    smooth: str | None


def _tail(ops: Sequence[str], call: int, receiver: str) -> _Tail | None:
    """Match addChild, four ordered pivot stores, and the optional smooth store."""
    i = call + 1
    if i >= len(ops):
        return None
    # A constructor result may be copied to the Haxe local before initializing its pivot.
    alias = re.fullmatch(rf"Mov\. (r\d+)\. {receiver}", ops[i])
    if alias:
        i += 1
    if i >= len(ops):
        return None
    receivers = rf"(?:{receiver}|{alias[1]})" if alias else receiver
    arg = rf"(?:{receiver[1:]}|{alias[1][1:]})" if alias else receiver[1:]
    parent = None
    if branch := re.fullmatch(r"JNull\. (r\d+)\. ([12])", ops[i]):
        parent, size = branch[1], int(branch[2])
        if i + size >= len(ops):
            return None
        invoke = ops[i + size]
        direct = re.fullmatch(rf"Call2\. r\d+\. h2d\.Object\.addChild\. {parent}\. {receivers}", invoke)
        if size == 2:
            virtual = re.fullmatch(rf"CallMethod\. r\d+\. \d+\. \[{parent[1:]}, {arg}\]", invoke)
            valid = ops[i + 1] == f"NullCheck. {parent}" and (direct or virtual)
        else:
            valid = direct
        if not valid:
            return None
        i += size + 1
    if i + 9 >= len(ops) or not (m := re.fullmatch(rf"Field\. (r\d+)\. {receivers}\. (\d+)", ops[i])):
        return None
    pivot = m[1]
    if ops[i + 1] != f"NullCheck. {pivot}":
        return None
    slots = [m[2]]
    for offset, value in enumerate(("(?:Float|SafeCast)", "(?:Float|SafeCast)", "Bool", "Bool")):
        load, store = ops[i + 2 + offset * 2 : i + 4 + offset * 2]
        item = re.match(rf"{value}\. (r\d+)\. ", load)
        if not item or (offset >= 2 and load != f"Bool. {item[1]}. {offset == 2}"):
            return None
        field = re.fullmatch(rf"SetField\. {pivot}\. (\d+)\. {item[1]}", store)
        if field is None or field[1] in slots[1:]:
            return None
        slots.append(field[1])
    i += 10
    smooth = None
    if i + 1 < len(ops) and (branch := re.fullmatch(r"JNull\. (r\d+)\. 1", ops[i])):
        if re.fullmatch(rf"SetField\. {receivers}\. \d+\. {branch[1]}", ops[i + 1]):
            smooth = branch[1]
    return _Tail(tuple(slots), parent, smooth)


def _definition(ops: Sequence[str], start: int, reg: str) -> int | None:
    for i in range(start - 1, max(-1, start - 96), -1):
        op = ops[i]
        if not op.startswith(_NON_WRITE) and op.split(". ", 2)[1:2] == [reg]:
            return i
    return None


def _source_tail(lines: Sequence[str], i: int, pad: str, sprite: str) -> tuple[int, str, int] | None:
    j = i + 1
    if j + 2 >= len(lines) or not (parent := _PARENT.fullmatch(lines[j].removeprefix(pad))):
        return None
    if list(lines[j + 1 : j + 3]) != [f"{pad}    {parent[1]}.addChild({sprite});", pad + "}"]:
        return None
    j += 3
    if j >= len(lines):
        return None
    if re.fullmatch(rf"{pad}var {_IDENT}: (?:[\w.]+\.)?SpritePivot;", lines[j]):
        j += 1
    if j + 7 >= len(lines) or not (p := _PIVOT.fullmatch(lines[j].removeprefix(pad))) or p[2] != sprite:
        return None
    pivot = re.escape(p[1])
    if not (
        re.fullmatch(rf"{pad}{pivot}\.centerFactorX = [^;]+;", lines[j + 1])
        and re.fullmatch(rf"{pad}{pivot}\.centerFactorY = [^;]+;", lines[j + 2])
        and lines[j + 3 : j + 8]
        == [
            f"{pad}{p[1]}.usingFactor = true;",
            f"{pad}{p[1]}.isUndefined = false;",
            pad + "if (null != null) {",
            f"{pad}    {sprite}.smooth = null;",
            pad + "}",
        ]
    ):
        return None
    return i + 1, parent[1], j + 5


def _fences(
    lines: Sequence[str],
    i: int,
    pad: str,
    sprite: str,
    parent: str,
    ops: Sequence[str],
    start: int,
    ds: int,
    dp: int,
) -> list[tuple[int, int]]:
    """Pair the straight-line prelude's insertion points with opcode positions."""
    fences = [(start, i)]
    j, k = i, start
    if re.fullmatch(rf"{pad}var {re.escape(sprite)}: (?:[\w.]+\.)?HSprite;", lines[j - 1]):
        j -= 1
    while j >= 4:
        guard = re.fullmatch(rf"{pad}if \(({_IDENT}) == null\) \{{", lines[j - 3])
        if guard and lines[j - 1] == pad + "}":
            default = re.fullmatch(rf"{pad}    {guard[1]} = (false|0(?:\.0)?|99999);", lines[j - 2])
            while k > 4 and k - 1 in (ds, dp):
                k -= 1
            if default and k >= 4 and (branch := re.fullmatch(r"JNotNull\. (r\d+)\. 3", ops[k - 4])):
                kind = {"false": "Bool", "0.0": "Float"}.get(default[1], "Int")
                if literal := re.fullmatch(
                    rf"{kind}\. (r\d+)\. {re.escape(default[1].capitalize())}", ops[k - 3]
                ):
                    boxed = re.fullmatch(rf"ToDyn\. (r\d+)\. {literal[1]}", ops[k - 2])
                    if boxed and ops[k - 1] == f"Mov. {branch[1]}. {boxed[1]}":
                        j -= 3
                        k -= 4
                        fences.append((k, j))
                        continue
        if (
            parent != "null"
            and start - dp <= 24
            and re.fullmatch(rf"{pad}(?:var )?{parent}(?:: [\w.<>, ]+)? = [^;]+;", lines[j - 1])
        ):
            fences.append((dp, j - 1))
        break
    return fences


def _has_two_args(text: str) -> bool:
    depth = commas = 0
    for token in re.findall(r""""(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|[(),\[\]{}]""", text):
        if token in ("(", "[", "{"):
            depth += 1
        elif token in (")", "]", "}"):
            depth -= 1
        elif token == "," and depth == 0:
            commas += 1
    return depth == 0 and commas == 1


def _frame_is_explicit_zero(
    orig: Sequence[str], rebuilt: Sequence[str], a: int, b: int, ra: str, rb: str
) -> bool:
    x, y = _definition(orig, a, ra), _definition(rebuilt, b, rb)
    if not x or y is None or rebuilt[y] != f"Null. {rb}":
        return False
    ref = re.fullmatch(rf"Ref\. {ra}\. (r\d+)", orig[x])
    return ref is not None and orig[x - 1] == f"Int. {ref[1]}. 0"


def _random_input(
    lines: list[str],
    pad: str,
    end: int,
    ops: Sequence[str],
    stop: int,
    names: set[str],
) -> tuple[int, list[tuple[int, str]]] | None:
    """Recover the selector and zero argument ahead of a factory's bounds check."""
    for line in range(end - 1, max(0, end - 24), -1):
        if _SPRITE.fullmatch(lines[line]):
            return None
        if not lines[line].startswith(pad + "if (") or not lines[line].endswith(".frames.length <= 0) {"):
            continue
        if line + 3 >= end or not lines[line + 1].startswith(pad + '    throw "Unknown group " + '):
            continue
        if lines[line + 2] != pad + "}" or "0 < 0 || " not in lines[line]:
            continue
        selector = next(((i, m) for i in range(line + 3, end) if (m := _RANDOM.search(lines[i]))), None)
        if selector is None:
            return None
        branch = thrown = None
        for i in range(stop - 1, max(-1, stop - 60), -1):
            if ops[i].startswith("Throw. "):
                thrown = i
                break
            m = _RANDOM_BRANCH.fullmatch(ops[i])
            if (
                m
                and i + 4 < stop
                and (pick := re.fullmatch(r"StaticClosure\. (r\d+)\. \$Std\.random", ops[i + 1]))
            ):
                if list(ops[i + 2 : i + 5]) == [
                    "JAlways. 1",
                    f"Mov. {pick[1]}. {m[1]}",
                    f"NullCheck. {pick[1]}",
                ]:
                    branch = i, m[1]
        if branch is None or thrown is None:
            return None
        index, source = branch
        source_def = _definition(ops, index, source)
        selected, match = selector
        load = f"Null. {source}" if match[1] == "null" else f"StaticClosure. {source}. $Std.random"
        if source_def is None or not source_def < thrown or ops[source_def] != load:
            return None
        bounds = next(
            (
                (i, m[1])
                for i in range(thrown - 1, max(-1, thrown - 6), -1)
                if (m := re.fullmatch(r"JSLt\. (r\d+)\. r\d+\. [34]", ops[i]))
            ),
            None,
        )
        if bounds is None or (zero_def := _definition(ops, *bounds)) is None:
            return None
        if source_def >= zero_def or ops[zero_def] != f"Int. {bounds[1]}. 0":
            return None
        zero, rng = f"rtSpriteZero{line}", f"rtSpriteRandom{line}"
        if zero in names or rng in names:
            return None
        lines[selected] = _RANDOM.sub(f"({rng} == null ? Std.random : {rng})", lines[selected], count=1)
        condition = lines[line][len(pad) + 4 : -3].replace("0 < 0 || ", f"{zero} < 0 || ", 1)
        prefix, limit = condition.rsplit(" || ", 1)
        lines[line] = f"{pad}if ({prefix} || {zero} >= {limit.removesuffix(' <= 0')}) {{"
        return line, [
            (source_def, f"{pad}var {rng}: ((Int) -> Int) = {match[1]};"),
            (zero_def, f"{pad}var {zero}: Int = 0;"),
        ]
    return None


def _stage_label_value(
    lines: list[str],
    orig: Sequence[str],
    rebuilt: Sequence[str],
    names: set[str],
) -> None:
    """Preserve the original null-check order for an adjacent sprite label update."""
    sites = [(i, m) for i, line in enumerate(lines) if (m := _LABEL.fullmatch(line))]
    if len(sites) != 1:
        return
    a, b = [list(_LABEL_OPS.finditer("\n".join(ops))) for ops in (orig, rebuilt)]
    if len(a) != 1 or len(b) != 1 or a[0]["field"] != b[0]["field"]:
        return
    if not (a[0]["late"] and not a[0]["early"] and b[0]["early"] and not b[0]["late"]):
        return
    i, m = sites[0]
    pad, receiver, value = m.groups()
    target, argument = f"rtSpriteTextTarget{i}", f"rtSpriteTextValue{i}"
    if target in names or argument in names:
        return
    # Retain the receiver read before both conversions, but delay its check until the setter.
    lines[i] = (
        f"{pad}var {target} = {receiver};\n"
        f"{pad}var {argument} = {value};\n"
        f"{pad}{target}.set_text({argument});"
    )


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str) -> str:
    if ".smooth = null;" not in src:
        return src
    lines = src.split("\n")
    sites = [(i, m) for i, line in enumerate(lines) if (m := _SPRITE.fullmatch(line))]
    a = [(i, m) for i, op in enumerate(orig) if (m := _CTOR.fullmatch(op))]
    b = [(i, m) for i, op in enumerate(rebuilt) if (m := _CTOR.fullmatch(op))]
    # Do not align across a constructor held in a nested closure or omitted by the renderer.
    if not len(sites) == len(a) == len(b):
        return src
    names = set(re.findall(_IDENT, src))
    insertions: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for (i, site), (j, x), (k, y) in zip(sites, a, b):
        pad, sprite, args = site.groups()
        shape = _source_tail(lines, i, pad, sprite)
        if shape is None:
            continue
        parent_line, parent, smooth_line = shape
        oa, rb = _tail(orig, j, f"r{x[1]}"), _tail(rebuilt, k, f"r{y[1]}")
        if (
            oa is None
            or rb is None
            or oa.pivot != rb.pivot
            or not oa.smooth
            or not oa.parent
            or rb.smooth
            or (parent == "null") != (rb.parent is None)
        ):
            continue
        new = _definition(orig, j, f"r{x[1]}")
        ds, dp = _definition(orig, j, oa.smooth), _definition(orig, j, oa.parent)
        if new is None or ds is None or dp is None or orig[new] != f"New. r{x[1]}":
            continue
        if (
            ds >= new
            or orig[ds] != f"Null. {oa.smooth}"
            or (orig[dp] == f"Null. {oa.parent}") != (parent == "null")
        ):
            continue
        if parent == "null" and (dp >= new or dp == ds):
            continue
        options = [(ds, smooth_line, "Smooth", "Null<Bool>")]
        if parent == "null":
            options.append((dp, parent_line, "Parent", "h2d.Object<Dynamic>"))
        if any(f"rtSprite{role}{i}" in names for _, _, role, _ in options):
            continue
        fences = _fences(lines, i, pad, sprite, parent, orig, new, ds, dp)
        prelude, insertions_for_prelude = None, []
        if recovered := _random_input(lines, pad, fences[-1][1], orig, fences[-1][0], names):
            prelude, insertions_for_prelude = recovered
            insertions[prelude].extend(insertions_for_prelude)
        for pos, line, role, typ in options:
            name = f"rtSprite{role}{i}"
            if prelude is not None and pos < insertions_for_prelude[-1][0]:
                destination = prelude
            else:
                destination = next((ln for fence, ln in reversed(fences) if pos < fence), i)
            insertions[destination].append((pos, f"{pad}var {name}: {typ} = null;"))
            lines[line] = f"{pad}if ({name} != null) {{"
            action = f"{name}.addChild({sprite})" if role == "Parent" else f"{sprite}.smooth = {name}"
            lines[line + 1] = f"{pad}    {action};"
        if _has_two_args(args) and _frame_is_explicit_zero(orig, rebuilt, j, k, f"r{x[2]}", f"r{y[2]}"):
            lines[i] = lines[i][:-2] + ", 0);"
    if insertions:
        _stage_label_value(lines, orig, rebuilt, names)
    for line, values in sorted(insertions.items(), reverse=True):
        lines[line:line] = [stmt for _, stmt in sorted(values)]
    return "\n".join(lines) if insertions else src
