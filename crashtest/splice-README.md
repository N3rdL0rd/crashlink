# crashtest splice A/B harness

`python -m crashtest splice` measures the effect of decompiler emission changes
on real code: it decompiles a sample of functions with two crashlink trees
(A = baseline, B = candidate), splices the pseudo-Haxe back into a curated
project, compiles, and scores the recompiled bytecode against the original
`hlboot.dat` with the equivalence engine + opcode diff.

## Backends

- `dc` (default): per-class stub builds via DeadCellsDecomp's
  `tools/stub_build.py`. Fast but the stub graph is incomplete, so most
  classes fail to compile.
- `haxe`: toy multi-file project, no Dead Cells dependencies.
- `dc-full`: splice into two **full copies** of the curated Dead Cells
  project and run the real `haxe build.opengl.hxml`. Compile errors are
  attributed to a spliced function by `file:line` + span bookkeeping; that
  function is reverted to curated text and the build retried (cap
  `--dc-full-max-reverts`, default 12). A function that compiles in only one
  variant is itself a result (`compile-error` status). Everything that
  survives is scored from the built `deadcells/bin/hlboot.dat`.

## dc-full usage

```bash
# two pristine copies of the curated project (DeadCellsDecomp checkout,
# including deadcells/hlboot.dat link and .haxe405-libs)
cp -r ~/code/DeadCellsDecomp /mnt/storage/improve/proj-A
cp -r ~/code/DeadCellsDecomp /mnt/storage/improve/proj-B

HAXELIB_PATH=<proj>/.haxe405-libs/haxelib \
python -m crashtest splice \
  --backend dc-full \
  --tree-a <baseline crashlink tree> \
  --tree-b <candidate crashlink tree> \
  --scorer-tree <baseline crashlink tree> \
  --original ~/code/DeadCellsDecomp/hlboot.dat \
  --dc-root ~/code/DeadCellsDecomp \
  --dc-full-a /mnt/storage/improve/proj-A \
  --dc-full-b /mnt/storage/improve/proj-B \
  --dc-full-haxe-guard ~/code/DeadCellsDecomp/tools/haxe_guard.sh \
  --sample random --n 120 --seed 1 \
  --workdir <workdir> --json-out results.json
```

Notes:

- Do **not** wrap the main process in `/mnt/storage/improve/heavy`: the
  worker subprocesses already take heavy slots, and the main process holding
  one starves the last worker (deadlock). Workers are wrapped automatically.
- `HAXELIB_PATH` must point at the 4.0.5 haxelib
  (`.haxe405-libs/haxelib`) so `haxe build.opengl.hxml` resolves castle /
  hscript / hlsteam.
- The build is incremental after the first run; each revert iteration costs
  ~10 s. Expect ~100 s for the first full build per variant.
- Decompiles are disk-cached under `<workdir>/decomp/<variant>/` and scores
  under `<workdir>/scores/`; re-running with the same trees reuses both.
- Curated files differ from raw decompiler output (hand-fixed, ~83% already
  match), so identical A/B pseudo text is skipped implicitly: it produces
  identical outcomes. The A-vs-B delta is what matters.
