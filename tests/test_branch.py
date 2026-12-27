"""Scope and rejection tests for recovery of short-circuit conditions."""

import pytest
from crashlink.pseudo.retry.branch import transform


BEFORE = "    if (cache == null || time >= cache.window || !false) {"
AFTER = "    if (!(cache != null && time < cache.window && false)) {"
REFERENCE = [
    "JNull. r0. 5",
    "NullCheck. r0",
    "Field. r3. r0. 2",
    "JNotLt. r1. r3. 2",
    "Bool. r4. False",
    "JTrue. r4. 6",
]
REBUILT = [
    "JNull. r5. 5",
    "NullCheck. r5",
    "Field. r6. r5. 2",
    "JSGte. r7. r6. 2",
    "Bool. r8. True",
    "JFalse. r8. 8",
]


def test_restore_condition():
    assert transform(BEFORE, REFERENCE, REBUILT) == AFTER
    assert transform(AFTER, REFERENCE, REBUILT) == AFTER
    assert transform(BEFORE, REBUILT, REBUILT) == BEFORE


@pytest.mark.parametrize(
    ("index", "replacement"),
    [
        (0, "JNull. r0. 4"),
        (1, "NullCheck. r2"),
        (2, "Field. r3. r0. 3"),
        (3, "JNotLt. r1. r2. 2"),
        (4, "Bool. r4. True"),
        (5, "JTrue. r2. 6"),
        (5, "JTrue. r4. -8"),
        (0, "JNull."),
    ],
)
def test_unrelated_or_invalid_evidence(index, replacement):
    ref = REFERENCE.copy()
    ref[index] = replacement
    assert transform(BEFORE, ref, REBUILT) == BEFORE


def test_uncertain_match():
    for src in [
        BEFORE + "\n" + BEFORE,
        BEFORE.replace("cache.", "other."),
        BEFORE.replace("time", "getTime()"),
        BEFORE.replace("false", "flag"),
    ]:
        assert transform(src, REFERENCE, REBUILT) == src
