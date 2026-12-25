"""End-to-end checks of CLI selection, diagnostics and pipeline contracts."""

import json
import os
import subprocess
import sys
from pathlib import Path
from shutil import which
from typing import get_args

import pytest

from ignore_walk.discovery import WorkspaceScheme


def run(root: Path, *args: str, data: bytes = b"", status: int = 0) -> bytes:
    result = subprocess.run(
        [sys.executable, "-m", "ignore_walk", *args],
        input=data,
        capture_output=True,
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
    )
    assert result.returncode == status, result.stderr
    return result.stdout


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    (tmp_path / ".gitignore").write_text("*.log\nbuild/\n")
    for path in ["build/output.py", "src/code.py", "src/debug.log"]:
        target = tmp_path / path
        target.parent.mkdir(exist_ok=True)
        target.touch()
    return tmp_path


def test_walk(tree: Path) -> None:
    assert json.loads(run(tree, "src", "--backend", "git", "--include", "*.py", "--json")) == [
        str(Path("src/code.py"))
    ]
    assert set(run(tree, "--dialect", "git-portable", "--ignored", "-0").split(b"\0")) == {
        os.fsencode(Path("build/output.py")),
        os.fsencode(Path("src/debug.log")),
        b"",
    }
    assert {
        json.loads(line)
        for line in run(
            tree, "walk", "--backend", "git", "--all", "--directories", "--jsonl"
        ).splitlines()
    } == {"build", "src"}


def test_filter_preserves_input(tree: Path) -> None:
    data = b"./src/code.py\nsrc/debug.log\n./src/code.py\n"
    assert run(tree, "filter", "--backend", "git", data=data).splitlines() == [b"./src/code.py"] * 2
    assert run(tree, "filter", "--backend", "git", "--ignored", data=data).splitlines() == [
        b"src/debug.log"
    ]
    special = b"two words.py\0a\nb.py\0"
    assert (
        run(tree, "filter", "--backend", "git", "--read0", "-0", data=special + b"x.log\0")
        == special
    )


def test_queries(tree: Path) -> None:
    args = ["--backend", "git"]
    assert run(tree, "check", *args, "src/code.py", status=1) == b""
    assert run(tree, "check", *args, "src/debug.log").splitlines() == [b"src/debug.log"]
    (trace,) = json.loads(run(tree, "trace", *args, "src/debug.log", "--json"))
    assert trace["backend"] == "git-portable" and trace["ignored_for_walk"]
    assert trace["matches"][-1]["pattern"] == "*.log"


@pytest.mark.skipif(which("git") is None, reason="requires Git")
def test_automatic_tracking(tree: Path) -> None:
    subprocess.run(["git", "init", "-b", "master"], cwd=tree, check=True)
    subprocess.run(["git", "add", "-f", "src/debug.log"], cwd=tree, check=True)
    assert json.loads(run(tree, "inspect", "--json"))[0]["scheme"] == "git"
    assert json.loads(run(tree, "doctor", "--json"))[0]["available"]
    result = json.loads(run(tree, "explain", "src/debug.log", "--jsonl"))
    assert result["ignored"] and not result["ignored_for_walk"]
    assert run(tree, "filter", data=b"src/debug.log\n").splitlines() == [b"src/debug.log"]
    assert json.loads(run(tree, "--include", "*.log", "--json")) == [str(Path("src/debug.log"))]


def test_inventory_and_errors(tree: Path) -> None:
    records = json.loads(run(tree, "backends", "--json"))
    assert {row["mode"] for row in records} == {
        f"{s}-{mode}" for s in get_args(WorkspaceScheme) for mode in ("portable", "native")
    }
    assert not json.loads(run(tree, "doctor", "--json", status=1))[0]["available"]
    assert run(tree, "--backend", "unknown", status=2) == b""
    assert run(tree, "--ignored", "--all", status=2) == b""
