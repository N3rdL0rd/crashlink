"""Recover callback declaration order and overloaded calls in generated UI code."""

import re
import textwrap

from .locations import _method_end
from .site_pair import _sprite_body
from .skills import _QUOTED


def widget(src, module, setter):
    """Reconstruct the inline sprite setter only from a supplied passing donor."""
    if not setter or "optionWidget.onValidate = () ->" not in src or "rtSize" in src:
        return src
    handler = re.search(r"optionWidget\.onAfterReflow = \((__anon_\d+)\)\.bind\(optionWidget\);", src)
    icon = re.search(r'var (\w+): String = \((\w+ \? "[^"\n]+" : "[^"\n]+")\);\s+bmp\.set\(null, \1\);', src)
    if not handler or not icon:
        return src
    body = _sprite_body(setter, "bmp")
    if not body:
        return src
    defs = list(
        re.finditer(
            r"(?m)^    public static function " + handler[1] + r"\((\w+): [\w.]+\): Void \{\n", module
        )
    )
    if len(defs) != 1:
        return src
    h = defs[0]
    end = _method_end(module, h.end() - 1, len(module))
    if end is None:
        return src
    helper = module[h.end() : end].rstrip()
    if _QUOTED.search(helper) or "optionWidget" in helper or ".get_outerWidth()" not in helper:
        return src
    helper = re.sub(r"(?<!\.)\b" + h[1] + r"\b", "optionWidget", helper)
    out = src.replace(handler[0], "optionWidget.onAfterReflow = function(): Void {\n" + helper + "\n    };")
    out = out.replace(
        icon[0],
        "@:privateAccess {\n        var l: SpriteLib = null;\n        var g: String = "
        + icon[2]
        + ";\n        var frame: Int = 0;\n"
        + textwrap.indent(body, "        ")
        + "\n    }",
    )
    out = re.sub(
        r"(?m)^( +)if \(!bmp\.pivot\.isUndefined && (!?)bmp\.pivot\.usingFactor\) \{",
        r"\1var rtP = bmp.pivot;\n\1if (!rtP.isUndefined && \2rtP.usingFactor) {",
        out,
    )
    ctor = re.search(
        r"if \(parentFlow == null\) \{\s+(\w+) = this\.mainFlow;\s+} else \{\s+\1 = parentFlow;\s+}\s+"
        r"var optionWidget: (\w+) = new \2\(this, \1\);",
        out,
    )
    if ctor:
        out = out.replace(
            ctor[0],
            f"var optionWidget = new {ctor[2]}(this, parentFlow == null ? this.mainFlow : parentFlow);",
        )
        out = out.replace("    var " + ctor[1] + ": h2d.Object<Dynamic>;\n", "", 1)
    smooth = re.search(
        r"(?m)^    var (\w+): Null<Bool> = null;\n(?= +if \(\1 != null\) \{\s+bmp\.smooth = \1;)", out
    )
    if smooth and "var bmp: HSprite = new" in out:
        out = out.replace(smooth[0], "", 1).replace(
            "    var bmp: HSprite = new", smooth[0] + "    var bmp: HSprite = new", 1
        )
    out = re.sub(
        r"(\w+\.maxWidthWanted) = (Std.int\(\w+ \* [0-9.]+\));",
        r"var rtMax: Float = \2;\n        \1 = rtMax;",
        out,
    )
    return re.sub(
        r"var (\w+): Int = bmp\.rawTile\.width;\s+var (\w+): Float = this\.get_pixelScale\(\);\s+"
        r"subFlow\.set_maxWidth\(Std\.int\((\w+) - \1 \* \2 - optionWidget\.horizontalSpacing\)\);",
        r"var rtSize = Std.int((\3 : Float) - bmp.rawTile.width * this.get_pixelScale() - optionWidget.horizontalSpacing);\n    subFlow.set_maxWidth(rtSize);",
        out,
    )


def layout(src, old, new):
    """Declare the enum payload at extraction so captures stay receiver-first."""
    if len(old) != len(new) or "rtTitle" in src or "super.addSimpleWidget(" not in src:
        return src

    def order(child):
        return [op.split(". ")[-1] for op in child["ops"] if op.startswith("EnumField.")]

    if not any(order(a) == ["0", "1"] and order(b) == ["1", "0"] for a, b in zip(old, new)):
        return src
    payload = re.search(r"var (\w+): (\{ var \w+: String;(?: var \w+: String;)+ \});", src)
    if not payload:
        return src
    name = payload[1]
    case = re.search(r"(case \w+\((\w+)\):\s+)" + name + r" = \2;", src)
    if not case:
        return src
    out = src.replace(case[0], case[1] + payload[0][:-1] + " = " + case[2] + ";").replace(payload[0], "", 1)
    out = re.sub(
        r"this\.title\.set_text\(([^\n]+\.toUpperCase\(\))\);",
        r"var rtTitle = this.title;\n    var rtName = \1;\n    rtTitle.set_text(rtName);",
        out,
    )
    width = re.compile(
        r"(?:var )?(\w+)(?:: h2d.Flow)? = this\.mainFlow;\s+(?:var )?(\w+)(?:: h2d.Flow)? = this\.mainFlow;\s+"
        r"(?:var (\w+): Int = \(([\w.]+) > 0 \? \4 : (hxd\.Window\.getInstance\(\)\.get_width\(\))\);|"
        r"if \(([\w.]+) > 0\) \{\s+(\w+) = \6;\s+} else \{\s+\7 = (hxd\.Window\.getInstance\(\)\.get_width\(\));\s+})\s+"
        r"\1\.set_minWidth\(\2\.set_maxWidth\((\w+)\)\);"
    )

    def build(m):
        w = m[4] or m[6]
        if (m[3] or m[7]) != m[9]:
            return m[0]
        return (
            f"this.mainFlow.set_minWidth(this.mainFlow.set_maxWidth(({w} > 0 ? {w} : {m[5] or m[8]} : Int)));"
        )

    out = width.sub(build, out)
    key = re.search(r'(?m)^( +)(\w+ = \(cast Data\.gui\.byId\.get\()("\w+")', out)
    if key and out.count(key[3]) == 2 and "rtKey" not in src:
        out = (
            out[: key.start()]
            + key[1]
            + "var rtKey = "
            + key[3]
            + ";\n"
            + out[key.start() :].replace(key[3], "rtKey")
        )
    # The optional Int precedes a required Flow. An untyped null binds to
    # the Int position, so explicitly type the remaining argument.
    return re.sub(
        r"(\.addSimpleWidget\([^\n]+, \(\) -> \{\n[^{}]+\n}), 0, null\);", r"\1, (null : h2d.Flow));", out
    )
