from crashlink.pseudo.roundtrip import scalar_slot


def test_cell():
    s = """var item: Array<Thing> = [null];
var dst: Array<Thing> = item;
dst[0] = value;
item[0].run();"""
    assert scalar_slot(s) == "var item: Thing = null;\n\nitem = value;\nitem.run();"
    for tail in ("consume(item);", "item[1].run();", "dst[0] = value;", "use(dst);"):
        assert scalar_slot(s + tail) == s + tail
