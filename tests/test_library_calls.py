from textwrap import indent

from crashlink.pseudo.paired.library_calls import fold, recover


def _body(text: str) -> str:
    return "function draw() {\n" + indent(text, "    ") + "}"


def _channel(name: str, shift: str, colour: str, n: int) -> str:
    white, mixed = f"w{n}", f"m{n}"
    return (
        f"var {white}: Float;\n{white} = (cast(16777215, UInt)){shift};\n"
        f"var {mixed}: Float = {white} + ((cast({colour}, UInt){shift}) - {white}) * ratio;\n"
        f"p.{name} = Std.int(({mixed} > 0.0 ? {mixed} + 0.5 : ({mixed} < 0.0 ? {mixed} - 0.5 : 0.0))) / 255.0;\n"
    )


def _tint(red="c", ratio="1.0"):
    parts = [("r", " >>> 16", red), ("g", " >>> 8 & 255", "c"), ("b", " & 255", "c")]
    text = "".join(_channel(name, shift, colour, i) for i, (name, shift, colour) in enumerate(parts))
    return _body(f"var ratio: Float = {ratio};\n{text}p.a = 0.5;\n")


def test_three_channels_become_one_tint():
    assert fold(_tint()) == _body("p.colorize(c);\np.a = 0.5;\n")
    scaled = fold(_tint(ratio="this.level"))
    assert "p.colorize(c, ratio);" in scaled and "var ratio: Float = this.level;" in scaled


def test_tint_needs_one_colour_and_private_temporaries():
    assert "colorize" not in fold(_tint(red="other"))
    live = _tint().replace("p.a = 0.5;", "p.a = w1;")
    assert "colorize" not in fold(live)


DELAY = """\
var fps: Float = p.fps;
var frames: Float;
frames = (wait * fps < 0.0 ? 0.0 : (wait * fps));
p.visible = !p.killed && frames <= 0.0;
p.delayF = frames;
"""


def test_delay_uses_the_same_particle_throughout():
    assert fold(_body(DELAY)) == _body("p.set_delayS(wait);\n")
    other = _body(DELAY.replace("p.fps", "q.fps"))
    assert fold(other) == other
    clamped = _body(DELAY.replace("0.0 : (wait * fps)", "0.0 : (wait * 2.0)"))
    assert fold(clamped) == clamped


SEED = "var next: Float;\nnext = (rng.seed * 16807.0) % 2147483647.0;\nrng.seed = next;\n"


def test_seeded_draws_become_calls():
    bits = "((Std.int(next) & 1073741823) : Int)"
    assert fold(_body(SEED + f"roll({bits} % count);\n")) == _body("roll(rng.random(count));\n")
    assert fold(_body(SEED + f"x = {bits} % 10007 / 10007.0 * 2.0;\n")) == _body("x = rng.rand() * 2.0;\n")


def test_seeded_draw_is_not_moved_past_other_statements():
    use = "x = ((Std.int(next) & 1073741823) : Int) % 4;\n"
    delayed = _body(SEED + "first();\nsecond();\n" + use)
    assert fold(delayed) == delayed
    twice = _body(SEED + use + "y = next;\n")
    assert fold(twice) == twice
    missing = _body((SEED + use).replace("rng", "null"))
    assert fold(missing) == missing


def test_rounding_requires_the_rounded_value():
    text = "var v: Float = a + b;\nx = Std.int((a + b > 0.0 ? v + 0.5 : (v < 0.0 ? v - 0.5 : 0.0)));\n"
    assert fold(_body(text)) == _body("x = libs.MLib.round(a + b);\n")
    other = _body(text.replace("(a + b >", "(a - b >"))
    assert fold(other) == other


def test_matching_methods_are_not_rewritten():
    source = _body(DELAY)
    assert recover(source, ["Ret. r0"], ["Ret. r0"], "") == source
