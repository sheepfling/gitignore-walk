"""Run the local Windows interpreter test matrix."""

from __future__ import annotations

from sys import argv

from scripts.ci import main

if __name__ == "__main__":
    raise SystemExit(main(["local", "--skip-linux", *argv[1:]]))
