"""Worker process for `python -m crashtest splice`.

Two roles, selected with --role:

  decomp  Loads the original bytecode image once (through whatever crashlink
          PYTHONPATH points at), answers JSON-lines requests to decompile
          functions to pseudo-Haxe, and to build a spliced class file into a
          .hl (backend "dc" uses DeadCellsDecomp's tools/stub_build.py imported
          by path; backend "haxe" compiles a whole tiny project with haxe).

  score   Loads the original image once and scores (hl_path, names) requests
          with crashlink's opcode score + behavioural signatures - the same
          classification tools/diff_opcodes.py uses (EXACT / EQUIVALENT /
          DIFFERENT / MISSING).

Protocol: one JSON object per line on stdin, one JSON object per line on
stdout. Requests are processed serially; "ping" -> {"ok": true}.

This file intentionally imports no crashlink at module level for the "score"
role differences - everything heavy is inside role setup.
"""

from __future__ import annotations

import argparse
import difflib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Brace matching / span helpers (same semantics as DeadCellsDecomp
# tools/agent_pipeline.py, vendored so the harness does not depend on that
# project's internals).
# ---------------------------------------------------------------------------


def _match_brace(text: str, open_pos: int):
    depth = 0
    i = open_pos
    n = len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j == -1 else j + 1
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j == -1 else j + 2
            continue
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
            i += 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def find_class_span(content: str, class_name: str):
    """(start, end) char offsets of `class <class_name> { ... }` (first match),
    or None. Tolerates dotted package prefixes and a leading '$'."""
    m = re.search(r"\bclass\s+(?:\w+\.)*\$?" + re.escape(class_name) + r"\b[^{]*\{", content)
    if not m:
        return None
    end = _match_brace(content, m.end() - 1)
    if end is None:
        return None
    return (m.start(), end + 1)


def find_function_span(content: str, class_name: str, method_name: str):
    """(start, end) of one method's full declaration inside `class_name`, or
    None when missing/ambiguous. Same contract as agent_pipeline's."""
    class_m = re.search(r"\bclass\s+(?:\w+\.)*\$?" + re.escape(class_name) + r"\b[^{]*\{", content)
    if not class_m:
        return None
    class_body_end = _match_brace(content, class_m.end() - 1)
    if class_body_end is None:
        return None
    class_body = content[class_m.end() : class_body_end]
    method_re = re.compile(r"\bfunction\s+" + re.escape(method_name) + r"\s*\(")
    matches = list(method_re.finditer(class_body))
    if len(matches) != 1:
        return None
    func_m = matches[0]
    open_brace = class_body.find("{", func_m.end())
    if open_brace == -1:
        return None
    close_brace = _match_brace(class_body, open_brace)
    if close_brace is None:
        return None
    line_start = class_body.rfind("\n", 0, func_m.start()) + 1
    return (class_m.end() + line_start, class_m.end() + close_brace + 1)


def list_class_methods(content: str, class_name: str):
    """All `function name(` declarations at brace depth 0 of the first matching
    class body -> list of method names (constructors reported as 'new')."""
    span = find_class_span(content, class_name)
    if span is None:
        return []
    body = content[span[0] : span[1]]
    # find the class body's opening brace, then scan depth-0 for `function`
    open_brace = body.find("{")
    if open_brace == -1:
        return []
    names = []
    depth = 0
    i = open_brace
    n = len(body)
    pat = re.compile(r"\bfunction\s+(\w+)\s*\(")
    while i < n:
        c = body[i]
        if body.startswith("//", i):
            j = body.find("\n", i)
            i = n if j == -1 else j + 1
            continue
        if body.startswith("/*", i):
            j = body.find("*/", i + 2)
            i = n if j == -1 else j + 2
            continue
        if c == '"':
            i += 1
            while i < n and body[i] != '"':
                i += 2 if body[i] == "\\" else 1
            i += 1
            continue
        if c == "{":
            depth += 1
            i += 1
            continue
        if c == "}":
            depth -= 1
            i += 1
            continue
        if depth == 1:
            m = pat.match(body, i)
            if m:
                names.append(m.group(1))
                # skip past the parameter list's opening paren region is
                # unnecessary; the '{' of the body will bump depth anyway
        i += 1
    return names


def splice_method(file_content: str, span, method_text: str) -> str:
    import textwrap

    indent = re.match(r"[ \t]*", file_content[span[0] :]).group(0)
    reindented = textwrap.indent(textwrap.dedent(method_text.strip("\n")), indent)
    return file_content[: span[0]] + reindented + "\n" + file_content[span[1] :]


def parse_target_name(item_name: str):
    """'$Class.method' / 'pack.Class.method' -> (owner_fqn, method_name)."""
    name = item_name[1:] if item_name.startswith("$") else item_name
    parts = name.split(".")
    owner = ".".join(parts[:-1])
    method = parts[-1]
    return owner, method


# ---------------------------------------------------------------------------
# Shared bytecode loading
# ---------------------------------------------------------------------------


class Image:
    def __init__(self, path: str):
        from crashlink.core import Bytecode, SearchIndex

        self.code = Bytecode.from_path(path)
        self.index = SearchIndex.build(self.code)

    def func(self, name: str):
        from crashlink.core import Function

        funcs = self.index._full.get(name)
        if funcs and isinstance(funcs[0], Function):
            return funcs[0]
        return None


# ---------------------------------------------------------------------------
# role: decomp
# ---------------------------------------------------------------------------


class DecompWorker:
    def __init__(self, original: str, dc_tools: str | None, haxe_home: str | None):
        self.original = original
        t0 = time.time()
        self.image = Image(original)
        self._log(f"image loaded in {time.time() - t0:.1f}s")
        self.dc_tools = dc_tools
        self._stub_mods = {}  # lazily imported DC stub_build module
        if haxe_home:
            os.environ["PATH"] = haxe_home + os.pathsep + os.environ.get("PATH", "")
            os.environ.setdefault("HAXE_STD_PATH", str(Path(haxe_home) / "std"))
        os.environ.setdefault("HAXE_GUARD_SLOTS", "4")

    def _log(self, msg: str) -> None:
        print(f"[worker] {msg}", file=sys.stderr, flush=True)

    # -- decompile ---------------------------------------------------------

    def decompile(self, names: list[str]) -> dict:
        from crashlink.decomp import IRFunction
        from crashlink.pseudo import pseudo

        out = {}
        for name in names:
            func = self.image.func(name)
            if func is None:
                out[name] = {"error": "not a Function in original image"}
                continue
            try:
                src = pseudo(IRFunction(self.image.code, func))
            except Exception as exc:  # pseudo() itself never raises, be safe
                out[name] = {"error": f"{type(exc).__name__}: {exc}"}
                continue
            if "decompilation failed:" in src:
                out[name] = {"error": src.splitlines()[0].strip("/").strip()}
                continue
            out[name] = {"src": src}
        return out

    # -- DC stub-build backend ---------------------------------------------

    def _load_stub_build(self):
        if "mod" in self._stub_mods:
            return self._stub_mods["mod"]
        if not self.dc_tools:
            raise RuntimeError("dc_tools not configured for backend=dc")
        path = Path(self.dc_tools) / "stub_build.py"
        spec = importlib.util.spec_from_file_location("dc_stub_build", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # Reuse the already-loaded original image for crashlink stubs instead
        # of paying a second ~2-3 GB hlboot.dat load per worker.
        mod._SHARED_CODE = self.image.code
        self._stub_mods["mod"] = mod
        return mod

    def _dc_builder_parts(self):
        """(index, stubber) shared across builds in this worker."""
        if "parts" in self._stub_mods:
            return self._stub_mods["parts"]
        mod = self._load_stub_build()
        index = mod.RepoIndex()
        stubber = mod.Stubber(index, Path(self.original))
        stubber.code = self.image.code
        stubber._load_tried = True
        self._stub_mods["parts"] = (mod, index, stubber)
        return mod, index, stubber

    def build_dc(self, req: dict) -> dict:
        """Build one class file (already spliced) against dependency stubs.

        req: {rel, content, out_dir, target_fqns, timeout}
        Returns {ok, hl, error, compile_seconds}.
        """
        mod, index, stubber = self._dc_builder_parts()
        rel = req["rel"]
        content = req["content"]
        out_dir = Path(req["out_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        proj = out_dir / "proj"
        src_dir = proj / "src"
        if src_dir.exists():
            import shutil

            shutil.rmtree(src_dir)
        src_dir.mkdir(parents=True, exist_ok=True)
        hl_path = out_dir / "out.hl"

        builder = mod.Builder(index, stubber, proj)
        builder._write(rel, content, "target")
        builder._register_written(rel, content, None, "target")
        own_fqns = set(index.file_types.get(rel, ()))
        target_fqns = list(req.get("target_fqns") or [])
        if not target_fqns:
            stem = Path(rel).stem
            pkg_m = mod.PACKAGE_RE.search(content)
            pkg = pkg_m.group(1) if pkg_m else ""
            main_fqn = f"{pkg}.{stem}" if pkg else stem
            if main_fqn in index.type_file:
                target_fqns = [main_fqn]
            elif index.file_types.get(rel):
                target_fqns = [index.file_types[rel][0]]

        initial_deps = mod.referenced_types(content, own_fqns, index)
        builder.stub_closure(sorted(initial_deps), own_fqns)

        keep_vars = "".join(f"    static var __keep{i}: {fqn};\n" for i, fqn in enumerate(target_fqns))
        (src_dir / "_StubMain.hx").write_text(
            "class _StubMain {\n" + keep_vars + "    static function main(): Void {}\n}\n",
            encoding="utf-8",
        )
        (proj / "build.hxml").write_text(
            "-cp src\n"
            "-lib castle\n"
            "-lib hscript\n"
            "-lib hlsteam\n"
            "-D hl_check_align\n"
            "-D windowSize=1280x720\n"
            "-dce no\n"
            "-main _StubMain\n"
            f'-hl "{hl_path}"\n',
            encoding="utf-8",
        )

        timeout = float(req.get("timeout", 180.0))
        max_iter = int(req.get("max_iterations", 60))
        total_compile = 0.0
        rc, output = 1, ""
        for iteration in range(max_iter + 1):
            rc, output, elapsed = builder.compile_once(hl_path, timeout)
            total_compile += elapsed
            (proj / "haxe.log").write_text(output, encoding="utf-8")
            self._log(f"build {rel} round {iteration} rc={rc} in {elapsed:.1f}s")
            if rc == 0:
                break
            added = False
            missing = sorted(set(mod.CLASS_NOT_FOUND_RE.findall(output)))
            if missing and builder.stub_closure(missing, own_fqns):
                added = True
            mod_missing = [f"{m}.{t}" for m, t in mod.MODULE_TYPE_RE.findall(output)]
            if mod_missing and builder.stub_closure(mod_missing, own_fqns):
                added = True
            patched = False
            for line in output.splitlines():
                loc = mod.ERROR_LOC_RE.match(line)
                src_line = ""
                if loc:
                    lrel = loc.group(1)
                    if lrel.startswith("src/"):
                        lrel = lrel[4:]
                    p = builder.src / lrel
                    if p.is_file():
                        rows = p.read_text(encoding="utf-8", errors="ignore").splitlines()
                        ln = int(loc.group(2))
                        if ln in range(1, len(rows) + 1):
                            src_line = rows[ln - 1]
                mh = mod.HAS_NO_FIELD_RE.search(line)
                if mh:
                    tname, field = mh.group(1), mh.group(2)
                else:
                    mf = mod.FIELD_NOT_FOUND_RE.search(line)
                    if not mf:
                        continue
                    field, tname = mf.group(1), mf.group(2)
                clean = tname.strip().lstrip("$")
                for pre in ("Class" + mod.LT, "Type" + mod.LT):
                    if clean.startswith(pre):
                        clean = clean[len(pre) :]
                if clean.endswith(mod.GT):
                    clean = clean[:-1]
                kind = "method" if re.search(rf"\b{re.escape(field)}\s*\(", src_line) else "var"
                short = clean.rsplit(".", 1)[-1]
                is_static = (
                    re.search(rf"\b{re.escape(short)}\s*\.\s*{re.escape(field)}\b", src_line) is not None
                )
                if builder.patch_member(tname, field, kind, is_static):
                    patched = True
            for fqn in sorted(set(mod.TYPE_PARAMS_RE.findall(output))):
                short = fqn.rsplit(".", 1)[-1]
                builder.non_generic.add(short)
                if builder.strip_all(short):
                    patched = True
            if not added and not patched:
                break
        if rc != 0 or not hl_path.is_file():
            errs = [ln for ln in output.splitlines() if ln.strip()]
            errlines = [ln for ln in errs if re.search(r":\d+: characters|error", ln, re.I)] or errs
            return {
                "ok": False,
                "error": "\n".join(errlines[:15]),
                "compile_seconds": total_compile,
                "hl": None,
            }
        return {
            "ok": True,
            "hl": str(hl_path),
            "compile_seconds": total_compile,
            "stubs": builder.stub_count,
        }

    def build_haxe(self, req: dict) -> dict:
        """Toy backend: write the given source files into a temp project and
        run `haxe build.hxml`. req: {files: {rel: content}, main, out_dir,
        hxml_extra}."""
        out_dir = Path(req["out_dir"])
        proj = out_dir / "proj"
        src_dir = proj / "src"
        if proj.exists():
            import shutil

            shutil.rmtree(proj)
        src_dir.mkdir(parents=True, exist_ok=True)
        for rel, text in req["files"].items():
            dest = src_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8")
        hl_path = out_dir / "out.hl"
        extra = req.get("hxml_extra", "")
        (proj / "build.hxml").write_text(
            f'-cp src\n-main {req["main"]}\n-dce no\n{extra}-hl "{hl_path}"\n',
            encoding="utf-8",
        )
        env = dict(os.environ)
        t0 = time.time()
        try:
            r = subprocess.run(
                ["haxe", "build.hxml"],
                cwd=proj,
                env=env,
                capture_output=True,
                text=True,
                timeout=float(req.get("timeout", 120)),
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "haxe timed out", "hl": None, "compile_seconds": time.time() - t0}
        output = (r.stdout or "") + (r.stderr or "")
        (proj / "haxe.log").write_text(output, encoding="utf-8")
        if r.returncode != 0 or not hl_path.is_file():
            errs = [ln for ln in output.splitlines() if ln.strip()]
            errlines = [ln for ln in errs if re.search(r":\d+:|error", ln, re.I)] or errs
            return {
                "ok": False,
                "error": "\n".join(errlines[:15]),
                "hl": None,
                "compile_seconds": time.time() - t0,
            }
        return {"ok": True, "hl": str(hl_path), "compile_seconds": time.time() - t0}

    def handle(self, req: dict) -> dict:
        op = req.get("op")
        if op == "ping":
            return {"ok": True}
        if op == "decompile":
            return {"ok": True, "results": self.decompile(req["names"])}
        if op == "funcs":
            from crashlink.core import Function

            names = [
                n for n, funcs in self.image.index._full.items() if funcs and isinstance(funcs[0], Function)
            ]
            return {"ok": True, "names": names}
        if op == "build":
            backend = req.get("backend", "dc")
            try:
                if backend == "dc":
                    res = self.build_dc(req)
                elif backend == "haxe":
                    res = self.build_haxe(req)
                else:
                    res = {"ok": False, "error": f"unknown backend {backend!r}", "hl": None}
            except Exception as exc:
                res = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "hl": None}
            return {"ok": True, "build": res}
        return {"ok": False, "error": f"unknown op {op!r}"}


# ---------------------------------------------------------------------------
# role: score
# ---------------------------------------------------------------------------


def _fmt_operand(val, code) -> str:
    from crashlink.core import (
        Reg,
        bytesRef,
        fIndex,
        floatRef,
        gIndex,
        intRef,
        strRef,
        tIndex,
    )
    from crashlink.disasm import type_name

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


def func_asm_lines(code, func) -> list[str]:
    lines = []
    for op in func.ops:
        parts = [op.op or "?"] + [_fmt_operand(v, code) for v in op.df.values()]
        lines.append(". ".join(parts))
    return lines


def opcode_score(a_lines, b_lines) -> float:
    if not a_lines and not b_lines:
        return 1.0
    return difflib.SequenceMatcher(None, a_lines, b_lines).ratio()


class ScoreWorker:
    def __init__(self, original: str):
        self.image = Image(original)
        self._cache = {}  # hl_path -> (mtime, size, Image|None, error)

    def _load_recompiled(self, hl: str):
        p = Path(hl)
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
        hit = self._cache.get(key)
        if hit is not None:
            return hit[2], hit[3]
        try:
            img = Image(str(p))
            err = None
        except Exception as exc:
            img, err = None, f"{type(exc).__name__}: {exc}"
        # bound the cache: stub .hl images are small but keep it tidy
        if len(self._cache) > 24:
            self._cache.clear()
        self._cache[key] = (st.st_mtime_ns, st.st_size, img, err)
        return img, err

    def score(self, hl: str, names: list[str], want_diff: bool) -> list[dict]:
        from crashlink.equivalence import signature

        img, err = self._load_recompiled(hl)
        results = []
        for name in names:
            of = self.image.func(name)
            if of is None:
                results.append({"name": name, "verdict": "MISSING", "missing_in": "original", "score": 0.0})
                continue
            if img is None:
                results.append({"name": name, "verdict": "ERROR", "error": err, "score": 0.0})
                continue
            rf = img.func(name)
            if rf is None:
                results.append(
                    {
                        "name": name,
                        "verdict": "MISSING",
                        "missing_in": "recompiled",
                        "score": 0.0,
                        "orig_ops": len(of.ops),
                    }
                )
                continue
            a = func_asm_lines(self.image.code, of)
            b = func_asm_lines(img.code, rf)
            s = opcode_score(a, b)
            try:
                so = signature(self.image.code, of)
                sr = signature(img.code, rf)
                equiv = so.digest is not None and so.matches(sr)
            except Exception:
                equiv = False
            if s == 1.0:
                verdict = "EXACT"
            elif equiv:
                verdict = "EQUIVALENT"
            else:
                verdict = "DIFFERENT"
            rec = {"name": name, "verdict": verdict, "score": s, "orig_ops": len(a), "recomp_ops": len(b)}
            if want_diff and verdict == "DIFFERENT":
                rec["diff"] = "\n".join(
                    difflib.unified_diff(a, b, fromfile="orig", tofile="rec", lineterm="", n=2)
                )
            results.append(rec)
        return results

    def handle(self, req: dict) -> dict:
        if req.get("op") == "ping":
            return {"ok": True}
        if req.get("op") == "score":
            try:
                results = self.score(req["hl"], req["names"], bool(req.get("diff", False)))
                return {"ok": True, "results": results}
            except Exception as exc:
                return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return {"ok": False, "error": f"unknown op {req.get('op')!r}"}


# ---------------------------------------------------------------------------
# process plumbing
# ---------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", choices=["decomp", "score"], required=True)
    ap.add_argument("--original", required=True)
    ap.add_argument("--dc-tools")
    ap.add_argument("--haxe-home")
    args = ap.parse_args()

    if args.role == "score":
        worker = ScoreWorker(args.original)
    else:
        worker = DecompWorker(args.original, args.dc_tools, args.haxe_home)

    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            out.write(json.dumps({"ok": False, "error": f"bad json: {exc}"}) + "\n")
            out.flush()
            continue
        try:
            resp = worker.handle(req)
        except Exception as exc:
            resp = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        out.write(json.dumps(resp) + "\n")
        out.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
