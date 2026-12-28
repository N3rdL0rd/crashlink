"""Generate an isolated Haxe tree from a paired audit. Verify it separately."""

import argparse
import json
from pathlib import Path

from . import prepare


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in (
        "source",
        "destination",
        "targets",
        "reference",
        "rebuilt",
        "original_fields",
        "rebuilt_fields",
        "original_shapes",
        "rebuilt_shapes",
    ):
        p.add_argument(name, type=Path)
    p.add_argument("--include", type=Path)
    p.add_argument("--exclude", type=Path)
    p.add_argument(
        "--pseudo", type=Path, help="JSON mapping qualified method names to original pseudo source"
    )
    p.add_argument(
        "--primary",
        type=Path,
        help="Use only first-stage method rules for this subset of included names",
    )
    p.add_argument(
        "--tweens",
        type=Path,
        help="Try adjacent getter and setter fusion before other rules for these methods",
    )
    a = p.parse_args()

    def names(path):
        return set(path.read_text(encoding="utf-8").splitlines())

    def load(path):
        return json.loads(path.read_bytes())

    print(
        json.dumps(
            prepare(
                a.source,
                a.destination,
                load(a.targets),
                a.reference,
                a.rebuilt,
                load(a.original_fields),
                load(a.rebuilt_fields),
                load(a.original_shapes),
                load(a.rebuilt_shapes),
                names(a.include) if a.include else None,
                names(a.exclude) if a.exclude else set(),
                names(a.primary) if a.primary else set(),
                names(a.tweens) if a.tweens else set(),
                pseudo=load(a.pseudo) if a.pseudo else None,
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
