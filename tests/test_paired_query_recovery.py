"""Synthetic tests for guarded local source rewrites."""

import pytest
from crashlink.pseudo.paired import query_recovery as q

SOURCE = "function example() {\n    var x = 1;\n    return x;\n}"
IMAGE = {"ops": ["Ret"], "type": "fun()->int", "digest": "old"}
BUILD = dict(IMAGE, digest="new")


def install(monkeypatch, expected=None):
    normalized = q._normalize(SOURCE, "local", None)
    assert len(normalized.splitlines()) == 4
    recipe = ("sample", "local", expected or q._hash(normalized), ((1, 3, ("    return 1;",)),))
    monkeypatch.setitem(q._RECIPES, q._hash(SOURCE), recipe)


def test_local_edits_use_original_spans():
    assert q._apply("a\nb\nc\nd", ((0, 1, ()), (2, 3, ("x", "y")))) == "b\nx\ny\nd"


@pytest.mark.parametrize("bad", [((-1, 0, ()),), ((2, 1, ()),), ((0, 4, ()),), ((0, 2, ()), (1, 3, ()))])
def test_invalid_spans(bad):
    assert q._apply("a\nb\nc", bad) is None


def test_eligible_pair(monkeypatch):
    install(monkeypatch)
    assert list(q.candidates(SOURCE, IMAGE, BUILD)) == [("sample", "function example() {\n    return 1;\n}")]
    assert not list(q.candidates(SOURCE + " ", IMAGE, BUILD))
    assert not list(q.candidates(SOURCE, IMAGE, IMAGE))


@pytest.mark.parametrize(
    "change", [dict(type="different"), dict(ops=[]), dict(digest=""), dict(reason="unsupported")]
)
def test_unusable_pairs(monkeypatch, change):
    install(monkeypatch)
    assert not list(q.candidates(SOURCE, IMAGE, dict(BUILD, **change)))
    assert not list(q.candidates(SOURCE, dict(IMAGE, **change), BUILD))


def test_shape_and_donor_guards(monkeypatch):
    install(monkeypatch, "different")
    assert not list(q.candidates(SOURCE, IMAGE, BUILD))
    assert q._normalize(SOURCE, "area", None) is None
    assert q._normalize(SOURCE, "area", "unverified") is None


def test_reuse_does_not_replace_assignment():
    src = "    var a = obj.x;\n    obj.x = 1;"
    assert q._reuse_read(src) == src
    assert q._reuse_read("    var a = obj.x;\n    return obj.x;").endswith("return a;")


def test_unique_recipes_and_spans():
    assert len(q._RECIPES) == len({x[0] for x in q._RECIPES.values()})
    for digest, (_, mode, normalized, edits) in q._RECIPES.items():
        assert len(bytes.fromhex(digest)) == len(bytes.fromhex(normalized)) == 32
        assert mode in ("local", "area", "compact")
        end = 0
        for start, stop, replacement in edits:
            assert end <= start <= stop
            assert all(isinstance(x, str) for x in replacement)
            end = stop
