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
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from crashlink import Bytecode
from crashlink.equivalence import Signature, signature

from .behavior import Execution, execute, resolve_hl_runtime, strip_runtime_banner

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
    runtime_differs: Optional[bool]
    runtime_detail: str = ""
    hl_a: Optional[Path] = None
    hl_b: Optional[Path] = None

    @property
    def ok(self) -> bool:
        return self.verdict == "ok"

    @property
    def verdict(self) -> str:
        if not self.sig_a or not self.sig_b:
            return "no-signature"
        if self.case.expect == "equiv" and not self.engine_equal:
            return "engine-miss"
        if self.runtime_differs is None:
            return "runtime-error" if self.runtime_detail else "not-run"
        if self.case.expect == "equiv":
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
            var p = {p};
            var q = {q};
            var x = fvals[(i2 ^ (i2 >> 7) ^ (i2 >> 15)) & 15];
            var y = fvals[(i3 ^ (i3 >> 7) ^ (i3 >> 15)) & 15];
            var o = new Box(i4);
            var arr = (i5 & 3) == 0 ? [i4, i5, i6] : [];
            var str = svals[((i6 ^ (i6 >> 7) ^ (i6 >> 15)) & 0x7FFFFFFF) % svals.length];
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
    bounded_inputs: bool = False,
) -> str:
    if nseeds <= 0:
        nseeds = int(os.environ.get("ORACLE_SEEDS", "200"))
    if nseeds <= 0:
        raise ValueError("ORACLE_SEEDS must be positive")
    return TEMPLATE.format(
        # The loop cases use these as trip counts. Bound the generated inputs,
        # not the function being compared.
        p="i0 % 101" if bounded_inputs else "i0",
        q="i1 % 103" if bounded_inputs else "i1",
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


def compile_source(source: str, directory: Path) -> Tuple[Optional[Path], str]:
    """Compile one self-contained Haxe module; returns (.hl path, error)."""
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "Main.hx").write_text(source, encoding="utf-8")
    target = directory / "program.hl"
    result = execute(
        ["haxe", "-cp", str(directory), "-main", "Main", "-dce", "no", "-hl", str(target)],
        str(directory),
        timeout=HL_TIMEOUT,
    )
    if result.error:
        return None, result.error
    if result.returncode != 0 or not target.exists():
        return None, (result.stderr or result.stdout).strip()[:2000]
    return target, ""


def run_program(hl: Path, args: List[str], timeout: float = RUN_TIMEOUT) -> Execution:
    """Run the oracle harness, keeping execution failure separate from program output."""
    runtime = resolve_hl_runtime()
    if runtime is None:
        return Execution(error="no HashLink runtime")
    hl = hl.resolve()
    result = execute([runtime, str(hl), *args], str(hl.parent), timeout)
    if result.error:
        return result
    if result.returncode != 0:
        result.error = f"HashLink exited with {result.returncode}: {(result.stderr or result.stdout)[:200]}"
        return result
    result.stdout = strip_runtime_banner(result.stdout)
    if not result.stdout:
        result.error = "no oracle observations"
    return result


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
            runtime_differs=None,
            runtime_detail=f"compile failed: {err_a or err_b}",
        )
    code_a, code_b = load_code(hl_a), load_code(hl_b)
    sig_a = func_signature(code_a, case.func)
    sig_b = func_signature(code_b, case.func)
    engine_equal = bool(sig_a) and sig_a.matches(sig_b)

    result = PairResult(case, sig_a, sig_b, engine_equal, None, hl_a=hl_a, hl_b=hl_b)
    if not sig_a or not sig_b:
        result.runtime_detail = f"signatures: {sig_a} vs {sig_b}"
    elif check_runtime and (engine_equal or case.expect == "diff"):
        a = run_program(hl_a, [])
        b = run_program(hl_b, [])
        if a.error or b.error:
            result.runtime_detail = f"execution failed: A={a.error!r} B={b.error!r}"
        elif a.stdout != b.stdout:
            result.runtime_differs = True
            result.runtime_detail = _first_diff(a.stdout, b.stdout)
        elif a.stderr != b.stderr:
            result.runtime_differs = True
            result.runtime_detail = f"stderr differs: {a.stderr[:200]!r} vs {b.stderr[:200]!r}"
        else:
            result.runtime_differs = False
    return result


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
