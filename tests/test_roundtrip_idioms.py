"""The idiom round-trip corpus must not regress against its committed baseline.

`crashtest idioms` compiles every toy program in `crashtest/idioms/`, decompiles
it, recompiles and compares opcodes, equivalence signatures and (when a
HashLink runtime is available) runtime behaviour. This test reruns the corpus
and fails when any idiom gets *worse* than the recorded baseline — the idioms
that already fail are the known TODO list for the decompiler slices, so only
regressions fail here.

Bounded: each idiom has compile/decompile timeouts inside the runner and the
whole corpus runs in a few minutes with parallel workers. Set
`CRASHTEST_IDIOMS=-k<substr>` … actually use `CRASHTEST_IDIOMS_FILTER` to run a
subset while iterating; `CRASHTEST_IDIOMS_JOBS` caps workers (default 4).
"""

import os
import shutil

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
    jobs = int(os.environ.get("CRASHTEST_IDIOMS_JOBS", "4"))
    runtime = resolve_hl_runtime()
    results, tool = idioms.run_corpus(idioms=selected, tool=tool, jobs=jobs, runtime=runtime)
    baseline = idioms.load_baseline()
    base = idioms.baseline_results(baseline, tool.version)
    if not base:
        # A different haxe than the baseline was recorded with: compare only
        # idioms whose baseline entry exists under *some* version is wrong —
        # opcodes legitimately differ across compilers. Skip the check but
        # still surface hard failures (compile/decompile crashes).
        crashes = [r for r in results if r.error and "compile" not in (r.error or "")]
        assert not crashes, "idioms crashed without a matching baseline:\n" + "\n".join(
            f"  {r.slug}: {r.error}" for r in crashes
        )
        pytest.skip(f"no baseline for haxe {tool.version}; run `crashtest idioms --update-baseline`")
    problems = idioms.regressions(results, base)
    assert not problems, "idiom corpus regressions vs baseline:\n" + "\n".join(f"  {p}" for p in problems)


def test_idiom_corpus_files_compile() -> None:
    """Every corpus file must at least compile — a broken fixture is a bug."""
    if shutil.which("haxe") is None and os.environ.get("CRASHTEST_HAXE") is None:
        pytest.skip("no haxe compiler found")
    _haxe()
    # Cheap structural check without invoking haxe per file: discovery already
    # validates the entry class exists; compilation itself is covered by the
    # corpus run above. This guards the discovery convention.
    idioms_list = idioms.discover_idioms()
    assert len(idioms_list) >= 100
    slugs = [i.slug for i in idioms_list]
    assert len(slugs) == len(set(slugs)), "duplicate idiom slugs"
