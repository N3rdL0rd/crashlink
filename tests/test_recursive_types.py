"""Recursive types use enclosing distances instead of image-specific table indices."""

import pytest
from crashlink.core import Bytecode, Field, Fun, Type, Virtual, strRef, tIndex
from crashlink.equivalence.names import Namer


def namer(*rows):
    code = Bytecode.create_empty()
    code.types.clear()
    for row in rows:
        typ = Type()
        if isinstance(row, int):
            definition = Type.TYPEDEFS[row]()
        elif isinstance(row, tuple):
            definition = Fun()
            definition.args = [tIndex(i) for i in row[:-1]]
            definition.ret = tIndex(row[-1])
        else:
            definition = Virtual()
            for name, index in row.items():
                ref = strRef(len(code.strings.value))
                code.strings.value.append(name)
                definition.fields.append(Field(ref, tIndex(index)))
        typ.kind.value = Type.TYPEDEFS.index(type(definition))
        typ.definition = definition
        code.types.append(typ)
    return Namer(code, lambda f: "unused")


def test_reordered_table_and_fields():
    a = namer({"value": 1, "parent": 0}, 3)
    b = namer(3, 6, {"parent": 2, "value": 0})
    assert a.type_index(0) == b.type_index(2) == "virt{parent:rec^0,value:I32}"
    assert a.type_index(1) == "I32"


def test_payload_and_edge_changes_are_visible():
    base = namer({"item": 1}, {"value": 2, "parent": 0}, 3).type_index(0)
    assert "rec^1" in base
    for inner, kind in [
        ({"value": 2, "parent": 1}, 3),
        ({"value": 2, "parent": 0}, 6),
        ({"value": 2, "other": 0}, 3),
    ]:
        assert namer({"item": 1}, inner, kind).type_index(0) != base


def test_two_mutually_recursive_roots_in_any_visit_order():
    rows = [{"call": 1}, (2, 0), {"owner": 0, "apply": 1}]
    expected = [namer(*rows).type_index(i) for i in range(3)]
    for order in [(0, 1, 2), (2, 1, 0), (1, 2, 0)]:
        n = namer(*rows)
        for i in order + order:
            assert n.type_index(i) == expected[i]


def test_shared_recursive_subgraphs_are_bounded_and_order_independent():
    # Every function both takes and returns the next function. Unfolding
    # repeated edges would print the same recursive leaf over 16,000 times.
    chain = [(i + 1, i + 1) for i in range(1, 15)]
    a = namer({"b": 1, "a": 1}, *chain, {"parent": 0})
    b = namer({"a": 1, "b": 1}, *chain, {"parent": 0})
    b.type_index(1)
    text = a.type_index(0)
    assert len(text) < 1000
    assert text == b.type_index(0)
    assert text != namer({"a": 1, "b": 2}, *chain, {"parent": 0}).type_index(0)


def test_active_stack_unwinds_after_malformed_input():
    n = namer({"child": 1, "oops": 99}, {"item": 1})
    for _ in range(2):
        with pytest.raises(IndexError):
            n.type_index(0)
    assert n.type_index(1) == "virt{item:rec^0}"
