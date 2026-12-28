"""End-to-end test of crashtest.splice on a tiny toy Haxe project.

Builds a two-class toy project, compiles it to .hl as the "original" image,
then runs the splice harness with tree-a == tree-b == this repo: every
function should decompile, splice, recompile and score (EXACT or EQUIVALENT
for the trivial bodies used here). Skipped without a haxe compiler.
"""

import json
import shutil
import subprocess
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

import pytest

from crashtest.splice import (
    Worker,
    _error_owner,
    _protect_files,
    _validate_projects,
    curated_method_names,
    extract_method_text,
    find_regressions,
    first_diff_hunk,
    owner_key,
    owner_variants,
    process_class,
    score_class,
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
    assert r.returncode == 0 and hl.is_file(), r.stderr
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


def test_splice_respects_member_boundaries():
    text = """class Foo {
    function short():Int return 1;
    // function target() {}
    function keep() {} public function target() {
        var closing = '}';
    }
    function outer() { function nested() {} }
}
"""
    assert find_function_span(text, "Foo", "short") is None
    assert find_function_span(text, "Foo", "nested") is None
    span = find_function_span(text, "Foo", "target")
    assert span is not None
    out = splice_method(text, span, "public function target() {}")
    assert "function keep()" in out and "function outer()" in out
    assert "var closing" not in out


def test_error_must_be_inside_the_spliced_method():
    text = """class Foo {
    function same() {}
    var notAMethod:Int;
}
class Bar {
    function same() {}
}
"""
    names = ["Foo.same", "Bar.same"]
    assert _error_owner(text, 6, names) == "Bar.same"
    assert _error_owner(text, 3, names) is None


@pytest.fixture()
def projects(tmp_path):
    root, a, b = (tmp_path / name for name in ("root", "a", "b"))
    src = root / "deadcells/src/game/Foo.hx"
    src.parent.mkdir(parents=True)
    src.write_text(FOO_HX)
    (root / "deadcells/build.opengl.hxml").write_text("-hl bin/hlboot.dat")
    for dest in (a, b):
        shutil.copytree(root, dest)
    return root, a, b


def test_dc_full_rejects_aliases_and_modified_copies(projects):
    root, a, b = projects
    with pytest.raises(ValueError):
        _validate_projects(root, a, root)
    with pytest.raises(ValueError):
        _validate_projects(root, b, b)
    src = b / "deadcells/src/game/Foo.hx"
    src.write_text("// user edits\n" + FOO_HX)
    with pytest.raises(ValueError):
        _validate_projects(root, a, b)
    assert src.read_text().startswith("// user edits")


def test_dc_full_rejects_link_to_curated_file(projects):
    root, a, b = projects
    rel = Path("deadcells/src/game/Foo.hx")
    (a / rel).unlink()
    (a / rel).symlink_to(root / rel)
    with pytest.raises(ValueError):
        _validate_projects(root, a, b)


def test_dc_full_restores_sources_and_prior_image_on_failure(projects):
    root, a, b = projects
    rel = Path("deadcells/src/game/Foo.hx")
    image = a / "deadcells/bin/hlboot.dat"
    image.parent.mkdir()
    image.write_bytes(b"previous build")
    _validate_projects(root, a, b)
    with pytest.raises(RuntimeError, match="build failed"), ExitStack() as stack:
        _protect_files(stack, a, root, [{"path": str(root / rel)}])
        assert not image.exists()
        (a / rel).write_text("spliced")
        image.write_bytes(b"incomplete")
        raise RuntimeError("build failed")
    assert (a / rel).read_bytes() == (root / rel).read_bytes()
    assert image.read_bytes() == b"previous build"


@pytest.fixture()
def start_worker(tmp_path):
    with ExitStack() as stack:

        def start(role, hl):
            worker = Worker(role, str(hl), str(REPO), None, None, str(tmp_path))
            stack.callback(worker.close)
            return worker

        yield start


def test_unspliced_and_failed_trials_are_not_scored(toy, tmp_path, start_worker):
    proj, hl = toy
    args = SimpleNamespace(backend="haxe", project=proj, main="Main", timeout=120)
    job = {"rel": "Foo.hx", "path": proj / "src/Foo.hx", "funcs": ["Foo.add", "Foo.scale", "Foo.new"]}
    worker = start_worker("decomp", hl)
    scorer = start_worker("score", hl)
    results = {}
    pseudo = {"Foo.add": FOO_HX}
    process_class(args, job, pseudo, worker, tmp_path, "A", scorer, tmp_path, results)
    assert results["Foo.add"]["A"]["status"] in ("exact", "equivalent")
    assert results["Foo.scale"]["A"]["status"] == "no-pseudo"
    broken = FOO_HX.replace("return this.base", "return unknownVariable")
    pseudo = {"Foo.add": broken, "Foo.scale": broken}
    process_class(args, job, pseudo, worker, tmp_path, "B", scorer, tmp_path, results)
    assert results["Foo.new"]["B"]["status"] == "no-pseudo"
    for name in ("Foo.add", "Foo.scale"):
        assert results[name]["B"]["status"] == "compile-error"
        assert results[name]["B"]["hl"] is None
    assert [reg["name"] for reg in find_regressions(results)] == ["Foo.add"]


def test_same_output_path_different_signature_is_not_a_match(toy, tmp_path, start_worker):
    proj, hl = toy
    foo = proj / "src/Foo.hx"

    def build_identity(typ):
        foo.write_text(
            FOO_HX.replace("add(x: Int): Int", f"add(x: {typ}): {typ}").replace("this.base + x", "x")
        )
        subprocess.run(
            ["haxe", "-cp", str(proj / "src"), "-main", "Main", "-dce", "no", "-hl", str(hl)],
            check=True,
            timeout=120,
        )

    build_identity("Int")
    scorer = start_worker("score", hl)
    names = ["Foo.add"]
    results = {}
    score_class(scorer, tmp_path, str(hl), names, results, "A")
    build_identity("Float")
    score_class(scorer, tmp_path, str(hl), names, results, "B")
    # Both methods just return the argument register, but the ABI changed.
    assert results["Foo.add"]["A"]["status"] == "exact"
    assert results["Foo.add"]["B"]["status"] == "partial"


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

    args = SimpleNamespace(
        tree_a=tree,
        tree_b=tree,
        scorer_tree=None,
        original=str(hl),
        backend="haxe",
        project=str(proj),
        main="Main",
        haxe_home=None,
        dc_root=None,
        dc_tools=None,
        workdir=str(workdir),
        sample="all",
        n=120,
        seed=1,
        classes=None,
        workers=1,
        timeout=120.0,
        report=None,
        json_out=str(tmp_path / "out.json"),
    )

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
