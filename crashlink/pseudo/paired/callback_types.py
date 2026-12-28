"""Opt-in recovery for recursive callback fields in generated records."""

import re
from collections.abc import Sequence

_ID = r"[A-Za-z_]\w*"
_ATOM = r"(?:Void|I32|I64|F32|F64|Bool|Dyn|Bytes|obj:[\w.$]+)"
_ARG = rf"(?:{_ATOM}|rec\^1)"
_FIELD_TYPE = re.compile(rf"({_ID}):({_ATOM}|#\d+(?:=fun\((?:{_ARG}(?:,{_ARG})*)?\)->{_ATOM})?)(?:,|$)")
_DECLARATION = re.compile(rf"^([ \t]*(?:private )?typedef {_ID} = \{{)([^\n{{}}]+)(\}};)[ \t]*$", re.M)
_HAXE_TYPE = rf"{_ID}(?:\.{_ID})*"
_METHOD = re.compile(rf"function ({_ID})\(([^()]*)\)\s*:\s*({_HAXE_TYPE})")
_PARAMETER = re.compile(rf"{_ID}\s*:\s*({_HAXE_TYPE})")
_VARIABLE = re.compile(rf"var ({_ID})\s*:\s*(.+)")


def _fields(typ: str) -> dict[str, str]:
    if not typ.startswith("virt{") or not typ.endswith("}"):
        return {}
    fields = {}
    at = 5
    while at < len(typ) - 1:
        field = _FIELD_TYPE.match(typ, at, len(typ) - 1)
        if not field or field[1] in fields:
            return {}
        fields[field[1]] = field[2]
        at = field.end()
    return fields


def _duplicated_callback(left: dict[str, str], right: dict[str, str]) -> tuple[str, str] | None:
    if not left or left.keys() != right.keys():
        return None
    changed = [field for field in left if left[field] != right[field]]
    if len(changed) != 1:
        return None
    field = changed[0]
    shared = left[field]
    head, sep, definition = right[field].partition("=")
    if not re.fullmatch(r"#\d+", shared) or not sep or head == shared or "rec^1" not in definition:
        return None
    owners = [name for name, typ in left.items() if typ == f"{shared}={definition}"]
    if len(owners) != 1:
        return None
    return owners[0], field


def _callback_declaration(body: str, first: str, second: str, fields: set[str]) -> str | None:
    methods = {}
    variables = {}
    items = body.split(";")
    if items[-1].strip():
        return None
    for index, item in enumerate(items[:-1]):
        stripped = item.strip()
        if method := _METHOD.fullmatch(stripped):
            name = method[1]
            methods[name] = (index, method[2], method[3])
        elif variable := _VARIABLE.fullmatch(stripped):
            name = variable[1]
            variables[name] = variable[2]
        else:
            return None
    if len(items) != len(fields) + 1 or fields != methods.keys() | variables.keys():
        return None
    if first in variables and second in methods:
        first, second = second, first
    if first not in methods or second not in variables:
        return None
    index, parameters, result = methods[first]
    parsed = [_PARAMETER.fullmatch(p.strip()) for p in parameters.split(",")] if parameters else []
    if any(p is None for p in parsed):
        return None
    arguments = ",".join(p[1] for p in parsed if p)
    variable = variables[second]
    expected = f"({arguments})->{result}"
    # The generated arrow can also be wrapped in an outer pair of parentheses.
    if re.sub(r"\s+", "", variable) not in (expected, f"({expected})"):
        return None
    item = items[index]
    items[index] = (
        item[: len(item) - len(item.lstrip())] + f"var {first}: {variable}" + item[len(item.rstrip()) :]
    )
    return ";".join(items)


def recover_record(src: str, original: str, rebuilt: str) -> str:
    """Restore sharing when generated method and variable syntax split a recursive type.

    The two evidence strings are canonical virtual types from Namer.type_index,
    not method signatures. Apply to generated typedefs and validate by compiling.
    """
    left = _fields(original)
    pair = _duplicated_callback(left, _fields(rebuilt))
    if pair is None:
        return src
    fields = set(left)
    candidates = []
    for declaration in _DECLARATION.finditer(src):
        if replacement := _callback_declaration(declaration[2], *pair, fields):
            candidates.append((declaration.span(2), replacement))
    if len(candidates) != 1:
        return src
    (start, end), new = candidates[0]
    return src[:start] + new + src[end:]


_REG = r"r\d+"
_PATH = rf"{_ID}(?:\.{_ID})*"
_STRING = r'"(?:[^"\\\n]|\\.)*"'
_FIELD = rf"Field\. (?P<callback>{_REG})\. (?P<owner>{_REG})\. (?P<method>\d+)\n"
_VALUE = rf"Field\. (?P<value>{_REG})\. (?P=owner)\. (?P<field>\d+)\n"
_CHECK = r"NullCheck\. (?P=callback)\n"
_GLOBAL = rf"GetGlobal\. (?P<literal>{_REG})\. global\[String\]\n"


def _string_call(value):
    return (
        rf"Call2\. r(?P<text>\d+)\. \$String\.__add__\. (?P=literal)\. (?P={value})\n"
        rf"(?:MakeEnum\. r(?P<argument>\d+)\. (?P<constructor>\d+)\. \[(?P=text)\]\n)?"
        rf"CallClosure\. {_REG}\. (?P=callback)\. \[(?(argument)(?P=argument)|(?P=text))\]"
    )


_DIRECT_STRING = re.compile(
    _FIELD
    + _CHECK
    + _GLOBAL
    + _VALUE
    + rf"JNotNull\. (?P=value)\. 2\nNull\. (?P<temp>{_REG})\nJAlways\. 1\n"
    + r"Call1\. (?P=temp)\. \$Std\.string\. (?P=value)\n"
    + _string_call("temp")
)
_STAGED_STRING = re.compile(
    _FIELD
    + _VALUE
    + rf"JNotNull\. (?P=value)\. 3\nNull\. (?P<temp>{_REG})\nMov\. (?P<string>{_REG})\. (?P=temp)\n"
    + r"JAlways\. 2\nCall1\. (?P=temp)\. \$Std\.string\. (?P=value)\nMov\. (?P=string)\. (?P=temp)\n"
    + _CHECK
    + _GLOBAL
    + _string_call("string")
)
_STAGED_SOURCE = re.compile(
    rf"^(?P<pad> +)var (?P<text>{_ID}): String;\n"
    rf"(?P=pad)if \(!(?P<owner>{_ID})\.{_ID}\) {{\n"
    rf"(?P=pad)    var (?P<callback>{_ID}): [^;\n]+ = (?P=owner)\.(?P<method>{_ID});\n"
    rf"(?P=pad)    var (?P<value>{_ID}): Null<(?:Int|Float|Bool)> = (?P=owner)\.(?P<field>{_ID});\n"
    r"(?P=pad)    if \((?P=value) == null\) {\n"
    r"(?P=pad)        (?P=text) = null;\n"
    r"(?P=pad)    } else {\n"
    r"(?P=pad)        (?P=text) = Std\.string\((?P=value)\);\n"
    r"(?P=pad)    }\n"
    rf"(?P=pad)    (?P=callback)\((?:(?P<wrap>{_PATH})\()?(?P<literal>{_STRING})"
    r" \+ (?P=text)(?(wrap)\))\);\n"
    r"(?P=pad)}$",
    re.M,
)


def recover(src: str, orig: Sequence[str], rebuilt: Sequence[str], pseudo: str) -> str:
    """Use the nullable scalar directly when the original callback concatenates it."""
    candidate = list(_STAGED_SOURCE.finditer(src))
    if len(candidate) != 1:
        return src
    (match,) = candidate
    reference = re.compile(rf"\b(?:{match['text']}|{match['callback']}|{match['value']})\b")
    if reference.search(src, 0, match.start()) or reference.search(src, match.end()):
        return src
    a = list(_DIRECT_STRING.finditer("\n".join(orig)))
    b = list(_STAGED_STRING.finditer("\n".join(rebuilt)))
    if len(a) != 1 or len(b) != 1:
        return src
    if any(a[0][name] != b[0][name] for name in ("method", "field", "constructor")):
        return src
    if bool(a[0]["constructor"]) != bool(match["wrap"]):
        return src
    pad, owner, method, field, literal, wrapper = (
        match[name] for name in ("pad", "owner", "method", "field", "literal", "wrap")
    )
    expression = f"{literal} + {owner}.{field}"
    if wrapper:
        expression = f"{wrapper}({expression})"
    guard = match[0].splitlines()[1]
    return (
        src[: match.start()]
        + f"{guard}\n{pad}    {owner}.{method}({expression});\n{pad}}}"
        + src[match.end() :]
    )
