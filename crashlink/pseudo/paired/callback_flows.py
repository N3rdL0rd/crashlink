"""Restore reflow handlers and adjacent getter/setter pairs in generated Haxe."""

import re
import textwrap

from .callback_bindings import lift
from .skills import _QUOTED


def collapse(src):
    """Fold nested fallback copies only after comparing all four copies."""
    pat = re.compile(
        r"(?m)^( +)if \(!(\w+)\.destroyed\) \{\s+if \(\2\.lib != null\) \{\s+"
        r"if \(\2\.groupName != null\) \{\s+if \(\2\.frameData != null\) \{\n"
    )
    for m in reversed(list(pat.finditer(src))):
        pad, name = m.groups()
        start = m.end()
        blocks = []
        for level in (3, 2, 1, 0):
            sep = pad + "    " * level + "} else {\n"
            split = src.find("\n" + sep, start - 1) + 1
            if split < start:
                break
            if level == 3:
                ok = src[start:split]
            elif split != start:
                break
            pos = split + len(sep)
            end = src.find("\n" + pad + "    " * level + "}\n", pos) + 1
            if end <= pos:
                break
            blocks.append(textwrap.dedent(src[pos:end]))
            start = end + len(pad) + level * 4 + 2
        if (
            len(blocks) != 4
            or len(set(blocks)) != 1
            or not src[start:].lstrip().startswith(name + ".rawTile.dx =")
        ):
            continue
        cond = (
            f"!{name}.destroyed && {name}.lib != null && {name}.groupName != null && {name}.frameData != null"
        )
        src = (
            src[: m.start()]
            + pad
            + "if ("
            + cond
            + ") {\n"
            + textwrap.indent(textwrap.dedent(ok), pad + "    ")
            + pad
            + "} else {\n"
            + textwrap.indent(blocks[0], pad + "    ")
            + pad
            + "}\n"
            + src[start:]
        )
    return src


def _setters(src, module):
    def sub(m):
        fn, arg = m.groups()
        matches = list(
            re.finditer(
                r"^    public static function "
                + fn
                + r"\((\w+): [^\n]+?, (\w+): Dynamic\): Void \{\n([\s\S]+?)^    }",
                module,
                re.MULTILINE,
            )
        )
        if len(matches) != 1:
            return m[0]
        param, other, txt = matches[0].groups()
        if other == arg:
            if "rtValue" in txt:
                return m[0]
            txt = re.sub(r"(?<!\.)\b" + other + r"\b", "rtValue", txt)
            other = "rtValue"
        if (
            _QUOTED.search(txt)
            or re.search(r"\bvar " + arg + r"\b", txt)
            or "cast(" + other + ", Float)" not in txt
        ):
            return m[0]
        return (
            "function("
            + other
            + ": Dynamic): Void { "
            + re.sub(r"(?<!\.)\b" + param + r"\b", arg, " ".join(txt.split()))
            + " }"
        )

    return re.sub(r"\((__anon_\d+)\)\.bind\((\w+), _\)", sub, src)


def _smooth(src):
    """Place nullable smoothing with the other sprite defaults."""
    for _ in range(src.count(".smooth =")):
        m = re.search(r"(?m)^( +)var (\w+): Null<Bool> = null;\n(?= +if \(\2 != null\))", src)
        if not m:
            break
        p = src.rfind(" = new HSprite(", 0, m.start())
        if p < 0:
            continue
        floats = list(re.finditer(r"(?m)^    var (\w+): Null<Float> = 0\.5;\n", src[:p]))
        if not floats:
            continue
        k = floats[-1].end()
        if re.search(r"\b" + m[2] + r"\b", src[k : m.start()]):
            continue
        src = src[:k] + m[0] + src[k : m.start()] + src[m.end() :]
    return src


_PAIR = re.compile(
    r"(?m)^( +)(?:var )?(\w+)(?:: \(Void -> Dynamic\))? = \(\) -> ([\w.]+\.(?:x|y|alpha));\n"
    r"((?:(?![^\n]*?\.create_\()[^\n]*\n){0,16}) +(\w+\.create_\()(\w+), "
    r"(\w+|function\(var1: Dynamic\): Void \{ \w+\.e\.alpha = cast\(var1, Float\); \}), (null,|cast 0,)"
)


def _pair(m):
    pad, getter, target, body, call, typed, setter, start = m.groups()
    obj, prop = target.rsplit(".", 1)
    # Discard only adapter glue between the paired lambdas. Require both
    # references and the corresponding setter, including the dirty flag.
    if (
        getter + " == null" not in body
        or typed + " = " not in body
        and typed + ": (Void -> Float) =" not in body
    ):
        return m[0]
    if re.fullmatch(r"\w+", setter) and setter + " = " not in body:
        return m[0]
    if re.search(
        r"\b(?:return|break|continue|throw|new|while|for|switch)\b|(?<!\.)\b(?!function\b|if\b|cast\b|"
        + getter
        + r"\b)\w+\(",
        body,
    ):
        return m[0]
    if re.search(r"\.(?!bind\()\w+\(", body):
        return m[0]
    if prop in ("x", "y"):
        if not re.search(
            r"var (\w+): h2d\.Flow = "
            + re.escape(obj)
            + r"; \1\.posChanged = true; \1\."
            + prop
            + r" = cast\(\w+, Float\);",
            body,
        ):
            return m[0]
        write = f"var rtTile = {obj}; rtTile.posChanged = true; rtTile.{prop} = cast(rtV, Float);"
    else:
        if target + " = cast(" not in body + setter:
            return m[0]
        write = target + " = cast(rtV, Float);"
    return (
        pad
        + call
        + "function(): Dynamic { return "
        + target
        + "; }, function(rtV: Dynamic): Void { "
        + write
        + " }, "
        + start
    )


def tweens(src, module):
    src = _setters(src, module)
    src = _PAIR.sub(_pair, src)
    return re.sub(
        r"(?m)^( +)var (\w+): \(\(Dynamic\) -> Void\) = \(var1\) -> (\w+)\.alpha = cast\(var1, Float\);\s+"
        r"(\w+) = \2;\s+(\w+\.create_\(function\(\): Dynamic \{ return \3\.alpha; \}, )\4,",
        r"\1\5function(rtV: Dynamic): Void { \3.alpha = cast(rtV, Float); },",
        src,
    )


def flow(src, module):
    """Recover allocation order and a typed array of Flow/time entries."""
    if (
        "fb.onAfterReflow = " not in src
        or ".create_(" not in src
        or "ui.Console.HIDE_UI" not in src
        or re.search(r"\brt(?:Flow|X|Hide|V|Tile)\b", src)
    ):
        return src
    out = _smooth(collapse(lift(src, module)))
    out = re.sub(
        r"(?m)^    ((?:var \w+: Float = [^\n]+;\n    )?)var outerWidth: Int = (fb|\w+)\.get_outerWidth\(\);\s+"
        r"\2\.posChanged = true;\s+\2\.x = -outerWidth;",
        r"    var rtFlow = fb;\n    \1var rtX: Float = -\2.get_outerWidth();\n    \2.posChanged = true;\n    \2.x = rtX;",
        out,
    )
    if "var rtFlow = fb;" not in out:
        return src
    out = out.replace("fb.set_visible(!ui", "rtFlow.set_visible(!ui")
    out = re.sub(
        r"(?m)^( +)(\w+)\.set_visible\(!ui.Console.ME.flags.exists\(ui.Console.HIDE_UI\)\);$",
        r"\1var rtHide = ui.Console.ME.flags.exists(ui.Console.HIDE_UI);\n\1\2.set_visible(!rtHide);",
        out,
    )
    if "var var1: h2d.Flow = fb;" in src:
        out = out.replace(
            "var content2: Array<Dynamic> = this.content;",
            "var content2: Array<{var e: h2d.Flow; var t: Float;}> = cast this.content;",
        )
    # The switch writes the result on each arm. Suppress the dummy constant.
    empty = re.search(r'var (\w+): String = "";', out)
    if empty and "switch (itemKind)" in out and out.count(empty[1] + " = enumParam") > 1:
        out = out.replace(empty[0], "var " + empty[1] + ": String;", 1)
    return first_alpha(tweens(out, module))


def first_alpha(src):
    """Let Haxe adapt the getter/setter used by an existing entry's fade."""
    pat = re.compile(
        r"(\w+) = \(\) -> (this\.\w+\[0\]\.e\.alpha);\s+"
        r"if \(\1 == null\) \{\s+(\w+) = null;\s+} else \{\s+\3 = \(\) -> cast\(\1\(\), Float\);\s+}\s+"
        r"(\w+) = \((\w+)\) -> \2 = cast\(\5, Float\);\s+(\w+) = \4;\s+"
        r"(\w+ = \w+\.create_\()\3, \6,"
    )
    return pat.sub(
        r"\7function(): Dynamic { return \2; }, function(rtV: Dynamic): Void { \2 = cast(rtV, Float); },", src
    )


def tween_end(src, old, new):
    """Restore a Void completion and evaluate the end value after both closures."""
    if (
        len(new) != len(old) + 1
        or not old
        or not old[-1]["type"].endswith(")->Void")
        or "rtItems" in src
        or ".onEnd = () -> this.destroyed = true;" not in src
    ):
        return src
    height = re.compile(
        r"var (\w+): Float = (this\.\w+\.y);\s+if \(([\w.]+) > 0\) \{\s+(\w+) = \3;\s+"
        r"} else \{\s+\4 = (hxd\.Window\.getInstance\(\).get_height\(\));\s+}\s+"
        r"(\w+\.create_\(function\(\): Dynamic \{ return \2; \}, function\(\w+: Dynamic\) \{[^{}]+}, null, )\1 - \4,"
    )
    out = height.sub(r"\6\2 - (\3 > 0 ? \3 : \5),", src)
    if out == src:
        return src
    out = out.replace(
        ".onEnd = () -> this.destroyed = true;", ".onEnd = function(): Void { this.destroyed = true; };"
    )
    empty = re.search(r'var (\w+): String = "";', out)
    if empty and out.count(empty[1] + " = enumParam") > 1:
        out = out.replace(empty[0], "var " + empty[1] + ": String;", 1)
    scan = re.search(
        r"(var \w+: [\w.]+ = \w+\.ii;\s+var \w+: Int = -1;\s+var \w+: Int = -1;\s+for \(\w+ in )([\w.]+\.inventory\.items)\)",
        out,
    )
    if not scan:
        return src
    out = out.replace(scan[0], f"var rtItems = {scan[2]};\n        {scan[1]}rtItems)")
    guard = re.search(r"(?m)^    if \((\w+)\) \{\n(?= +var \w+: [\w.]+ = [\w.]+\.dropAndUpdateItem\()", out)
    if not guard:
        return src
    # Uninitialized branch flags should be released before the later Bool
    # is boxed as a reference. Keep flags that escape the branch in place.
    end = out.find("\n    }\n", guard.end())
    if end < 0:
        return src
    move = []
    for decl in re.finditer(r"(?m)^    var (\w+): Bool;\n", out[: guard.start()]):
        pattern = r"\b" + decl[1] + r"\b"
        if re.search(pattern, out[guard.end() : end]) and not re.search(
            pattern, out[decl.end() : guard.end()] + out[end:]
        ):
            move.append(decl[0])
    prefix = out[: guard.end()]
    for item in move:
        prefix = prefix.replace(item, "", 1)
    return prefix + "".join("    " + item for item in move) + out[guard.end() :]
