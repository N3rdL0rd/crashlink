"""Per-function / per-class A/B splice harness for emission changes.

For each class in a fixed sample, two crashlink source trees (A = baseline,
B = candidate) each decompile every function the *curated* class file defines,
the pseudo-Haxe is spliced into that file, the class is compiled against
dependency stubs (DeadCellsDecomp tools/stub_build.py machinery, imported by
path inside the worker), and every function is scored against the original
image with opcode similarity + behavioural signatures (the same EXACT /
EQUIVALENT / partial / missing / compile-error classification the project
uses).

Nothing here imports crashlink or DeadCellsDecomp modules: all bytecode work
happens in worker subprocesses (`crashtest._splice_worker`) whose PYTHONPATH
selects the crashlink tree, so the harness itself is tree- and
project-agnostic. The Dead Cells specifics (stub_build import path, haxe
toolchain env, src roots) are only used when --backend dc.

Usage (Dead Cells):

    python -m crashtest splice \
        --tree-a /mnt/storage/improve/Splice-base \
        --tree-b /mnt/storage/improve/int \
        --dc-root /mnt/storage/improve/Splice-dc \
        --original /home/nerd/code/DeadCellsDecomp/hlboot.dat \
        --workdir /mnt/storage/improve/Splice/work \
        --sample random --n 120 --seed 1

    # second sample targeted at the emission-change families:
    python -m crashtest splice ... --sample families

    # named classes instead of a sample:
    python -m crashtest splice ... --classes en.Caltrop tool.CPoint level.LevelMap

All heavy steps (image loads ~2-3 GB) run under /mnt/storage/improve/heavy when
it exists; haxe compiles go through the project's haxe_guard.sh with
HAXE_GUARD_SLOTS (default 4).
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ._splice_worker import (
    find_function_span,
    parse_target_name,
    splice_method,
)

WORKER = Path(__file__).resolve().parent / "_splice_worker.py"
HEAVY = "/mnt/storage/improve/heavy"
DEFAULT_HAXE_HOME = "/home/nerd/code/dcDecomp/toolchain/haxe-4.0.5"

PACKAGE_RE = re.compile(r"(?m)^\s*package\s+([\w.]+)\s*;")
TYPE_DECL_RE = re.compile(
    r"(?m)^(?:@[:\w]+(?:\([^)]*\))?\s*)*(?:public\s+|private\s+|final\s+|extern\s+)*"
    r"(class|enum|abstract|typedef|interface)\s+(\w+)"
)

# Status ranks for A/B comparison. matched (exact/equivalent) share the top
# rank so exact<->equivalent flips are not regressions.
STATUS_RANK = {
    "compile-error": 0,
    "no-pseudo": 0,
    "missing": 1,
    "partial": 2,
    "equivalent": 3,
    "exact": 3,
}
PARTIAL = "partial"


def eprint(*args) -> None:
    print(*args, file=sys.stderr, flush=True)


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def tree_rev(path: str) -> str:
    r = sh(["git", "-C", path, "rev-parse", "HEAD"])
    rev = r.stdout.strip() if r.returncode == 0 else "unknown"
    dirty = sh(["git", "-C", path, "status", "--porcelain"]).stdout.strip()
    return rev + ("+dirty" if dirty else "")


class Worker:
    """One persistent worker subprocess (JSON-lines protocol)."""

    def __init__(
        self,
        role: str,
        original: str,
        tree: str | None,
        dc_tools: str | None,
        haxe_home: str | None,
        cwd: str,
    ):
        self.role = role
        env = dict(os.environ)
        if tree:
            env["PYTHONPATH"] = tree + os.pathsep + env.get("PYTHONPATH", "")
        env.setdefault("HAXE_GUARD_SLOTS", "4")
        cmd = [sys.executable, str(WORKER), "--role", role, "--original", original]
        if dc_tools:
            cmd += ["--dc-tools", dc_tools]
        if haxe_home:
            cmd += ["--haxe-home", haxe_home]
        argv = [HEAVY] + cmd if os.path.exists(HEAVY) else cmd
        log_dir = Path(cwd) / "worker-logs"
        log_dir.mkdir(exist_ok=True)
        self._log_path = log_dir / f"{role}-{os.getpid()}-{id(self) % 9999}.log"
        self._err = open(self._log_path, "w")
        self.proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._err,
            text=True,
            env=env,
            cwd=cwd,
            bufsize=1,
        )
        self.alive = True

    def request(self, req: dict) -> dict:
        if not self.alive:
            raise RuntimeError(f"worker {self.role} is dead")
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(json.dumps(req) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            self.alive = False
            raise RuntimeError(f"worker {self.role} died (rc={self.proc.poll()})")
        resp = json.loads(line)
        if not resp.get("ok", True):
            raise RuntimeError(f"worker {self.role} error: {resp.get('error')}")
        return resp

    def close(self):
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()
        try:
            self._err.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Source scanning
# ---------------------------------------------------------------------------


def scan_sources(root: Path) -> dict[str, dict]:
    """classpath-rel path -> {abspath, package, types, text}."""
    out = {}
    for path in sorted(root.rglob("*.hx")):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rel = path.relative_to(root).as_posix()
        pkg_m = PACKAGE_RE.search(text)
        pkg = pkg_m.group(1) if pkg_m else ""
        types = [(k, n) for k, n in TYPE_DECL_RE.findall(text)]
        out[rel] = {
            "abspath": str(path),
            "package": pkg,
            "types": types,
            "text": text,
        }
    return out


def owner_fqns(info: dict, rel: str) -> list[str]:
    """Candidate bytecode owner names for the types declared in a file."""
    pkg = info["package"]
    stem = Path(rel).stem
    module = f"{pkg}.{stem}" if pkg else stem
    fqns = [module]
    for kind, name in info["types"]:
        if kind == "typedef" or name == stem:
            continue
        fqns.append(f"{module}.{name}")
        if pkg:
            fqns.append(f"{pkg}._{stem}.{name}")
            fqns.append(f"{pkg}.{stem}.{name}")
    return fqns


def owner_key(name: str) -> str:
    """Normalise a bytecode function name's owner for set membership."""
    bare = name[1:] if name.startswith("$") else name
    return bare.rpartition(".")[0]


def owner_variants(owner: str) -> set[str]:
    return {
        owner,
        owner.replace("._", "."),
        re.sub(r"\._", ".", owner),
        owner.replace("$", ""),
        owner.replace("$", "").replace("._", "."),
    }


FAMILY_PATTERNS = {
    "typed-arrays": re.compile(r"Array<\s*\{|DynElem|\bcdb\."),
    "uint-math": re.compile(r"\bUInt\b|>>>"),
    "increments": re.compile(r"\+\+|--"),
    "sfx-args": re.compile(r"play(?:Charge|Release|Hit|Custom)Sfx"),
    "bool-chains": re.compile(r"\|\|.*[<>]=?\s*0|hasColl|collisions\["),
    "switches": re.compile(r"\bswitch\s*\("),
    "closures": re.compile(r"__anon|\.bind\(|=>"),
}


def families_of(text: str) -> list[str]:
    return [name for name, pat in FAMILY_PATTERNS.items() if pat.search(text)]


# ---------------------------------------------------------------------------
# Splice text construction (pure python, main process)
# ---------------------------------------------------------------------------


def curated_method_names(info: dict) -> set[str]:
    """Method names (Haxe spelling, 'new' for constructors) declared in the
    curated file, per owner type short name -> set. Used to restrict splicing
    to functions the curated file actually defines."""
    from ._splice_worker import list_class_methods

    text = info["text"]
    out: dict[str, set[str]] = {}
    for kind, name in info["types"]:
        if kind in ("typedef", "interface"):
            continue
        methods = list_class_methods(text, name)
        if methods:
            out[name] = set(methods)
    return out


def extract_method_text(pseudo_src: str, owner: str, method: str) -> str | None:
    """Pull one method's text out of pseudo()'s `class X { ... }` wrapper."""
    short = owner.split(".")[-1].lstrip("$")
    if short.startswith("_"):
        short = short[1:]
    meth = "new" if method == "__constructor__" else method
    span = find_function_span(pseudo_src, short, meth)
    if span is None:
        return None
    return pseudo_src[span[0] : span[1]]


def splice_all(
    curated_text: str,
    funcs: list[str],
    pseudo_srcs: dict[str, str | None],
) -> tuple[str, dict[str, str | None]]:
    """Splice every decompilable function into the curated file.

    Returns (content, {func_name: method_text | None}); None = pseudo missing
    or unlocatable, curated text kept for that function."""
    content = curated_text
    applied: dict[str, str | None] = {}
    for name in funcs:
        owner, method = parse_target_name(name)
        src = pseudo_srcs.get(name)
        meth_text = extract_method_text(src, owner, method) if src else None
        if meth_text is None:
            applied[name] = None
            continue
        short = owner.split(".")[-1].lstrip("$")
        if short.startswith("_"):
            short = short[1:]
        meth = "new" if method == "__constructor__" else method
        span = find_function_span(content, short, meth)
        if span is None:
            applied[name] = None
            continue
        content = splice_method(content, span, meth_text)
        applied[name] = meth_text
    return content, applied


def first_diff_hunk(diff_text: str) -> str:
    """First meaningful hunk of a unified diff (for regression reports)."""
    lines = [
        ln for ln in diff_text.splitlines() if ln.startswith(("+", "-")) and not ln.startswith(("+++", "---"))
    ]
    return "\n".join(lines[:8])


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def safe_id(s: str) -> str:
    return re.sub(r"[^\w.-]", "_", s)


def add_parser(subparsers) -> None:
    p = subparsers.add_parser(
        "splice",
        help="A/B splice harness: decompile functions with two crashlink "
        "trees, splice into a curated project, compile, score",
    )
    p.add_argument("--tree-a", default=os.environ.get("SPLICE_TREE_A"))
    p.add_argument("--tree-b", default=os.environ.get("SPLICE_TREE_B"))
    p.add_argument(
        "--scorer-tree", default=None, help="crashlink tree for the scoring engine (default: tree-a)"
    )
    p.add_argument("--original", default=os.environ.get("SPLICE_ORIGINAL"))
    p.add_argument("--dc-root", default=os.environ.get("SPLICE_DC_ROOT"))
    p.add_argument("--dc-tools", default=None)
    p.add_argument("--backend", choices=["dc", "haxe", "dc-full"], default="dc")
    p.add_argument(
        "--dc-full-a",
        default=os.environ.get("SPLICE_DC_FULL_A"),
        help="backend=dc-full: full curated-project copy for variant A (contains deadcells/)",
    )
    p.add_argument(
        "--dc-full-b",
        default=os.environ.get("SPLICE_DC_FULL_B"),
        help="backend=dc-full: full curated-project copy for variant B",
    )
    p.add_argument(
        "--dc-full-haxe-guard",
        default=os.path.expanduser("~/code/DeadCellsDecomp/tools/haxe_guard.sh"),
        help="backend=dc-full: path to the shared haxe slot guard script",
    )
    p.add_argument(
        "--dc-full-max-reverts",
        type=int,
        default=12,
        help="backend=dc-full: max compile-error revert iterations per variant",
    )
    p.add_argument("--project", default=None, help="backend=haxe: curated toy project dir (contains src/)")
    p.add_argument("--main", default="Main", help="backend=haxe: -main class")
    p.add_argument("--haxe-home", default=os.environ.get("HAXE_HOME", DEFAULT_HAXE_HOME))
    p.add_argument("--workdir", default=os.environ.get("SPLICE_WORKDIR", "/tmp/splice-work"))
    p.add_argument("--sample", choices=["random", "families", "all"], default="random")
    p.add_argument("--n", type=int, default=120)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument(
        "--classes", nargs="*", default=None, help="explicit class FQNs (dc) or src-rel paths (haxe)"
    )
    p.add_argument("--workers", type=int, default=int(os.environ.get("SPLICE_WORKERS", "2")))
    p.add_argument("--timeout", type=float, default=240.0)
    p.add_argument("--report", default=None)
    p.add_argument("--json-out", default=None)
    return p


def main_args(args) -> int:
    return run_cli(args)


def run_cli(args) -> int:
    workdir = Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)

    if not args.original:
        print("error: --original (or SPLICE_ORIGINAL) is required", file=sys.stderr)
        return 2
    if args.backend in ("dc", "dc-full") and not args.dc_root:
        print(f"error: --dc-root (or SPLICE_DC_ROOT) is required for backend={args.backend}", file=sys.stderr)
        return 2
    if args.backend == "dc-full" and (not args.dc_full_a or not args.dc_full_b):
        print("error: --dc-full-a and --dc-full-b project copies are required for backend=dc-full", file=sys.stderr)
        return 2
    if args.backend == "haxe" and not args.project:
        print("error: --project is required for backend=haxe", file=sys.stderr)
        return 2
    if not args.tree_a or not args.tree_b:
        print("error: --tree-a and --tree-b are required", file=sys.stderr)
        return 2

    dc_tools = args.dc_tools or (str(Path(args.dc_root) / "tools") if args.dc_root else None)
    args.dc_tools = dc_tools

    rev_a = tree_rev(args.tree_a)
    rev_b = tree_rev(args.tree_b)
    scorer_tree = args.scorer_tree or args.tree_a
    scorer_vid = "scorer@" + tree_rev(scorer_tree)
    vid_a = f"{Path(args.tree_a).name}@{rev_a}"
    vid_b = f"{Path(args.tree_b).name}@{rev_b}"
    eprint(f"variant A: {vid_a}\nvariant B: {vid_b}\nscorer:    {scorer_vid}")

    # -- source scan ---------------------------------------------------------
    if args.backend in ("dc", "dc-full"):
        dc_root = Path(args.dc_root)
        sources: dict[str, dict] = {}
        for sub in ("game", "vendor"):
            root = dc_root / "deadcells" / "src" / sub
            if not root.is_dir():
                continue
            for rel, info in scan_sources(root).items():
                info["sub"] = sub
                sources[rel] = info
    else:
        sources = scan_sources(Path(args.project) / "src")

    # -- workers --------------------------------------------------------------
    cwd = tempfile.mkdtemp(prefix="splice-cwd-")
    scorer = Worker("score", args.original, scorer_tree, None, None, cwd)
    # scorer ping overlaps with decomp worker startup below? It must be ready
    # before run(); spawn it now and ping in parallel with decomp workers.

    decomp_workers = {"A": [], "B": []}
    pending_ws = []
    for vid, tree in (("A", args.tree_a), ("B", args.tree_b)):
        for _ in range(args.workers):
            w = Worker("decomp", args.original, tree, dc_tools, args.haxe_home, cwd)
            pending_ws.append((vid, w))
            decomp_workers[vid].append(w)
    # ping after all spawned so image loads overlap; heavy-slot waits and
    # image loads happen concurrently across workers
    from concurrent.futures import ThreadPoolExecutor

    def _ping(w):
        w.request({"op": "ping"})
        return w

    with ThreadPoolExecutor(max_workers=len(pending_ws) + 1) as ex:
        futs = [ex.submit(_ping, w) for _, w in pending_ws]
        futs.append(ex.submit(_ping, scorer))
        for f in futs:
            f.result()
    eprint(f"scorer + {args.workers} decomp workers per variant ready")

    try:
        results = run(args, sources, decomp_workers, scorer, workdir, vid_a, vid_b, scorer_vid)
    finally:
        scorer.close()
        for ws in decomp_workers.values():
            for w in ws:
                w.close()

    print_report(results, vid_a, vid_b)
    if args.report:
        Path(args.report).write_text(markdown_report(results, vid_a, vid_b))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(results, indent=1))
    return 0


def run(args, sources, decomp_workers, scorer, workdir, vid_a, vid_b, scorer_vid) -> dict:
    t0 = time.time()
    func_names = decomp_workers["A"][0].request({"op": "funcs"})["names"]
    func_set = set(func_names)
    eprint(f"{len(func_set)} functions in original image")

    jobs = pick_jobs(args, sources, func_set)
    eprint(f"{len(jobs)} class files selected")

    # ---- phase 1: decompile (per variant, disk-cached) ----------------------
    pseudo = {}
    for vid, side, tree in ((vid_a, "A", args.tree_a), (vid_b, "B", args.tree_b)):
        pseudo[vid] = decompile_all(args, decomp_workers[side], workdir, vid, jobs, tree)
        eprint(f"[{side}] decompile done ({time.time() - t0:.0f}s)")

    if args.backend == "dc-full":
        return run_dc_full(args, jobs, pseudo, scorer, workdir, vid_a, vid_b, scorer_vid, t0)

    # ---- phase 2: splice + build + score, per variant ------------------------
    fn_results: dict[str, dict] = {}
    class_rows = []
    for vid, side in ((vid_a, "A"), (vid_b, "B")):
        workers = decomp_workers[side]
        wi = 0
        for ji, job in enumerate(jobs):
            row = process_class(
                args, job, pseudo[vid], workers, wi, workdir, vid, side, scorer, scorer_vid, fn_results, ji
            )
            wi = row.pop("_next_wi", wi)
            class_rows.append(row)
            if (ji + 1) % 10 == 0:
                eprint(f"[{side}] {ji + 1}/{len(jobs)} classes ({time.time() - t0:.0f}s)")
        eprint(f"[{side}] all classes done ({time.time() - t0:.0f}s)")

    regressions = find_regressions(fn_results)
    # fetch first differing hunk for each regression (B side hl)
    for reg in regressions:
        b = reg["B"]
        if "diff" not in b and b.get("hl"):
            try:
                resp = scorer.request({"op": "score", "hl": b["hl"], "names": [reg["name"]], "diff": True})
                for r in resp["results"]:
                    if r.get("diff"):
                        b["first_hunk"] = first_diff_hunk(r["diff"])
            except Exception:
                pass

    return {
        "classes": class_rows,
        "functions": fn_results,
        "regressions": regressions,
        "meta": {
            "tree_a": vid_a,
            "tree_b": vid_b,
            "scorer": scorer_vid,
            "original": args.original,
            "backend": args.backend,
            "sample": args.sample,
            "seed": args.seed,
            "n": len(jobs),
        },
    }


# ---------------------------------------------------------------------------
# backend=dc-full: splice into two full project copies, iterate `haxe build`
# reverting functions whose pseudo text breaks compilation, then score the
# resulting hlboot.dat images.
# ---------------------------------------------------------------------------

HAXE_ERR_RE = re.compile(r"^([^\s:]+\.hx):(\d+):")
FUNC_DECL_RE = re.compile(
    r"^\s*(?:(?:public|private|static|override|inline|final|macro|@:.*)\s+)*"
    r"function\s+(\w+)\s*\("
)


def dc_full_env(haxe_home: str) -> dict:
    env = dict(os.environ)
    env["HAXE_STD_PATH"] = str(Path(haxe_home) / "std")
    env["PATH"] = str(Path(haxe_home)) + os.pathsep + env.get("PATH", "")
    env.setdefault("HAXE_GUARD_SLOTS", "4")
    return env


def dc_full_build(project: Path, haxe_home: str, guard: str, timeout: float) -> tuple[bool, str]:
    """Run the full Dead Cells build inside `project` (a repo copy containing
    deadcells/). Returns (ok, combined output)."""
    env = dc_full_env(haxe_home)
    cmd = [guard, "haxe", "build.opengl.hxml"] if Path(guard).is_file() else ["haxe", "build.opengl.hxml"]
    try:
        r = subprocess.run(
            cmd,
            cwd=project / "deadcells",
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, "haxe build timed out"
    return r.returncode == 0, (r.stdout or "") + (r.stderr or "")


def job_src_rel(dc_root: Path, job: dict) -> Path:
    """Job source path relative to deadcells/src/ (includes the game/vendor
    subdirectory, since scan_sources ran per-sub)."""
    curated = Path(job["path"])
    return curated.relative_to(dc_root / "deadcells" / "src")


def job_dest(project: Path, dc_root: Path, job: dict) -> Path:
    return project / "deadcells" / "src" / job_src_rel(dc_root, job)


def splice_job_content(curated: str, job: dict, pseudo_map: dict, skip: set[str]) -> tuple[str, list[str]]:
    """Splice all of `job`'s functions that have pseudo text and are not in
    `skip` (already reverted). Returns (content, applied_names)."""
    content = curated
    applied = []
    for name in job["funcs"]:
        if name in skip:
            continue
        owner, method = parse_target_name(name)
        src = pseudo_map.get(name)
        meth_text = extract_method_text(src, owner, method) if src else None
        if meth_text is None:
            continue
        short = owner.split(".")[-1].lstrip("$")
        if short.startswith("_"):
            short = short[1:]
        meth = "new" if method == "__constructor__" else method
        span = find_function_span(content, short, meth)
        if span is None:
            continue
        content = splice_method(content, span, meth_text)
        applied.append(name)
    return content, applied


def func_at_line(text: str, lineno: int) -> str | None:
    """Name of the `function` whose body contains 1-based `lineno`, found by
    scanning backwards for the nearest function declaration line."""
    lines = text.splitlines()
    if lineno < 1 or lineno > len(lines):
        return None
    for i in range(lineno - 1, -1, -1):
        m = FUNC_DECL_RE.match(lines[i])
        if m:
            return m.group(1)
    return None


def bytecode_names_for_method(job: dict, haxe_name: str) -> list[str]:
    out = []
    for n in job["funcs"]:
        meth = n.rpartition(".")[2]
        if meth == haxe_name or (haxe_name == "new" and meth == "__constructor__"):
            out.append(n)
    return out


def run_dc_full(args, jobs, pseudo, scorer, workdir, vid_a, vid_b, scorer_vid, t0) -> dict:
    """Full-build backend: for each variant, splice all wanted functions into
    a project copy, build, revert-on-error, score the image."""
    dc_root = Path(args.dc_root)
    projects = {"A": Path(args.dc_full_a), "B": Path(args.dc_full_b)}
    fn_results: dict[str, dict] = {}
    class_rows = []
    all_names = sorted({n for job in jobs for n in job["funcs"]})
    # job lookup by src-rel path (as haxe reports it, minus src/ prefix)
    rel_to_job = {job_src_rel(dc_root, j).as_posix(): j for j in jobs}

    for side, vid in (("A", vid_a), ("B", vid_b)):
        project = projects[side]
        pseudo_map = pseudo[vid]
        reverted: dict[str, str] = {}  # func -> first error line
        applied_map: dict[str, list[str]] = {}  # rel -> applied func names

        # initial splice of every job file
        for job in jobs:
            curated = Path(job["path"]).read_text(encoding="utf-8", errors="ignore")
            content, applied = splice_job_content(curated, job, pseudo_map, set())
            applied_map[job_src_rel(dc_root, job).as_posix()] = applied
            dest = job_dest(project, dc_root, job)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
        eprint(f"[{side}] spliced {sum(len(v) for v in applied_map.values())} functions into {len(jobs)} files")

        ok, output = dc_full_build(project, args.haxe_home, args.dc_full_haxe_guard, max(args.timeout * 4, 600))
        it = 0
        while not ok and it < args.dc_full_max_reverts:
            it += 1
            errlocs = []
            for ln in output.splitlines():
                m = HAXE_ERR_RE.match(ln)
                if m:
                    errlocs.append((m.group(1), int(m.group(2)), ln.strip()))
            if not errlocs:
                eprint(f"[{side}] iter {it}: build failed, no parseable file:line errors")
                break
            reverted_any = False
            for rel_path, lineno, errline in errlocs:
                rel_hx = rel_path[4:] if rel_path.startswith("src/") else rel_path
                job = rel_to_job.get(rel_hx)
                if job is None:
                    eprint(f"[{side}] iter {it}: error in unmapped file {rel_path}")
                    continue
                written = job_dest(project, dc_root, job)
                text = written.read_text(encoding="utf-8", errors="ignore")
                hname = func_at_line(text, lineno)
                if hname is None:
                    eprint(f"[{side}] iter {it}: no enclosing function at {rel_path}:{lineno}")
                    continue
                cands = [n for n in bytecode_names_for_method(job, hname) if n in applied_map.get(rel_hx, [])]
                if not cands:
                    # error inside a function we did not splice (or already
                    # reverted): nothing to attribute; skip
                    continue
                name = cands[0]
                if name in reverted:
                    continue
                # rebuild this file without `name`
                curated = Path(job["path"]).read_text(encoding="utf-8", errors="ignore")
                content, applied = splice_job_content(curated, job, pseudo_map, set(reverted) | {name})
                written.write_text(content, encoding="utf-8")
                applied_map[rel_hx] = applied
                reverted[name] = errline[:200]
                reverted_any = True
                eprint(f"[{side}] iter {it}: reverted {name} <- {errline[:140]}")
            if not reverted_any:
                eprint(f"[{side}] iter {it}: no attributable errors left; stopping reverts")
                break
            ok, output = dc_full_build(project, args.haxe_home, args.dc_full_haxe_guard, max(args.timeout * 4, 600))
            eprint(f"[{side}] rebuild after iter {it}: ok={ok}")

        hl = project / "deadcells" / "bin" / "hlboot.dat"
        class_rows.append(
            {
                "rel": "<dc-full>",
                "variant": side,
                "funcs": len(all_names),
                "applied": sum(len(v) for v in applied_map.values()),
                "reverted": len(reverted),
                "mode": "dc-full",
                "compile_errors": sorted(reverted),
            }
        )
        if not ok or not hl.is_file():
            eprint(f"[{side}] build failed after {it} revert iterations; marking all compile-error")
            for n in all_names:
                fn_results.setdefault(n, {})[side] = {
                    "status": "compile-error",
                    "score": 0.0,
                    "hl": None,
                    "variant": side,
                    "reverted": n in reverted,
                }
            continue
        score_class(scorer, workdir, scorer_vid, str(hl), all_names, fn_results, vid, side)
        for n, reason in reverted.items():
            ent = fn_results.get(n, {}).get(side)
            if ent is not None:
                ent["status"] = "compile-error"
                ent["reverted"] = True
                ent["revert_reason"] = reason
        eprint(f"[{side}] scored {len(all_names)} functions ({time.time() - t0:.0f}s), reverted={len(reverted)}")

    regressions = find_regressions(fn_results)
    for reg in regressions:
        b = reg["B"]
        if "diff" not in b and b.get("hl"):
            try:
                resp = scorer.request({"op": "score", "hl": b["hl"], "names": [reg["name"]], "diff": True})
                for r in resp["results"]:
                    if r.get("diff"):
                        b["first_hunk"] = first_diff_hunk(r["diff"])
            except Exception:
                pass
    return {
        "classes": class_rows,
        "functions": fn_results,
        "regressions": regressions,
        "meta": {
            "tree_a": vid_a,
            "tree_b": vid_b,
            "scorer": scorer_vid,
            "original": args.original,
            "backend": args.backend,
            "sample": args.sample,
            "seed": args.seed,
            "n": len(jobs),
        },
    }


def decompile_all(args, workers, workdir, vid, jobs, tree) -> dict[str, str | None]:
    """All functions needed by `jobs`, disk-cached under workdir/decomp."""
    need = sorted({n for job in jobs for n in job["funcs"]})
    cache_dir = workdir / "decomp" / safe_id(vid)
    cache_dir.mkdir(parents=True, exist_ok=True)

    def cfile(name):
        return cache_dir / f"{hashlib.sha1(name.encode()).hexdigest()}.json"

    cached: dict[str, str | None] = {}
    for name in need:
        f = cfile(name)
        if f.is_file():
            try:
                cached[name] = json.loads(f.read_text())
            except Exception:
                pass
    missing = [n for n in need if n not in cached]
    eprint(f"[{vid}] {len(cached)} cached, {len(missing)} to decompile")
    idx = 0
    pending = list(missing)
    while pending:
        w = workers[idx % len(workers)]
        idx += 1
        batch = pending[:64]
        pending = pending[64:]
        try:
            resp = w.request({"op": "decompile", "names": batch})
        except Exception as exc:
            eprint(f"[{vid}] decompile failed: {exc}; restarting worker")
            slot = workers.index(w)
            w.close()
            nw = Worker(
                "decomp",
                args.original,
                tree,
                args.dc_tools,
                args.haxe_home,
                tempfile.mkdtemp(prefix="splice-cwd-"),
            )
            nw.request({"op": "ping"})
            workers[slot] = nw
            pending = batch + pending
            continue
        for name, res in resp["results"].items():
            val = res.get("src") if isinstance(res, dict) else None
            cached[name] = val
            cfile(name).write_text(json.dumps(val))
    return cached


def process_class(
    args, job, pseudo_srcs_map, workers, wi, workdir, vid, side, scorer, scorer_vid, fn_results, ji
) -> dict:
    """Splice + build + score one class file for one variant. Returns a
    per-class report row; `_next_wi` carries the worker index forward."""
    curated = Path(job["path"]).read_text(encoding="utf-8", errors="ignore")
    pseudo_srcs = {n: pseudo_srcs_map.get(n) for n in job["funcs"]}
    content, applied = splice_all(curated, job["funcs"], pseudo_srcs)

    row = {
        "rel": job["rel"],
        "variant": side,
        "funcs": len(job["funcs"]),
        "applied": sum(1 for v in applied.values() if v is not None),
        "mode": "batch",
        "compile_errors": [],
    }

    content_hash = hashlib.sha1(content.encode()).hexdigest()[:16]
    bdir = workdir / "builds" / safe_id(vid) / content_hash
    meta_file = bdir / "meta.json"
    hl = None
    compile_status = {}
    fn_hl = {}
    if meta_file.is_file():
        meta = json.loads(meta_file.read_text())
        if meta.get("ok") and meta.get("hl") and Path(meta["hl"]).is_file():
            hl = meta["hl"]
            compile_status = meta.get("compile_status", {})
            row["mode"] = meta.get("mode", "batch")
            row["compile_errors"] = meta.get("compile_errors", [])
            fn_hl = {k: v for k, v in meta.get("fn_hl", {}).items() if Path(v).is_file()}
    if hl is None:
        req = build_request(args, job, content, str(bdir))
        resp = workers[wi % len(workers)].request({"op": "build", **req})
        wi += 1
        bres = resp["build"]
        if bres.get("ok"):
            hl = bres["hl"]
            mode = "batch"
            compile_status = {}
        else:
            eprint(
                f"[{side}] batch build failed for {job['rel']}: "
                f"{(bres.get('error') or '')[:140]}; per-function fallback"
            )
            mode, compile_status, fn_hl, wi = per_function_builds(
                args, job, curated, applied, workers, wi, workdir, vid, side
            )
            hl = next(iter(fn_hl.values()), None)
            row["compile_errors"] = [n for n, s in compile_status.items() if s == "compile-error"]
            # functions with no pseudo / compile-error keep curated text:
            # score them from the first successful trial hl so they still
            # get a verdict, flagged with their compile status
            rest = [n for n in job["funcs"] if n not in fn_hl]
            if rest and hl:
                score_class(scorer, workdir, scorer_vid, hl, rest, fn_results, vid, side, compile_status)
        bdir.mkdir(parents=True, exist_ok=True)
        meta_file.write_text(
            json.dumps(
                {
                    "ok": bool(hl),
                    "hl": hl,
                    "mode": mode,
                    "compile_status": compile_status,
                    "compile_errors": row["compile_errors"],
                    "fn_hl": fn_hl if mode == "fallback" else {},
                }
            )
        )
        row["mode"] = mode

    if row["mode"] == "batch" and hl:
        score_class(scorer, workdir, scorer_vid, hl, job["funcs"], fn_results, vid, side)
    elif row["mode"] == "fallback":
        # score each ok function from its own trial hl (score-cached)
        for name, fhl in fn_hl.items():
            if side not in fn_results.get(name, {}):
                score_class(scorer, workdir, scorer_vid, fhl, [name], fn_results, vid, side)
        rest = [n for n in job["funcs"] if n not in fn_hl and side not in fn_results.get(n, {})]
        if rest and hl:
            score_class(scorer, workdir, scorer_vid, hl, rest, fn_results, vid, side, compile_status)
    row["_next_wi"] = wi
    return row


def per_function_builds(args, job, curated, applied, workers, wi, workdir, vid, side):
    """Batch build failed: build once per function (only that function's
    pseudo spliced).

    Returns (mode, {func: 'ok'|'compile-error'|'no-pseudo'}, {func: hl})."""
    fn_hl = {}
    status = {}
    wi_out = wi
    for name in job["funcs"]:
        meth_text = applied.get(name)
        if meth_text is None:
            status[name] = "no-pseudo"
            continue
        owner, method = parse_target_name(name)
        short = owner.split(".")[-1].lstrip("$")
        if short.startswith("_"):
            short = short[1:]
        meth = "new" if method == "__constructor__" else method
        span = find_function_span(curated, short, meth)
        if span is None:
            status[name] = "compile-error"
            continue
        content = splice_method(curated, span, meth_text)
        chash = hashlib.sha1(content.encode()).hexdigest()[:16]
        bdir = workdir / "builds" / safe_id(vid) / ("fn-" + chash)
        meta_file = bdir / "meta.json"
        hl = None
        if meta_file.is_file():
            meta = json.loads(meta_file.read_text())
            if meta.get("ok") and meta.get("hl") and Path(meta["hl"]).is_file():
                hl = meta["hl"]
        if hl is None:
            req = build_request(args, job, content, str(bdir))
            resp = workers[wi_out % len(workers)].request({"op": "build", **req})
            wi_out += 1
            bres = resp["build"]
            bdir.mkdir(parents=True, exist_ok=True)
            meta_file.write_text(
                json.dumps({"ok": bool(bres.get("ok")), "hl": bres.get("hl"), "error": bres.get("error")})
            )
            if bres.get("ok"):
                hl = bres["hl"]
        if hl is None:
            status[name] = "compile-error"
        else:
            status[name] = "ok"
            fn_hl[name] = hl
    return "fallback", status, fn_hl, wi_out


def pick_jobs(args, sources, func_set) -> list[dict]:
    by_owner: dict[str, list[str]] = {}
    for name in func_set:
        by_owner.setdefault(owner_key(name), []).append(name)

    all_jobs = []
    for rel, info in sources.items():
        owners = owner_fqns(info, rel)
        owner_set = set()
        for o in owners:
            owner_set.update(owner_variants(o))
        funcs, seen = [], set()
        for o in owner_set:
            for n in by_owner.get(o, ()):
                if n not in seen:
                    seen.add(n)
                    funcs.append(n)
        if not funcs:
            continue
        # restrict to methods the curated file actually declares: the owner
        # type's short name -> declared method names; bytecode 'X.__constructor__'
        # corresponds to curated 'new'
        declared = curated_method_names(info)
        kept = []
        for n in funcs:
            owner = owner_key(n)
            short = owner.split(".")[-1].lstrip("$")
            if short.startswith("_"):
                short = short[1:]
            method = n.rpartition(".")[2]
            haxe_meth = "new" if method == "__constructor__" else method
            if not declared:
                kept.append(n)  # no decls found (e.g. enum file): keep all
                continue
            if short in declared and haxe_meth in declared[short]:
                kept.append(n)
        if not kept:
            continue
        all_jobs.append(
            {
                "rel": rel,
                "path": info["abspath"],
                "owners": sorted(owner_set),
                "funcs": sorted(kept),
                "families": families_of(info["text"]),
            }
        )

    if args.classes:
        wanted = set()
        for c in args.classes:
            wanted.update(owner_variants(c.lstrip("$")))
        picked = []
        for job in all_jobs:
            hit_owners = [o for o in job["owners"] if o in wanted]
            if not hit_owners:
                continue
            if args.backend in ("dc", "dc-full"):
                job = dict(job)
                job["funcs"] = [n for n in job["funcs"] if owner_key(n) in wanted]
                if not job["funcs"]:
                    continue
            picked.append(job)
        return picked

    if args.sample == "all":
        return all_jobs
    if args.sample == "families":
        fam_jobs = sorted((j for j in all_jobs if j["families"]), key=lambda j: j["rel"])
        return fam_jobs[: args.n] if args.n else fam_jobs
    rng = random.Random(args.seed)
    pool = sorted(all_jobs, key=lambda j: j["rel"])
    rng.shuffle(pool)
    return pool[: args.n]


def build_request(args, job, content, out_dir) -> dict:
    if args.backend == "dc":
        return {
            "backend": "dc",
            "rel": job["rel"],
            "content": content,
            "out_dir": out_dir,
            "timeout": args.timeout,
        }
    files = {}
    src_root = Path(args.project) / "src"
    for p in src_root.rglob("*.hx"):
        rel = p.relative_to(src_root).as_posix()
        files[rel] = content if rel == job["rel"] else p.read_text(encoding="utf-8", errors="ignore")
    return {
        "backend": "haxe",
        "files": files,
        "main": args.main,
        "out_dir": out_dir,
        "timeout": args.timeout,
    }


def score_class(scorer, workdir, scorer_vid, hl, names, fn_results, vid, side, compile_status=None):
    cache_dir = workdir / "scores" / safe_id(scorer_vid)
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(
        (hl + "|" + ",".join(sorted(names)) + ("|c" if compile_status else "")).encode()
    ).hexdigest()[:24]
    cf = cache_dir / f"{key}.json"
    if cf.is_file():
        results = json.loads(cf.read_text())
    else:
        try:
            resp = scorer.request({"op": "score", "hl": hl, "names": names})
            results = resp["results"]
        except Exception as exc:
            eprint(f"score failed for {hl}: {exc}")
            results = [{"name": n, "verdict": "ERROR", "score": 0.0, "error": str(exc)} for n in names]
        cf.write_text(json.dumps(results))
    for r in results:
        name = r["name"]
        verdict = r.get("verdict", "ERROR")
        status = {
            "EXACT": "exact",
            "EQUIVALENT": "equivalent",
            "DIFFERENT": "partial",
            "MISSING": "missing",
        }.get(verdict, "error")
        # a function whose pseudo failed to compile keeps curated text in
        # fallback mode; mark it compile-error regardless of the hl score
        if compile_status and compile_status.get(name) == "compile-error":
            status = "compile-error"
        entry = fn_results.setdefault(name, {})
        entry[side] = {
            "status": status,
            "score": r.get("score", 0.0),
            "hl": hl,
            "variant": side,
        }


def find_regressions(fn_results) -> list[dict]:
    regs = []
    for name, variants in fn_results.items():
        a, b = variants.get("A"), variants.get("B")
        if a is None or b is None:
            continue
        ra = (STATUS_RANK.get(a["status"], 0), a.get("score", 0.0))
        rb = (STATUS_RANK.get(b["status"], 0), b.get("score", 0.0))
        worse = rb[0] < ra[0] or (rb[0] == ra[0] == STATUS_RANK[PARTIAL] and rb[1] < ra[1] - 1e-9)
        if worse:
            regs.append({"name": name, "A": a, "B": b})
    regs.sort(
        key=lambda r: (STATUS_RANK.get(r["B"]["status"], 0) - STATUS_RANK.get(r["A"]["status"], 0), r["name"])
    )
    return regs


def print_report(results, vid_a, vid_b) -> None:
    fns = results["functions"]
    counts = {"A": {}, "B": {}}
    for name, v in fns.items():
        for vid in ("A", "B"):
            st = v.get(vid, {}).get("status", "unscored")
            counts[vid][st] = counts[vid].get(st, 0) + 1
    print(
        f"\n{'=' * 70}\nA/B splice results: {results['meta']['n']} classes, {len(fns)} functions\n{'=' * 70}"
    )
    print(f"{'status':<14} {'A':>8} {'B':>8} {'delta':>8}")
    for st in (
        "exact",
        "equivalent",
        "partial",
        "missing",
        "compile-error",
        "no-pseudo",
        "error",
        "unscored",
    ):
        ca, cb = counts["A"].get(st, 0), counts["B"].get(st, 0)
        print(f"{st:<14} {ca:>8} {cb:>8} {cb - ca:>+8}")
    ma = counts["A"].get("exact", 0) + counts["A"].get("equivalent", 0)
    mb = counts["B"].get("exact", 0) + counts["B"].get("equivalent", 0)
    print(f"{'MATCHED':<14} {ma:>8} {mb:>8} {mb - ma:>+8}")
    regs = results.get("regressions", [])
    print(f"\nregressions (B worse than A): {len(regs)}")
    for r in regs[:40]:
        a, b = r["A"], r["B"]
        print(
            f"  {r['name']}: A={a['status']}({a.get('score', 0):.2f}) "
            f"B={b['status']}({b.get('score', 0):.2f})"
        )


def markdown_report(results, vid_a, vid_b) -> str:
    lines = [
        "# Splice A/B report",
        "",
        f"- A: `{vid_a}`  B: `{vid_b}`  scorer: `{results['meta']['scorer']}`",
        f"- classes: {results['meta']['n']}  functions: {len(results['functions'])}",
        "",
    ]
    return "\n".join(lines)
