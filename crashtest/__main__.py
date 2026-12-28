"""
Main entry point.
"""

import argparse

from crashlink.globals import VERSION

from .build import build
from .run import run, run_single_case, sweep


def main() -> None:
    parser = argparse.ArgumentParser(description="crashtest - crashlink's decompiler test runner")
    parser.add_argument("--version", action="version", version=VERSION)
    subparsers = parser.add_subparsers(dest="command", required=True, help="Command to run")

    run_parser = subparsers.add_parser("run", help="Run one or all test cases")
    run_parser.add_argument(
        "name",
        nargs="?",
        help="Test case name (file name or display name); omit to run all",
    )
    run_parser.add_argument("--show-orig", "-o", action="store_true", help="Print the original Haxe source")
    run_parser.add_argument(
        "--show-decompiled",
        "-d",
        action="store_true",
        default=True,
        help="Print decompiled output",
    )
    run_parser.add_argument(
        "--no-decompiled",
        action="store_false",
        dest="show_decompiled",
        help="Hide decompiled output",
    )
    run_parser.add_argument("--show-ir", "-i", action="store_true", help="Print the lifted IR")
    run_parser.add_argument(
        "--no-recompile",
        "-n",
        action="store_true",
        help="Hide opcode diagnostics (behavioral execution is always required)",
    )
    run_parser.add_argument("--no-diff", action="store_true", help="Skip opcode diff output")
    run_parser.add_argument("--verbose", "-v", action="store_true", help="Show all available details")

    sweep_parser = subparsers.add_parser(
        "sweep", help="Decompile the first N functions of a bytecode image to a file"
    )
    sweep_parser.add_argument("bytecode", help="Path to the .hl/.dat bytecode image")
    sweep_parser.add_argument("count", type=int, help="Number of functions to decompile")
    sweep_parser.add_argument("--out", "-o", default="sweep.hx", help="Output file (default: sweep.hx)")

    subparsers.add_parser("build", help="Build the result site")
    _auto_parser = subparsers.add_parser("auto", help="Run all tests and build the site")
    from .hxsmith import cli as hxsmith_cli

    hxsmith_cli.add_parser(subparsers)
    from .hxcorpus import cli as hxcorpus_cli

    hxcorpus_cli.add_parser(subparsers)
    from . import splice as splice_mod

    splice_mod.add_parser(subparsers)
    from . import idioms as idioms_cli

    idioms_cli.add_parser(subparsers)

    args = parser.parse_args()
    if args.command == "run":
        if args.name:
            success = run_single_case(args)
        else:
            success = run()
        raise SystemExit(0 if success else 1)
    elif args.command == "hxsmith":
        from .hxsmith import cli

        raise SystemExit(cli.main(args))
    elif args.command == "hxcorpus":
        from .hxcorpus import cli as corpus_cli

        raise SystemExit(corpus_cli.main(args))
    elif args.command == "splice":
        raise SystemExit(splice_mod.main_args(args))
    elif args.command == "idioms":
        from . import idioms as idioms_cli

        raise SystemExit(idioms_cli.main(args))
    elif args.command == "sweep":
        sweep(args.bytecode, args.count, args.out)
    elif args.command == "build":
        build()
    elif args.command == "auto":
        print("Running tests...")
        success = run()
        print("Building site...")
        build()
        raise SystemExit(0 if success else 1)


if __name__ == "__main__":
    main()
