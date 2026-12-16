"""Traceon command-line startup and legacy module entry point."""

from __future__ import annotations

import argparse
import os
import sys
from multiprocessing import freeze_support

from bpic17_app import APP_TITLE


def main() -> int:
    parser = argparse.ArgumentParser(prog="traceon", description=APP_TITLE)
    parser.add_argument(
        "--xes",
        type=str,
        default=None,
        help="Optional path to an .xes or .xes.gz file to load on startup.",
    )
    args = parser.parse_args()

    xes_path = args.xes
    if xes_path is not None and not os.path.isfile(xes_path):
        parser.error(f"--xes must point to an existing file: {xes_path!r}")

    from bpic17_app.gui import launch_app

    return launch_app(initial_xes=xes_path)


if __name__ == "__main__":
    freeze_support()
    sys.exit(main())
