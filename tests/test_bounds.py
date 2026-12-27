"""Tests for range reconstruction."""

from crashlink.pseudo.retry.bounds import transform

ORIG = ["Int. r0. 0", "NullCheck. r1", "Field. r2. r1. 0", "Label", "JSGte. r0. r2. 4"]
REBUILT = [
    "NullCheck. r1",
    "Field. r2. r1. 0",
    "Int. r0. 0",
    "Mov. r4. r2",
    "Label",
    "JSGte. r0. r4. 5",
]


def test_inline_bound_local():
    source = "    var n: Int = this.array.length;\n    for (j in 0...n) {"
    assert transform(source, ORIG, REBUILT) == "    for (j in 0...this.array.length) {"
    assert transform(source, REBUILT, REBUILT) == source
    for unsafe in [source + "\n        trace(n);", source.replace("array", "array()")]:
        assert transform(unsafe, ORIG, REBUILT) == unsafe


def test_static_loop_requires_identical_field_and_unused_counter():
    a = [
        "Int. r0. 0",
        "GetGlobal. r1. global[test.$Config]",
        "Field. r2. r1. 5",
        "Label",
        "JSGte. r0. r2. 6",
    ]
    b = [a[0], a[3], a[1], a[2], a[4]]
    src = "    var i: Int = 0;\n    while (i < test.Config.limit) {\n        var k: Int = i;\n        i++;"
    assert transform(src, a, b) == "    for (k in 0...test.Config.limit) {"
    assert transform(src, b, b) == src
    unsafe = src + "\n        observe(i);"
    assert transform(unsafe, a, b) == unsafe
    b[3] = "Field. r2. r1. 7"
    assert transform(src, a, b) == src
