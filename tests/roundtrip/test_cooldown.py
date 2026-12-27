from crashlink.pseudo.roundtrip import uniform_clocks


def test_require_matching_cooldown_fields():
    preamble = "    f(this.stepPhase1, this.stepPhase3);\n"
    block = """    var f: Float = Math.ffloor(seconds * rate * 1000.0) / 1000.0;
    var t: tool.Cooldown.CdInst = clock.fastCheck.get(17);
    if (!(t != null && f < t.frames && false)) {
        if (f <= 0.0 && t != null) {
            if (t != null) {
                clock.cdList.remove(t);
                t.frames = 0.0;
                clock.fastCheck.remove(t.k);
            }
        } else {
            if (t != null) {
                t.frames = f;
            } else {
                i = new tool.Cooldown.CdInst(17, f);
                clock.fastCheck.set(17, i);
                clock.cdList.push(i);
            }
        }
    }"""
    assert uniform_clocks(preamble + block) == preamble + "    clock._setF(17, seconds * rate, false);"
    assert uniform_clocks(block) == block
    for edit in [block.replace("set(17", "set(18"), block.replace("t.frames = f;", "t.frames = 10.0;")]:
        assert uniform_clocks(preamble + edit) == preamble + edit
