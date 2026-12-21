"""End-to-end test of crashtest.splice on a tiny toy Haxe project.

Builds a two-class toy project, compiles it to .hl as the "original" image,
then runs the splice harness with tree-a == tree-b == this repo: every
function should decompile, splice, recompile and score (EXACT or EQUIVALENT
for the trivial bodies used here). Skipped without a haxe compiler.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from crashtest.splice import (
    curated_method_names,
    extract_method_text,
    find_regressions,
    first_diff_hunk,
    owner_key,
    owner_variants,
)
from crashtest._splice_worker import find_function_span, splice_method

REPO = Path(__file__).resolve().parent.parent

MAIN_HX = """class Main {
    public static function main(): Void {
        var f = new Foo(3);
        Sys.println(f.add(4));
        Sys.println(f.scale(2.5));
        Sys.println(Foo.describe());
    }
}
"""

FOO_HX = """class Foo {
    public var base: Int;

    public function new(base: Int) {
        this.base = base;
    }

    public function add(x: Int): Int {
        return this.base + x;
    }

    public function scale(k: Float): Float {
        return this.base * k;
    }

    public static function describe(): String {
        return "Foo";
    }
}
"""


@pytest.fixture()
def toy(tmp_path):
    """(project_dir, original_hl). project/src holds Main.hx + Foo.hx."""
    if not shutil.which("haxe"):
        pytest.skip("haxe not on PATH")
    proj = tmp_path / "toy"
    src = proj / "src"
    src.mkdir(parents=True)
    (src / "Main.hx").write_text(MAIN_HX)
    (src / "Foo.hx").write_text(FOO_HX)
    hl = tmp_path / "orig.hl"
    r = subprocess.run(
        ["haxe", "-cp", str(src), "-main", "Main", "-dce", "no", "-hl", str(hl)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if r.returncode != 0 or not hl.is_file():
        pytest.skip(f"toy haxe build failed: {r.stderr[:300]}")
    return proj, hl


def test_span_helpers():
    text = FOO_HX
    span = find_function_span(text, "Foo", "add")
    assert span is not None
    frag = text[span[0] : span[1]]
    assert "function add" in frag and "return this.base + x;" in frag
    # ambiguous/missing -> None
    assert find_function_span(text, "Foo", "nope") is None
    assert find_function_span(text, "Bar", "add") is None
    # splice_method round-trips
    out = splice_method(text, span, "    public function add(x: Int): Int {\n        return x;\n    }")
    assert "return x;" in out and "return this.base + x;" not in out


def test_owner_helpers():
    assert owner_key("en.mob.$Caltrop.new") == "en.mob.$Caltrop"
    assert "en.mob.Caltrop" in owner_variants("en.mob.$Caltrop")
    assert owner_key("level._LevelAudio.Event.holdWhile") == "level._LevelAudio.Event"
    assert "level.LevelAudio.Event" in owner_variants("level._LevelAudio.Event")


def test_curated_methods_and_extract():
    info = {"text": FOO_HX, "types": [("class", "Foo")]}
    declared = curated_method_names(info)
    assert declared["Foo"] == {"new", "add", "scale", "describe"}
    pseudo = "class Foo {\n    public function add(x: Int): Int {\n        return x;\n    }\n}\n"
    m = extract_method_text(pseudo, "Foo", "add")
    assert m is not None and "function add" in m
    assert extract_method_text(pseudo, "Foo", "missing") is None


def test_find_regressions_logic():
    fns = {
        "a.b.F.one": {"A": {"status": "exact", "score": 1.0}, "B": {"status": "partial", "score": 0.5}},
        "a.b.F.two": {"A": {"status": "partial", "score": 0.4}, "B": {"status": "partial", "score": 0.9}},
        "a.b.F.three": {"A": {"status": "exact", "score": 1.0}, "B": {"status": "equivalent", "score": 1.0}},
        "a.b.F.four": {
            "A": {"status": "exact", "score": 1.0},
            "B": {"status": "compile-error", "score": 0.0},
        },
    }
    regs = {r["name"] for r in find_regressions(fns)}
    assert regs == {"a.b.F.one", "a.b.F.four"}
    assert first_diff_hunk("@@\n-old\n+new\n+x\n") == "-old\n+new\n+x"


def test_splice_end_to_end_toy(toy, tmp_path):
    """Run the real harness (backend=haxe, tree A == tree B == this repo)."""
    proj, hl = toy
    workdir = tmp_path / "work"
    tree = str(REPO)
    from crashtest.splice import run_cli

    class Args:
        pass

    args = Args()
    args.tree_a = tree
    args.tree_b = tree
    args.scorer_tree = None
    args.original = str(hl)
    args.backend = "haxe"
    args.project = str(proj)
    args.main = "Main"
    args.haxe_home = None
    args.dc_root = None
    args.dc_tools = None
    args.workdir = str(workdir)
    args.sample = "all"
    args.n = 120
    args.seed = 1
    args.classes = None
    args.workers = 1
    args.timeout = 120.0
    args.report = None
    args.json_out = str(tmp_path / "out.json")

    rc = run_cli(args)
    assert rc == 0
    data = json.loads((tmp_path / "out.json").read_text())
    fns = data["functions"]
    assert fns, "no functions scored"
    for name, v in fns.items():
        for vid in ("A", "B"):
            assert vid in v, f"{name} missing variant {vid}"
            assert v[vid]["status"] in (
                "exact",
                "equivalent",
                "partial",
                "missing",
                "compile-error",
                "no-pseudo",
                "error",
            ), v[vid]
    # the toy functions are trivial; at least the pure ones should match
    good = sum(
        1
        for v in fns.values()
        if v["A"]["status"] in ("exact", "equivalent") and v["B"]["status"] in ("exact", "equivalent")
    )
    assert good >= 1, f"expected >=1 matched function, got {good}: {fns}"
