import itertools

from crashlink.pseudo.paired.area_calls import fold


def _indent(text: str, depth: int) -> str:
    return "\n".join("    " * depth + line if line else line for line in text.split("\n"))


class _Hand:
    """An area hit test written out as the decompiler writes its expansion."""

    def __init__(self):
        self.names = (f"v{i}" for i in itertools.count())

    def x(self) -> tuple[str, str]:
        v, r = next(self.names), next(self.names)
        return v, "\n".join(
            [
                f"var {v}: Float;",
                "if (area.relativeTo == null) {",
                f"    {v} = area.x;",
                "} else {",
                f"    var {r}: Entity;",
                f"    {r} = area.relativeTo;",
                f"    {v} = ({r}.cx + {r}.xr) * 24.0 + area.x * area.relativeTo.dir;",
                "}",
            ]
        )

    def y(self) -> tuple[str, str]:
        v, r, s = next(self.names), next(self.names), next(self.names)
        return v, "\n".join(
            [
                f"var {v}: Float;",
                "if (area.relativeTo == null) {",
                f"    {v} = area.y;",
                "} else {",
                "    if (area.relativeTo.affects[0].length > 0) {",
                f"        var {r}: Entity = area.relativeTo;",
                f"        {v} = ({r}.cy + {r}.yr) * 24.0 - area.relativeTo.hei * 0.5 + area.y;",
                "    } else {",
                f"        var {s}: Entity = area.relativeTo;",
                f"        {v} = ({s}.cy + {s}.yr) * 24.0 - {s}.hei * 0.5 + area.y;",
                "    }",
                "}",
            ]
        )

    def chain(self, out: str, tests: list[tuple[str, str]]) -> str:
        """`out = a && b && ...`, each operand with the statements it needs."""
        setup, test = tests[0]
        if len(tests) == 1:
            return f"{setup}\n{out} = {test};"
        rest = self.chain(out, tests[1:])
        return f"{setup}\nif ({test}) {{\n{_indent(rest, 1)}\n}} else {{\n    {out} = false;\n}}"

    def box(self, out: str, wide: str, high: str) -> str:
        tests = []
        for axis, centre, half in (
            ("x", "(b.cx + b.xr) * 24.0", wide),
            ("y", "(b.cy + b.yr) * 24.0 - b.hei * 0.5", high),
        ):
            extra = "b.radius" if axis == "x" else "b.hei * 0.5"
            for operator, sign in ((">=", "-"), ("<", "+")):
                name, setup = self.x() if axis == "x" else self.y()
                tests.append((setup, f"{name} {operator} {centre} {sign} {extra} {sign} {half}"))
        return self.chain(out, tests)

    def points(self, out: str) -> str:
        tests = []
        for axis, centre, size in (
            ("x", "(b.cx + b.xr) * 24.0", "area.widPx"),
            ("y", "(b.cy + b.yr) * 24.0 - b.hei * 0.5", "area.heiPx"),
        ):
            for operator, sign in ((">=", "-"), ("<", "+")):
                name, setup = self.x() if axis == "x" else self.y()
                tests.append(
                    (setup, f"{centre} {operator} {name} {sign} {size} * 0.5 {sign} b.radius * 0.75")
                )
        return self.chain(out, tests)

    def circle(self, out: str) -> str:
        (x, xs), (y, ys) = self.x(), self.y()
        radius = "(area.widPx / 24.0 * 24.0 * 0.5 + b.radius)"
        dx, dy = f"({x} - (b.cx + b.xr) * 24.0)", f"({y} - ((b.cy + b.yr) * 24.0 - b.hei * 0.5))"
        return f"{xs}\n{ys}\n{out} = {dx} * {dx} + {dy} * {dy} <= {radius} * {radius};"

    def hits(self, out: str) -> str:
        small = "area.widPx / 24.0 * 24.0 * 0.5 * 0.75"
        return "\n".join(
            [
                "if (!(b.life > 0 && !b.destroyed)) {",
                f"    {out} = false;",
                "} else {",
                "    if (b.useRectHitbox) {",
                "        if (area.isCircle) {",
                _indent(self.box(out, small, small), 3),
                "        } else {",
                _indent(self.box(out, "area.widPx * 0.5", "area.heiPx * 0.5"), 3),
                "        }",
                "    } else {",
                "        if (area.isCircle) {",
                _indent(self.circle(out), 3),
                "        } else {",
                _indent(self.points(out), 3),
                "        }",
                "    }",
                "}",
            ]
        )


def _method(body: str) -> str:
    return f"public function f(area: tool.Area, b: Entity): Void {{\n{_indent(body, 1)}\n}}\n"


def test_hit_test_assigned_to_a_local():
    body = f"var hit: Bool;\n{_Hand().hits('hit')}\nif (hit) {{\n    b.kill();\n}}"
    assert fold(_method(body)) == _method("var hit: Bool = area.hits(b);\nif (hit) {\n    b.kill();\n}")


def test_hit_test_with_another_bound_stays():
    body = f"var hit: Bool;\n{_Hand().hits('hit')}\nif (hit) {{\n    b.kill();\n}}"
    src = _method(body.replace("b.radius * 0.75", "b.radius * 0.5", 1))
    assert ".hits(" not in fold(src)


def test_hit_test_whose_centre_is_read_later_stays():
    hand = _Hand().hits("hit")
    centre = next(line.split()[1][:-1] for line in hand.split("\n") if line.strip().startswith("var v"))
    src = _method(f"var {centre}: Float = 0.0;\nvar hit: Bool;\n{hand}\nuse(hit, {centre});")
    assert ".hits(" not in fold(src)


def test_hit_test_that_returns():
    hand = _Hand()
    body = hand.hits("hit").replace("hit = ", "return ")
    src = f"public function f(area: tool.Area, b: Entity): Bool {{\n{_indent(body, 1)}\n}}\n"
    assert fold(src) == "public function f(area: tool.Area, b: Entity): Bool {\n    return area.hits(b);\n}\n"


def test_centres_on_their_own():
    x, xs = _Hand().x()
    y, ys = _Hand().y()
    assert fold(_method(f"{xs}\nfx.at({x});")) == _method(f"var {x}: Float = area.getCenterX();\nfx.at({x});")
    assert fold(_method(f"{ys}\nfx.at({y});")) == _method(f"var {y}: Float = area.getCenterY();\nfx.at({y});")


def test_centre_without_the_mirrored_offset_stays():
    x, xs = _Hand().x()
    src = _method(f"{xs}\nfx.at({x});".replace("area.x * area.relativeTo.dir", "area.x"))
    assert fold(src) == src


def test_centre_with_an_effect_in_a_branch_stays():
    x, xs = _Hand().x()
    src = _method(f"{xs}\nfx.at({x});".replace("} else {", "    fx.mark();\n} else {"))
    assert fold(src) == src


def test_centre_read_through_a_reused_register():
    body = "\n".join(
        [
            "var v: Float;",
            "var t: Float;",
            "if (area.relativeTo == null) {",
            "    v = area.x;",
            "} else {",
            "    var r: Entity = area.relativeTo;",
            "    t = r.xr;",
            "    t = area.x;",
            "    t *= area.relativeTo.dir;",
            "    v = ((r.cx + t) * 24.0) + t;",
            "}",
            "fx.at(v);",
        ]
    )
    assert fold(_method(body)) == _method("var v: Float = area.getCenterX();\nfx.at(v);")
