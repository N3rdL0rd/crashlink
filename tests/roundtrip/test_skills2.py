from crashlink.pseudo.roundtrip import recover_skills, teleport_arguments


def test_single_use():
    block = """    fx = this._level.fx;
    who = this;
    var a: Float = this.x + this.z;
    var b: Float = this.y;
    var c: Float = t.x;
    var d: Int = t.y;
    var e: Float = this.h;
    fx.entityHorizontalTeleport(who, a * 3, b, c, d - e, 17);"""
    assert (
        teleport_arguments(block)
        == "    this._level.fx.entityHorizontalTeleport(this, (this.x + this.z) * 3, this.y, t.x, t.y - this.h, 17);"
    )
    for case in (block.replace("t.x", "t.get()"), block.replace("d - e", "a - e")):
        assert teleport_arguments(case) == case


def test_scope():
    src = "    this.cd._setS(42, 0.5, false);"
    assert recover_skills(src, "") == src
    both = "    this.switchRoomSkill.start();\n    this.energyBallSkill.stop();\n" + src
    out = recover_skills(both, "")
    assert "rtClock._setF(42, 0.5 * this.cd.baseFps, false);" in out
    assert recover_skills(out, "") == out


def test_clock_declaration():
    from crashlink.pseudo.roundtrip import cooldown_locals

    s = "    var cd2: tool.Cooldown;\n    cd2 = this.cd;\n    use(cd2);"
    assert cooldown_locals(s) == "    var cd2: tool.Cooldown = this.cd;\n    use(cd2);"
    escaped = s.replace("cd2 =", "use(cd2);\n    cd2 =")
    assert cooldown_locals(escaped) == escaped


def test_guarded_forwarding():
    from crashlink.pseudo.roundtrip import _forwarded_coordinates

    s = "() -> __anon_1(__ClosureCtx_2.Ctx(call, (this.cx + dx), (this.cy + dy)))"

    def field(slots):
        return "(switch (f) { case __ClosureCtx_2.Ctx(" + slots + "): __param; })"

    a, b, c = map(field, ["__param, _, _", "_, __param, _", "_, _, __param"])
    h = "    public static function __anon_1(f: __ClosureCtx_2): Void {\n        "
    assert _forwarded_coordinates(s, h + f"{a}({b}, {c});\n    }}")
    assert not _forwarded_coordinates(s, h + f"{a}({c}, {b});\n    }}")
