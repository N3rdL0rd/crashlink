"""Fold inlined library bodies back into the calls the source made.

These bodies are arithmetic on temporaries, so writing them out again fixes an
evaluation order that the original compiler was free to choose. Calling the
library method restores the order. The target project must declare the methods
as `inline`; an original image that defines a method without ever calling it is
evidence that it was.

Every rewrite is a proposal. Rebuild and compare it.
"""

import re

_ID = r"[A-Za-z_]\w*"
_PATH = rf"{_ID}(?:\.{_ID})*"
_WHITE = r"\(*(?:cast\(16777215, UInt\)|16777215)\)*"
_TEMP = re.compile(rf"^ +(?:var {_ID}: \w+(?: = [^\n]*)?|{_ID} = [^\n]*);$")
_CHANNEL = re.compile(rf"^(?P<i> +)(?P<p>{_PATH})\.(?P<c>[rgb]) = Std\.int\([^\n]+\) / 255\.0;$")
_SEED = re.compile(
    rf"^(?P<i> +)(?:var (?P<v>{_ID}): Float;\n +(?P=v) = |var (?P<w>{_ID}): Float = |(?P<x>{_ID}) = )"
    rf"\(?(?P<r>{_PATH})\.seed \* 16807\.0\)? % 2147483647\.0;\n +(?P=r)\.seed = (?P<use>{_ID});\n",
    re.M,
)


def _uses(src, name):
    return len(re.findall(rf"(?:(?<=\.\.\.)|(?<![\w.])){name}\b", src))


def _balanced(text):
    return text.count("(") == text.count(")") and text.count("[") == text.count("]")


def _tinted(text, shift):
    """The colour whose channel at `shift` is mixed in, ignoring the white base."""
    tail = {"r": r" >>> 16", "g": r" >>> 8 & 255", "b": r" & 255"}[shift]
    forms = rf"cast\((?P<a>[^;\n]+?), UInt\){tail}|(?<![\w.])(?P<b>{_PATH}|\d+){tail}"
    found = {m["a"] or m["b"] for m in re.finditer(forms, text)} - {"16777215", None}
    return found.pop() if len(found) == 1 else None


def _colorize(src):
    lines, out, changed = src.split("\n"), [], False
    for line in lines:
        out.append(line)
        last = _CHANNEL.match(line)
        if not last or last["c"] != "b":
            continue
        start, seen = len(out) - 1, {"b": len(out) - 1}
        while start > 0:
            row = out[start - 1]
            other = _CHANNEL.match(row)
            if other and other["p"] == last["p"] and other["c"] not in seen and other["i"] == last["i"]:
                seen[other["c"]] = start - 1
            elif not (_TEMP.match(row) and row.startswith(last["i"]) and row[len(last["i"])] != " "):
                break
            start -= 1
        if sorted(seen) != ["b", "g", "r"] or not seen["r"] < seen["g"] < seen["b"]:
            continue
        # The block opens with the red channel of the white base.
        block = out[start:]
        white = next((k for k, row in enumerate(block) if re.search(rf"{_WHITE} >>> 16", row)), None)
        if white is None:
            continue
        begin = start + white
        if re.fullmatch(rf" +{_ID} = [^\n]+", out[begin]) and re.fullmatch(
            rf" +var {_ID}: Float;", out[begin - 1]
        ):
            begin -= 1
        parts, at = {}, begin
        for c in "rgb":
            parts[c] = "\n".join(out[at : seen[c] + 1])
            at = seen[c] + 1
        colours = {_tinted(parts[c], c) for c in "rgb"}
        if len(colours) != 1 or None in colours:
            continue
        colour = colours.pop()
        ratio = re.search(
            rf"\) \* ({_PATH}|\d+\.\d+)\)?;?$", parts["b"].split("\n")[-2] if "\n" in parts["b"] else "", re.M
        )
        scale = ratio[1] if ratio else None
        argument = ""
        if scale:
            constant = re.fullmatch(rf" +var {re.escape(scale)}: Float = 1\.0;", out[begin - 1])
            if constant and _uses("\n".join(out[begin:]), scale) >= 3:
                begin -= 1
            elif scale != "1.0":
                argument = f", {scale}"
        block = "\n".join(out[begin:])
        temps = set(re.findall(rf"\bvar ({_ID}):", block))
        rest = "\n".join(lines)
        if any(_uses(rest, t) != _uses(block, t) for t in temps):
            continue
        out[begin:] = [f"{last['i']}{last['p']}.colorize({colour}{argument});"]
        changed = True
    return "\n".join(out) if changed else src


_DELAY = re.compile(
    rf"(?P<fps>(?:^ +var {_ID}: (?:Int|Float)(?: = |;\n +{_ID} = ){_PATH}\.fps;\n)*)"
    rf"^(?P<i> +)(?:var (?P<s>{_ID}): Float(?: = |;\n +(?P=s) = )(?P<b>[^\n]+? \* {_PATH});\n(?P=i))?"
    rf"var (?P<v>{_ID}): Float(?: = |;\n +(?P=v) = )\(?(?P<a>[^\n]+?) \* (?P<f>{_PATH}) < 0\.0 \? 0\.0 : "
    rf"(?P<c>[^\n]+?)\)?;\n"
    rf"(?P=i)(?P<p>{_PATH})\.visible = !(?P=p)\.killed && (?P=v) <= 0\.0;\n(?P=i)(?P=p)\.delayF = (?P=v);$",
    re.M,
)


def _delay(src):
    def call(m):
        names = set(re.findall(rf"\bvar ({_ID}):", m["fps"])) | {m["v"], m["s"]} - {None}
        product = f"{m['a']} * {m['f']}"
        if m["b"] not in (None, product) or m["c"].strip("()") not in (m["s"], product.strip("()")):
            return m[0]
        if not _balanced(m["a"]) or any(_uses(src, n) != _uses(m[0], n) for n in names):
            return m[0]
        if m["f"] != f"{m['p']}.fps" and not re.search(
            rf"\b{re.escape(m['f'])}(?:: \w+)? = {re.escape(m['p'])}\.fps;", m["fps"]
        ):
            return m[0]
        return f"{m['i']}{m['p']}.set_delayS({m['a']});"

    return _DELAY.sub(call, src)


_ROUND = re.compile(
    rf"^(?P<i> +)(?:var (?P<v>{_ID}): Float(?: = |;\n +(?P=v) = ))(?P<e>[^\n]+);\n"
    rf"(?P<mid>(?P=i)[^\n]*?)Std\.int\(\((?P<t>[^\n]+?) > 0\.0 \? (?P=v) \+ 0\.5 : \((?P=v) < 0\.0 \? (?P=v) - 0\.5 : 0\.0\)\)\)",
    re.M,
)


def _round(src):
    def call(m):
        if (
            m["t"] not in (m["v"], m["e"])
            or _uses(src, m["v"]) != _uses(m[0], m["v"])
            or not _balanced(m["e"])
        ):
            return m[0]
        return f"{m['mid']}libs.MLib.round({m['e']})"

    return _ROUND.sub(call, src)


def _random(src):
    """`r.seed = ...; f(int(seed) % n)` becomes `f(r.random(n))`."""
    at = 0
    while m := _SEED.search(src, at):
        at = m.end()
        name = str(m["v"] or m["w"] or m["x"])
        if m["use"] != name or m["r"] == "null":
            continue
        read = re.compile(
            rf"\(?\(Std\.int\({name}\) & 1073741823\)(?: : Int\))?(?P<k> % 10007 / 10007\.0| % (?P<n>{_PATH}|\d+)(?!\.))?"
        )
        body = src[m.end() :]
        use = read.search(body)
        # The draw belongs to the statement right after the seed update.
        if not use or body[: use.start()].count(";\n") > 1 or _uses(src, name) != _uses(m[0], name) + 1:
            continue
        r = m["r"]
        value = f"{r}.int()"
        if use["k"]:
            value = f"{r}.random({use['n']})" if use["n"] else f"{r}.rand()"
        text = body[: use.start()] + value + body[use.end() :]
        head = src[: m.start()]
        declared = re.search(rf"^ +var {name}: Float;\n", head, re.M) if m["x"] else None
        if declared:
            head = head[: declared.start()] + head[declared.end() :]
        src = head + text
        at = len(head)
    return src


def fold(src):
    for rule, marker in (
        (_colorize, " / 255.0;"),
        (_delay, ".delayF = "),
        (_round, " > 0.0 ? "),
        (_random, "16807.0"),
    ):
        if marker in src:
            src = rule(src)
    return src


def recover(src, orig, rebuilt, pseudo):
    """Propose library calls while the rebuilt method still differs."""
    if not orig or not rebuilt or orig == rebuilt:
        return src
    return fold(src)
