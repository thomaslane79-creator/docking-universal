#!/usr/bin/env python3
"""Generate a local, display-only receptor surface map."""

from argparse import ArgumentParser
from pathlib import Path
import signal

from docking_universal.receptor_surfaces import build_receptor_map


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("receptor", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("cache", type=Path)
    args = parser.parse_args()

    def stop(_signum, _frame):
        # Unwind subprocess.run so its active solver is killed and collected.
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, stop)
    try:
        build_receptor_map(args.receptor, args.sha256, args.cache)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
