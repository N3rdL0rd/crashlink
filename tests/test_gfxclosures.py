"""Synthetic callbacks exercising shared failure and typed lookup recovery."""

from crashlink.pseudo.retry.gfxclosures import recover


def _node(ops, result="bool", digest="source"):
    return {"children": {"4": {"ops": ops, "type": "fun()->" + result, "digest": digest}}}


def _apply(source, expected, observed):
    return recover(source, _node(expected), _node(observed, digest="trial"))


def _sample():
    return """function(): Bool {
    var i: Int;
    var j: Int;
    var base: Float;
    var obj: Table;
    var threshold: Float;
    var ok: Bool;
    if (i < 0 || i >= grid.cols || j < 0 || j >= grid.rows || grid.bits[i + j * grid.cols] & 8 != 0) {
        base = item.limit;
        if (item.cache == null) {
            obj = null;
        } else {
            obj = item.cache.table;
        }
        threshold = obj.read(item.key);
        if (base >= threshold && item.age == 1.0) {
            ok = true;
        } else {
            ok = expensive();
        }
    } else {
        ok = expensive();
    }
    return ok;
}"""


def _compare(source):
    return _apply(source, ["JSLt", "JSGte"] * 2 + ["GetMem"], ["GetMem"] * 2)


def test_nested_failure_preserves_short_circuit_and_order():
    result = _compare(_sample())
    assert result.count("expensive()") == 1
    assert "i >= 0 && i < grid.cols && j >= 0 && j < grid.rows ?" in result
    assert (
        " : true) || !(item.limit >= (item.cache == null ? null : item.cache.table).read(item.key)" in result
    )
    assert _compare(result) == result


def test_nested_failure_keeps_distinct_fallbacks_and_live_values():
    source = _sample()
    for s in [
        source.replace("expensive()", "another()", 1),
        source.replace("return ok;", "return ok && base > 0;"),
        source.replace("i: Int", "i: Float"),
    ]:
        assert _compare(s) == s
    assert _apply(source, ["GetMem"], ["GetMem"]) == source


def test_typed_receiver_replaces_dynamic_length_call():
    s = """    var slot: Array<Dynamic>;
    if (ready()) {
        slot = item.bins[2];
    } else {
        return false;
    }
    return slot.length > 1;"""
    assert "return item.bins[2].length > 1;" in _apply(s, [], ["SafeCast", "Call1. r2. T.get_length. r1"])
    assert _apply(s, [], ["SafeCast"]) == s


def test_typed_return_requires_object_array_result_and_extra_cast():
    source = """    var fetch: (Void -> Array<Dynamic>) = function(): Array<Dynamic> {
    var rows: Array<Record> = ([] : Array<Record>);
    rows.push(first);
    return rows;
};"""
    a = _node([], "obj:hl.types.ArrayObj")
    b = _node(["SafeCast"], "obj:hl.types.ArrayDyn", "trial")
    assert recover(source, a, b) == source.replace("Array<Dynamic>", "Array<Record>")
    assert recover(source, a, a) == source
    assert recover(source, a, _node([], "obj:hl.types.ArrayDyn", "trial")) == source


def test_reorder_call_only_on_matching_evaluation_evidence():
    source = """    magnitude = 1.5;
    factor = data.scale;
    if (data.available) {
        offset = data.value;
    } else {
        offset = 1.0;
    }
    sink.accept(this, "test", null, magnitude, factor * offset);"""
    ops = "NullCheck GetGlobal Null Float ToDyn".split()
    assert (
        _apply(source, ops, ["Mov"])
        == '    sink.accept(this, "test", null, 1.5, data.scale * (data.available ? data.value : 1.0));'
    )
    assert _apply(source, ops, []) == source


def test_companion_requires_consistent_producers_and_consumer_types():
    from crashlink.pseudo.retry.gfxclosures import companions

    target = """class Sink {
    public var fetch: (Void -> Array<Dynamic>);
    public function new(a: Int, fetch: (Void -> Array<Dynamic>), finalArg: Bool) {
        this.fetch = fetch;
    }
}"""
    producer = """    var make: (Void -> Array<Dynamic>) = function(): Array<Dynamic> {
    var values: Array<Entry> = ([] : Array<Entry>);
    values.push(first);
    return values;
};
    this.output = new pkg.Sink(4, make, true);"""
    modules = {
        "pkg/Sink.hx": target,
        "a.hx": producer.replace("Array<Dynamic>", "Array<Entry>"),
        "b.hx": producer,
    }

    def metadata(kind):
        t = "fun()->obj:hl.types.Array" + kind
        fields = {"pkg.Sink": [["fetch", t]]}
        fun = {"pkg.$Sink.__constructor__": [f"fun(obj:pkg.Sink,I32,{t},Bool)->Void", []]}
        return fields, fun

    left, ctor = metadata("Obj")
    right, other = metadata("Dyn")
    args = (left, right, ctor, other)
    assert companions(modules, *args) == {
        "pkg/Sink.hx": target.replace("Array<Dynamic>", "Array<Entry>"),
        "b.hx": modules["a.hx"],
    }
    assert companions(modules, left, right, ctor, ctor) == {}
    assert companions({**modules, "x.hx": "new pkg.Sink(1, unknown, true)"}, *args) == {}
    modules["b.hx"] = producer.replace("Entry", "Different")
    assert companions(modules, *args) == {}


def test_loader_staging_in_callback_preserves_unrelated_typed_receivers():
    source = """    var result = (cast cache.loadCache("a", hxd.res.Image) : hxd.res.Image);
    sink.channel.play((cast hxd.Res.get_loader().loadCache("b", hxd.res.Sound) : hxd.res.Sound), 0);"""
    expected = [
        "Call0. r1. hxd.$Res.get_loader",
        "NullCheck. r0",
        "NullCheck. r1",
        "Call3. r2. hxd.res.Loader.loadCache. r1. r4. r5",
        "UnsafeCast. r3. r2",
    ]
    staged = _apply(source, expected, [])
    assert source.splitlines()[0] == staged.splitlines()[0]
    assert staged.index("= sink.channel;") < staged.index("= hxd.Res.get_loader();") < staged.index(".play(")


def test_dynamic_array_callback_checks_all_producers_and_can_be_disabled():
    from crashlink.pseudo.retry.gfxclosures import companions

    name = "pkg.Provider"
    target = "    public dynamic function getItems(): Array<Dynamic> { return null; }"
    producer = """    this.cache.getItems = function(): Array<Dynamic> {
    var data: Array<Entry> = ([] : Array<Entry>);
    data.push(item);
    return data;
};"""
    modules = {"pkg/Provider.hx": target, "Client.hx": producer}
    meta = (
        {name: [["getItems", "fun()->obj:hl.types.ArrayObj"]]},
        {name: [["getItems", "fun()->obj:hl.types.ArrayDyn"]]},
        {},
        {},
    )
    assert companions(modules, *meta) == {
        key: src.replace("Array<Dynamic>", "Array<Entry>") for key, src in modules.items()
    }
    assert companions(modules, *meta, dynamic=False) == {}
    modules["Extra.hx"] = "cache.getItems = () -> ([] : Array<Other>);"
    assert companions(modules, *meta) == {}
