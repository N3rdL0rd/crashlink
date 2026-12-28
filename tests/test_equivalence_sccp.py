"""Small bytecode graphs that source-level optimizers would fold away."""

from types import SimpleNamespace

from crashlink import core as hl
from crashlink.equivalence import Signer, signature
from crashlink.equivalence.build import Built, Graph
from crashlink.equivalence.digest import digest, render
from crashlink.equivalence.lift import Block, Lifted, Term
from crashlink.equivalence.names import Namer
from crashlink.equivalence.sccp import canonicalise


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


def test_narrow_signed_comparison_keeps_both_outcomes():
    def sign(on_true):
        code = hl.Bytecode.create_empty()
        u8 = _type(code, 1, hl.U8())
        ops = [
            _int(code, 0, 255),
            _int(code, 1, 1),
            hl.Opcode("JSLt", {"a": hl.Reg(0), "b": hl.Reg(1), "offset": hl.VarInt(2)}),
            _int(code, 2, 0),
            hl.Opcode("Ret", {"ret": hl.Reg(2)}),
            _int(code, 2, on_true),
            hl.Opcode("Ret", {"ret": hl.Reg(2)}),
        ]
        return _sign(code, [u8, u8, 1], ops)

    # CMP8 sees 0xff as negative; treating the byte as 255 would hide this arm.
    assert sign(1) != sign(2)


def test_i64_unsigned_comparison_keeps_backend_dependent_arm():
    def sign(on_true):
        code = hl.Bytecode.create_empty()
        i64 = _type(code, 4, hl.I64())
        ops = [
            _int(code, 0, 1),
            _int(code, 1, 32),
            hl.Opcode("Shl", {"dst": hl.Reg(2), "a": hl.Reg(0), "b": hl.Reg(1)}),
            hl.Opcode("JULt", {"a": hl.Reg(2), "b": hl.Reg(0), "offset": hl.VarInt(2)}),
            _int(code, 3, 0),
            hl.Opcode("Ret", {"ret": hl.Reg(3)}),
            _int(code, 3, on_true),
            hl.Opcode("Ret", {"ret": hl.Reg(3)}),
        ]
        return _sign(code, [i64, 1, i64, 1], ops)

    # hl2c truncates 1 << 32 to zero, while the JIT compares all 64 bits.
    assert sign(1) != sign(2)


def test_forwarded_comparison_keeps_its_memory_effect():
    def sign(forward):
        graph = Graph()
        entry = graph.pure("entrymem", ())
        a = graph.pure("param", (0, "Dyn"), ty="Dyn")
        b = graph.pure("param", (1, "Dyn"), ty="Dyn")
        compare = graph.effect("compare", ("effect:JEq",), entry, a, b)
        zero = graph.pure("int", ("I32", 0), ty="I32")
        one = graph.pure("int", ("I32", 1), ty="I32")
        offset = int(forward)
        blocks = [
            Block(offset, term=Term("cond", (0, 1), "effect:JEq", succs=(offset + 1, offset + 2))),
            Block(offset + 1, term=Term("ret", (2,))),
            Block(offset + 2, term=Term("ret", (2,))),
        ]
        preds = [[] if not forward else [0], [offset], [offset]]
        exit_mem = [compare, compare, compare]
        term_nodes = [[a, b], [zero], [one]]
        if forward:
            blocks.insert(0, Block(0, term=Term("jump", succs=(1,))))
            preds.insert(0, [])
            exit_mem.insert(0, entry)
            term_nodes.insert(0, [])
        lifted = Lifted(blocks, preds)
        state = SimpleNamespace(
            lifted=lifted, g=graph, preds=[[-1], *preds[1:]], exit_mem=exit_mem, term_nodes=term_nodes
        )
        canonicalise(state)
        built = Built(graph, lifted)
        built.exit_mem = state.exit_mem
        built.term_nodes = state.term_nodes
        return digest(built, ())

    assert sign(True) == sign(False)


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


def test_converting_null_to_a_virtual_has_no_effect():
    def sign(convert, null):
        code = hl.Bytecode.create_empty()
        dynamic = _type(code, 9, hl.Dyn())
        virtual = _type(code, 15, hl.Virtual())
        ops = [hl.Opcode("Null", {"dst": hl.Reg(1)})] if null else []
        if convert:
            ops.append(hl.Opcode("ToVirtual", {"dst": hl.Reg(2), "src": hl.Reg(1 if null else 0)}))
        ops += [_int(code, 3, 0), hl.Opcode("Ret", {"ret": hl.Reg(3)})]
        return _sign(code, [dynamic, dynamic, virtual, 1], ops, params=1)

    assert sign(True, null=True) == sign(False, null=True)
    # An unknown value can fail to convert.
    assert sign(True, null=False) != sign(False, null=False)
