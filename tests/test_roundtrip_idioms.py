"""The idiom round-trip corpus must not regress against its committed baseline.

`crashtest idioms` compiles every toy program in `crashtest/idioms/`, decompiles
it, recompiles and compares opcodes, equivalence signatures and (when a
HashLink runtime is available) runtime behaviour. This test reruns the corpus
and fails when any idiom gets *worse* than the recorded baseline — the idioms
that already fail are the known TODO list for the decompiler slices, so only
regressions fail here.

`CRASHTEST_IDIOMS_FILTER` selects slugs by substring; `CRASHTEST_IDIOMS_JOBS`
caps workers (default 4).
"""

import os

import pytest

from crashtest import idioms
from crashtest.behavior import resolve_hl_runtime


def _haxe():
    spec = os.environ.get("CRASHTEST_HAXE")
    tool = idioms.resolve_haxe(spec)
    if tool is None:
        pytest.skip("no haxe compiler found (set CRASHTEST_HAXE or install haxe)")
    return tool


def test_idiom_corpus_no_regressions() -> None:
    tool = _haxe()
    filt = os.environ.get("CRASHTEST_IDIOMS_FILTER")
    all_idioms = idioms.discover_idioms()
    selected = [i for i in all_idioms if filt in i.slug] if filt else all_idioms
    assert selected, "no idioms selected"
    assert len({i.slug for i in selected}) == len(selected), "duplicate idiom slugs"
    jobs = int(os.environ.get("CRASHTEST_IDIOMS_JOBS", "4"))
    runtime = resolve_hl_runtime()
    results, tool = idioms.run_corpus(idioms=selected, tool=tool, jobs=jobs, runtime=runtime)
    baseline = idioms.load_baseline()
    base = idioms.baseline_results(baseline, tool.version)
    if not base:
        # Compiler versions differ in opcode layout. Compilation failures of
        # the input fixtures and incorrect executions are never layout noise.
        crashes = [
            r
            for r in results
            if not r.compile_ok or r.behavior is False or (r.error and not r.error.startswith("recompile:"))
        ]
        assert not crashes, "idioms crashed without a matching baseline:\n" + "\n".join(
            f"  {r.slug}: {r.error}" for r in crashes
        )
        pytest.skip(f"no baseline for haxe {tool.version}; run `crashtest idioms --update-baseline`")
    if filt:
        base = [r for r in base if filt in r.slug]
    problems = idioms.regressions(results, base)
    assert not problems, "idiom corpus regressions vs baseline:\n" + "\n".join(f"  {p}" for p in problems)


def test_filtered_check_does_not_replace_the_baseline(tmp_path):
    import argparse

    parser = argparse.ArgumentParser()
    idioms.add_parser(parser.add_subparsers())
    baseline = tmp_path / "baseline.json"
    baseline.write_text('{"versions": {"4.0.5": {"idioms": []}}}')
    args = parser.parse_args(["idioms", "--baseline", str(baseline), "-k", "Array", "--update-baseline"])
    assert idioms.main(args) != 0
    assert baseline.read_text() == '{"versions": {"4.0.5": {"idioms": []}}}'


def test_no_runtime_skips_execution_even_when_installed(tmp_path, monkeypatch):
    tool = _haxe()
    monkeypatch.setenv("HL_RUNTIME", str(tmp_path / "must-not-run"))
    sample = next(i for i in idioms.discover_idioms() if i.slug == "ArrayBounds")
    results, _ = idioms.run_corpus([sample], tool, runtime=None)
    assert results[0].recompile_ok and results[0].behavior is None
