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
        "passed",
    ):
        p.add_argument(name, type=Path)
    p.add_argument("--include", type=Path)
    p.add_argument("--exclude", type=Path)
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
                names(a.passed),
                names(a.include) if a.include else None,
                names(a.exclude) if a.exclude else set(),
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
