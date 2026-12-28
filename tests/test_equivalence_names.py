"""Regression tests for distinct bytecode slots with the same apparent name."""

from crashlink.asm import AsmFile
from crashlink.equivalence import signature
from crashlink.equivalence.names import Namer


def _namer(code):
    return Namer(code, lambda _: "anonymous")


def test_shadowed_object_fields_keep_their_declaring_owner():
    source = """.version 5
.types
    I32
    .obj "Base"
        .fields
{padding}            "value" t@1
    .obj "Child"
        .super t@2
        .fields
            "value" t@1
.f@0
    .returns t@1
    .args 1
    .regs t@3 t@1
    .ops
        Field reg1, reg0, {slot}
        Ret reg1
.entrypoint f@0
"""

    def sign(slot, padding=""):
        code = AsmFile(source.format(slot=slot, padding=padding)).assemble()
        result = signature(code, code.functions[0])
        assert result.digest is not None, result.reason
        return result

    inherited = sign(0)
    own = sign(1)
    assert not inherited.matches(own)
    assert inherited.matches(sign(1, '            "unused" t@1\n'))
    assert own.matches(sign(2, '            "unused" t@1\n'))


def test_inherited_same_named_methods_keep_separate_slots():
    source = """.version 5
.types
    I32
    .obj "Base"
        .protos
            "read" f@1 {base_slot}
    .obj "Child"
        .super t@2
        .protos
            "read" f@2 {child_slot}
.f@0
    .returns t@1
    .args 1
    .regs t@3 t@1
    .ops
        CallMethod reg1, {call_slot}, [reg0]
        Ret reg1
.f@1
    .returns t@1
    .args 1
    .regs t@2 t@1
    .ops
        Int reg1, 1
        Ret reg1
.f@2
    .returns t@1
    .args 1
    .regs t@3 t@1
    .ops
        Int reg1, 2
        Ret reg1
.entrypoint f@0
"""

    def slots(base, child):
        code = AsmFile(source.format(base_slot=base, child_slot=child, call_slot=base)).assemble()
        namer = _namer(code)
        result = tuple(namer.method(code.types[3], i) for i in (base, child))
        assert not namer.unstable
        return result

    names = slots(0, 1)
    assert names[0] != names[1]
    assert names == slots(1, 2)


def test_same_owner_proto_names_do_not_identify_different_direct_calls():
    source = """.version 5
.types
    I32
    .obj "Owner"
        .protos
            "read" f@1 -1
            "read" f@2 -1
.f@0
    .returns t@1
    .args 0
    .regs t@1
    .ops
        Call0 reg0, f@{callee}
        Ret reg0
.f@1
    .returns t@1
    .args 0
    .regs t@1
    .ops
        Int reg0, 1
        Ret reg0
.f@2
    .returns t@1
    .args 0
    .regs t@1
    .ops
        Int reg0, 2
        Ret reg0
.entrypoint f@0
"""

    def sign(callee):
        code = AsmFile(source.format(callee=callee)).assemble()
        result = signature(code, code.functions[0])
        assert result.digest is not None, result.reason
        return result

    assert not sign(1).matches(sign(2))


def test_holder_is_named_by_declaring_type_not_by_storage_type_or_index():
    source = """.version 5
.types
    .obj "Storage"
    .obj "Owner"
        .global g@{holder}
.globals
    t@1
    t@1
.f@0
    .returns t@1
    .args 0
    .regs t@1
    .ops
        GetGlobal reg0, g@{read}
        Ret reg0
.entrypoint f@0
"""

    def sign(holder, read):
        code = AsmFile(source.format(holder=holder, read=read)).assemble()
        return signature(code, code.functions[0])

    before, after = sign(0, 0), sign(1, 1)
    assert before.matches(after)
    assert sign(0, 1).reason == "a reference with no stable name"


def test_constants_resolve_supported_pools_but_do_not_merge_distinct_cells():
    source = """.version 5
.types
    {kind}
    .obj "Storage"
        .fields
            "value" t@1
.globals
    t@2
{extra_global}.ints
    7
    7
.constants
    g@0 {pool_index}
{extra_constant}.f@0
    .returns t@2
    .args 0
    .regs t@2
    .ops
        GetGlobal reg0, g@0
        Ret reg0
.entrypoint f@0
"""

    def sign(kind="I32", pool_index=0, duplicate=False):
        code = AsmFile(
            source.format(
                kind=kind,
                pool_index=pool_index,
                extra_global="    t@2\n" if duplicate else "",
                extra_constant="    g@1 1\n" if duplicate else "",
            )
        ).assemble()
        return signature(code, code.functions[0])

    assert sign().matches(sign(pool_index=1))
    assert sign(duplicate=True).reason == "a reference with no stable name"
    assert sign(kind="Dyn").reason == "a reference with no stable name"


def test_enum_singleton_identity_comes_from_the_initialized_slot():
    source = """.version 5
.types
    Type
    Array
    Dyn
    I32
    .obj "$Type"
        .protos
            "initEnum" f@1 -1
    .obj "Enum"
        .fields
            "__evalues__" t@2
    .enum "Side"
        "Left"
        "Right"
.globals
    t@7
    t@7
.f@0
    .returns t@0
    .args 0
    .regs t@1 t@1 t@6 t@2 t@4 t@3 t@7 t@0
    .ops
        Type reg0, t@6
        Type reg1, t@7
        Call2 reg2, f@1, reg0, reg1
        Field reg3, reg2, 0
        Int reg4, 0
        GetArray reg5, reg3, reg4
        SafeCast reg6, reg5
        SetGlobal g@1, reg6
        Int reg4, 1
        GetArray reg5, reg3, reg4
        SafeCast reg6, reg5
        SetGlobal g@0, reg6
        Ret reg7
.f@1
    .returns t@6
    .args 2
    .regs t@1 t@1 t@6
    .ops
        New reg2
        Ret reg2
.entrypoint f@0
"""
    code = AsmFile(source).assemble()
    assert _namer(code).global_(0) == ("enum", "enum:Side", "1", "Right")
    assert _namer(code).global_(1) == ("enum", "enum:Side", "0", "Left")

    # An early return after registration, as Haxe 4.3 emits, leaves both identities intact.
    returning = source.replace(
        "        Ret reg7\n.f@1", "        JNull reg6, 1\n        Ret reg7\n        Ret reg7\n.f@1"
    )
    assert returning != source
    code = AsmFile(returning).assemble()
    assert _namer(code).global_(0) == ("enum", "enum:Side", "1", "Right")
    assert _namer(code).global_(1) == ("enum", "enum:Side", "0", "Left")
    for broken in (
        source.replace("        Ret reg7\n.f@1", "        JNull reg6, -5\n        Ret reg7\n.f@1"),
        source.replace("Int reg4, 1", "Int reg4, 0"),
        source.replace("SetGlobal g@1", "SetGlobal g@0"),
        source.replace("SafeCast reg6, reg5", "Null reg6"),
        source.replace("        Int reg4, 1", "        JAlways 1\n        Int reg4, 1"),
    ):
        assert _namer(AsmFile(broken).assemble()).global_(0)[0] == "global?"


def test_string_global_is_not_inlined_if_its_cell_is_written():
    source = """.version 5
.types
    Bytes
    I32
    .obj "String"
        .fields
            "bytes" t@1
            "length" t@2
.globals
    t@3
.ints
    4
.constants
    g@0 "text" i@0
.f@0
    .returns t@3
    .args 1
    .regs t@3 t@3
    .ops
{store}        GetGlobal reg1, g@0
        Ret reg1
.entrypoint f@0
"""
    read_only = AsmFile(source.format(store="")).assemble()
    assert _namer(read_only).global_(0) == ("str", "text")
    written = AsmFile(source.format(store="        SetGlobal g@0, reg0\n")).assemble()
    assert signature(written, written.functions[0]).reason == "a reference with no stable name"
    read_only.functions[0].ops.insert(0, written.functions[0].ops[0])
    read_only.invalidate_code_caches()
    assert signature(read_only, read_only.functions[0]).reason == "a reference with no stable name"


REGISTRATION = """.version 5
.types
    Type
    Bytes
    Dyn
    .obj "$Type"
        .protos
            "initClass" f@1 -1
            "register" f@2 -1
    .obj "Class"
        .fields
            "__type__" t@1
    .obj "$Shape"
        .super t@5
    .virtual
        "area" t@3
    F64
    .obj "Other"
.globals
    t@6
    t@5
.f@0
    .returns t@0
    .args 0
    .regs t@1 t@1 t@2 t@5 t@6 t@0 t@5
    .ops
        Type reg0, t@6
        Type reg1, t@7
        String reg2, "demo.Shape"
        Call3 reg3, f@1, reg0, reg1, reg2
        SafeCast reg4, reg3
        SetGlobal g@0, reg4
        New reg6
        Type reg0, t@8
        SetField reg6, 0, reg0
        SetGlobal g@1, reg6
        String reg2, "Float"
        Call2 reg5, f@2, reg2, reg6
        Ret reg5
.f@1
    .returns t@5
    .args 3
    .regs t@1 t@1 t@2 t@5
    .ops
        New reg3
        Ret reg3
.f@2
    .returns t@0
    .args 2
    .regs t@2 t@5 t@0
    .ops
        Ret reg2
.entrypoint f@0
"""


def test_class_objects_without_a_holder_are_named_by_startup_registration():
    names = _namer(AsmFile(REGISTRATION).assemble())
    assert names.global_(0) == ("class", "obj:$Shape", "virt{area:Dyn}", "demo.Shape")
    assert names.global_(1) == ("coretype", "obj:Class", "F64", "Float")
    assert not names.unstable


def test_startup_registration_needs_the_registered_object():
    for index, old, new in (
        (0, "SafeCast reg4, reg3", "Null reg4"),
        (0, "        SafeCast reg4, reg3", "        New reg3\n        SafeCast reg4, reg3"),
        (0, 'String reg2, "demo.Shape"', "Null reg2"),
        (0, "        Type reg1, t@7", "        Type reg1, t@7\n        JAlways 0"),
        (0, "SetGlobal g@1, reg6", "SetGlobal g@0, reg4"),
        (1, "Call2 reg5, f@2, reg2, reg6", "Call2 reg5, f@2, reg2, reg3"),
        (1, '        String reg2, "Float"', '        New reg6\n        String reg2, "Float"'),
        (1, "SetField reg6, 0, reg0", "Null reg0"),
    ):
        assert old in REGISTRATION
        code = AsmFile(REGISTRATION.replace(old, new)).assemble()
        assert _namer(code).global_(index)[0] == "global?", (old, new)
