"""Keep the unsigned RGB interpolation path when Haxe folded white and a unit weight."""

import re


def recover(src, a, b):
    if "16777215 >>> 16;" not in src or "rtRgbMix" in src:
        return src
    budget = (a.count("ToUFloat.") - b.count("ToUFloat.")) // 6
    if budget <= 0:
        return src
    limit = len(
        re.findall(
            r"^Float\. r\d+\. 1\.0\nInt\. (r\d+)\. 16777215\nInt\. (r\d+)\. 16\nUShr\. r\d+\. \1\. \2\nToUFloat\.",
            a,
            re.M,
        )
    )
    lines = src.split("\n")
    for i, line in enumerate(lines):
        if not line.endswith(" = 16777215 >>> 16;") or limit <= 0 or budget <= 0:
            continue
        pad = line[: -len(line.lstrip())]
        name = "rtRgbMix" + str(i)
        edits = {}
        first = None
        j = i
        for channel, op in zip("rgb", (" >>> 16", " >>> 8 & 255", " & 255")):
            if j + 2 >= len(lines):
                break
            pattern = r"((?:var )?(\w+)(?:: Float)? = )16777215" + op + ";"
            m = re.fullmatch(pattern, lines[j].strip())
            if not m or not lines[j].startswith(pad):
                break
            w = re.fullmatch(
                r"((?:var )?(\w+)(?:: Float)? = )("
                + m[2]
                + r" \+ )?\(\((\w+)"
                + op
                + r"\) - "
                + m[2]
                + r"\) \* 1\.0;",
                lines[j + 1].strip(),
            )
            if not w or (first and w[4] != first):
                break
            first = w[4]
            edits[j] = pad + m[1] + "(((16777215 : UInt)" + op + ") : UInt);"
            edits[j + 1] = (
                pad + w[1] + (w[3] or "") + "(((" + first + op + ") : UInt) - " + m[2] + ") * " + name + ";"
            )
            j += 2
            if not w[3]:
                if j + 1 >= len(lines):
                    break
                expr = m[2] + " + " + w[2]
                combined = re.fullmatch(
                    r"(?:var )?(\w+)(?:: Float)? = " + re.escape(expr) + r";",
                    lines[j].strip(),
                )
                if not combined:
                    break
                j += 1
                edits[j] = lines[j].replace("(" + expr + " > 0.0 ?", "(" + combined[1] + " > 0.0 ?")
            if "." + channel + " = Std.int(" not in lines[j] or not lines[j].endswith(" / 255.0;"):
                break
            j += 1
        else:
            edits[i] = pad + "var " + name + ": Float = 1.0;\n" + edits[i]
            for k, v in edits.items():
                lines[k] = v
            limit -= 1
            budget -= 1
    return "\n".join(lines)
