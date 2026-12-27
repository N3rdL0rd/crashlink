---
slug: /paired-recovery
title: Source-assisted recovery
---

Use this workflow to propose edits to generated Haxe that already compiles. The ordinary decompiler never runs the project compiler or edits the source tree. The optional passes expect UTF-8 Haxe modules under `src/game`. Many rules target specific Dead Cells methods, local names and library versions. They are not general Haxe transformations. Always rebuild and verify.

## Pick a starting point

- `python -m crashlink.pseudo.roundtrip project original.hl methods.txt --build build.hxml > proposal.diff` checks the methods listed in `methods.txt` (one fully qualified name per line) against a temporary build. The HXML file must be in the project root and produce `bin/hlboot.dat`. Omit `--build` to generate a diff without compiling. Haxe macros run project code. Use only trusted projects.
- `python -m crashlink.pseudo.paired --help` and `python -m crashlink.pseudo.refine --help` take paired disassembly directories and additional layout evidence. Each file in a disassembly directory is named for a fully qualified method and contains a zlib-compressed JSON array of resolved opcode lines. Use the same formatter on both images. The two commands propose a new tree and produce a record of the rules used. The Python API `crashlink.pseudo.retry.propose` also takes the two register type lists.
- Use the workflow below for the narrower case of matching parent instructions with different anonymous child signatures.

**Check the whole diff.** `--build` checks only the listed methods. A proposal can also change shared declarations, other methods and vendor code. Compare previously passing functions before accepting the patch.

## Paired input formats

Both `paired` and `refine` take a JSON object mapping method names to `[originalOpcodeCount, rebuiltOpcodeCount]`. For a missing rebuilt method, `paired` accepts `null` as the second count to propose a class name correction. `passed`, `--include` and `--exclude` are text files with one name per line. Selecting methods does not restrict project-wide layout and type proposals.

- For `paired`, each field file maps class names to ordered lists of field names.
- For `refine`, each field file maps class names to ordered lists of `[fieldName, typeName]` pairs. Each shapes file is an array of such lists, one per virtual record. Use the same type names as the snapshot command, for example `obj:hl.types.ArrayObj`.

## Checking anonymous children

An anonymous closure can appear as the same placeholder in two instruction listings even when its body changed. Inspect `StaticClosure` and `InstanceClosure` at corresponding instruction offsets. Compare the strict signatures of the actual callees, including the lifted callbacks they invoke. Never pair by image-local function ID.

Install the repository's CI dependencies for the snapshot formatter. Put the fully qualified names of the affected parents in `parents.txt`, one per line. Use two project directories. The base contains the last accepted changes. The trial contains the source corresponding to the compared build. Compile both with the same compiler, definitions and libraries. Keep the snapshots private because they include disassembly and resolved constants.

~~~sh
python -m crashlink.pseudo.retry snapshot original.hl parents.txt ref.json
python -m crashlink.pseudo.retry snapshot trial/bin/client.hl parents.txt trial.json
python -m crashlink.pseudo.retry prepare ref.json trial.json base trial attempt
~~~

The source pass reads eligible method bodies from the trial, applies structural rules, and writes them into a copy of the base. The output must be outside the two inputs and must not exist. Inspect the shared files listed by the command. The optional `--dynamic` flag also tries to recover object array returns on dynamic methods and their callers. It can affect many modules.

Compile the attempt separately. Replace the file and build paths here with your own. The comparison writes passing names to standard output. Exit code 1 indicates a partial result or an error, so check diagnostics and require a successful final comparison.

~~~sh
(cd attempt && haxe build.match.hxml)
python -m crashlink.pseudo.retry snapshot attempt/bin/client.hl parents.txt rebuilt.json
python -m crashlink.pseudo.retry compare ref.json rebuilt.json > verified.txt
~~~

If some proposals failed, review the list and repeat from the untouched base. Select only passing parents. Do a second build and comparison because removing failed edits can also remove type information. The following assumes a nonempty selection.

~~~sh
python -m crashlink.pseudo.retry prepare ref.json trial.json base trial selected --select verified.txt
(cd selected && haxe build.match.hxml)
python -m crashlink.pseudo.retry snapshot selected/bin/client.hl parents.txt selected.json
python -m crashlink.pseudo.retry compare ref.json selected.json --select verified.txt
~~~

Before adopting changes, compare **all** previously passing functions as well. A matching signature models named calls by callee identity. It does not independently verify those callees or guarantee binary identity. Regenerate both sets of signatures when changing verifier versions.
