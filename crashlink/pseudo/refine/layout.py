"""Align declarations using class field and virtual interface tables."""

import re

_MEMBER = re.compile(
    r"^    public static (?:var (\w+): [^\n]+;|(?:inline )?function (\w+)\([^\n]* \{\n.*?^    })$",
    re.DOTALL | re.MULTILINE,
)


def reorder(text, owner, wanted, current):
    """Only move methods, and preserve variable order and initializer text."""
    if wanted == current or len(set(current)) != len(current) or sorted(wanted) != sorted(current):
        return text
    block = re.search(
        r"^class " + re.escape(owner) + r"\b[^\n]*\{\n(.*?)^}",
        text,
        re.DOTALL | re.MULTILINE,
    )
    if not block:
        return text
    body = block[1]
    members = list(_MEMBER.finditer(body))
    if [m[1] or m[2] for m in members] != current:
        return text
    if any(body[: m.start()].rstrip().split("\n")[-1].strip().startswith("@") for m in members):
        return text
    fields = [m[1] for m in members if m[1]]
    if not fields or [x for x in wanted if x in fields] != fields:
        return text
    parts = {m[1] or m[2]: m[0] for m in members}
    # Insert methods relative to field declarations, leaving instance members alone.
    prev = 0
    after = []
    for m in members:
        after.append(body[prev : m.start()])
        if m[1]:
            i = wanted.index(m[1])
            start = wanted.index(fields[fields.index(m[1]) - 1]) + 1 if fields.index(m[1]) else 0
            after.append("\n".join(parts[k] for k in wanted[start : i + 1]))
            if m[1] == fields[-1]:
                after.extend("\n" + parts[k] for k in wanted[i + 1 :])
        prev = m.end()
    after.append(body[prev:])
    return text[: block.start(1)] + "".join(after) + text[block.end(1) :]


def apply(root, left, right):
    changed = []
    for key in sorted(left.keys() & right.keys()):
        if not re.fullmatch(r"(?:\w+\.)*\$\w+", key):
            continue
        a, b = ([k for k, v in data[key]] for data in (left, right))
        if a == b or sorted(a) != sorted(b):
            continue
        name = key.replace("$", "")
        path = root / (name.replace(".", "/") + ".hx")
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        new = reorder(text, name.split(".")[-1], a, b)
        if text != new:
            path.write_text(new, encoding="utf-8")
            changed.append(key)
    return changed


def interfaces(root, original, baseline):
    """Remove only unreferenced synthesized accessors absent in the virtual."""
    candidates = set()
    orig = {tuple(sorted(k for k, v in seq)) for seq in original}
    for row in baseline:
        keys = {k for k, v in row}
        if tuple(sorted(keys)) in orig:
            continue
        for getter in keys:
            if getter.startswith("get_") and getter[4:] in keys and tuple(sorted(keys - {getter})) in orig:
                candidates.add((getter[4:], frozenset(keys - {getter})))
    changed = []
    for key, fields in sorted(candidates, key=lambda x: (x[0], sorted(x[1]))):
        if not key.isidentifier():
            continue
        prop = f"var {key}(get, never):"
        stub = f"function get_{key}():"
        files = {}
        for p in root.rglob("*.hx"):
            s = p.read_text(encoding="utf-8")
            if re.search(r"\." + re.escape(key) + r"\b", s):
                break
            if prop in s:
                files[p] = s
        else:
            candidates_i = [
                p
                for p, s in files.items()
                if "interface " + p.stem + " {" in s
                and set(re.findall(r"^    (?:function|var) (\w+)", s, re.MULTILINE)) == fields
            ]
            if len(candidates_i) != 1 or len(files) < 2:
                continue
            i = candidates_i[0]
            if not all(
                p == i
                or (
                    "implements " + i.stem in s
                    and stub in s
                    and f'throw "get_{key}: inline, not in the bytecode"' in s
                    and "public " + prop in s
                )
                for p, s in files.items()
            ):
                continue
            for p, s in files.items():
                old = prop if p == i else "public " + prop
                new = ("" if p == i else "extern public ") + prop.replace("(get,", "(default,")
                p.write_text(s.replace(old, new), encoding="utf-8")
                changed.append(str(p.relative_to(root)))
    return changed
