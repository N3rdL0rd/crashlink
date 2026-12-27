"""Recover typed inline sprite arguments lost when constants were substituted.

Input to these optional rules is method text plus two resolved instruction lists.
A changed result is a candidate only. Retain it only after recompiling and
independently comparing its instructions or strict signature with the original.
"""

from __future__ import annotations

import re
from collections import Counter

# Match one known straight-line guard, with its receiver and use tied together.
_BARE = re.compile(r"^( +)if \(null != null\) \{$")
_SMOOTH = re.compile(r"(\w+)\.smooth = null;")
_PARENT = re.compile(r"null\.addChild\((\w+)\);")
_LIB = re.compile(r"(\w+)\.lib = null;")
_FRAME = re.compile(r"(\w+)\.setFrame\((\d+)\);")


def _materialize_inline_sprite_args(lines, ops):
    """Rebuild optional constructor arguments at the point of allocation."""
    anchors = {}
    for i, line in enumerate(lines):
        m = re.fullmatch(r"( +)(?:var )?(\w+)(?:: [\w.]+)? = new [\w.]+\(.*\);", line)
        if m:
            anchors[(m[1], m[2])] = i
        guard = _BARE.fullmatch(line)
        if not guard or i + 2 >= len(lines):
            continue
        pad = guard[1]
        if lines[i + 2] != pad + "}":
            continue
        stmt = lines[i + 1].strip()
        smooth = _SMOOTH.fullmatch(stmt)
        parent = _PARENT.fullmatch(stmt)
        matched = smooth or parent
        if not matched:
            continue
        obj = matched[1]
        start = anchors.get((pad, obj))
        if start is None or i - start > 18:
            continue
        if any(not x.startswith(pad) for x in lines[start + 1 : i]):
            continue
        if smooth:
            if not ops["SetField"]:
                continue
            slot = "rtVisualSmooth" + str(i)
            ty = "Null<Bool>"
            new = f"{obj}.smooth = {slot};"
        else:
            if not ops["CallMethod"]:
                continue
            slot = "rtVisualParent" + str(i)
            ty = "h2d.Object<Dynamic>"
            new = f"{slot}.addChild({obj});"
        # The parent guard runs first, while the smooth argument is pushed
        # first. Prepending both declarations restores that order.
        lines[start] = f"{pad}var {slot}:{ty} = null;\n" + lines[start]
        lines[i] = f"{pad}if ({slot} != null) {{"
        lines[i + 1] = pad + "    " + new


def _materialize_library(lines):
    """Recover allocation guard, shared frame and optional frame selector."""
    for i, line in enumerate(lines):
        guard = _BARE.fullmatch(line)
        if not guard or i + 1 >= len(lines):
            continue
        pad = guard[1]
        if lines[i + 1] != pad + "    if (null.pages == null || null.pages.length == 0) {":
            continue
        end = next(
            (j for j in range(i + 2, min(i + 40, len(lines))) if lines[j] == pad + "}"),
            None,
        )
        if end is None:
            continue
        writes = [(j, m[1]) for j in range(i + 2, end) if (m := _LIB.fullmatch(lines[j].strip()))]
        if len(writes) != 1:
            continue
        write, sprite = writes[0]
        if pad + "        " + sprite + ".lib.addChild(" + sprite + ");" not in lines[write + 1 : end]:
            continue
        library = "rtVisualLibrary" + str(i)
        prefix = f"{pad}var {library}:SpriteLib = null;\n"
        lines[i + 1] = lines[i + 1].replace("null.pages", library + ".pages")
        lines[write] = lines[write].replace("= null;", "= " + library + ";")
        # Restore the original comparison operand order when comparing
        # a literal to an instance field.
        if end + 1 < len(lines):
            group = re.fullmatch(r'( +)if \((\w+)\.groupName != ("[^"\\]+")\) \{', lines[end + 1])
            if group and group[2] == sprite:
                lines[end + 1] = f"{group[1]}if ({group[3]} != {sprite}.groupName) {{"
        stop = next(
            (
                j
                for j in range(end + 1, min(end + 70, len(lines)))
                if lines[j].strip() == sprite + ".setEmptyTexture();"
            ),
            None,
        )
        if stop is not None:
            frame = "rtVisualFrame" + str(i)
            m = _FRAME.fullmatch(lines[stop - 2].strip())
            if m and m[1] == sprite and any(f".frames[{m[2]}]" in x for x in lines[end:stop]):
                prefix += f"{pad}var {frame}:Int = {m[2]};\n"
                for j in range(end + 1, stop):
                    lines[j] = (
                        lines[j]
                        .replace(f".frames[{m[2]}]", f".frames[{frame}]")
                        .replace(
                            f"{sprite}.setFrame({m[2]});",
                            f"{sprite}.setFrame({frame});",
                        )
                    )
                    if lines[j].strip().startswith("throw '") and ".groupName}" in lines[j]:
                        lines[j] = lines[j].replace("${" + m[2] + "}", "${" + frame + "}")
        # A random-frame expansion evaluates the optional function before
        # its outer validity test and the library inside that test.
        expr = "null == null ? Std.random : null"
        for j in range(i - 1, max(i - 25, 2), -1):
            if lines[j].startswith(pad + "var ") and expr in lines[j]:
                outer = pad[:-4]
                if lines[j - 2].startswith(outer + "if (!" + sprite + ".destroyed") and lines[j - 1].endswith(
                    " = " + sprite + ".groupName;"
                ):
                    chooser = "rtVisualChooser" + str(i)
                    lines[j - 2] = f"{outer}var {chooser}:Int->Int = null;\n" + lines[j - 2]
                    lines[j] = lines[j].replace(expr, f"{chooser} == null ? Std.random : {chooser}")
                    lines[j - 1] = prefix + lines[j - 1]
                    prefix = ""
                    for k in range(j + 1, i):
                        if "0 < 0 || !" in lines[k] and ".frames.length <= 0)" in lines[k]:
                            first = "rtVisualFirst" + str(i)
                            lines[k] = f"{pad}var {first}:Int = 0;\n" + lines[k].replace(
                                "0 < 0 || !", first + " < 0 || !"
                            ).replace(
                                ".frames.length <= 0)",
                                ".frames.length <= " + first + ")",
                            )
                            break
                break
        lines[i] = prefix + f"{pad}if ({library} != null) {{"


def recover(src, orig, rebuilt, pseudo):
    if "if (null != null) {" not in src or "rtVisual" in src or not rebuilt:
        return src
    a = Counter(x.partition(".")[0] for x in orig)
    b = Counter(x.partition(".")[0] for x in rebuilt)
    if a["JNull"] <= b["JNull"] or a["Null"] <= b["Null"]:
        return src
    lines = src.split("\n")
    _materialize_inline_sprite_args(lines, a)
    if a["Throw"] > b["Throw"] and ".pages" in src and ": SpriteLib" in src:
        _materialize_library(lines)
    return "\n".join(lines)
