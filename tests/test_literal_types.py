"""Pair-directed reconstruction of anonymous record literals."""

from crashlink.pseudo.retry.literal_types import transform


def test_direct_record_argument():
    left = ["New. r1", "SetField. r1. 0. r2", "Call2. r3. A.f. r0. r1"]
    right = left[:2] + ["ToVirtual. r4. r1", "Call2. r3. A.f. r0. r4"]
    a = ["obj:A", "virt{value:I32}"]
    body = "a.f(cast { value: 2 });"
    assert transform(body, left, right, a, a) == "a.f({ value: 2 });"
    assert transform(body, right, right, a, a) == body
    assert transform(body, left, right, [], []) == body
    assert transform(body * 2, left, right, a, a) == body * 2


def test_nullable_primitive():
    right = ["New. r1", "Int. r2. 2", "SetField. r1. 0. r2", "ToVirtual. r4. r1"]
    left = right[:2] + ["ToDyn. r3. r2", "SetField. r1. 0. r3", right[-1]]
    a = ["obj:A", "virt{value:Null(I32)}"]
    b = ["obj:A", "virt{value:I32}"]
    body = "a.f(cast { value: 2 });"
    assert transform(body, left, right, a, b) == "a.f(cast { value: (2 : Null<Int>) });"
    assert transform(body, left, right, b, a) == body
    assert transform(body, left, right, ["", "virt{other:Null(I32)}"], b) == body
    assert transform(body, left, right, a, a) == body


def test_comments_and_strings():
    left = ["New. r0", "SetField. r0. 0. r1"]
    right = left + ["ToVirtual. r2. r0"]
    t = ["virt{field:Bool}"]
    for body in [
        '"cast { field: true }"',
        "// cast { field: true }",
        "/* cast { field: true } */",
    ]:
        assert transform(body, left, right, t, t) == body
