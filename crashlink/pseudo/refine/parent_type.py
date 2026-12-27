"""Recover subtype parameters erased from constructor-injected parent fields."""

import re

_BASE = re.compile(
    r"^class (\w+) implements [\w.]+ \{\n    public var parent: (\w+);\n\n    public function new\(parent: \2\) \{\n        this.parent = parent;\n    }",
    re.MULTILINE,
)


def apply(root):
    modules = {p: p.read_text(encoding="utf-8") for p in root.rglob("*.hx")}
    bases = [(p, m) for p, s in modules.items() if (m := _BASE.search(s))]
    changed = []
    for path, m in bases:
        name, base = m.groups()
        package = re.search(r"^package ([\w.]+);", modules[path], re.MULTILINE)
        if not package:
            continue
        qualified = package[1] + "." + ("" if name == path.stem else path.stem + ".") + name
        extends = " extends " + qualified
        child = re.compile(
            r"^class \w+"
            + re.escape(extends)
            + r" \{[^}]*?public function new\(parent: ([\w.]+)\) \{\n        super\(parent\);",
            re.MULTILINE,
        )
        children = [p for p, s in modules.items() if extends + " {" in s]
        if len(children) < 2:
            continue
        args = {p: child_match[1] for p in children if (child_match := child.search(modules[p]))}
        if len(args) != len(children):
            continue
        if len({a for p, a in args.items() if "(cast this.parent : " + a + ")" in modules[p]}) < 2:
            continue
        if any(
            "this.parent ="
            in modules[p]
            .replace("this.parent = (cast this.parent : " + a + ");", "")
            .replace("this.parent ==", "")
            for p, a in args.items()
        ):
            continue
        src = modules[path]
        if "RtChild" in src:
            continue
        intro = (
            m[0]
            .replace("class " + name + " ", f"class {name}<RtChild:{base}> ")
            .replace("parent: " + base, "parent: RtChild")
        )
        files = {path: src.replace(m[0], intro)}
        for p, a in args.items():
            files[p] = modules[p].replace(extends + " {", extends + f"<{a}> {{")
        # The lifted anonymous helper is not generic. Keep the bound at
        # the context boundary and erase the type argument on the write.
        context = re.compile(
            r"^enum (__ClosureCtx_\d+) \{\n    Ctx\([^\n]*: " + re.escape(qualified) + r"\);",
            re.MULTILINE,
        )
        for p, s in modules.items():
            if ": " + qualified not in s:
                continue
            for found in context.finditer(s):
                files[p] = files.get(p, s).replace(
                    found[0], found[0].replace(qualified, qualified + f"<{base}>")
                )
                files[path] = re.sub(
                    r"(" + found[1] + r"\.Ctx\([^()]*, )this\)",
                    r"\1cast this)",
                    files[path],
                )
        for p, s in files.items():
            if s != modules[p]:
                p.write_text(s, encoding="utf-8")
                modules[p] = s
                changed.append(str(p.relative_to(root)))
    return sorted(set(changed))
