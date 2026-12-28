from textwrap import dedent

from crashlink.pseudo.paired.collection_inputs import recover


_SOURCE = """\
    public function buckets(input: Array<Node>, rounds: Int, width: Int, mask: Int): Array<Dynamic> {
        var output: Array<Array<Node>> = [];
        var i: Int = 0;
        while (i < rounds) {
            i++;
            var bucket: Array<Node> = ([] : Array<Node>);
            var j: Int = 0;
            while (j < width) {
                if (1 << j & mask != 0) {
                    bucket.push(input[j]);
                }
                j++;
            }
            output.push(bucket);
            if (bucket.length >= 2) {
                var copied: Array<Node> = cast bucket.copy();
                copied.reverse();
                output.push(bucket);
            }
        }
        return (cast output : Array<Dynamic>);
    }"""


def _ops(text):
    return dedent(text).strip().splitlines()


_ORIGINAL = _ops("""
    Int. r1. 0
    Mov. r2. r3
    Label
    JSGte. r1. r2. 20
    Incr. r1
    Int. r4. 0
    Mov. r5. r6
    Label
    JSGte. r4. r5. 9
    Mov. r7. r4
    Incr. r4
    Int. r8. 1
    Shl. r8. r8. r7
    And. r8. r8. r9
    Int. r10. 0
    JNotEq. r8. r10. 1
    JAlways. -10
    Call1. r11. hl.types.ArrayObj.copy. r12
    Mov. r12. r11
    NullCheck. r11
    Call1. r13. hl.types.ArrayObj.reverse. r11
    Call2. r14. hl.types.ArrayObj.push. r15. r12
    Ret. r15
""")
_REBUILT = _ops("""
    Int. r1. 0
    Label
    JSGte. r1. r3. 15
    Incr. r1
    Int. r4. 0
    Label
    JSGte. r4. r6. 6
    Int. r8. 1
    Shl. r8. r8. r4
    And. r8. r8. r9
    Int. r10. 0
    JEq. r8. r10. 3
    Call1. r11. hl.types.ArrayObj.copy. r12
    NullCheck. r11
    Call1. r13. hl.types.ArrayObj.reverse. r11
    Call2. r14. hl.types.ArrayObj.push. r15. r12
    SafeCast. r16. r15
    Ret. r16
""")


def test_preserves_reversed_copy_in_nested_result():
    assert (
        recover(_SOURCE, _ORIGINAL, _REBUILT, None)
        == """\
    public function buckets(input: Array<Node>, rounds: Int, width: Int, mask: Int): Array<Array<Node>> {
        var output: Array<Array<Node>> = [];
        for (i in 0...rounds) {
            var bucket: Array<Node> = ([] : Array<Node>);
            for (j in 0...width) {
                if (1 << j & mask == 0) {
                    continue;
                }
                bucket.push(input[j]);
            }
            output.push(bucket);
            if (bucket.length >= 2) {
                bucket = cast bucket.copy();
                bucket.reverse();
                output.push(bucket);
            }
        }
        return output;
    }"""
    )


def test_does_not_redirect_push_without_copy_alias_evidence():
    original = [op.replace("Mov. r12. r11", "Mov. r14. r11") for op in _ORIGINAL]
    assert recover(_SOURCE, original, _REBUILT, None) == _SOURCE


_MAP_SOURCE = """\
    public function trim(key: Choice, count: Int): Int {
        var length: Int = (this.groups.get(key) : Array<Dynamic>).length;
        var owner: haxe.Constraints.IMap<Dynamic, Dynamic> = this.groups;
        var tail: Array<Dynamic> = (this.groups.get(key) : Array<Dynamic>).slice(count, null);
        (cast owner : haxe.ds.EnumValueMap<Dynamic,Dynamic>).set(key, tail);
        return length;
    }"""
_MAP_ORIGINAL = _ops("""
    GetThis. r0. 9
    NullCheck. r0
    Call2. r1. haxe.ds.BalancedTree.get. r0. r2
    SafeCast. r3. r1
    NullCheck. r3
    Field. r4. r3. 0
    GetThis. r0. 9
    NullCheck. r0
    Call2. r1. haxe.ds.BalancedTree.get. r0. r2
    SafeCast. r3. r1
    NullCheck. r3
    Null. r6
    Call3. r7. hl.types.ArrayObj.slice. r3. r5. r6
    SafeCast. r3. r7
""")
_MAP_REBUILT = [
    op.replace("Field. r4. r3. 0", "Call1. r4. hl.types.ArrayDyn.get_length. r3").replace(
        "hl.types.ArrayObj.slice", "hl.types.ArrayDyn.slice"
    )
    for op in _MAP_ORIGINAL[:-1]
]


def test_recovers_object_array_storage_without_assuming_element_type():
    assert (
        recover(_MAP_SOURCE, _MAP_ORIGINAL, _MAP_REBUILT, None)
        == """\
    public function trim(key: Choice, count: Int): Int {
        var length: Int = (cast this.groups : haxe.ds.EnumValueMap<Dynamic, hl.types.ArrayObj<Dynamic>>).get(key).length;
        var owner: haxe.Constraints.IMap<Dynamic, Dynamic> = this.groups;
        var tail: hl.types.ArrayObj<Dynamic> = (cast this.groups : haxe.ds.EnumValueMap<Dynamic, hl.types.ArrayObj<Dynamic>>).get(key).slice(count, null);
        (cast owner : haxe.ds.EnumValueMap<Dynamic,Dynamic>).set(key, tail);
        return length;
    }"""
    )


def test_requires_length_read_on_the_map_result():
    original = [op.replace("Field. r4. r3. 0", "Field. r4. r7. 0") for op in _MAP_ORIGINAL]
    assert recover(_MAP_SOURCE, original, _MAP_REBUILT, None) == _MAP_SOURCE
