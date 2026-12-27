"""Recover call expressions split across temporary variables in loop callbacks."""

from collections import Counter
import re

from ..paired.construction import _args

# The receiver path and the second coordinate each have a discarded field
# read. Only restore the call if both reads are absent from the reference.
_HEAD = re.compile(
    r"^( +)var (\w+): ([\w.]+) = this;\n"
    r"\1var (\w+): [\w.]+ = \2\.(\w+);\n"
    r"\1var (\w+): ([\w.]+) = \2\.\5\.(\w+);\n"
    r"\1var (\w+): Float = (\w+);\n"
    r"\1var (\w+): \3 = this;\n"
    r"\1var (\w+): Int = \11\.(\w+);\n",
    re.M,
)

_HOISTED = re.compile(
    r"var (\w+): Float = ([^;\n]+);\n"
    r" +var (\w+): \{ [^\n]+ \} = (\w+);\n"
    r" +var (\w+): Float = \3\.(\w+);\n +"
)


def _calls(child, reference):
    result = Counter()
    wanted = (
        "EnumField NullCheck Field NullCheck Field NullCheck ToSFloat Float Add Float Mul "
        "EnumField NullCheck Field Int Add Int Mul ToSFloat"
        if reference
        else "EnumField NullCheck Field Field NullCheck Field ToSFloat EnumField NullCheck Field"
    )
    ops = child["ops"]
    tags = [line.partition(".")[0] for line in ops]
    for i, op in enumerate(ops):
        parts = op.split(". ")
        if len(parts) == 4 and parts[0] == "CallN" and wanted in " ".join(tags[max(0, i - 30) : i]):
            result[parts[2]] += 1
    return result


def _proposal(s, head, calls):
    pad, owner, _, unused, field, receiver, typ, member, offset, x, alias, discard, y = head.groups()
    start = head.end() + len(pad)
    staged = _HOISTED.match(s, start)
    if staged:
        start = staged.end()
    method = re.compile(re.escape(receiver) + r"\.(\w+)\(").match(s, start)
    if not method or s.count("\n" + pad + receiver + "." + method[1] + "(") != 1:
        return
    keys = [
        k
        for k in calls
        if k.endswith("." + method[1]) and k.rsplit(".", 1)[0].split(".")[-1] == typ.split(".")[-1]
    ]
    if len(keys) != 1 or calls[keys[0]] != 1:
        return
    args, end = _args(s, method.end())
    if len(args) not in (4, 5) or not s.startswith(");\n" + pad + x + " += this.", end):
        return
    if not re.fullmatch(r"\(" + offset + r" \+ [\d.]+\) \* [\d.]+", args[0]):
        return
    names = [owner, unused, receiver, offset, alias, discard]
    if staged:
        value, expr, record, source, extra, attr = staged.groups()
        if args[1] != value or args[-1] != record + "." + attr:
            return
        args[1] = expr
        args[-1] = source + "." + attr
        names.extend([value, record, extra])
    if not re.fullmatch(r"\(" + alias + r"\." + y + r" \+ \d+\) \* \d+", args[1]):
        return
    args[0] = args[0].replace("(" + offset + " ", "(" + x + " ")
    args[1] = args[1].replace("(" + alias + ".", "(this.")
    target = f"{pad}this.{field}.{member}.{method[1]}(" + ", ".join(args) + ");"
    stop = s.find("\n" + pad[:-4] + "}", end)
    if stop < 0 or len(set(names)) != len(names):
        return
    if re.search(r"\b(?:" + "|".join(names) + r")\b", target + s[end + 2 : stop]):
        return
    return end + 2, target


def recover(body: str, original: dict, trial: dict) -> str:
    """Propose a call only for two aligned parents with a unique child witness."""
    if original["ops"] != trial["ops"] or original["children"].keys() != trial["children"].keys():
        return body
    heads = list(_HEAD.finditer(body))
    if not heads:
        return body
    calls = Counter()
    for key, child in original["children"].items():
        built = trial["children"][key]
        if not child.get("digest") or not built.get("digest") or child["digest"] == built["digest"]:
            continue
        old, new = _calls(child, True), _calls(built, False)
        calls.update({name: max(old[name], new[name]) for name in old.keys() & new.keys()})
    for m in reversed(heads):
        change = _proposal(body, m, calls)
        if change:
            end, call = change
            body = body[: m.start()] + call + body[end:]
    return body
