"""Small bytecode graphs that source-level optimizers would fold away."""

from crashlink import core as hl
from crashlink.equivalence import Signer, signature
from crashlink.equivalence.build import Built, Graph
from crashlink.equivalence.digest import digest, render
from crashlink.equivalence.lift import Block, Lifted
from crashlink.equivalence.names import Namer


def _type(code, kind, definition):
    typ = hl.Type()
    typ.kind.value = kind
    typ.definition = definition
    code.types.append(typ)
    return len(code.types) - 1


def _int(code, dst, value):
    const = hl.SerialisableInt()
    const.value = value
    code.ints.append(const)
    return hl.Opcode("Int", {"dst": hl.Reg(dst), "ptr": hl.intRef(len(code.ints) - 1)})


def _sign(code, regs, ops, params=0):
    # create_empty supplies I32 at index 1. Each fixture returns an I32.
    fun = hl.Fun()
    fun.args = [hl.tIndex(i) for i in regs[:params]]
    fun.ret = hl.tIndex(1)
    func = hl.Function()
    func.type = hl.tIndex(_type(code, 10, fun))
    func.regs = [hl.tIndex(i) for i in regs]
    func.ops = ops
    code.functions.append(func)
    result = signature(code, func)
    assert result.digest, result.reason
    return result.digest


def test_pruning_a_diamond_keeps_the_live_phi_input():
    def sign(live, dead):
        code = hl.Bytecode.create_empty()
        ops = [
            _int(code, 0, 1),
            hl.Opcode("Sub", {"dst": hl.Reg(0), "a": hl.Reg(0), "b": hl.Reg(0)}),
            hl.Opcode("JSLt", {"a": hl.Reg(0), "b": hl.Reg(0), "offset": hl.VarInt(2)}),
            _int(code, 1, live),
            hl.Opcode("JAlways", {"offset": hl.VarInt(1)}),
            _int(code, 1, dead),
            hl.Opcode("Ret", {"ret": hl.Reg(1)}),
        ]
        return _sign(code, [1, 1], ops)

    # DFS visits the dead arm first. After pruning, its block number is reused
    # by the live arm; looking up the phi by the new number selects dead instead.
    original = sign(10, 20)
    assert original != sign(11, 20)
    assert original == sign(10, 21)


def test_forwarded_branch_keeps_both_live_incoming_values():
    def sign(first, second, dead):
        code = hl.Bytecode.create_empty()
        ops = [
            _int(code, 1, first),
            hl.Opcode("Sub", {"dst": hl.Reg(2), "a": hl.Reg(1), "b": hl.Reg(1)}),
            hl.Opcode("JSLt", {"a": hl.Reg(2), "b": hl.Reg(2), "offset": hl.VarInt(3)}),
            hl.Opcode("JTrue", {"cond": hl.Reg(0), "offset": hl.VarInt(3)}),
            _int(code, 1, second),
            hl.Opcode("JAlways", {"offset": hl.VarInt(1)}),
            _int(code, 1, dead),
            hl.Opcode("Ret", {"ret": hl.Reg(1)}),
        ]
        return _sign(code, [3, 1, 1], ops, params=1)

    # Folding the first branch moves the second branch into the entry block.
    # Its outgoing edge still supplies the original true arm's value.
    original = sign(1, 2, 3)
    assert original == sign(1, 2, 4)
    assert original != sign(2, 1, 3)


def test_float_literal_is_rounded_to_its_register_before_comparison():
    def sign(result):
        code = hl.Bytecode.create_empty()
        f32 = _type(code, 5, hl.F32())
        for value in (16777216.0, 16777217.0):
            const = hl.SerialisableF64()
            const.value = value
            code.floats.append(const)
        ops = [
            hl.Opcode("Float", {"dst": hl.Reg(0), "ptr": hl.floatRef(0)}),
            hl.Opcode("Float", {"dst": hl.Reg(1), "ptr": hl.floatRef(1)}),
            hl.Opcode("JEq", {"a": hl.Reg(0), "b": hl.Reg(1), "offset": hl.VarInt(2)}),
            _int(code, 2, 0),
            hl.Opcode("Ret", {"ret": hl.Reg(2)}),
            _int(code, 2, result),
            hl.Opcode("Ret", {"ret": hl.Reg(2)}),
        ]
        return _sign(code, [f32, f32, 1], ops)

    assert sign(1) != sign(2)


def test_unsigned_byte_arithmetic_does_not_sign_extend():
    def sign(result):
        code = hl.Bytecode.create_empty()
        u8 = _type(code, 1, hl.U8())
        ops = [
            _int(code, 0, 127),
            hl.Opcode("Incr", {"dst": hl.Reg(0)}),
            _int(code, 1, 128),
            hl.Opcode("JEq", {"a": hl.Reg(0), "b": hl.Reg(1), "offset": hl.VarInt(2)}),
            _int(code, 2, 0),
            hl.Opcode("Ret", {"ret": hl.Reg(2)}),
            _int(code, 2, result),
            hl.Opcode("Ret", {"ret": hl.Reg(2)}),
        ]
        return _sign(code, [u8, u8, 1], ops)

    assert sign(1) != sign(2)


def _object(code, name, parent=-1):
    obj = hl.Obj()
    obj.name.value = len(code.strings.value)
    code.strings.value.append(name)
    obj.super.value = parent
    return _type(code, 11, obj)


def test_get_this_reads_the_current_receiver():
    def sign(receiver):
        code = hl.Bytecode.create_empty()
        box = _object(code, "Box")
        code.strings.value.append("value")
        code.types[box].definition.fields.append(hl.Field(hl.strRef(1), hl.tIndex(1)))
        ops = [
            hl.Opcode("Mov", {"dst": hl.Reg(0), "src": hl.Reg(receiver)}),
            hl.Opcode("GetThis", {"dst": hl.Reg(2), "field": hl.fieldRef(0)}),
            hl.Opcode("Ret", {"ret": hl.Reg(2)}),
        ]
        return _sign(code, [box, box, 1], ops, params=2)

    assert sign(0) != sign(1)


def test_distinct_private_types_cannot_claim_the_same_public_name():
    code = hl.Bytecode.create_empty()
    a = _object(code, "pkg._First.Item")
    b = _object(code, "pkg._Second.Item")
    namer = Namer(code, Signer(code)._anon_digest)
    assert namer.type_index(a) != namer.type_index(b)


def test_virtual_override_is_resolved_by_slot_not_name():
    code = hl.Bytecode.create_empty()
    base = _object(code, "Base")
    child = _object(code, "Child", base)
    for index, name in ((base, "original"), (child, "renamed")):
        proto = hl.Proto()
        proto.name.value = len(code.strings.value)
        code.strings.value.append(name)
        proto.pindex.value = 0
        proto.findex.value = index
        code.types[index].definition.protos.append(proto)
    namer = Namer(code, Signer(code)._anon_digest)
    assert namer.devirtualise(code.types[base], 0) is None


def test_render_distinguishes_global_reads_before_and_after_stores():
    def read_global(after):
        graph = Graph()
        built = Built(graph, Lifted([Block(0)], [[]]))
        entry = graph.pure("entrymem", ())
        mem = entry
        for i in range(1500):
            mem = graph.effect("SetGlobal", ("global", "state"), mem, graph.pure("int", ("I32", i)))
        built.exit_mem = [mem]
        built.term_nodes = [[graph.pure("global", ("global", "state"), mem if after else entry)]]
        return built

    before, after = read_global(False), read_global(True)
    assert digest(before, ()) != digest(after, ())
    assert render(before) != render(after)
