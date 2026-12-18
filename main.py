"""Run one or more command files, in order, against a single in-memory state.

  python main.py vehicles.txt guests.txt bookings.txt trips.txt
  python main.py data/sample_commands.txt --quiet      # only quotes, bills, ledgers, statements
  python main.py data/sample_commands.txt --out out.txt
"""
from __future__ import annotations

import argparse
import sys

from engine.commands import CommandRunner


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="P2P vehicle sharing pricing and settlement engine")
    ap.add_argument("files", nargs="+", help="command files, processed in the order given")
    ap.add_argument("--quiet", action="store_true",
                    help="print only quotes, bills, ledgers and statements (no event lines)")
    ap.add_argument("--out", help="write the output to this file instead of stdout")
    args = ap.parse_args(argv)

    runner = CommandRunner(emit_events=not args.quiet)
    output: list[str] = []
    for path in args.files:
        with open(path, encoding="utf-8") as fh:
            output.extend(runner.run(fh))

    text = "\n".join(output).rstrip("\n") + "\n"
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())