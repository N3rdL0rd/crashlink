"""A pair of real HashLink closures with indistinguishable parent listings."""

import shutil
import subprocess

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
