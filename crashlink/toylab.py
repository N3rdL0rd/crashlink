"""Compile a toy Haxe file with a configurable Haxe and print its HL opcodes.

`crashlink toylab FILE.hx [NAMES...] [--all]` runs `haxe -hl` on the file and
disassembles the resulting functions, so a source-shape question costs seconds
instead of a whole-project build.

The compiler defaults to `haxe` on PATH; set `CRASHLINK_HAXE` to a Haxe binary
and `CRASHLINK_HAXE_STD` to its `std` directory to use another version (e.g.
Haxe 4.0.5 for bytecode-v5-faithful output).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional


def compile_hx(
    path: Path, *, output_dir: Path, haxe: Optional[str] = None, std: Optional[str] = None
) -> Path:
    """Compile `path` (.hx) into an unused output location and return the .hl path.

    The class is the file stem; `-dce no` keeps every function so `--all` sees
    the whole file."""
    binary = haxe or os.environ.get("CRASHLINK_HAXE", "haxe")
    env = dict(os.environ)
    std_path = std or os.environ.get("CRASHLINK_HAXE_STD")
    if std_path:
        env["HAXE_STD_PATH"] = std_path
    out = output_dir / (path.stem + ".hl")
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"refusing to overwrite {out}")
    cmd = [binary, "-hl", str(out), "-main", path.stem, "-cp", str(path.parent), "-dce", "no"]
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if proc.returncode != 0 or not out.exists():
        raise RuntimeError(f"haxe failed:\n{proc.stdout}{proc.stderr}")
    return out


def selected_names(idx, cls: str, names: List[str], all_: bool) -> List[str]:
    """The function names to print: explicit names, or every function of the
    file's classes with `--all`."""
    if names:
        return names
    if not all_:
        return []
    return sorted(n for n in idx._full if n.lstrip("$").split(".")[0] == cls or n.startswith(cls + "."))


def print_ops(code, idx, names: List[str]) -> List[str]:
    """Print resolved opcode lines for each named function; returns missing names."""
    from .core import Function
    from .diffing import func_asm_lines

    missing = []
    for name in names:
        found = None
        label = name
        for cand in (name, f"${name}", name.lstrip("$"), f"${name.lstrip('$')}"):
            hits = idx._full.get(cand)
            if hits and isinstance(hits[0], Function):
                found, label = hits[0], cand
                break
        if found is None:
            missing.append(name)
            print(f"===== {name}: not found", file=sys.stderr)
            continue
        print(f"===== {label}")
        for line in func_asm_lines(code, found):
            print("  " + line)
    return missing
