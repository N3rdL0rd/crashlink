# crashtest splice A/B harness

`python -m crashtest splice` measures the effect of decompiler emission changes
on real code: it decompiles a sample of functions with two crashlink trees
(A = baseline, B = candidate), splices the pseudo-Haxe back into a curated
project, compiles, and scores the recompiled bytecode against the original
bytecode. A match requires equal behavioural signatures. `exact` also
requires identical opcode text; `equivalent` allows different instructions.
The opcode similarity score alone does not establish a match. A method
that could not be emitted or spliced is `no-pseudo`, even if the curated
method would have matched.

## Backends

- `dc` (default): per-class stub builds via DeadCellsDecomp's
  `tools/stub_build.py`. Missing dependency stubs can cause compile errors.
- `haxe`: a project with `src/` and a main class (`Main` by default), no
  Dead Cells dependencies.
- `dc-full`: splice into two **full copies** of the curated Dead Cells
  project and run `haxe build.opengl.hxml`. Compile errors are
  attributed to a spliced function by `file:line` + span bookkeeping; that
  function is reverted to curated text and the build retried (cap
  `--dc-full-max-reverts`, default 12). A function that compiles in only one
  variant is itself a result (`compile-error` status). Everything that
  survives is scored from the built `deadcells/bin/hlboot.dat`.

## Usage

Install Haxe on `PATH` or pass `--haxe-home` pointing to a toolchain
directory containing `haxe` and `std/`. Use `--scorer-tree` to select the
scoring implementation (default: `--tree-a`).

```bash
python -m crashtest splice --backend haxe \
  --tree-a ./baseline --tree-b ./candidate \
  --project ./example --original ./example/original.hl \
  --sample all --workdir ./work --json-out results.json
```

For `dc-full`, configure the project's Haxe libraries (including castle,
hscript and hlsteam) and prepare two separate, disposable copies. Their
`deadcells/src/` Haxe files and `deadcells/build.opengl.hxml` must match
`--dc-root`. Do not use symlinks for these paths or the build output, or
run another build in either copy during the comparison.

```bash
python -m crashtest splice --backend dc-full \
  --tree-a ./baseline --tree-b ./candidate \
  --original ./DeadCellsDecomp/hlboot.dat --dc-root ./DeadCellsDecomp \
  --dc-full-a ./project-a --dc-full-b ./project-b \
  --sample random --n 120 --seed 1 \
  --workdir ./work --json-out results.json
```

The harness restores the selected sources and any previous
`deadcells/bin/hlboot.dat` after each build, including on build errors.
Other project build outputs may change. To use a compiler slot guard,
pass its path with `--dc-full-haxe-guard`.

Reuse a `--workdir` to cache successful decompilations and scores. Builds
run in fresh directories or project copies. The work directory retains
compiled images and worker logs; remove it when you no longer need them.
