"""Capture Darcs walking behavior around a nested repository."""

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
from gitignore_walk.darcs import DarcsBoringPolicy


def _run(
    darcs: str,
    arguments: Sequence[str],
    *,
    cwd: Path,
    environment: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [darcs, *arguments],
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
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


def _candidate_paths(output: str) -> list[str]:
    paths: set[str] = set()
    for line in output.splitlines():
        if line.startswith("a "):
            path = line[2:].removeprefix("./").replace("\\", "/")
            paths.add(path)
    return sorted(paths)


def _capture(darcs: str, container_image: str | None) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="gitignore-walk-darcs-nested-") as temporary:
        root = Path(temporary).resolve()
        home = root / "home"
        home.mkdir()
        parent = root / "parent"
        nested = parent / "nested"
        parent.mkdir()
        environment = {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "APPDATA": str(home),
            "DARCS_PAGER": "cat",
            "PAGER": "cat",
            "DARCS_EMAIL": "Oracle <oracle@example.invalid>",
            "LC_ALL": "C",
            "LANG": "C",
            "TZ": "UTC",
            "PATH": os.pathsep.join(
                (str(Path(darcs).resolve().parent), os.environ.get("PATH", os.defpath))
            ),
        }

        for label, repository in (("parent", parent), ("nested", nested)):
            repository.mkdir(parents=True, exist_ok=True)
            initialized = _run(
                darcs,
                ("init", "--repodir", str(repository)),
                cwd=repository,
                environment=environment,
            )
            if initialized.returncode != 0:
                detail = initialized.stderr or initialized.stdout
                raise RuntimeError(f"Darcs {label} init failed: {detail}")

        (parent / "outer.txt").write_text("outer candidate\n", encoding="utf-8")
        (nested / "inner.txt").write_text("nested candidate\n", encoding="utf-8")
        native = _run(
            darcs,
            ("whatsnew", "--look-for-adds", "--summary"),
            cwd=parent,
            environment=environment,
        )
        if native.returncode != 0:
            detail = native.stderr or native.stdout
            raise RuntimeError(f"Darcs whatsnew failed: {detail}")
        native_paths = _candidate_paths(native.stdout)
        native_file_paths = sorted(path for path in native_paths if (parent / Path(path)).is_file())

        policy = DarcsBoringPolicy(
            parent,
            darcs_executable=darcs,
            environment=environment,
        )
        policy_paths = {
            direction: sorted(
                path.relative_to(parent).as_posix()
                for path in IgnoreWalker(policy).iter_files(topdown=topdown)
            )
            for direction, topdown in (("topdown", True), ("bottomup", False))
        }

        version = _run(darcs, ("--version",), cwd=root, environment=environment)
        if version.returncode != 0 or not version.stdout:
            raise RuntimeError("Darcs version query failed")
        expected_native_paths = ["nested/", "nested/inner.txt", "outer.txt"]
        expected_file_paths = ["nested/inner.txt", "outer.txt"]
        policy_matches_native = all(paths == native_file_paths for paths in policy_paths.values())
        native_matches_expected = native_paths == expected_native_paths

        capture: dict[str, Any] = {
            "schema_version": 1,
            "status": "captured" if policy_matches_native and native_matches_expected else "failed",
            "case": {
                "id": "darcs.walk-follows-nested-repository-candidates",
                "native_command": ["darcs", "whatsnew", "--look-for-adds", "--summary"],
                "expected_native_paths": expected_native_paths,
                "observed_native_paths": native_paths,
                "expected_file_paths": expected_file_paths,
                "observed_native_file_paths": native_file_paths,
                "observed_policy_paths": policy_paths,
                "candidate_matches_native": policy_matches_native,
                "native_matches_expected": native_matches_expected,
                "nested_metadata_excluded": all(
                    "_darcs" not in path.split("/")
                    for paths in policy_paths.values()
                    for path in paths
                ),
                "exit_code": native.returncode,
                "stdout": native.stdout,
                "stderr": native.stderr,
            },
            "client": {
                "darcs": version.stdout.strip(),
                "executable": darcs,
                "distribution": _distribution(),
                "platform": platform.platform(),
                "runner_python": sys.version.split()[0],
            },
        }
        if container_image is not None:
            capture["capture_environment"] = {
                "container_image": container_image,
                "note": (
                    "Container userspace on the recorded host kernel; not a native host profile."
                ),
            }
        return capture


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--darcs", default="darcs", help="Darcs executable")
    parser.add_argument("--output", type=Path, required=True, help="capture destination")
    parser.add_argument(
        "--container-image",
        help="pinned container image used for this supplemental capture",
    )
    args = parser.parse_args(argv)
    executable = shutil.which(args.darcs)
    if executable is None:
        parser.error(f"Darcs executable not found: {args.darcs}")
    result = _capture(executable, args.container_image)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Darcs nested-repository walk: {result['status']}")
    print(f"Client: {result['client']['darcs']}")
    print(f"Native candidates: {result['case']['observed_native_paths']}")
    print(f"Policy paths: {result['case']['observed_policy_paths']}")
    print(f"Capture: {args.output}")
    return 0 if result["status"] == "captured" else 1


if __name__ == "__main__":
    raise SystemExit(main())
