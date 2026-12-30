"""Tests of fail-closed dispatch and skill recovery helpers."""

import pytest

from crashlink.pseudo.paired import skill_recovery as q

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


def test_reindent_targets_and_guard(monkeypatch):
    assert set(q._REINDENT) <= {v[0] for v in q._RECIPES.values()}
    install(monkeypatch)
    assert q.accepts_source(SOURCE)
    assert not q.accepts_source(None)
    assert not q.accepts_source(SOURCE.encode())
    assert not list(q.candidates(SOURCE, None, BUILD))
    assert not list(q.candidates(SOURCE, IMAGE, None))
    assert not list(q.candidates(SOURCE, IMAGE, dict(BUILD, digest="target")))


def test_support_requires_selected_loot_and_expected_module(tmp_path):
    module = tmp_path / "src/game/Data.hx"
    module.parent.mkdir(parents=True)
    content = q._LOOT_DECL + b" = [];\n}\n"
    module.write_bytes(content)
    q.prepare_support(tmp_path, {"another.method"})
    assert module.read_bytes() == content
    with pytest.raises(ValueError, match="Unexpected Data.hx"):
        q.prepare_support(tmp_path, {"level.LootGen.generate"})
    assert module.read_bytes() == content


def test_typed_loot_module_requires_expected_output(monkeypatch):
    from hashlib import sha256

    content = q._LOOT_DECL + b' = ["name"];\n}\n'
    typed = content.replace(b"Array<Dynamic>", b"Array<String>")
    monkeypatch.setattr(q, "LOOT_NAMES_SOURCE", sha256(content).hexdigest())
    with pytest.raises(ValueError, match="Invalid loot name table"):
        q.typed_loot_names(content)
    monkeypatch.setattr(q, "LOOT_NAMES_UPDATED", sha256(typed).hexdigest())
    assert q.typed_loot_names(content) == typed
