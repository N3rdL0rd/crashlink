from crashlink.pseudo.retry.void_adapters import transform


def test_only_affected_closure():
    direct = [
        "InstanceClosure. r1. <none>. r0",
        "Int. r3. 0",
        "Call3. r5. A.run. r0. r1. r3",
    ]
    wrapped = [
        "InstanceClosure. r2. <none>. r0",
        "JNotNull. r2. 2",
        "Null. r1",
        "JAlways. 1",
        "InstanceClosure. r1. <none>. r2",
        "Int. r3. 0",
        "Call3. r5. A.run. r0. r1. r3",
    ]
    src = "a.run(() -> a.f(), 0); a.run(() -> b.f(), 0);"
    t = ["obj:A", "fun()->Void", "fun()->F64"]
    result = transform(src, direct * 2, direct + wrapped, t, t)
    assert result == "a.run(() -> a.f(), 0); a.run(function(): Void { b.f(); }, 0);"
    assert transform(src, direct, direct + wrapped, t, t) == src
    assert transform(src, wrapped * 2, wrapped * 2, t, t) == src
    assert transform(src, direct * 2, wrapped * 2, t, []) == src
