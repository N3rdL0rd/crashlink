"""Round-trip corpus: one toy Haxe program per decompiler idiom.

Each program in `crashtest/idioms/` is compiled with Haxe, decompiled by
crashlink's project exporter, recompiled, and compared three ways:

- opcodes: every user function's resolved opcode listing must be identical;
- equivalence: `crashlink.equivalence.equivalent` must hold per function;
- behaviour: both images run under HashLink and must print the same thing
  (skipped, not failed, when no runtime is available).

`crashtest idioms` prints a per-idiom table and writes a JSON report; the
committed baseline in `crashtest/idioms/baseline.json` lets `pytest` catch
regressions caused by decompiler or engine changes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from crashlink.core import Bytecode
from crashlink import disasm, project
from crashlink.equivalence import equivalent

from .behavior import compare_programs, resolve_hl_runtime
from .run import to_asm_resolved

IDIOMS_DIR = Path(__file__).resolve().parent / "idioms"
BASELINE_PATH = IDIOMS_DIR / "baseline.json"

_HAXE_TIMEOUT = 60.0


# ---------------------------------------------------------------------------
# toolchain


@dataclass(frozen=True)
class HaxeTool:
    """A usable `haxe` invocation: binary plus environment additions."""

    argv0: str
    env: Dict[str, str]
    version: str
    haxe_version: Tuple[int, int]

    def command(self, *args: str) -> List[str]:
        return [self.argv0, *args]


def _haxe_env(tool: HaxeTool) -> Dict[str, str]:
    env = dict(os.environ)
    env.update(tool.env)
    return env


def resolve_haxe(spec: Optional[str] = None) -> Optional[HaxeTool]:
    """Find a Haxe compiler.

    `spec` may name a toolchain directory (containing `haxe` and `std/`, as in
    DeadCellsDecomp's haxe-4.0.5) or a `haxe` binary. With no spec, `haxe` on
    PATH is used. Returns None when nothing usable is found.
    """
    candidates: List[Tuple[str, Dict[str, str]]] = []
    if spec:
        p = Path(spec).expanduser()
        if p.exists():
            p = p.resolve()
        if p.is_dir():
            binary = p / "haxe"
            env = {}
            if (p / "std").is_dir():
                env["HAXE_STD_PATH"] = str(p / "std")
            env["PATH"] = str(p) + os.pathsep + os.environ.get("PATH", "")
            candidates.append((str(binary), env))
        else:
            candidates.append((str(p), {}))
    else:
        found = shutil.which("haxe")
        if found:
            candidates.append((found, {}))
    for argv0, env in candidates:
        try:
            out = subprocess.run(
                [argv0, "-version"],
                capture_output=True,
                text=True,
                timeout=15,
                env=_haxe_env(HaxeTool(argv0, env, "", (0, 0))),
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if out.returncode or not (out.stdout or out.stderr).strip():
            continue
        version = (out.stdout or out.stderr).strip().splitlines()[0].strip()
        m = re.search(r"(\d+)\.(\d+)", version)
        if not m:
            continue
        return HaxeTool(argv0, env, version, (int(m.group(1)), int(m.group(2))))
    return None


# ---------------------------------------------------------------------------
# idiom discovery


@dataclass(frozen=True)
class Idiom:
    rel: str  # path relative to the idioms dir, e.g. "pkg/Foo.hx" or "Foo.hx"
    source: Path
    package: str
    class_name: str
    slug: str  # report key: rel without .hx, "/" -> "."

    @property
    def main(self) -> str:
        return f"{self.package}.{self.class_name}" if self.package else self.class_name


def _camel(stem: str) -> str:
    return "".join(w[:1].upper() + w[1:] for w in stem.split("_"))


def discover_idioms(root: Path = IDIOMS_DIR) -> List[Idiom]:
    idioms = []
    for path in sorted(root.rglob("*.hx")):
        text = path.read_text(encoding="utf-8")
        pkg_m = re.search(r"(?m)^package\s+([\w.]+)\s*;", text)
        package = pkg_m.group(1) if pkg_m else ""
        rel = path.relative_to(root).as_posix()
        stem = path.stem
        # The entry class is the file's stem in CamelCase; verify a class by
        # that name exists so a stray helper file cannot silently become an
        # idiom with the wrong main.
        class_name = _camel(stem)
        if not re.search(rf"(?m)^\s*(?:private\s+)?class\s+{re.escape(class_name)}\b", text):
            # Fall back to the class that owns `static function main`.
            m = re.search(
                r"(?m)^\s*class\s+(\w+)[^\n]*\{(?:(?!^\s*class\s).)*?static\s+function\s+main", text, re.S
            )
            if m:
                class_name = m.group(1)
        idioms.append(
            Idiom(
                rel=rel,
                source=path,
                package=package,
                class_name=class_name,
                slug=rel[: -len(".hx")].replace("/", "."),
            )
        )
    return idioms


# ---------------------------------------------------------------------------
# per-idiom evaluation


@dataclass
class IdiomResult:
    slug: str
    rel: str
    main: str
    compile_ok: bool = False
    decompile_ok: bool = False
    recompile_ok: bool = False
    behavior: Optional[bool] = None  # None = no runtime / not run
    behavior_error: Optional[str] = None
    functions: int = 0
    missing: int = 0  # user functions absent from the recompiled image
    exact: int = 0
    equivalent_count: int = 0
    error: Optional[str] = None
    first_diff: Optional[str] = None
    elapsed: float = 0.0

    @property
    def score(self) -> int:
        """Checks passed: recompile + behaviour + per-function equivalence."""
        s = int(self.recompile_ok)
        if self.behavior is True:
            s += 1
        if self.functions and self.equivalent_count == self.functions and self.missing == 0:
            s += 1
        if self.exact == self.functions and self.functions:
            s += 1
        return s

    def to_json(self) -> Dict[str, Any]:
        return {
            "slug": self.slug,
            "rel": self.rel,
            "main": self.main,
            "compile_ok": self.compile_ok,
            "decompile_ok": self.decompile_ok,
            "recompile_ok": self.recompile_ok,
            "behavior": self.behavior,
            "behavior_error": self.behavior_error,
            "functions": self.functions,
            "missing": self.missing,
            "exact": self.exact,
            "equivalent": self.equivalent_count,
            "score": self.score,
            "error": self.error,
            "first_diff": self.first_diff,
            "elapsed": round(self.elapsed, 3),
        }

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "IdiomResult":
        r = cls(slug=data["slug"], rel=data["rel"], main=data["main"])
        for k in (
            "compile_ok",
            "decompile_ok",
            "recompile_ok",
            "behavior",
            "behavior_error",
            "functions",
            "missing",
            "exact",
            "equivalent_count",
            "error",
            "first_diff",
            "elapsed",
        ):
            setattr(r, k, data.get("equivalent" if k == "equivalent_count" else k))
        return r


def _user_functions(code: Bytecode) -> Dict[str, Any]:
    """full_name -> Function for every non-std function in the image."""
    return {code.full_func_name(f): f for f in code.functions if not disasm.is_std(code, f)}


def _compile_source(tool: HaxeTool, idiom: Idiom, hl_path: Path, classpath: Path) -> Tuple[bool, str]:
    env = _haxe_env(tool)
    try:
        r = subprocess.run(
            tool.command("-cp", str(classpath), "-main", idiom.main, "-hl", str(hl_path)),
            capture_output=True,
            text=True,
            timeout=_HAXE_TIMEOUT,
            env=env,
            cwd=str(classpath),
        )
    except subprocess.TimeoutExpired:
        return False, "haxe compile timed out"
    if r.returncode != 0:
        return False, (r.stderr or r.stdout).strip()[:500]
    return True, ""


def _rebuild_project(tool: HaxeTool, proj: Path) -> Tuple[bool, str]:
    env = _haxe_env(tool)
    try:
        r = subprocess.run(
            tool.command("build.hxml"),
            capture_output=True,
            text=True,
            timeout=_HAXE_TIMEOUT,
            env=env,
            cwd=str(proj),
        )
    except subprocess.TimeoutExpired:
        return False, "project rebuild timed out"
    if r.returncode != 0:
        return False, (r.stderr or r.stdout).strip()[:500]
    return True, ""


def evaluate_idiom(
    idiom: Idiom,
    tool: HaxeTool,
    work_root: Path,
    runtime: Optional[str],
    haxe_version: Tuple[int, int] = (4, 3),
    classpath: Path = IDIOMS_DIR,
) -> IdiomResult:
    """Compile, decompile, recompile and compare one idiom. Runs in a worker."""
    start = time.monotonic()
    result = IdiomResult(slug=idiom.slug, rel=idiom.rel, main=idiom.main)
    work = work_root / idiom.slug.replace(".", "_")
    work.mkdir(parents=True, exist_ok=True)
    try:
        orig_hl = work / "orig.hl"
        ok, err = _compile_source(tool, idiom, orig_hl, classpath)
        result.compile_ok = ok
        if not ok:
            result.error = f"compile: {err}"
            return result
        try:
            orig_code = Bytecode.from_path(str(orig_hl))
        except Exception as exc:  # noqa: BLE001
            result.error = f"load original: {exc}"
            return result

        try:
            files = project.export(orig_code, haxe_version=haxe_version)
            result.decompile_ok = True
        except Exception as exc:  # noqa: BLE001
            result.error = f"decompile: {type(exc).__name__}: {exc}"
            return result

        proj = work / "project"
        project.write(str(proj), files)
        ok, err = _rebuild_project(tool, proj)
        result.recompile_ok = ok
        if not ok:
            result.error = f"recompile: {err}"
            # Still score what we can: no image to compare.
            return result

        recomp_hl = proj / "out.hl"
        try:
            recomp_code = Bytecode.from_path(str(recomp_hl))
        except Exception as exc:  # noqa: BLE001
            result.error = f"load recompiled: {exc}"
            return result

        # behaviour first: it is the ground truth the opcode metrics support.
        if runtime:
            try:
                comp = compare_programs(orig_hl, recomp_hl, idiom.class_name, timeout=10.0, runtime=runtime)
                result.behavior = comp.passed
                if not comp.passed:
                    result.behavior_error = comp.error or "behavior differs"
            except Exception as exc:  # noqa: BLE001
                result.behavior = False
                result.behavior_error = f"{type(exc).__name__}: {exc}"

        orig_funcs = _user_functions(orig_code)
        recomp_funcs = _user_functions(recomp_code)
        result.functions = len(orig_funcs)
        first_diff: Optional[str] = None
        for name, of in orig_funcs.items():
            rf = recomp_funcs.get(name)
            if rf is None:
                result.missing += 1
                if first_diff is None:
                    first_diff = f"{name}: missing in recompiled image"
                continue
            orig_asm = to_asm_resolved(of, orig_code)
            recomp_asm = to_asm_resolved(rf, recomp_code)
            if orig_asm == recomp_asm:
                result.exact += 1
            try:
                is_equiv = equivalent(orig_code, of, recomp_code, rf)
            except Exception:  # noqa: BLE001 - signature failure counts as not equivalent
                is_equiv = False
            if is_equiv:
                result.equivalent_count += 1
            if first_diff is None and not is_equiv:
                o = orig_asm.splitlines()
                r = recomp_asm.splitlines()
                first_diff = (
                    f"{name}: first opcode diff\n"
                    + "\n".join(f"  orig: {a}\n  recomp: {b}" for a, b in zip(o, r) if a != b)[:800]
                )
                if len(o) != len(r):
                    first_diff += f"\n  (op counts {len(o)} vs {len(r)})"
        result.first_diff = first_diff
        return result
    except Exception as exc:  # noqa: BLE001 - a worker must always return a result
        result.error = f"{type(exc).__name__}: {exc}"
        return result
    finally:
        result.elapsed = time.monotonic() - start


# ---------------------------------------------------------------------------
# corpus runner + report


def run_corpus(
    idioms: Optional[List[Idiom]] = None,
    tool: Optional[HaxeTool] = None,
    jobs: int = 0,
    root: Path = IDIOMS_DIR,
    runtime: Optional[str] = None,
    work_root: Optional[Path] = None,
) -> Tuple[List[IdiomResult], HaxeTool]:
    """Evaluate every idiom (or the given subset); returns (results, tool)."""
    if idioms is None:
        idioms = discover_idioms(root)
    if tool is None:
        tool = resolve_haxe()
        if tool is None:
            raise RuntimeError("no haxe compiler found (set --haxe or PATH)")
    if jobs <= 0:
        jobs = min(8, os.cpu_count() or 4)
    if work_root is None:
        with tempfile.TemporaryDirectory(prefix="crashtest-idioms-") as tmp:
            return run_corpus(idioms, tool, jobs, root, runtime, Path(tmp))
    work_root.mkdir(parents=True, exist_ok=True)

    # `project.export` takes the compiler's feature level: `??` needs 4.3,
    # `Std.isOfType` 4.2. Anything older gets the 4.0-compatible spelling.
    if tool.haxe_version >= (4, 3):
        haxe_version: Tuple[int, int] = (4, 3)
    elif tool.haxe_version >= (4, 2):
        haxe_version = (4, 2)
    else:
        haxe_version = (4, 0)

    results: List[IdiomResult] = []
    if jobs <= 1 or len(idioms) == 1:
        for idiom in idioms:
            results.append(evaluate_idiom(idiom, tool, work_root, runtime, haxe_version, root))
    else:
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            futs = [
                pool.submit(evaluate_idiom, idiom, tool, work_root, runtime, haxe_version, root)
                for idiom in idioms
            ]
            for fut in futs:
                results.append(fut.result())
    results.sort(key=lambda r: r.slug)
    return results, tool


def _pct(num: int, den: int) -> str:
    return f"{100.0 * num / den:5.1f}%" if den else "  n/a"


def render_report(results: List[IdiomResult], tool: HaxeTool, runtime: Optional[str]) -> str:
    """Human-readable per-idiom table."""
    lines = [
        f"idioms corpus — haxe {tool.version} — runtime: {runtime or 'none (behavior skipped)'}",
        f"{'idiom':38} {'cmp':3} {'dec':3} {'re':3} {'beh':4} {'func':>4} {'exact':>5} {'equiv':>5}  notes",
    ]
    total_funcs = total_exact = total_equiv = 0
    ok = 0
    for r in results:
        total_funcs += r.functions
        total_exact += r.exact
        total_equiv += r.equivalent_count
        good = r.recompile_ok and r.behavior is not False and not r.error
        ok += int(good)
        beh = "skip" if r.behavior is None else ("ok" if r.behavior else "DIFF")
        note = r.error or (r.behavior_error or "") or ""
        if r.first_diff and not good:
            note = (note + " | " if note else "") + r.first_diff.splitlines()[0]
        lines.append(
            f"{r.slug:38} {str(r.compile_ok)[0]:>3} {str(r.decompile_ok)[0]:>3} "
            f"{str(r.recompile_ok)[0]:>3} {beh:>4} {r.functions:>4} "
            f"{_pct(r.exact, r.functions):>5} {_pct(r.equivalent_count, r.functions):>5}  {note[:90]}"
        )
    lines.append(
        f"{'TOTAL':38} {'':3} {'':3} {'':3} {'':4} {total_funcs:>4} "
        f"{_pct(total_exact, total_funcs):>5} {_pct(total_equiv, total_funcs):>5}  "
        f"{ok}/{len(results)} idioms fully passing"
    )
    return "\n".join(lines)


def report_json(results: List[IdiomResult], tool: HaxeTool, runtime: Optional[str]) -> Dict[str, Any]:
    return {
        "haxe": tool.version,
        "haxe_argv0": tool.argv0,
        "runtime": runtime,
        "idioms": [r.to_json() for r in results],
    }


# ---------------------------------------------------------------------------
# baseline / regression

# Fields whose improvement counts as progress; a True->False or decrease is a
# regression. `behavior` is tri-state: only True->False regresses.
_REGRESS_FIELDS = ("compile_ok", "decompile_ok", "recompile_ok")


def regressions(current: List[IdiomResult], baseline: List[IdiomResult]) -> List[str]:
    """Describe every way `current` is worse than `baseline`."""
    base = {r.slug: r for r in baseline}
    problems: List[str] = []
    for r in current:
        b = base.get(r.slug)
        if b is None:
            problems.append(f"{r.slug}: new idiom not in baseline (regenerate with --update-baseline)")
            continue
        for f in _REGRESS_FIELDS:
            if getattr(b, f) and not getattr(r, f):
                problems.append(f"{r.slug}: {f} regressed True -> False")
        if b.behavior is True and r.behavior is False:
            problems.append(f"{r.slug}: behavior regressed pass -> fail ({r.behavior_error or r.error})")
        if b.error is None and r.error is not None and b.recompile_ok == r.recompile_ok:
            # An error where the baseline had none (and recompilation outcome is
            # unchanged) means a new crash in decompile/compare.
            problems.append(f"{r.slug}: new error {r.error}")
        for f in ("exact", "equivalent_count"):
            if getattr(r, f) < getattr(b, f):
                problems.append(f"{r.slug}: {f} dropped {getattr(b, f)} -> {getattr(r, f)}")
        if r.missing > b.missing:
            problems.append(f"{r.slug}: missing functions {b.missing} -> {r.missing}")
    for slug in sorted(base.keys() - {r.slug for r in current}):
        problems.append(f"{slug}: idiom removed from corpus")
    return problems


def load_baseline(path: Path = BASELINE_PATH) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_bytes())


def baseline_results(data: Dict[str, Any], version: Optional[str] = None) -> List[IdiomResult]:
    """Baseline entries for one haxe version (or the only recorded one)."""
    versions = data.get("versions", {})
    if version and version in versions:
        return [IdiomResult.from_json(d) for d in versions[version]["idioms"]]
    if version is None and len(versions) == 1:
        return [IdiomResult.from_json(d) for d in next(iter(versions.values()))["idioms"]]
    return []


def save_baseline(
    results: List[IdiomResult],
    tool: HaxeTool,
    runtime: Optional[str],
    path: Path = BASELINE_PATH,
) -> None:
    data = load_baseline(path)
    versions = data.setdefault("versions", {})
    versions[tool.version] = {
        "haxe": tool.version,
        "runtime": Path(runtime).name if runtime else None,
        "idioms": [r.to_json() for r in results],
    }
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# CLI


def add_parser(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("idioms", help="Round-trip corpus: one toy program per idiom")
    p.add_argument("--haxe", help="haxe binary or toolchain dir (default: haxe on PATH)")
    p.add_argument("-j", "--jobs", type=int, default=0, help="parallel workers (default: min(8, cpus))")
    p.add_argument("--filter", "-k", help="only idioms whose slug contains this")
    p.add_argument("--list", action="store_true", help="list idioms and exit")
    p.add_argument("--out", type=Path, help="write the JSON report here")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="exit 1 on regression vs baseline")
    mode.add_argument("--update-baseline", action="store_true", help="record results as the baseline")
    p.add_argument("--baseline", type=Path, default=BASELINE_PATH)
    p.add_argument("--no-runtime", action="store_true", help="skip HashLink behaviour checks")


def main(args: argparse.Namespace) -> int:
    idioms = discover_idioms()
    if args.filter:
        idioms = [i for i in idioms if args.filter in i.slug]
    if not idioms or (args.filter and args.update_baseline):
        print("Select at least one idiom; baseline updates require the entire corpus", file=sys.stderr)
        return 2
    if args.list:
        for i in idioms:
            print(f"{i.slug:40} {i.rel}  main={i.main}")
        print(f"{len(idioms)} idioms")
        return 0
    tool = resolve_haxe(args.haxe)
    if tool is None:
        print("no haxe compiler found", file=sys.stderr)
        return 2
    runtime = None if args.no_runtime else resolve_hl_runtime()
    print(f"haxe {tool.version} ({tool.argv0}); runtime: {runtime or 'none'}", file=sys.stderr)
    results, tool = run_corpus(idioms=idioms, tool=tool, jobs=args.jobs, runtime=runtime)
    print(render_report(results, tool, runtime))
    report = report_json(results, tool, runtime)
    if args.out:
        args.out.write_text(json.dumps(report, indent=1) + "\n")
        print(f"\nreport: {args.out}", file=sys.stderr)
    if args.update_baseline:
        save_baseline(results, tool, runtime, args.baseline)
        print(f"baseline updated: {args.baseline}", file=sys.stderr)
    if args.check:
        data = load_baseline(args.baseline)
        base = baseline_results(data, tool.version)
        if not base:
            print(
                f"no baseline for haxe {tool.version} in {args.baseline}; run with --update-baseline first",
                file=sys.stderr,
            )
            return 2
        if args.filter:
            base = [r for r in base if args.filter in r.slug]
        problems = regressions(results, base)
        if problems:
            print("\nREGRESSIONS vs baseline:")
            for p in problems:
                print(f"  {p}")
            return 1
        print("\nno regressions vs baseline")
    return 0
