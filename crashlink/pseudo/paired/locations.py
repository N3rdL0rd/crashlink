"""Index project modules once, including secondary classes and abstract implementations."""

import re
from collections import defaultdict


def index(root, names):
    wanted = defaultdict(list)
    for n in names:
        owner, short = n.rsplit(".", 1)
        pkg, _, name = owner.replace("$", "").rpartition(".")
        if pkg.rsplit(".", 1)[-1].startswith("_"):
            internal = pkg.rpartition(".")[2][1:]
            if name == "Entry" and internal == "AnimationStateMap":
                name += "_" + internal
            pkg = pkg.rpartition(".")[0]
        if name.endswith("_Impl_") and short == "_new":
            short = "new"
        name = name.removesuffix("_Impl_")
        wanted[(pkg, name)].append((short.replace("__constructor__", "new"), n))
    result = {}
    cls = re.compile(
        r"^(?:@[^\n]*? +)?(?:(?:private|final|extern) )*(?:class|abstract) +(\w+)\b",
        re.M,
    )
    method = re.compile(r"^    (?:@[^\n]*? +)?(?:\w+ +)*function +(\w+)(?:<[^()\n]*>)?\s*\(", re.M)
    end = re.compile(r"^    } *$", re.M)
    for path in root.rglob("*.hx"):
        body = path.read_text()
        rel = path.relative_to(root)
        pkg = ".".join(rel.parts[:-1])
        classes = list(cls.finditer(body))
        for i, c in enumerate(classes):
            req = dict(wanted.get((pkg, c[1]), ()))
            if not req:
                continue
            b = classes[i + 1].start() if i + 1 < len(classes) else len(body)
            for m in method.finditer(body, c.end(), b):
                n = req.get(m[1])
                if not n:
                    continue
                u = end.search(body, m.end(), b)
                if not u or method.search(body, m.end(), u.start()):
                    raise ValueError(("Method boundary", n))
                if n in result:
                    raise ValueError(("Ambiguous method", n))
                result[n] = [str(rel), m.start(), u.end()]
    return result
