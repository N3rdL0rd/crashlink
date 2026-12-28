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

See splice-README.md for the CLI and project layout.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from ._splice_worker import (
    find_function_span,
    parse_target_name,
    splice_method,
)

WORKER = Path(__file__).resolve().parent / "_splice_worker.py"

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
    if not shutil.which("git"):
        return "unknown"
    r = sh(["git", "-C", path, "rev-parse", "HEAD"])
    rev = r.stdout.strip() if r.returncode == 0 else "unknown"
    dirty = sh(["git", "-C", path, "status", "--porcelain"]).stdout.strip()
    return rev + ("+dirty" if dirty else "")


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _cache_id(tree: Path, original_digest: str) -> str:
    # Git HEAD + dirty cannot distinguish two edits, untracked modules or non-Git trees.
    digest = hashlib.sha256(f"{sys.version}\0{original_digest}\0{_file_digest(WORKER)}".encode())
    for path in sorted((tree / "crashlink").rglob("*.py")):
        digest.update(path.relative_to(tree).as_posix().encode() + b"\0")
        digest.update(_file_digest(path).encode())
    return digest.hexdigest()


def _cache_write(path: Path, value) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(value, f)
    os.replace(f.name, path)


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
            # Do not load stale timestamp-based pycs after same-size edits.
            env["PYTHONPYCACHEPREFIX"] = str(Path(cwd) / "pycache")
        env.setdefault("HAXE_GUARD_SLOTS", "4")
        cmd = [sys.executable, str(WORKER), "--role", role, "--original", original]
        if dc_tools:
            cmd += ["--dc-tools", dc_tools]
        if haxe_home:
            cmd += ["--haxe-home", haxe_home]
        log_dir = Path(cwd) / "worker-logs"
        log_dir.mkdir(exist_ok=True)
        self._log_path = log_dir / f"{role}-{os.getpid()}-{id(self) % 9999}.log"
        self._err = open(self._log_path, "w")
        self.proc = subprocess.Popen(
            cmd,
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
            raise RuntimeError(f"worker {self.role} died (rc={self.proc.poll()}); see {self._log_path}")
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
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        if self.proc.stdout:
            self.proc.stdout.close()
        self._err.close()


# ---------------------------------------------------------------------------
# Source scanning
# ---------------------------------------------------------------------------


def scan_sources(root: Path) -> dict[str, dict]:
    """classpath-rel path -> {abspath, package, types, text}."""
    out = {}
    for path in sorted(root.rglob("*.hx")):
        text = path.read_text(encoding="utf-8")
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


def curated_method_names(info: dict) -> dict[str, set[str]]:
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
        default=None,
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
    p.add_argument("--haxe-home", default=os.environ.get("HAXE_HOME"))
    p.add_argument("--workdir", default=os.environ.get("SPLICE_WORKDIR"))
    p.add_argument("--sample", choices=["random", "families", "all"], default="random")
    p.add_argument("--n", type=int, default=120)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument(
        "--classes", nargs="*", default=None, help="explicit class FQNs (dc) or src-rel paths (haxe)"
    )
    p.add_argument("--workers", type=int, default=os.environ.get("SPLICE_WORKERS", "2"))
    p.add_argument("--timeout", type=float, default=240.0)
    p.add_argument("--report", default=None)
    p.add_argument("--json-out", default=None)
    return p


def main_args(args) -> int:
    return run_cli(args)


def run_cli(args) -> int:
    if not args.original:
        print("error: --original (or SPLICE_ORIGINAL) is required", file=sys.stderr)
        return 2
    if args.backend in ("dc", "dc-full") and not args.dc_root:
        print(f"error: --dc-root (or SPLICE_DC_ROOT) is required for backend={args.backend}", file=sys.stderr)
        return 2
    if args.backend == "dc-full" and (not args.dc_full_a or not args.dc_full_b):
        print(
            "error: --dc-full-a and --dc-full-b project copies are required for backend=dc-full",
            file=sys.stderr,
        )
        return 2
    if args.backend == "haxe" and not args.project:
        print("error: --project is required for backend=haxe", file=sys.stderr)
        return 2
    if not args.tree_a or not args.tree_b:
        print("error: --tree-a and --tree-b are required", file=sys.stderr)
        return 2

    if args.workers < 1:
        eprint("error: --workers must be positive")
        return 2

    # Workers run outside the invoking directory; relative paths must still select
    # the requested tree, not a crashlink installation from site-packages.
    for key in (
        "tree_a",
        "tree_b",
        "scorer_tree",
        "original",
        "dc_root",
        "dc_tools",
        "haxe_home",
        "dc_full_a",
        "dc_full_b",
        "dc_full_haxe_guard",
    ):
        if value := getattr(args, key, None):
            setattr(args, key, str(Path(value).resolve()))
    scorer_tree = args.scorer_tree or args.tree_a
    trees = {args.tree_a, args.tree_b, scorer_tree}
    for tree in trees:
        if not (Path(tree) / "crashlink" / "__init__.py").is_file():
            eprint(f"error: not a crashlink source tree: {tree}")
            return 2
    if not Path(args.original).is_file():
        eprint(f"error: original bytecode not found: {args.original}")
        return 2
    outputs = [Path(p).resolve() for p in (args.report, args.json_out) if p]
    if len(set(outputs)) != len(outputs) or any(p.exists() and p.samefile(args.original) for p in outputs):
        eprint("error: --report, --json-out and --original must name different files")
        return 2
    if args.backend == "dc-full":
        try:
            _validate_projects(Path(args.dc_root), Path(args.dc_full_a), Path(args.dc_full_b))
        except (OSError, ValueError) as exc:
            eprint(f"error: {exc}")
            return 2
    dc_tools = None
    if args.backend == "dc":
        dc_tools = args.dc_tools or str(Path(args.dc_root) / "tools")
        if not (Path(dc_tools) / "stub_build.py").is_file():
            eprint(f"error: missing {dc_tools}/stub_build.py")
            return 2
    workdir = Path(args.workdir).resolve() if args.workdir else Path(tempfile.mkdtemp(prefix="splice-"))
    workdir.mkdir(parents=True, exist_ok=True)
    eprint(f"workdir: {workdir}")

    original_digest = _file_digest(Path(args.original))
    ids = {tree: _cache_id(Path(tree), original_digest) for tree in trees}
    labels = {tree: f"{Path(tree).name}@{tree_rev(tree)}:{ids[tree][:12]}" for tree in trees}
    vid_a, vid_b, scorer_vid = labels[args.tree_a], labels[args.tree_b], labels[scorer_tree]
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
    cwd = tempfile.mkdtemp(prefix="run-", dir=workdir)
    with ExitStack() as stack:
        scorer = Worker("score", args.original, scorer_tree, None, None, cwd)
        stack.callback(scorer.close)
        decomp_workers = {"A": [], "B": []}
        for side, tree in (("A", args.tree_a), ("B", args.tree_b)):
            for _ in range(args.workers):
                worker = Worker("decomp", args.original, tree, dc_tools, args.haxe_home, cwd)
                stack.callback(worker.close)
                decomp_workers[side].append(worker)
        # All workers load their images as soon as they start.
        scorer.request({"op": "ping"})
        for workers in decomp_workers.values():
            for worker in workers:
                worker.request({"op": "ping"})
        try:
            results = run(args, sources, decomp_workers, scorer, workdir, vid_a, vid_b, scorer_vid, ids)
        except (ValueError, RuntimeError) as exc:
            eprint(f"error: {exc}")
            return 1

    print_report(results, vid_a, vid_b)
    if args.report:
        Path(args.report).write_text(markdown_report(results, vid_a, vid_b))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(results, indent=1))
    return 0


def run(args, sources, decomp_workers, scorer, workdir, vid_a, vid_b, scorer_vid, ids) -> dict:
    t0 = time.time()
    func_names = decomp_workers["A"][0].request({"op": "funcs"})["names"]
    func_set = set(func_names)
    eprint(f"{len(func_set)} functions in original image")

    jobs = pick_jobs(args, sources, func_set)
    eprint(f"{len(jobs)} class files selected")
    if not jobs:
        raise ValueError("no matching class files in the curated sources")

    # ---- phase 1: decompile (per variant, disk-cached) ----------------------
    pseudo = {}
    for vid, side, tree in ((vid_a, "A", args.tree_a), (vid_b, "B", args.tree_b)):
        pseudo[side] = decompile_all(decomp_workers[side], workdir / "decomp" / ids[tree], vid, jobs)
        eprint(f"[{side}] decompile done ({time.time() - t0:.0f}s)")

    # ---- phase 2: splice + build + score, per variant ------------------------
    score_dir = workdir / "scores" / ids[args.scorer_tree or args.tree_a]
    score_dir.mkdir(parents=True, exist_ok=True)
    fn_results: dict[str, dict] = {}
    class_rows = []
    if args.backend == "dc-full":
        for side, project in (("A", Path(args.dc_full_a)), ("B", Path(args.dc_full_b))):
            with ExitStack() as stack:
                _protect_files(stack, project, Path(args.dc_root), jobs)
                row = run_dc_full(
                    args, jobs, pseudo[side], scorer, workdir, score_dir, project, side, fn_results
                )
                class_rows.append(row)
    else:
        for side in ("A", "B"):
            workers = decomp_workers[side]
            for ji, job in enumerate(jobs):
                row = process_class(
                    args,
                    job,
                    pseudo[side],
                    workers[ji % len(workers)],
                    workdir,
                    side,
                    scorer,
                    score_dir,
                    fn_results,
                )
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


def dc_full_env(haxe_home: str | None) -> dict:
    env = dict(os.environ)
    if haxe_home:
        env["HAXE_STD_PATH"] = str(Path(haxe_home) / "std")
        env["PATH"] = haxe_home + os.pathsep + env.get("PATH", "")
    env.setdefault("HAXE_GUARD_SLOTS", "4")
    return env


def dc_full_build(
    project: Path, haxe_home: str | None, guard: str | None, timeout: float
) -> tuple[bool, str]:
    """Run the full Dead Cells build inside `project` (a repo copy containing
    deadcells/). Returns (ok, combined output)."""
    env = dc_full_env(haxe_home)
    cmd = ([guard] if guard else []) + ["haxe", "build.opengl.hxml"]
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


def _validate_projects(root: Path, a: Path, b: Path) -> None:
    """Reject aliases and non-pristine inputs before modifying either copy."""
    projects = {root.resolve(), a.resolve(), b.resolve()}
    if len(projects) != 3 or any(p in q.parents for p in projects for q in projects):
        raise ValueError("--dc-root, --dc-full-a and --dc-full-b must be separate, non-nested projects")
    src = Path("deadcells/src")
    files = {p.relative_to(root) for p in (root / src).rglob("*.hx")}
    hxml = Path("deadcells/build.opengl.hxml")
    for project in (a, b):
        if not files or {p.relative_to(project) for p in (project / src).rglob("*.hx")} != files:
            raise ValueError(f"source files differ from --dc-root in {project}")
        for rel in files | {hxml}:
            dest = project / rel
            if dest.resolve() != dest or dest.read_bytes() != (root / rel).read_bytes():
                raise ValueError(f"expected an unmodified, unlinked copy: {dest}")
        output = project / "deadcells/bin/hlboot.dat"
        if output.resolve() != output or (output.exists() and not output.is_file()):
            raise ValueError(f"unsafe full-build output: {output}")


def _protect_files(stack: ExitStack, project: Path, root: Path, jobs: list[dict]) -> None:
    # Move originals aside rather than truncating files that may be hard-linked.
    # Restore their exact contents and permissions even on a worker/build error.
    backup = Path(tempfile.mkdtemp(prefix=".splice-", dir=project))
    stack.callback(backup.rmdir)
    for i, job in enumerate(jobs):
        dest = job_dest(project, root, job)
        if dest.resolve() != dest:
            raise ValueError(f"refusing to splice through a symlink: {dest}")
        saved = backup / str(i)
        dest.replace(saved)
        stack.callback(saved.replace, dest)
    output = project / "deadcells/bin/hlboot.dat"
    if output.exists():
        saved = backup / "hlboot.dat"
        output.replace(saved)
        stack.callback(saved.replace, output)
    else:
        stack.callback(output.unlink, missing_ok=True)


def _error_owner(text: str, lineno: int, applied: list[str]) -> str | None:
    """Attribute a diagnostic only when one spliced declaration covers its line."""
    matches = []
    for name in applied:
        owner, method = parse_target_name(name)
        short = owner.rpartition(".")[2].lstrip("$").removeprefix("_")
        span = find_function_span(text, short, "new" if method == "__constructor__" else method)
        if span and text.count("\n", 0, span[0]) < lineno <= text.count("\n", 0, span[1]) + 1:
            matches.append(name)
    return matches[0] if len(matches) == 1 else None


def _unscored(fn_results, name, side, status):
    entry = {"status": status, "score": 0.0, "hl": None, "variant": side}
    fn_results.setdefault(name, {})[side] = entry
    return entry


def run_dc_full(args, jobs, pseudo_map, scorer, workdir, score_dir, project, side, fn_results) -> dict:
    """Splice one protected project copy, revert attributable errors, then score."""
    dc_root = Path(args.dc_root)
    rel_to_job = {job_src_rel(dc_root, j).as_posix(): j for j in jobs}
    reverted: dict[str, str] = {}
    applied_map: dict[str, list[str]] = {}

    def write_job(rel):
        job = rel_to_job[rel]
        curated = Path(job["path"]).read_text(encoding="utf-8")
        names = [n for n in job["funcs"] if n not in reverted]
        content, applied = splice_all(curated, names, pseudo_map)
        applied_map[rel] = [n for n, text in applied.items() if text is not None]
        job_dest(project, dc_root, job).write_text(content, encoding="utf-8")

    for rel in rel_to_job:
        write_job(rel)

    timeout = max(args.timeout * 4, 600)
    hl = project / "deadcells/bin/hlboot.dat"
    ok, output = dc_full_build(project, args.haxe_home, args.dc_full_haxe_guard, timeout)
    for _ in range(args.dc_full_max_reverts):
        if ok:
            break
        # Every diagnostic refers to the same version. Rewriting the file
        # between diagnostics shifts line numbers onto unrelated methods.
        changed = set()
        for line in output.splitlines():
            m = HAXE_ERR_RE.match(line)
            if not m:
                continue
            rel = m.group(1).removeprefix("src/")
            if rel not in rel_to_job:
                continue
            text = job_dest(project, dc_root, rel_to_job[rel]).read_text(encoding="utf-8")
            name = _error_owner(text, int(m.group(2)), applied_map[rel])
            if name and name not in reverted:
                reverted[name] = line.strip()[:200]
                changed.add(rel)
        if not changed:
            break
        for rel in changed:
            write_job(rel)
        # A failed invocation can leave output behind for the next retry.
        hl.unlink(missing_ok=True)
        ok, output = dc_full_build(project, args.haxe_home, args.dc_full_haxe_guard, timeout)
    if not ok or not hl.is_file():
        raise RuntimeError(f"[{side}] full build failed to produce hlboot.dat: {output[-2000:]}")
    artifact = Path(tempfile.mkdtemp(prefix=f"full-{side}-", dir=workdir)) / "hlboot.dat"
    shutil.move(str(hl), artifact)
    applied = {n for names in applied_map.values() for n in names}
    all_names = {n for job in jobs for n in job["funcs"]}
    for name in sorted(all_names - applied):
        if name in reverted:
            entry = _unscored(fn_results, name, side, "compile-error")
            entry.update(reverted=True, revert_reason=reverted[name])
        else:
            _unscored(fn_results, name, side, "no-pseudo")
    if applied:
        score_class(scorer, score_dir, str(artifact), sorted(applied), fn_results, side)
    return {
        "rel": "<dc-full>",
        "variant": side,
        "funcs": len(all_names),
        "applied": len(applied),
        "reverted": len(reverted),
        "mode": "dc-full",
        "compile_errors": sorted(reverted),
    }


def decompile_all(workers, cache_dir, vid, jobs) -> dict[str, str | None]:
    need = sorted({n for job in jobs for n in job["funcs"]})
    cache_dir.mkdir(parents=True, exist_ok=True)

    def cfile(name):
        return cache_dir / f"{hashlib.sha256(name.encode()).hexdigest()}.json"

    cached: dict[str, str | None] = {}
    for name in need:
        try:
            src = json.loads(cfile(name).read_text())
        except (FileNotFoundError, ValueError):
            continue
        if isinstance(src, str):
            cached[name] = src
    missing = [n for n in need if n not in cached]
    eprint(f"[{vid}] {len(cached)} cached, {len(missing)} to decompile")
    for i in range(0, len(missing), 64):
        worker = workers[(i // 64) % len(workers)]
        batch = missing[i : i + 64]
        resp = worker.request({"op": "decompile", "names": batch})
        for name in batch:
            src = resp["results"][name].get("src")
            cached[name] = src
            if src is not None:
                _cache_write(cfile(name), src)
    return cached


def process_class(args, job, pseudo, worker, workdir, side, scorer, score_dir, fn_results) -> dict:
    """Score only emitted methods, falling back to isolated builds on a batch failure."""
    curated = Path(job["path"]).read_text(encoding="utf-8")
    content, applied = splice_all(curated, job["funcs"], pseudo)
    names = []
    for name, text in applied.items():
        if text is None:
            _unscored(fn_results, name, side, "no-pseudo")
        else:
            names.append(name)
    row = {
        "rel": job["rel"],
        "variant": side,
        "funcs": len(job["funcs"]),
        "applied": len(names),
        "mode": "batch",
        "compile_errors": [],
    }

    def build(text):
        # Compiler, libraries and dependency sources are external inputs. Never
        # reuse a previous build based only on the text of the spliced file.
        out = tempfile.mkdtemp(prefix=f"build-{side}-", dir=workdir)
        req = build_request(args, job, text, out)
        return worker.request({"op": "build", **req})["build"]

    if not names:
        return row
    batch = build(content)
    if batch["ok"]:
        score_class(scorer, score_dir, batch["hl"], names, fn_results, side)
        return row

    eprint(f"[{side}] batch build failed for {job['rel']}: {batch['error'][:140]}")
    row["mode"] = "fallback"
    for name in names:
        if len(names) == 1:
            trial = batch
        else:
            text, _ = splice_all(curated, [name], pseudo)
            trial = build(text)
        if trial["ok"]:
            score_class(scorer, score_dir, trial["hl"], [name], fn_results, side)
        else:
            row["compile_errors"].append(name)
            _unscored(fn_results, name, side, "compile-error")
    return row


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
            if args.backend == "haxe" and job["rel"] in wanted:
                picked.append(job)
                continue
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
        files[rel] = content if rel == job["rel"] else p.read_text(encoding="utf-8")
    return {
        "backend": "haxe",
        "files": files,
        "main": args.main,
        "out_dir": out_dir,
        "timeout": args.timeout,
    }


def score_class(scorer, cache_dir, hl, names, fn_results, side):
    key = hashlib.sha256(json.dumps([_file_digest(Path(hl)), sorted(names)]).encode()).hexdigest()
    cf = cache_dir / f"{key}.json"
    try:
        results = json.loads(cf.read_text())
    except (FileNotFoundError, ValueError):
        results = scorer.request({"op": "score", "hl": hl, "names": names})["results"]
        if all(r["verdict"] != "ERROR" for r in results):
            _cache_write(cf, results)
    for r in results:
        name = r["name"]
        verdict = r.get("verdict", "ERROR")
        status = {
            "EXACT": "exact",
            "EQUIVALENT": "equivalent",
            "DIFFERENT": "partial",
            "MISSING": "missing",
        }.get(verdict, "error")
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
        if a is None or b is None or "error" in (a["status"], b["status"]):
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
