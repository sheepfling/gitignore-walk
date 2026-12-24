"""Capture Breezy nested-working-tree traversal boundaries."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from gitignore_walk import IgnoreWalker
from gitignore_walk.breezy import BreezyIgnorePolicy


def _run(
    brz: str,
    arguments: Sequence[str],
    *,
    cwd: Path,
    environment: dict[str, str],
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [brz, *arguments],
        cwd=cwd,
        env=environment,
        capture_output=True,
        timeout=60,
        check=False,
    )


def _distribution() -> str:
    """Return the operating-system distribution name for this capture host."""
    release_file = Path("/etc/os-release")
    if release_file.is_file():
        for line in release_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.partition("=")[2].strip().strip('"')
    if platform.system() == "Darwin":
        version = platform.mac_ver()[0]
        return f"macOS {version}" if version else "macOS"
    return platform.platform()


def _capture(brz: str) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="gitignore-walk-brz-nested-") as temporary:
        root = Path(temporary).resolve()
        home = root / "home"
        home.mkdir()
        parent = root / "parent"
        nested = parent / "nested"
        parent.mkdir()
        environment = {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "BRZ_HOME": str(home / "brz-home"),
            "BRZ_PLUGIN_PATH": "",
            "BRZ_LOG": os.devnull,
            "PATH": str(Path(brz).resolve().parent),
            "LC_ALL": "C",
            "LANG": "C",
            "TZ": "UTC",
        }

        for label, target in (("parent", parent), ("nested", nested)):
            result = _run(
                brz,
                ("init", "--no-plugins", str(target)),
                cwd=root,
                environment=environment,
            )
            if result.returncode != 0:
                detail = result.stderr.decode("utf-8", errors="replace")
                raise RuntimeError(f"Breezy {label} init failed ({result.returncode}): {detail}")

        (parent / "outer.txt").write_text("outer\n", encoding="utf-8")
        (nested / "inner.txt").write_text("inner\n", encoding="utf-8")
        native = _run(
            brz,
            ("status", "--no-plugins", "--short"),
            cwd=parent,
            environment=environment,
        )
        if native.returncode != 0:
            detail = native.stderr.decode("utf-8", errors="replace")
            raise RuntimeError(f"Breezy status failed ({native.returncode}): {detail}")
        native_output = native.stdout.decode("utf-8", errors="replace")
        native_nested_marker = "nested+" in native_output
        native_outer_visible = "outer.txt" in native_output
        native_inner_visible = "inner.txt" in native_output

        policy = BreezyIgnorePolicy(
            parent,
            brz_executable=brz,
            environment=environment,
            global_ignore_file=home / "none",
        )
        walked_paths = {
            direction: sorted(
                path.relative_to(parent).as_posix()
                for path in IgnoreWalker(policy).iter_files(
                    topdown=topdown,
                )
            )
            for direction, topdown in (("topdown", True), ("bottomup", False))
        }

        version = _run(brz, ("--version",), cwd=root, environment=environment)
        if version.returncode != 0 or not version.stdout:
            raise RuntimeError("Breezy version query failed")
        expected_paths = ["outer.txt"]
        native_matches_expected = (
            native_nested_marker and native_outer_visible and not native_inner_visible
        )
        policy_matches_expected = all(paths == expected_paths for paths in walked_paths.values())
        candidate_matches_native_boundary = native_matches_expected and policy_matches_expected

        return {
            "schema_version": 1,
            "status": "captured" if candidate_matches_native_boundary else "failed",
            "case": {
                "id": "brz.walk-stops-at-nested-tree",
                "native_command": ["brz", "status", "--no-plugins", "--short"],
                "expected_policy_paths": expected_paths,
                "observed_native_status": native_output,
                "native_nested_marker_visible": native_nested_marker,
                "native_outer_file_visible": native_outer_visible,
                "native_inner_file_visible": native_inner_visible,
                "observed_policy_paths": walked_paths,
                "candidate_matches_native_boundary": candidate_matches_native_boundary,
                "exit_code": native.returncode,
                "stderr": native.stderr.decode("utf-8", errors="replace"),
            },
            "client": {
                "brz": version.stdout.decode("utf-8", errors="replace").splitlines()[0],
                "executable": brz,
                "distribution": _distribution(),
                "platform": platform.platform(),
                "runner_python": sys.version.split()[0],
            },
        }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--brz", default="brz", help="Breezy executable")
    parser.add_argument("--output", type=Path, required=True, help="capture destination")
    args = parser.parse_args(argv)
    executable = shutil.which(args.brz)
    if executable is None:
        parser.error(f"Breezy executable not found: {args.brz}")
    result = _capture(executable)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Breezy nested-tree capture: {result['status']}")
    print(f"Client: {result['client']['brz']}")
    print(f"Native status: {result['case']['observed_native_status'].splitlines()}")
    print(f"Policy paths: {result['case']['observed_policy_paths']}")
    print(f"Capture: {args.output}")
    return 0 if result["status"] == "captured" else 1


if __name__ == "__main__":
    raise SystemExit(main())
