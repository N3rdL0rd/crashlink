"""Tests of fail-closed dispatch and shared layout emitters."""

import pytest
from crashlink.pseudo.paired import layout_recovery as q

SOURCE = "function example() {\n    var x = 1;\n    return x;\n}"
IMAGE = {"ops": ["Ret"], "digest": "target", "type": "fun()->I32"}
BUILD = dict(IMAGE, digest="current")


def install(monkeypatch, *, mode="local", edits=((1, 3, ("    return 1;",)),), digest=None):
    body = SOURCE if mode == "raw" else q._normalize(SOURCE, mode, None)
    monkeypatch.setitem(q._RECIPES, q._hash(SOURCE), ("example", mode, digest or q._hash(body), edits))


@pytest.mark.parametrize("mode", ["compact", "raw", "local"])
def test_proposal_requires_both_digests(monkeypatch, mode):
    install(monkeypatch, mode=mode)
    assert list(q.candidates(SOURCE, IMAGE, BUILD)) == [("example", "function example() {\n    return 1;\n}")]
    assert not list(q.candidates(SOURCE + " ", IMAGE, BUILD))
    install(monkeypatch, mode=mode, digest="changed")
    assert not list(q.candidates(SOURCE, IMAGE, BUILD))


@pytest.mark.parametrize(
    "change", [dict(type="other"), dict(ops=[]), dict(reason="unsupported"), dict(digest="")]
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


def test_key_scope_and_shape():
    lookup = (
        "    if (i._itemData == null) {\n        var key = kind;\n        i._itemData = lookup(key);\n    }"
    )
    different = lookup.replace("key", "stale")
    assert q._item_keys(lookup) is None
    assert q._item_keys("\n".join([lookup] + [different] * 24)) == "\n".join([lookup] * 25)
    assert q._item_keys("\n".join([lookup] * 25)[:-1]) is None


def test_counter_scope_ends_before_formatting():
    plain = q._counter("label", "count")
    scoped = q._counter("label", "count", scoped=True)
    assert plain[:11] == scoped[:11] and plain[-1] == scoped[-1]
    assert "makeText(label," in plain[10] and "Std.string(count)" in plain[-1]
    assert scoped[11].lstrip().startswith("{") and scoped[16].endswith("}")
    assert all("$PERCENT" not in line for line in q._rounding("ratio"))


def test_inventory():
    assert len(q._RECIPES) == len({v[0] for v in q._RECIPES.values()})
    for sha, (_, mode, normalized, edits) in q._RECIPES.items():
        assert len(bytes.fromhex(sha)) == len(bytes.fromhex(normalized)) == 32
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
