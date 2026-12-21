"""Runtime oracle for the behavioural-equivalence engine.

Compiles pairs of small Haxe programs, signs the target function with
`crashlink.equivalence`, and — when the engine calls the pair equivalent — runs both
programs under the real HashLink runtime on many deterministic pseudo-random inputs,
requiring identical observable behaviour (return value, exceptions, side-effect trace).

The same harness evaluates *near-identical but wrong* rewrites: pairs the engine must
distinguish. A wrong pair the engine calls equivalent AND that diverges at runtime is an
unsoundness in the engine; one it calls equivalent that agrees everywhere sampled is
reported as unproven (the normalisation may still be too strong).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from crashlink import Bytecode
from crashlink.equivalence import Signature, signature

from .behavior import resolve_hl_runtime

HL_TIMEOUT = 30.0
RUN_TIMEOUT = 10.0


@dataclass
class Case:
    """One pair of program variants to compare.

    `expect` is the engine verdict the case pins down: "equiv" pairs must have equal
    signatures and equal runtime behaviour; "diff" pairs must differ in signature and
    (so the negative is meaningful) diverge at runtime on at least one input.
    """

    id: str
    source_a: str
    source_b: str
    expect: str  # "equiv" | "diff"
    func: str = "$Main.f"
    note: str = ""


@dataclass
class PairResult:
    case: Case
    sig_a: Optional[Signature]
    sig_b: Optional[Signature]
    engine_equal: bool
    runtime_differs: bool
    runtime_detail: str = ""
    hl_a: Optional[Path] = None
    hl_b: Optional[Path] = None

    @property
    def ok(self) -> bool:
        if self.case.expect == "equiv":
            return self.engine_equal and not self.runtime_differs
        return not self.engine_equal and self.runtime_differs

    @property
    def verdict(self) -> str:
        if self.case.expect == "equiv":
            if not self.engine_equal:
                return "engine-miss"
            if self.runtime_differs:
                return "UNSOUND"
            return "ok"
        if self.engine_equal:
            return "UNSOUND" if self.runtime_differs else "unproven"
        return "ok" if self.runtime_differs else "weak-negative"


# ---------------------------------------------------------------------------
# Program template
# ---------------------------------------------------------------------------
#
# Every case shares one harness: `f` is called once per pseudo-random input derived
# from a seed, inside a try/catch, and the observable state (return value, exception,
# static `log` trace, `o.v`, `arr` contents) is printed per iteration. `main` loops
# over `ORACLE_SEEDS`-many seeds (default embedded below), so one process per program
# covers the whole input space.

TEMPLATE = """
{extra_top}
class Box {{ public var v:Int; public function new(v:Int) {{ this.v = v; }} }}
class Main {{
    static var log:Array<Int> = [];
    @:keep static function a(x:Int):Int {{ log.push(x); return x; }}
    @:keep static function b(x:Int):Int {{ log.push(-x); return x; }}
{extra}
    @:keep static function f({params}):{ret} {{
{body}
    }}
{extra_after}
    static function main() {{
        var nseeds = Std.parseInt(Sys.args()[0] ?? "{nseeds}") ?? {nseeds};
        var fvals:Array<Float> = [0.0, -0.0, 1.5, -2.5, 0.1, -0.1, 1e300, -1e300,
            3.141592653589793, 2.718281828459045, 1.0 / 0.0, -1.0 / 0.0, 0.0 / 0.0, 1e-300, -1e-300, 123456.789];
        var svals:Array<String> = ["", "a", "abc", "x,y", "0", "-1", "1.5", "NaN", "null", " "];
        for (seed in 0...nseeds) {{
            var s = seed * 1103515245 + 12345;
            var i0 = s; s = s * 1103515245 + 12345;
            var i1 = s; s = s * 1103515245 + 12345;
            var i2 = s; s = s * 1103515245 + 12345;
            var i3 = s; s = s * 1103515245 + 12345;
            var i4 = s; s = s * 1103515245 + 12345;
            var i5 = s; s = s * 1103515245 + 12345;
            var i6 = s; s = s * 1103515245 + 12345;
            var i7 = s; s = s * 1103515245 + 12345;
            var p = i0;
            var q = i1;
            var x = fvals[(i2 ^ (i2 >> 7) ^ (i2 >> 15)) & 15];
            var y = fvals[(i3 ^ (i3 >> 7) ^ (i3 >> 15)) & 15];
            var o = new Box(i4);
            var arr = (i5 & 3) == 0 ? [i4, i5, i6] : [];
            var str = svals[(i6 ^ (i6 >> 7) ^ (i6 >> 15)) & 15];
            var dyn:Dynamic = (i7 & 7) == 0 ? null : ((i7 & 15) == 1 ? new Box(i7) : i7);
            var nul:Null<Int> = (i7 & 1) == 0 ? null : i7;
            log = [];
            var shown = "";
            try {{
                var r = f(p, q, x, y, o, arr, str, dyn, nul);
                shown = {show};
            }} catch (e:Dynamic) {{
                shown = "EXC:" + Std.string(e);
            }}
            Sys.println(shown + "|" + log.join(",") + "|" + o.v + "|" + arr.join(","));
        }}
    }}
}}
"""

PARAMS = "p:Int, q:Int, x:Float, y:Float, o:Box, arr:Array<Int>, s:String, d:Dynamic, u:Null<Int>"

SHOWS = {
    "Int": "Std.string(r)",
    "Float": 'Std.string(r) + "/" + Std.string(1 / r)',
    "Bool": "Std.string(r)",
    "String": "r",
}


def program_source(
    body: str,
    *,
    ret: str = "Int",
    params: str = PARAMS,
    extra: str = "",
    extra_after: str = "",
    extra_top: str = "",
    nseeds: int = 0,
) -> str:
    if nseeds <= 0:
        nseeds = int(os.environ.get("ORACLE_SEEDS", "200"))
    return TEMPLATE.format(
        params=params,
        ret=ret,
        body=body,
        extra=extra,
        extra_after=extra_after,
        extra_top=extra_top,
        nseeds=nseeds,
        show=SHOWS.get(ret, "Std.string(r)"),
    )


# ---------------------------------------------------------------------------
# Compile / run / sign
# ---------------------------------------------------------------------------


def _haxe() -> Optional[str]:
    return shutil.which("haxe")


def compile_source(source: str, directory: Path) -> Tuple[Optional[Path], str]:
    """Compile one self-contained Haxe module; returns (.hl path, error)."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "Main.hx").write_text(source, encoding="utf-8")
    target = directory / "program.hl"
    result = subprocess.run(
        ["haxe", "-cp", str(directory), "-main", "Main", "-dce", "no", "-hl", str(target)],
        capture_output=True,
        text=True,
        timeout=HL_TIMEOUT,
    )
    if result.returncode != 0 or not target.exists():
        return None, (result.stderr or result.stdout).strip()[:2000]
    return target, ""


def run_program(hl: Path, args: List[str], timeout: float = RUN_TIMEOUT) -> Tuple[str, str]:
    """Run `hl program.hl args...`; returns (stdout, stderr_or_error)."""
    runtime = resolve_hl_runtime()
    if runtime is None:
        return "", "no HashLink runtime"
    try:
        result = subprocess.run(
            [runtime, str(hl), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return "", f"timeout after {timeout}s"
    # The hlmod runtime prints `[hlmod] ...` banner/progress lines on stdout that
    # differ between runs (hashes, proxy generation); strip them from the compared
    # output. Program output never starts with that marker.
    out = "\n".join(line for line in result.stdout.splitlines() if not line.startswith("[hlmod]"))
    err = "\n".join(line for line in result.stderr.splitlines() if not line.startswith("[hlmod]"))
    return out, err


def load_code(hl: Path) -> Bytecode:
    return Bytecode.from_path(str(hl))


def func_signature(code: Bytecode, name: str) -> Signature:
    func = next((f for f in code.functions if code.full_func_name(f) == name), None)
    if func is None:
        return Signature(None, f"no function {name}")
    return signature(code, func)


# ---------------------------------------------------------------------------
# Case evaluation
# ---------------------------------------------------------------------------


def evaluate(
    case: Case,
    workdir: Path,
    *,
    check_runtime: bool = True,
) -> PairResult:
    """Compile, sign and (for engine-equal pairs) differentially run one case."""
    dir_a = workdir / f"{case.id}-a"
    dir_b = workdir / f"{case.id}-b"
    hl_a, err_a = compile_source(case.source_a, dir_a)
    hl_b, err_b = compile_source(case.source_b, dir_b)
    if hl_a is None or hl_b is None:
        return PairResult(
            case,
            Signature(None, err_a),
            Signature(None, err_b),
            engine_equal=False,
            runtime_differs=False,
            runtime_detail=f"compile failed: {err_a or err_b}",
        )
    code_a, code_b = load_code(hl_a), load_code(hl_b)
    sig_a = func_signature(code_a, case.func)
    sig_b = func_signature(code_b, case.func)
    engine_equal = bool(sig_a) and sig_a.matches(sig_b)

    runtime_differs = False
    detail = ""
    if check_runtime and engine_equal:
        out_a, err_a2 = run_program(hl_a, [])
        out_b, err_b2 = run_program(hl_b, [])
        if out_a != out_b:
            runtime_differs = True
            detail = _first_diff(out_a, out_b)
        elif (err_a2 or err_b2) and err_a2 != err_b2:
            runtime_differs = True
            detail = f"stderr differs: {err_a2[:200]!r} vs {err_b2[:200]!r}"
    elif check_runtime and case.expect == "diff" and not engine_equal:
        # Still sample runtime: a diff pair that never diverges is a weak negative.
        out_a, _ = run_program(hl_a, [])
        out_b, _ = run_program(hl_b, [])
        runtime_differs = out_a != out_b
        if not runtime_differs:
            detail = "no runtime divergence observed"
    return PairResult(case, sig_a, sig_b, engine_equal, runtime_differs, detail, hl_a, hl_b)


def _first_diff(a: str, b: str) -> str:
    la, lb = a.splitlines(), b.splitlines()
    for i, (x, y) in enumerate(zip(la, lb)):
        if x != y:
            return f"line {i}: {x[:160]!r} vs {y[:160]!r}"
    return f"length differs: {len(la)} vs {len(lb)} lines"


def report(results: List[PairResult]) -> str:
    lines = []
    counts: Dict[str, int] = {}
    for r in results:
        counts[r.verdict] = counts.get(r.verdict, 0) + 1
        mark = {
            "ok": "PASS",
            "UNSOUND": "FAIL",
            "engine-miss": "MISS",
            "unproven": "UNPROVEN",
            "weak-negative": "WEAK",
        }.get(r.verdict, r.verdict)
        lines.append(
            f"[{mark}] {r.case.id} ({r.case.expect}): engine_equal={r.engine_equal} "
            f"runtime_differs={r.runtime_differs} {r.runtime_detail}"
        )
    lines.append("summary: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return "\n".join(lines)
