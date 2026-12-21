"""Function-level bytecode diffing between two HashLink images.

`crashlink diff A.hl B.hl` compares same-named functions: first by resolved
opcode text (registers canonicalised by first appearance, jump targets
normalised), then — with `--semantic` — by the behavioural signatures of
`crashlink.equivalence`, and `--census` buckets the remaining differences over
every non-matching function.
"""

from __future__ import annotations

import difflib
import re
from typing import Dict, List, Optional, Tuple, TypedDict

from .core import (
    Bytecode,
    Function,
    Reg,
    SearchIndex,
    bytesRef,
    fIndex,
    floatRef,
    gIndex,
    intRef,
    strRef,
    tIndex,
)
from .disasm import type_name
from .equivalence import Signature, signature
from .equivalence.digest import explain

_REG = re.compile(r"\br(\d+)\b")
_JUMP_TAIL = re.compile(r"(\.\s+)-?\d+$")


def _fmt_operand(val: object, code: Bytecode) -> str:
    """Resolve a single opcode operand to its semantic value."""
    try:
        if isinstance(val, Reg):
            return f"r{val.value}"
        if isinstance(val, strRef):
            return repr(val.resolve(code))
        if isinstance(val, intRef):
            return str(val.resolve(code).value)
        if isinstance(val, floatRef):
            return str(val.resolve(code).value)
        if isinstance(val, fIndex):
            return code.full_func_name(val.resolve(code))
        if isinstance(val, tIndex):
            return type_name(code, val.resolve(code))
        if isinstance(val, gIndex):
            return f"global[{type_name(code, val.resolve(code))}]"
        if isinstance(val, bytesRef):
            return repr(val.resolve(code))
    except Exception:
        pass
    return str(val)


def func_asm_lines(code: Bytecode, func: Function) -> List[str]:
    """Opcode text with resolved operands, one instruction per line."""
    lines = []
    for op in func.ops:
        parts = [op.op or "?"] + [_fmt_operand(v, code) for v in op.df.values()]
        lines.append(". ".join(parts))
    return lines


def canon(lines: List[str]) -> List[str]:
    """Rename registers by first appearance and blank jump targets, so pure
    register-allocation and jump-layout noise compares equal."""
    mapping: Dict[str, str] = {}

    def sub(m: "re.Match[str]") -> str:
        key = m.group(1)
        if key not in mapping:
            mapping[key] = f"R{len(mapping)}"
        return mapping[key]

    out = []
    for line in lines:
        line = _JUMP_TAIL.sub(r"\1#", line)
        out.append(_REG.sub(sub, line))
    return out


def score(a_lines: List[str], b_lines: List[str]) -> float:
    """difflib ratio of matching opcode lines."""
    if not a_lines and not b_lines:
        return 1.0
    return difflib.SequenceMatcher(None, a_lines, b_lines).ratio()


def signature_of(code: Bytecode, func: Function, strict: bool = True) -> Signature:
    """Behavioural signature; a crashlink bug becomes a reason, not an abort."""
    try:
        return signature(code, func, strict=strict)
    except Exception as exc:  # pragma: no cover - defensive against crashlink bugs
        return Signature(None, f"{type(exc).__name__}: {exc}")


def find_function(idx: SearchIndex, code: Bytecode, name: str) -> Optional[Function]:
    """Look up `name`: `f@N`/bare findex, exact full name, `$`-prefixed, or unique partial."""
    token = name[2:] if name.startswith("f@") else name
    if token.isdigit():
        findex = int(token)
        for func in code.functions:
            if func.findex.value == findex:
                return func
        return None
    for candidate in (name, name.lstrip("$"), f"${name.lstrip('$')}"):
        hits = idx._full.get(candidate)
        if hits and isinstance(hits[0], Function):
            return hits[0]
    partial = idx.find_partial(name) or idx.find_partial(name.lstrip("$"))
    funcs = [h for h in partial if isinstance(h, Function)]
    if len(funcs) == 1:
        return funcs[0]
    return None


def iter_common_names(a: SearchIndex, b: SearchIndex) -> List[str]:
    """Names present as functions in both images, sorted."""
    names = set()
    for name, funcs in a._full.items():
        if funcs and isinstance(funcs[0], Function) and name in b._full:
            other = b._full[name]
            if other and isinstance(other[0], Function):
                names.add(name)
    return sorted(names)


def diff_function(
    code_a: Bytecode,
    func_a: Function,
    code_b: Bytecode,
    func_b: Function,
    *,
    semantic: bool = False,
    context: int = 3,
) -> Tuple[str, str]:
    """Unified diff of one function pair. Returns (status, text).

    status is "exact", "equivalent", "different" or "unsupported"."""
    a_lines = func_asm_lines(code_a, func_a)
    b_lines = func_asm_lines(code_b, func_b)
    if canon(a_lines) == canon(b_lines):
        return "exact", ""
    if semantic:
        sig_a = signature_of(code_a, func_a)
        sig_b = signature_of(code_b, func_b)
        if sig_a.matches(sig_b):
            return "equivalent", ""
        if sig_a.digest is None or sig_b.digest is None:
            reasons = []
            if sig_a.digest is None:
                reasons.append(f"original: {sig_a.reason}")
            if sig_b.digest is None:
                reasons.append(f"recompiled: {sig_b.reason}")
            return "unsupported", "\n".join(reasons)
        text = "\n".join(
            difflib.unified_diff(
                explain(code_a, func_a).split("\n"),
                explain(code_b, func_b).split("\n"),
                fromfile="original",
                tofile="recompiled",
                lineterm="",
                n=context,
            )
        )
        return "different", text
    text = "\n".join(
        difflib.unified_diff(canon(a_lines), canon(b_lines), fromfile="a", tofile="b", lineterm="", n=context)
    )
    return "different", text


class CensusResult(TypedDict):
    buckets: Dict[Tuple[str, str], int]
    examples: Dict[Tuple[str, str], str]
    statuses: Dict[str, str]


def census(
    code_a: Bytecode,
    code_b: Bytecode,
    names: List[str],
    *,
    semantic: bool = False,
    min_score: float = 0.0,
) -> CensusResult:
    """Bucket every non-matching common function by its first differing op pair.

    Returns a dict with `buckets` (shape -> count), `examples` (shape -> name)
    and `statuses`. With `semantic`, buckets come from the first hunk of the
    `explain` diff instead of the opcode diff."""
    idx_a = SearchIndex.build(code_a)
    idx_b = SearchIndex.build(code_b)
    buckets: Dict[Tuple[str, str], int] = {}
    examples: Dict[Tuple[str, str], str] = {}
    statuses: Dict[str, str] = {}
    for name in names:
        fa = find_function(idx_a, code_a, name)
        fb = find_function(idx_b, code_b, name)
        if fa is None or fb is None:
            statuses[name] = "missing"
            continue
        a_lines = func_asm_lines(code_a, fa)
        b_lines = func_asm_lines(code_b, fb)
        s = score(a_lines, b_lines)
        if s >= 1.0:
            statuses[name] = "exact"
            continue
        if s < min_score:
            statuses[name] = "skipped"
            continue
        if semantic:
            try:
                ea = explain(code_a, fa).split("\n")
                eb = explain(code_b, fb).split("\n")
            except Exception:
                statuses[name] = "unsupported"
                continue
            sm = difflib.SequenceMatcher(None, ea, eb, autojunk=False)
            hunks = [t for t in sm.get_opcodes() if t[0] != "equal"]
            if not hunks:
                statuses[name] = "equivalent?"
                continue
            tag, i1, i2, j1, j2 = hunks[0]
            key = (_shape(ea[i1:i2]), _shape(eb[j1:j2]))
        else:
            ca, cb = canon(a_lines), canon(b_lines)
            i = 0
            while i < min(len(ca), len(cb)) and ca[i] == cb[i]:
                i += 1
            if i >= min(len(ca), len(cb)):
                statuses[name] = "length-only"
                continue
            key = (_shape([ca[i]]), _shape([cb[i]]))
        buckets[key] = buckets.get(key, 0) + 1
        examples.setdefault(key, name)
        statuses[name] = "partial"
    return {"buckets": buckets, "examples": examples, "statuses": statuses}


def _shape(lines: List[str]) -> str:
    """Generalise a diff line into a bucket key: registers, offsets and
    numbers blanked so one fix can be aimed at many functions."""
    out = []
    for line in lines:
        s = line.strip()
        s = re.sub(r"\br\d+\b", "r", s)
        s = re.sub(r"(?<![\w.])-?\d+(?:\.\d+)?(?![\w.])", "#", s)
        out.append(s[:100])
    return " | ".join(out) if out else "<none>"
