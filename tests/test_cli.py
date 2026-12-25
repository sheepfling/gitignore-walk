"""End-to-end checks of CLI selection, diagnostics and pipeline contracts."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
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


def test_quoted_home_prefix(tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tree))
    monkeypatch.setenv("USERPROFILE", str(tree))
    (path,) = json.loads(run(tree, "~/src", "--backend", "git", "--include", "*.py", "--json"))
    assert Path(path).is_absolute()
    assert Path(path).samefile(tree / "src" / "code.py")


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
    assert result["ignored"] and result["tracked_ignored"] and not result["ignored_for_walk"]
    assert run(tree, "--require-membership", "filter", data=b"src/debug.log\n").splitlines() == [
        b"src/debug.log"
    ]
    assert run(tree, "--native", "--dialect", "git", "filter", data=b"src/debug.log\n") == b""
    assert json.loads(run(tree, "--portable", "doctor", "--json"))[0]["backend"] == "git-portable"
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


def test_metadata_and_name_filters(tree: Path) -> None:
    (tree / ".git").mkdir()
    (tree / ".git" / "config").touch()
    names = json.loads(run(tree, "--dialect", "git", "--all", "--json"))
    assert str(Path(".git/config")) not in names
    assert ".gitignore" in names
    assert json.loads(
        run(
            tree,
            "--backend",
            "git",
            "walk",
            "--ignored",
            "--include-metadata",
            "--include",
            "config",
            "--json",
        )
    ) == [str(Path(".git/config"))]
    data = b".git/config\nsrc/code.py\nsrc/debug.log\nbuild/output.py\n"
    assert run(
        tree,
        "--backend",
        "git",
        "filter",
        "--all",
        "--exclude",
        "*.log",
        "--exclude",
        "output*",
        data=data,
    ).splitlines() == [b"src/code.py"]
    assert (
        run(
            tree, "filter", "--all", "--include-metadata", "--backend", "git", data=data
        ).splitlines()
        == data.splitlines()
    )


def test_mode_selection(tree: Path) -> None:
    (tree / ".hgignore").write_text("syntax: glob\n*.py\n")
    assert run(
        tree, "--portable", "--dialect", "mercurial", "filter", data=b"a.py\nb.log\n"
    ).splitlines() == [b"b.log"]
    assert run(tree, "--backend", "git-native", "--portable", status=2) == b""
    assert run(tree, "--native", "filter", "--require-membership", status=2) == b""
    assert json.loads(run(tree, "--json", "inspect")) == []
    assert run(tree, "--backend", "git", "--include", "*.py", "--exclude", "code.*") == b""


@pytest.mark.parametrize("delimiter", [b"\n", b"\0"])
def test_live_filter(tree: Path, delimiter: bytes) -> None:
    # Keep stdin open until we get a response, including when a record spans writes.
    args = ["--read0", "-0"] if delimiter == b"\0" else []
    with (
        subprocess.Popen(
            [sys.executable, "-m", "ignore_walk", "--backend", "git", "filter", *args],
            cwd=tree,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
        ) as process,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        assert process.stdin and process.stdout
        try:
            process.stdin.write(b"src/code.py" + delimiter + b"src/co")
            process.stdin.flush()
            assert pool.submit(process.stdout.read, 11).result(timeout=15) == b"src/code.py"
            process.stdin.write(b"de.py" + delimiter)
        finally:
            process.stdin.close()
        assert process.stdout.read().split(delimiter)[1].strip() == b"src/code.py"
        assert process.wait(timeout=15) == 0


@pytest.mark.skipif(which("git") is None, reason="requires Git")
def test_tracking_pipelines(tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    subprocess.run(["git", "init", "-b", "master"], cwd=tree, check=True)
    target = "build/with spaces.log"
    (tree / target).touch()
    subprocess.run(["git", "add", "-f", target, "src/code.py"], cwd=tree, check=True)
    names = [target, "build/output.py", "src/code.py", "src/debug.log"]
    data = b"".join(os.fsencode(name) + b"\0" for name in names)
    assert (
        run(tree, "--tracked-ignored", "filter", "--read0", "-0", data=data)
        == os.fsencode(target) + b"\0"
    )
    assert json.loads(run(tree, "--tracked-ignored", "--json")) == [str(Path(target))]
    assert json.loads(run(tree, "check", "--tracked-ignored", "--json", *names)) == [target]
    assert run(tree, "check", "--tracked-ignored", "src/code.py", status=1) == b""
    assert run(tree, "--tracked", "check", *names).splitlines() == [
        os.fsencode(target),
        b"src/code.py",
    ]
    assert run(tree, "filter", "--untracked", "--read0", data=data).splitlines() == [
        b"build/output.py",
        b"src/debug.log",
    ]
    assert run(tree, "--tracked", "--portable", status=2) == b""
    assert run(tree, "--tracked", "--directories", status=2) == b""
    monkeypatch.setenv("PATH", str(tree))
    assert run(tree, "filter", "--tracked-ignored", data=b"src/code.py\n", status=2) == b""
