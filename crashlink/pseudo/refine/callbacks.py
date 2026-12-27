"""Source proposals for lifted helpers, closure adapters, and record arrays."""

import re
import textwrap

from crashlink.pseudo.paired.construction import _args
from crashlink.pseudo.paired.skills import _BIND, _QUOTED, _lift

_LITERAL = _QUOTED.pattern + r"|//[^\n]*|/\*[\s\S]*?\*/"
_REF = re.compile(_LITERAL + r"|(?<![\w.])(__anon_\d+)\b(?!\s*\()")
_USE = re.compile(_LITERAL + "|" + _BIND.pattern)
_DECL = re.compile(
    r"^    public static function (__anon_\d+)(\([^\n]*\): [\w.]+ \{)\n"
    r"(.*?)^    }$",
    re.MULTILINE | re.DOTALL,
)
_STATIC = re.compile(r"StaticClosure\. r\d+\. (.+)")


def _static_helpers(s, a, b, module):
    # Named static functions and anonymous literals are distinct HL operands.
    # Align static closure sites before deciding which helpers to restore.
    before, after = [[m[1] for op in ops if (m := _STATIC.fullmatch(op))] for ops in (a, b)]
    if not before or len(before) != len(after):
        return s
    names = {y.rsplit(".", 1)[-1] for x, y in zip(before, after) if x == "<none>" and ".__anon_" in y}
    if not names:
        return s
    decls = {}
    for m in _DECL.finditer(module):
        if m[1] in names:
            decls[m[1]] = None if m[1] in decls else m

    def inline(m):
        name = m[1]
        d = decls.get(name)
        if not d or "__ClosureCtx_" in d[2] or name in d[3]:
            return m[0]
        if re.search(r"\b(?:this|super)\b", d[3]):
            return m[0]
        if s[m.end() :].lstrip().startswith((").bind", ".bind")):
            return m[0]
        line = s[s.rfind("\n", 0, m.start()) + 1 :]
        pad = line[: len(line) - len(line.lstrip(" "))]
        body = textwrap.indent(textwrap.dedent(d[3]), pad + "    ")
        return "function" + d[2] + "\n" + body + pad + "}"

    return _REF.sub(inline, s)


def _fresh_formals(decl, use):
    """Rename helper parameters that shadow captures, including in nested lambdas.

    A parameter present in both outer and nested scopes can be renamed in
    lockstep. Projections still refer to the old name after _lift expands
    them. Never rename field labels, interpolated names or free identifiers.
    """
    head, _, body = decl.partition("\n")
    if "rtFreshFormal" in decl or "rtFreshFormal" in use[0] or "$" in body:
        return decl
    outer = set(re.findall(r", (\w+): ", head))
    nested = set()
    for group in re.finditer(r"function\(([^()\n]*)\)|\(([^()\n]*)\) ->", body):
        nested.update(p.split(":")[0] for p in (group[1] or group[2] or "").split(", "))
    collisions = outer & nested & set(use[3].split(", "))
    for index, name in enumerate(sorted(collisions)):
        bare = r"(?<!\.)\b" + re.escape(name) + r"\b"
        plain = re.sub(r"function\([^()\n]*\)", "", body)
        if re.search(bare + r"\s*:", plain) or re.search(r"\bvar " + bare, plain):
            return decl
        alias = "rtFreshFormal" + str(index)
        head = head.replace(", " + name + ": ", ", " + alias + ": ")
        body = re.sub(bare, alias, body)
    return head + "\n" + body


def _lift_quoted(use, module):
    # A literal identical to the environment name is not an environment read.
    # Hide strings for the existing projection checks, then restore verbatim.
    if not use[1]:
        return use[0]
    matches = [d for d in _DECL.finditer(module) if d[1] == use[1]]
    if len(matches) != 1:
        return use[0]
    decl = matches[0][0]
    if "rtLiteralToken" in decl or "rtLiteralToken" in use[0]:
        return use[0]
    strings = []

    def mask(m):
        if m[0].startswith("'") and "$" in m[0]:
            return m[0]
        strings.append(m[0])
        return '"rtLiteralToken' + str(len(strings)) + '"'

    lifted = _lift(use, _fresh_formals(_QUOTED.sub(mask, decl), use))
    return re.sub(r'"rtLiteralToken(\d+)"', lambda m: strings[int(m[1]) - 1], lifted)


def _adapters(ops):
    for i in range(4, len(ops)):
        parts = ops[i].split(". ")
        if len(parts) != 4 or parts[0] != "InstanceClosure" or parts[2] != "<none>":
            continue
        reg, orig = parts[1], parts[3]
        if ops[i - 4].startswith(
            ("StaticClosure. " + orig + ". ", "InstanceClosure. " + orig + ". ")
        ) and ops[i - 3 : i] == [f"JNotNull. {orig}. 2", f"Null. {reg}", "JAlways. 1"]:
            yield i


_CALL = re.compile(_LITERAL + r"|\b(new )?([\w.]+)\(")
_ARROW = re.compile(r"\(([\w, :.]*)\) -> ([^{};\n]+)")


def _void_argument(s, a, b):
    # Only a single adapter immediately consumed by a direct call. Require a
    # corresponding unwrapped closure in the original at the same argument.
    wrapped = list(_adapters(b))
    if len(wrapped) != 1 or any(_adapters(a)):
        return s
    i = wrapped[0]
    if i + 1 >= len(b):
        return s
    call = b[i + 1].split(". ")
    if not re.fullmatch(r"Call[1-4]", call[0]):
        return s
    reg = b[i].split(". ")[1]
    if call[3:].count(reg) != 1 or call[-1] != reg:
        return s
    target = call[2]
    signature = r"^" + re.escape(call[0]) + r"\. r\d+\. " + re.escape(target) + r"\. "
    pos = [j for j, op in enumerate(a) if re.match(signature, op)]
    if len(pos) != 1 or not pos[0] or sum(bool(re.match(signature, op)) for op in b) != 1:
        return s
    j = pos[0]
    direct = a[j - 1].split(". ")
    if (
        direct[0] not in ("InstanceClosure", "StaticClosure")
        or direct[1] != a[j].split(". ")[-1]
        or direct[2] != "<none>"
    ):
        return s
    cls, _, method = target.rpartition(".")
    ctor = method == "__constructor__"
    suffix = cls.rsplit(".", 1)[-1].lstrip("$") if ctor else method
    calls = [
        m for m in _CALL.finditer(s) if m[2] and bool(m[1]) == ctor and m[2].rsplit(".", 1)[-1] == suffix
    ]
    if len(calls) != 1:
        return s
    args, end = _args(s, calls[0].end())
    if not args or len(args) not in (len(call) - 3, len(call) - 4):
        return s
    arrow = _ARROW.fullmatch(args[-1])
    if not arrow or "->" in arrow[2]:
        return s
    args[-1] = f"function({arrow[1]}): Void {{ {arrow[2]}; }}"
    return s[: calls[0].end()] + ", ".join(args) + s[end:]


_ARRAY = re.compile(r"^( +)var (\w+): hl\.NativeArray<(\{ [^\n]+? \})> = new hl\.NativeArray<\3>\((\d+)\);$")
_RECORD = re.compile(r"var (\w+): \{ [^\n]+ \} = cast \{\};")
_INIT = re.compile(r"(\w+)\.(\w+) = ([^;\n]+);")


def _allocation_sites(ops, literal):
    sites = set()
    for i, op in enumerate(ops):
        if i < 2 or not op.startswith("Call2. ") or ". std.alloc_array. " not in op:
            continue
        ty, n = ops[i - 2 : i] if literal else reversed(ops[i - 2 : i])
        type_op = re.fullmatch(r"Type\. (r\d+)\. Virtual\[([^\]]+)\]", ty)
        count = re.fullmatch(r"Int\. (r\d+)\. (\d+)", n)
        if type_op and count and op.endswith(f". {type_op[1]}. {count[1]}"):
            sites.add((type_op[2], count[2]))
    return sites


def _literal_at(lines, i, m, counts):
    pad, name, typ, size = m.groups()
    if counts[name] != int(size) + 2 or not int(size):
        return
    need = set(re.findall(r"(?<!@:optional )var (\w+):", typ))
    j = i + 1
    items = []
    missing = set()
    while j < len(lines) and len(items) < int(size):
        record = _RECORD.fullmatch(lines[j].removeprefix(pad))
        fields = {}
        if record:
            j += 1
            while j < len(lines):
                field = _INIT.fullmatch(lines[j].removeprefix(pad))
                if not field or field[1] != record[1]:
                    break
                if field[2] in fields:
                    return
                fields[field[2]] = field[3]
                j += 1
            if counts[record[1]] != len(fields) + 2 or not fields:
                return
        prefix = f"{pad}{name}[{len(items)}] = cast "
        if j == len(lines) or not lines[j].startswith(prefix) or not lines[j].endswith(";"):
            return
        value = lines[j][len(prefix) : -1]
        if record:
            if value != record[1]:
                return
            value = "{ " + ", ".join(f"{k}: {v}" for k, v in fields.items()) + " }"
        if value.startswith("{ ") and value.endswith(" }"):
            missing.update(need - set(re.findall(r"(?:\{ |, )(\w+): ", value)))
        elif re.fullmatch(r"\w+", value):
            value = "cast " + value
        else:
            return
        items.append(value)
        j += 1
    alloc = f"cast hl.types.ArrayObj.alloc({name})"
    if len(items) != int(size) or j >= len(lines) or alloc not in lines[j]:
        return
    receiver = lines[j].split(alloc)[0].removeprefix(pad)
    if not re.fullmatch(
        r"(?:var \w+: (?:std\.)?Array<.+> = |(?:this\.)?\w+ = |(?:super\.|this\.)?\w+\(|return )",
        receiver,
    ):
        return
    # Some generated interfaces discarded optional metadata on unused members.
    # Restore it locally on the literal, keeping the external type unchanged.
    for key in sorted(missing):
        typ = typ.replace("var " + key + ":", "@:optional var " + key + ":")
    literal = "([" + ", ".join(items) + "] : Array<" + typ + ">)"
    if missing:
        literal = "cast " + literal
    return j, lines[j].replace(alloc, literal)


def _record_arrays(s, a, b):
    from collections import Counter

    sites = _allocation_sites(a, True) & _allocation_sites(b, False)
    if not sites:
        return s
    lines = s.split("\n")
    counts = Counter(re.findall(r"\b\w+\b", s))
    for i in reversed(range(len(lines))):
        m = _ARRAY.fullmatch(lines[i])
        if not m:
            continue
        fields = ", ".join(re.findall(r"var (\w+):", m[3]))
        if (fields, m[4]) not in sites:
            continue
        edit = _literal_at(lines, i, m, counts)
        if edit:
            end, replacement = edit
            lines[i : end + 1] = [replacement]
    return "\n".join(lines)


def recover(s, a, b, module):
    if "new hl.NativeArray<{" in s and "hl.types.ArrayObj.alloc(" in s:
        s = _record_arrays(s, a, b)
    if " -> " in s and any(op.startswith("InstanceClosure.") for op in b):
        s = _void_argument(s, a, b)
    if "__anon_" not in s or not module:
        return s
    if (
        ".bind(__ClosureCtx_" in s
        and sum(op.startswith("EnumAlloc.") for op in a) > sum(op.startswith("EnumAlloc.") for op in b)
        and any(op.startswith("MakeEnum.") for op in b)
    ):
        s = _USE.sub(lambda m: _lift_quoted(m, module), s)
    return _static_helpers(s, a, b, module)
