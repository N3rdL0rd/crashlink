"""A pair of real HashLink closures with indistinguishable parent listings."""

import json
import shutil
import subprocess
import sys

import pytest

from crashlink.pseudo.retry.__main__ import snapshot
from crashlink.pseudo.retry.anonymous import accepted, eligible


@pytest.mark.skipif(not shutil.which("haxe"), reason="Haxe is required")
def test_hidden_constant_change(tmp_path):
    pytest.importorskip("crashtest.run")
    name = "$Sample.bind"

    def compile_sample(value):
        code = (
            "class Sample {\n"
            "    @:keep static function bind(x:Int):Void->Int { return function() {return x+"
            + str(value)
            + ";}; }\n"
            "    static function main() {trace(bind(1)());}\n"
            "}"
        )
        (tmp_path / "Sample.hx").write_text(code, encoding="utf-8")
        subprocess.run(["haxe", "-hl", "demo.hl", "-main", "Sample"], cwd=tmp_path, check=True)
        return snapshot(tmp_path / "demo.hl", [name])["functions"]

    left, right = compile_sample(3), compile_sample(4)
    assert eligible(left[name], right[name])
    assert accepted(left, left) == {name}
    assert accepted(left, right) == set()


@pytest.mark.skipif(not shutil.which("haxe"), reason="Haxe is required")
def test_generated_helper_numbers_are_not_closure_identities(tmp_path):
    pytest.importorskip("crashtest.run")
    name = "$Sample.bind"

    def compile_sample(index, value):
        code = f"""class Sample {{
            static function __anon_{index}():Int {{ return {value}; }}
            @:keep static function bind():Void->Int {{ return __anon_{index}; }}
            static function main() {{ trace(bind()()); }}
        }}"""
        (tmp_path / "Sample.hx").write_text(code, encoding="utf-8")
        subprocess.run(["haxe", "-hl", "demo.hl", "-main", "Sample"], cwd=tmp_path, check=True)
        return snapshot(tmp_path / "demo.hl", [name])["functions"]

    original = compile_sample(12, 3)
    renumbered = compile_sample(95, 3)
    changed = compile_sample(95, 4)
    assert accepted(original, renumbered) == {name}
    assert eligible(original[name], changed[name])
    assert not accepted(original, changed)


def test_compare_requires_matching_cohorts_unless_selected(tmp_path):
    node = {"digest": "same", "children": {}, "ops": ["Ret. r0"]}
    left, right = tmp_path / "ref.json", tmp_path / "trial.json"
    left.write_text(json.dumps({"functions": {"A.f": node}}))
    right.write_text(json.dumps({"functions": {"A.f": node, "B.f": node}}))
    cmd = [sys.executable, "-m", "crashlink.pseudo.retry", "compare", str(left), str(right)]
    rejected = subprocess.run(cmd, capture_output=True)
    assert rejected.returncode and b"manifests differ" in rejected.stderr
    selected = tmp_path / "selected.txt"
    selected.write_text("A.f\n")
    assert subprocess.check_output([*cmd, "--select", str(selected)], text=True) == "A.f\n"


def test_prepare_never_changes_the_base_and_requires_new_output(tmp_path):
    from crashlink.pseudo.retry.anonymous import prepare

    left, right = tmp_path / "base", tmp_path / "trial"
    for i, folder in enumerate((left, right)):
        target = folder / "src/game/Test.hx"
        target.parent.mkdir(parents=True)
        target.write_text(
            "class Test {\n    public function make() {\n        return () -> " + str(i) + ";\n    }\n}\n",
            encoding="utf-8",
        )
    dest = tmp_path / "out"
    key = "Test.make"

    def data(digest):
        child = {"digest": digest, "type": "fun()->I32", "ops": ["Ret. r0"], "children": {}, "regs": ["I32"]}
        return {
            key: {
                "digest": digest,
                "children": {"0": child},
                "ops": ["StaticClosure. r0. <none>", "Ret. r0"],
                "regs": ["fun()->I32"],
            }
        }

    args = (left, right, dest, data("before"), data("trial"), ({}, {}), ({}, {}))
    result = prepare(*args)
    assert result["methods"] == {key: []}
    assert (left / "src/game/Test.hx").read_text() != (dest / "src/game/Test.hx").read_text()
    assert (right / "src/game/Test.hx").read_text() == (dest / "src/game/Test.hx").read_text()
    with pytest.raises(ValueError):
        prepare(*args)
