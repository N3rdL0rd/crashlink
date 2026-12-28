"""Inspect and repair anonymous callbacks in a separately compiled Haxe trial."""

import argparse
import json
from pathlib import Path

from . import anonymous


def names(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or len(set(lines)) != len(lines) or not all(lines):
        raise ValueError("Expected one unique function name per line")
    return lines


def snapshot(path, targets):
    from ... import Bytecode

    try:
        from crashtest.run import to_asm_resolved
    except ImportError as exc:
        raise SystemExit(
            "The snapshot command needs the crashtest dependencies. Install crashlink[ci]."
        ) from exc
    image = Bytecode.from_path(str(path))

    def lines(code, fn):
        # A lifted helper's generated name contains an image-local function ID.
        # Compare its body at this site, not the spelling of the helper.
        ops = to_asm_resolved(fn, code).splitlines()
        for i, line in enumerate(ops):
            if line.startswith(("StaticClosure. ", "InstanceClosure. ")):
                parts = line.split(". ")
                if parts[2].rsplit(".", 1)[-1].startswith("__anon_"):
                    parts[2] = "<none>"
                    ops[i] = ". ".join(parts)
        return ops

    return dict(functions=anonymous.capture(image, targets, lines), types=anonymous.array_metadata(image))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    capture = sub.add_parser("snapshot", help="Read a HashLink image and save a private comparison file")
    for arg in ("image", "manifest", "output"):
        capture.add_argument(arg, type=Path)
    propose = sub.add_parser("prepare", help="Write proposals into a fresh project directory")
    check = sub.add_parser("compare", help="Print confirmed names, failing if a selected parent differs")
    for command in (propose, check):
        command.add_argument("reference", type=Path)
        command.add_argument("trial", type=Path)
        command.add_argument("--select", type=Path, help="Subset of the manifest to test")
    for arg in ("base", "source", "destination"):
        propose.add_argument(arg, type=Path)
    propose.add_argument(
        "--dynamic", action="store_true", help="Also try project-wide dynamic method return types"
    )
    args = parser.parse_args()
    if args.action == "snapshot":
        data = snapshot(args.image, names(args.manifest))
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(data, stream)
        return
    left, right = (json.loads(path.read_bytes()) for path in (args.reference, args.trial))
    ref, other = left["functions"], right["functions"]
    if not args.select and ref.keys() != other.keys():
        parser.error("Reference and trial manifests differ")
    targets = set(names(args.select)) if args.select else set(ref)
    if not targets or not targets <= ref.keys() or not targets <= other.keys():
        parser.error("Missing or empty selection")
    if args.action == "compare":
        matches = anonymous.accepted({k: ref[k] for k in targets}, {k: other[k] for k in targets})
        for key in sorted(matches):
            print(key)
        if matches != targets:
            raise SystemExit(1)
        return
    report = anonymous.prepare(
        args.base,
        args.source,
        args.destination,
        ref,
        other,
        left["types"],
        right["types"],
        selected=targets,
        dynamic=args.dynamic,
    )
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
