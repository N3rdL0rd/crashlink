"""Function-level bytecode diffing between two HashLink images.

`crashlink diff A.hl B.hl` compares same-named functions: first by resolved
opcode text (temporary registers canonicalised by first appearance), or
with `--semantic` by the behavioural signatures of
`crashlink.equivalence`, and `--census` buckets the remaining differences over
every non-matching function.
"""

from __future__ import annotations

import difflib
import re
from typing import Dict, List, Optional, Tuple, TypedDict

from .core import (
    Bytecode,
    Fun,
    Function,
    Reg,
    Regs,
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


def _fmt_operand(val: object, code: Bytecode) -> str:
    """Resolve a single opcode operand to its semantic value."""
    try:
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
            name = type_name(code, val.resolve(code))
            if name == "String" and val.value in code.initialized_globals:
                return f"global[{name}] {code.const_str(val.value)!r}"
            return f"global[{name}]"
        if isinstance(val, bytesRef):
            return repr(val.resolve(code))
    except Exception:
        pass
    return str(val)


def func_asm_lines(code: Bytecode, func: Function, *, canonical: bool = False) -> List[str]:
    """Resolve operands before formatting, without rewriting constants or jump offsets."""
    nparams = 0
    if canonical:
        typ = func.type.resolve(code).definition
        if isinstance(typ, Fun):
            nparams = len(typ.args)
    registers: Dict[int, str] = {}

    def reg(r: Reg) -> str:
        # Arguments are positional. Only local allocation is arbitrary.
        if not canonical or r.value < nparams:
            return f"r{r.value}"
        if r.value not in registers:
            registers[r.value] = f"R{len(registers)}"
        return registers[r.value]

    def operand(value: object) -> str:
        if isinstance(value, Reg):
            return reg(value)
        if isinstance(value, Regs):
            return "[" + ", ".join(map(reg, value.value)) + "]"
        return _fmt_operand(value, code)

    return [". ".join([op.op or "?", *map(operand, op.df.values())]) for op in func.ops]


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
        func = code.get_findex_map().get(int(token))
        return func if isinstance(func, Function) else None
    owner, dot, method = name.rpartition(".")
    pkg, sep, cls = owner.rpartition(".")
    static = pkg + sep + "$" + cls.lstrip("$") + dot + method
    for candidate in (name, static):
        hits = idx.find(candidate)
        if hits:
            return hits[0] if len(hits) == 1 and isinstance(hits[0], Function) else None
    partial = idx.find_partial(name) or idx.find_partial(name.lstrip("$"))
    funcs = [h for h in partial if isinstance(h, Function)]
    if len(funcs) == 1:
        return funcs[0]
    return None


def iter_common_names(a: SearchIndex, b: SearchIndex) -> List[str]:
    """Names present as functions in both images, sorted."""
    return sorted(
        name
        for name, funcs in a._full.items()
        if name != "<none>"
        and len(funcs) == 1
        and isinstance(funcs[0], Function)
        and len(other := b.find(name)) == 1
        and isinstance(other[0], Function)
    )


def _compare(code_a, fa, code_b, fb, a_lines, b_lines, semantic):
    same_listing = a_lines == b_lines
    if not semantic:
        return ("exact" if same_listing else "different"), ""
    # Identical text can hide different closure bodies, types or field bindings.
    left, right = signature_of(code_a, fa), signature_of(code_b, fb)
    if left.matches(right):
        return ("exact" if same_listing else "equivalent"), ""
    if not left or not right:
        reasons = [
            f"{label}: {sig.reason}" for label, sig in (("original", left), ("recompiled", right)) if not sig
        ]
        return "unsupported", "\n".join(reasons)
    return "different", f"signatures differ: {left.digest} != {right.digest}"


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
    a_lines = func_asm_lines(code_a, func_a, canonical=True)
    b_lines = func_asm_lines(code_b, func_b, canonical=True)
    status, detail = _compare(code_a, func_a, code_b, func_b, a_lines, b_lines, semantic)
    if status != "different":
        return status, detail
    if semantic:
        a_lines = explain(code_a, func_a).splitlines()
        b_lines = explain(code_b, func_b).splitlines()
    text = "\n".join(
        difflib.unified_diff(
            a_lines, b_lines, fromfile="original", tofile="recompiled", lineterm="", n=context
        )
    )
    return status, text or detail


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
    idx_a = code_a.search_index()
    idx_b = code_b.search_index()
    buckets: Dict[Tuple[str, str], int] = {}
    examples: Dict[Tuple[str, str], str] = {}
    statuses: Dict[str, str] = {}
    for name in names:
        fa = find_function(idx_a, code_a, name)
        fb = find_function(idx_b, code_b, name)
        if fa is None or fb is None:
            statuses[name] = "missing"
            continue
        a_lines = func_asm_lines(code_a, fa, canonical=True)
        b_lines = func_asm_lines(code_b, fb, canonical=True)
        if min_score and score(a_lines, b_lines) < min_score:
            statuses[name] = "skipped"
            continue
        status, _ = _compare(code_a, fa, code_b, fb, a_lines, b_lines, semantic)
        statuses[name] = status
        if status != "different":
            continue
        if semantic:
            a_lines = explain(code_a, fa).splitlines()
            b_lines = explain(code_b, fb).splitlines()
        i = next(
            (i for i, (a, b) in enumerate(zip(a_lines, b_lines)) if a != b), min(len(a_lines), len(b_lines))
        )
        key = (_shape(a_lines[i : i + 1]), _shape(b_lines[i : i + 1]))
        buckets[key] = buckets.get(key, 0) + 1
        examples.setdefault(key, name)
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
