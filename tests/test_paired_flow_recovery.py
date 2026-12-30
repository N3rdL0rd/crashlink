"""Tests of fail-closed dispatch and flow recovery helpers."""

import pytest

from crashlink.pseudo.paired import flow_recovery as q

SOURCE = "function example() {\n    var x = 1;\n    return x;\n}"
IMAGE = {"ops": ["Ret"], "digest": "target", "type": "fun()->I32"}
BUILD = dict(IMAGE, digest="current")


def install(monkeypatch, *, mode="local", edits=((1, 3, ("    return 1;",)),), digest=None):
    body = SOURCE if mode == "raw" else q._normalize(SOURCE, mode, None)
    monkeypatch.setitem(
        q._RECIPES, q._hash(SOURCE), ("example", mode, IMAGE["digest"], digest or q._hash(body), edits)
    )


@pytest.mark.parametrize("mode", ["compact", "raw", "local"])
def test_proposal_requires_both_digests(monkeypatch, mode):
    install(monkeypatch, mode=mode)
    assert list(q.candidates(SOURCE, IMAGE, BUILD)) == [("example", "function example() {\n    return 1;\n}")]
    assert not list(q.candidates(SOURCE + " ", IMAGE, BUILD))
    install(monkeypatch, mode=mode, digest="changed")
    assert not list(q.candidates(SOURCE, IMAGE, BUILD))


@pytest.mark.parametrize(
    "change", [{"type": "other"}, {"ops": []}, {"reason": "unsupported"}, {"digest": ""}]
)
def test_skip_unusable_pairs(monkeypatch, change):
    install(monkeypatch)
    assert not list(q.candidates(SOURCE, IMAGE, dict(BUILD, **change)))
    assert not list(q.candidates(SOURCE, dict(IMAGE, **change), BUILD))
    assert not list(q.candidates(SOURCE, IMAGE, IMAGE))


@pytest.mark.parametrize("edits", [(), ((0, 100, ()),), ((1, 3, ("}",)),), ((1, 3, ()), (2, 3, ()))])
def test_invalid_edits_cannot_escape(monkeypatch, edits):
    install(monkeypatch, edits=edits)
    assert not list(q.candidates(SOURCE, IMAGE, BUILD))


def test_wrong_reference(monkeypatch):
    install(monkeypatch)
    assert not list(q.candidates(SOURCE, dict(IMAGE, digest="other"), BUILD))


def test_unsupported_sprite_construction():
    assert q._sprite_options("var s: HSprite = new HSprite();") is None
    assert q._sprite_options(SOURCE) is None


def test_locked_axis_order():
    text = q._axis("ctrl", "scale")
    assert text.index("isInputLocked") < text.index("isHeld(back)") < text.index("isHeld(forward)")
    assert text.count("* scale") == 2


def test_inventory():
    assert len(q._RECIPES) == len({v[0] for v in q._RECIPES.values()})
    for sha, (_, mode, ref, normalized, edits) in q._RECIPES.items():
        assert len(bytes.fromhex(sha)) == len(bytes.fromhex(normalized)) == 32
        assert len(bytes.fromhex(ref)) == 16
        assert mode in {"raw", "compact", "local", "area"}
        stop = 0
        for lo, hi, replacement in edits:
            assert stop <= lo <= hi
            stop = hi
            assert all(isinstance(x, str) for x in replacement)


def test_nested_record_boundary():
    source = "var field: { var row: { var x:Int; }; } = value;"
    assert q._record(source, "{ var row:") == "{ var row: { var x:Int; }; }"
    assert q._record("var empty: { var row: Int;", "{ var row:") is None
    assert q._record(source, "{ var missing:") is None
