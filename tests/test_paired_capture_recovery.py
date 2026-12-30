"""Tests of fail-closed dispatch and flow recovery helpers."""

import pytest

from crashlink.pseudo.paired import capture_recovery as q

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


def test_installs_without_overwrite(tmp_path):
    q.install_support(tmp_path)
    q.install_support(tmp_path)
    assert all((tmp_path / n).read_text() == src for n, src in q._SUPPORT.items())
    path = tmp_path / "RecoveryCases.hx"
    path.write_text("local")
    with pytest.raises(FileExistsError):
        q.install_support(tmp_path)
    assert path.read_text() == "local"


def test_rejects_support_symlink(tmp_path):
    path = tmp_path / "RecoveryCases.hx"
    path.symlink_to(tmp_path / "missing")
    with pytest.raises(FileExistsError):
        q.install_support(tmp_path)
    assert not (tmp_path / "missing").exists()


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
