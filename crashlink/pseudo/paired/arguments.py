"""Restore Haxe range and iterator argument evaluation from paired disassembly.

Only adjacent single-use bounds or explicit typed array casts are eligible.
The caller must recompile and check every resulting proposal.
"""

import re
from collections import Counter

_RANGE = re.compile(
    r"^(?P<i> +)(?P<local>var )?(?P<end>\w+)(?:: Int)? = "
    r"(?P<expr>\w+(?:\.\w+)+(?: [-+] \d+)?);\n"
    r"(?P=i)for \((?P<var>\w+) in (?P<low>\d+)\.\.\.(?P=end)\) \{$",
    re.M,
)
_CAST_ARRAY = re.compile(
    r"^(?P<i> +)for \((?P<var>\w+) in (?P<rows>\(cast [^\n]+ : Array<[^\n]+>\))\) \{$",
    re.M,
)

# Recover the bounds only when the original initializes the counter
# before the field lookup and the build loads the bound via Mov instead.
_ORIGINAL = re.compile(
    r"^Int\. (r\d+)\. (\d+)\n"
    r"(?:(?:GetThis|GetGlobal|NullCheck|Field|Int|Add|Sub|Call1)\. [^\n]+\n){1,12}"
    r"Label\nJSGte\. \1\. r\d+\. \d+\nMov\. r\d+\. \1\nIncr\. \1$",
    re.M,
)
_STAGED = re.compile(
    r"^Int\. (r\d+)\. (\d+)\nMov\. (r\d+)\. r\d+\n"
    r"Label\nJSGte\. \1\. \3\. \d+\nMov\. r\d+\. \1\nIncr\. \1$",
    re.M,
)


def _bounds(src, a, b):
    if "..." not in src:
        return src
    pairs = Counter(m[2] for m in _ORIGINAL.finditer(a)) & Counter(m[2] for m in _STAGED.finditer(b))
    candidates = list(_RANGE.finditer(src))
    counts = Counter(m["low"] for m in candidates)
    if not pairs or not counts:
        return src
    tokens = Counter(re.findall(r"\b\w+\b", src))

    def replace(m):
        name = m["end"]
        if counts[m["low"]] > pairs[m["low"]]:
            return m[0]
        if m["local"]:
            if tokens[name] != 2:
                return m[0]
        elif tokens[name] != 3 or not re.search(r"^ +var " + name + r": Int;$", src, re.M):
            return m[0]
        return f"{m['i']}for ({m['var']} in {m['low']}...{m['expr']}) {{"

    return _RANGE.sub(replace, src)


# Array iterator lowering advances the cursor before the bounds check.
# Haxe's built-in array foreach advances it after loading the element.
_ROW_OLD = re.compile(
    r"^Int\. (r\d+)\. 0\nLabel\nNullCheck\. (r\d+)\n"
    r"Field\. (r\d+)\. \2\. 0\nJSGte\. \1\. \3\. \d+\n"
    r"Mov\. (r\d+)\. \1\nIncr\. \1\n"
    r"Field\. r\d+\. \2\. 0\nJULt\. \4\.",
    re.M,
)
_ROW_NEW = re.compile(
    r"^Label\nNullCheck\. (r\d+)\nField\. (r\d+)\. \1\. 0\n"
    r"JSGte\. (r\d+)\. \2\. \d+\n"
    r"Field\. r\d+\. \1\. 0\nJULt\. \3\.",
    re.M,
)


def _arrays(src, a, b):
    matches = list(_CAST_ARRAY.finditer(src))
    if not matches or "rtIterator" in src:
        return src
    if len(matches) > min(len(_ROW_OLD.findall(a)), len(_ROW_NEW.findall(b))):
        return src

    def restore(m):
        i = m["i"]
        tmp = "rtIterator" + str(m.start())
        return (
            f"{i}var {tmp}Rows = {m['rows']};\n"
            f"{i}var {tmp}Index: Int = 0;\n"
            f"{i}while ({tmp}Index < {tmp}Rows.length) {{\n"
            f"{i}    var {m['var']} = {tmp}Rows[{tmp}Index++];"
        )

    return _CAST_ARRAY.sub(restore, src)


def recover(src, orig, rebuilt, pseudo):
    if not rebuilt or orig == rebuilt or "for (" not in src:
        return src
    a, b = "\n".join(orig), "\n".join(rebuilt)
    return _arrays(_bounds(src, a, b), a, b)
