"""Synthetic fail-closed and cooldown tests for initialization recovery."""

from crashlink.pseudo import roundtrip as rt


def test_no_unrelated_sprite_expansion(tmp_path):
    s = 'subIcon.set(null, "unlocked");'
    assert rt.local_sprite_set(tmp_path, s) == s
    s += "\n.onBeforeReflow = () -> { ii._itemData.tier1; }"
    assert rt.local_sprite_set(tmp_path, s) == s


def test_partial_tier_tree():
    s = "        var rtBatchNames = false;\n" + "ii.getOnlyName(rtBatchNames);\n" * 144
    assert rt.residual_initializers(s, "") == s


def test_partial_skill():
    s = "function initSkills() { var rtCellX = 1; atk.dynNeedFacing(); g.cd._setS(3, 2.0, false); }"
    assert rt.residual_initializers(s, "") == s


def test_frame_update_requires_identical_body():
    s = """    var f: Float = Math.ffloor(t * 1000.0) / 1000.0;
    get2 = clock.fastCheck.get(11);
    if (get2 == null || !(f < get2.frames) || !false) {
        if (f <= 0.0 && get2 != null) {
            if (get2 != null) {
                clock.cdList.remove(get2);
                get2.frames = 0.0;
                clock.fastCheck.remove(get2.k);
            }
        } else {
            if (get2 != null) {
                get2.frames = f;
            } else {
                cdInst = new tool.Cooldown.CdInst(11, f);
                clock.fastCheck.set(11, cdInst);
                clock.cdList.push(cdInst);
            }
        }
    }"""
    assert rt.fold_frame_updates(s) == "    clock._setF(11, t, false);"
    for altered in (
        s.replace("set(11", "set(12"),
        s.replace("push(cdInst);", "push(cdInst); trace(f);"),
        s.replace("!false", "!flag"),
    ):
        assert rt.fold_frame_updates(altered) == altered


def test_changed_inline_provider_is_ignored(tmp_path):
    path = tmp_path / "libs/heaps/slib/HSprite.hx"
    path.parent.mkdir(parents=True)
    path.write_text(
        "    public inline function set(l: SpriteLib, g: String, frame: Int = 0, stopAllAnims: Bool = false): Void {\n"
        "        trace(g);\n    }"
    )
    s = 'ii._itemData.tier1;\nfb.onBeforeReflow = () -> {\n    subIcon.set(null, "unlocked");\n}'
    assert rt.local_sprite_set(tmp_path, s) == s


def test_repeated_names_need_a_complete_inner_group():
    s = (
        "        var rtBatchNames = false;\n"
        '        var tName: Text;\n        var var24: String = "Legendary";\n'
        "                    tier12 = ii._itemData.tier1;\n"
        + "ii.getOnlyName(rtBatchNames);\n" * 144
        + 'if (null == "Brutality") {}\n        var subIcon: HSprite;'
    )
    assert rt.residual_initializers(s, "") == s
