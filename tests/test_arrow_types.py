from crashlink.pseudo.retry.arrow_types import transform


def test_nested_adapter():
    def adapter(a, b):
        return [
            f"JNotNull. r{a}. 2",
            f"Null. r{b}",
            "JAlways. 1",
            f"InstanceClosure. r{b}. <none>. r{a}",
        ]

    a = ["InstanceClosure. r1. <none>. r0"] + adapter(1, 2)
    b = ["InstanceClosure. r3. <none>. r0"] + adapter(3, 1) + adapter(1, 2)
    t = ["obj:A", "fun()->Dyn", "fun()->F64", "fun()->F64"]
    body = "    var x: (Void -> Dynamic) = () -> a.v;"
    assert transform(body, a, b, t, t) == "    var x: (Void -> Dynamic) = function():Dynamic { return a.v; };"
    assert transform(body, a, a, t, t) == body
    assert transform(body, b, b, t, t) == body
    assert transform(body, a, b, t, []) == body
