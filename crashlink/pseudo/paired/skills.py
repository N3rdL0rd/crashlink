"""Reconstruct closure literals from lifted Haxe helpers and stable field stores.

These are source proposals, requiring independent recompile-and-compare.
"""

import re
import textwrap

_BIND = re.compile(r"\((__anon_\d+)\)\.bind\((__ClosureCtx_\d+)\.Ctx\((\w+(?:, \w+)*)\)((?:, _)*)\)")
_FORMAL = re.compile(r"(\w+): ([\w.]+(?:<[\w.]+>)?)")
_QUOTED = re.compile(r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')""")
_FIELD = re.compile(r"^( +)([\w.]+\.\w+ = )(?:function\(|\(__anon_\d+\)\.bind\(|\([^()\n]*\) -> )", re.M)
_ARROW = re.compile(r"( +)([\w.]+\.\w+ = )\(([\w., :<>]*)\) -> ([^\n{};]+);")


def _lift(use, module):
    """Substitute explicit enum projections, renaming shadowed formals first."""
    fn, ctx, params, blanks = use.groups()
    args = params.split(", ")
    if len(args) != len(set(args)) or len(args) < 2:
        return use[0]
    decl = re.compile(
        r"^    public static function " + fn + r"\((\w+): " + ctx + r"([^\n]*)\): ([\w.]+) \{\n(.*?)^    }$",
        re.M | re.S,
    )
    found = list(decl.finditer(module))
    if len(found) != 1:
        return use[0]
    env, rest, ret, body = found[0].groups()
    if rest and not rest.startswith(", "):
        return use[0]
    parts = rest[2:].split(", ") if rest else []
    if len(parts) != blanks.count("_") or "rtLifted" in body:
        return use[0]
    if re.search(r"\bvar (" + "|".join(args) + r")\b", body):
        return use[0]
    for params in re.findall(r"function\(([^()\n]*)\)|\(([^()\n]*)\) ->", body):
        if any(re.search(r"\b" + name + r"\b", "".join(params)) for name in args):
            return use[0]
    formals = []
    for i, part in enumerate(parts):
        formal = _FORMAL.fullmatch(part)
        if not formal:
            return use[0]
        name, ty = formal.groups()
        if name in args:
            token = r"(?<!\.)\b" + name + r"\b"
            if any(v.startswith("'") and "$" in v and re.search(token, v) for v in _QUOTED.findall(body)):
                return use[0]
            bare = re.sub(r"function\([^()\n]*\)", "", body)
            if re.search(r"(?<!cast )\b" + name + r"\s*:", bare):
                return use[0]
            alias = "rtLiftedArg" + str(i)
            units = re.split("(" + _QUOTED.pattern + ")", body)
            body = "".join(t if j % 2 else re.sub(token, alias, t) for j, t in enumerate(units))
            name = alias
        formals.append(f"{name}: {ty}")
    seen = set()

    def slot(m):
        fields = m[1].split(", ")
        if len(fields) != len(args) or fields.count("__param") != 1 or set(fields) != {"__param", "_"}:
            return m[0]
        arg = args[fields.index("__param")]
        seen.add(arg)
        return arg

    proj = re.compile(r"\(switch \(" + env + r"\) \{ case " + ctx + r"\.Ctx\(([_a-z, ]+)\): __param; \}\)")
    # Reject direct reads of the environment not expressed as field projections.
    if re.search(r"(?<!\.)\b" + env + r"\b", proj.sub("", body)):
        return use[0]
    body = proj.sub(slot, body)
    if ctx in body or seen != set(args):
        return use[0]
    line = use.string[use.string.rfind("\n", 0, use.start()) + 1 :]
    pad = line[: len(line) - len(line.lstrip(" "))]
    return (
        "function("
        + ", ".join(formals)
        + "): "
        + ret
        + " {\n"
        + textwrap.indent(textwrap.dedent(body), pad + "    ")
        + pad
        + "}"
    )


def _stores(ops):
    """Classify closures stored directly into fields, in instruction order."""
    kinds = []
    for i, op in enumerate(ops[:-1]):
        p = op.split(". ")
        if len(p) != 4 or p[0] != "InstanceClosure":
            continue
        dest, recv = p[1], p[3]
        if not ops[i + 1].startswith(("SetField. ", "SetThis. ")) or not ops[i + 1].endswith(". " + dest):
            continue
        wrapped = (
            i >= 4
            and ops[i - 4].startswith(f"InstanceClosure. {recv}. ")
            and ops[i - 3 : i] == [f"JNotNull. {recv}. 2", f"Null. {dest}", "JAlways. 1"]
        )
        kinds.append(wrapped)
    return kinds


def _field_callbacks(s, orig, rebuilt):
    after = _stores(rebuilt)
    if not any(after):
        return s
    before = _stores(orig)
    sites = list(_FIELD.finditer(s))
    if len(sites) > len(before):
        # Ignore field writes in nested function bodies.
        sites = []
        stack = []
        for part in re.finditer(
            _QUOTED.pattern
            + r"|(?:function\([^()\n]*\)(?:: [\w.]+)?|->) \{|[{}]|"
            + "(?="
            + _FIELD.pattern
            + ")",
            s,
            re.M,
        ):
            token = part[0]
            if token.startswith(('"', "'")):
                continue
            if token.endswith("{"):
                stack.append(len(token) > 1)
            elif token == "}":
                if stack:
                    stack.pop()
            elif not any(stack):
                sites.append(part)
    if not len(sites) == len(before) == len(after):
        return s
    for m, a, b in reversed(list(zip(sites, before, after))):
        if a or not b:
            continue
        line = _ARROW.match(s, m.start())
        if line:
            pad, dest, args, expr = line.groups()
            s = (
                s[: line.start()]
                + pad
                + dest
                + "function("
                + args
                + "): Void { "
                + expr
                + "; };"
                + s[line.end() :]
            )
    return s


def recover(src, orig, rebuilt, pseudo, module=""):
    if not rebuilt or not any(op.startswith("InstanceClosure. ") for op in orig):
        return src
    if not any(op.startswith("InstanceClosure. ") for op in rebuilt):
        return src
    s = _field_callbacks(src, orig, rebuilt)
    # Distinguish int multiplication followed by conversion from float
    # multiplication where both operands were promoted before the operation.
    if "(cast " in s and sum(x.startswith("ToSFloat.") for x in orig) > sum(
        x.startswith("ToSFloat.") for x in rebuilt
    ):

        def promote(m):
            pattern = (
                r"Int\. (r\d+)\. "
                + m[1]
                + r"\nToSFloat\. (r\d+)\. \1\nGetThis\. r\d+\. \d+\nJFalse\. r\d+\. 2\nInt\. (r\d+)\. "
                + m[2]
                + r"\nJAlways\. 1\nInt\. \3\. "
                + m[3]
                + r"\nToSFloat\. (r\d+)\. \3\nMul\. r\d+\. \2\. \4"
            )
            if re.search(pattern, "\n".join(orig)):
                return m[0].replace("(cast " + m[1] + ")", "(" + m[1] + ":Float)")
            return m[0]

        s = re.sub(r"\(cast (\d+)\) \* \(this\.\w+ \? (\d+) : (\d+)\)", promote, s)
    if ".bind(__ClosureCtx_" in s and module:
        delta = sum(op.startswith("EnumAlloc.") for op in orig) - sum(
            op.startswith("EnumAlloc.") for op in rebuilt
        )
        if delta > 0 and any(op.startswith("MakeEnum.") for op in rebuilt):
            s = _BIND.sub(lambda m: _lift(m, module), s)
    # Nested functions' branches are not listed in their enclosing function.
    # Restrict the negated float guard to the inline timer pattern.
    if "function(" in s or "-> {" in s:
        s = re.sub(
            r"if \((\w+) == null \|\| (\w+) >= \1\.frames \|\| !false\) \{",
            r"if (!(\1 != null && \2 < \1.frames && false)) {",
            s,
        )
    return s
