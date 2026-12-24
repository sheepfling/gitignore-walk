"""Automatic selection keeps discovery, evaluation and scan scope separate."""

import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from gitignore_walk import IgnoreWalker
from gitignore_walk.diagnostics import check_policy
from gitignore_walk.discovery import WorkspaceDiscoveryError, discover_workspace
from gitignore_walk.runtime import PolicyRuntime
from gitignore_walk.selection import (
    AutoPolicyConfig,
    discover_policy,
    dump_policy_config,
    load_policy_config,
)


@pytest.mark.parametrize(
    "scheme,marker",
    [
        ("git", ".git"),
        ("jujutsu", ".jj"),
        ("sapling", ".sl"),
        ("mercurial", ".hg"),
        ("breezy", ".bzr"),
        ("subversion", ".svn"),
        ("fossil", ".fslckout"),
        ("darcs", "_darcs"),
        ("perforce", ".p4ignore"),
    ],
)
def test_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scheme: str, marker: str
) -> None:
    if scheme in {"jujutsu", "sapling"}:
        (tmp_path / ".git").mkdir()
    if scheme in {"perforce", "fossil"}:
        (tmp_path / marker).touch()
    else:
        (tmp_path / marker).mkdir()
    docs = tmp_path / "docs"
    docs.mkdir()
    monkeypatch.chdir(docs)
    with patch("subprocess.run") as run:
        selection = discover_policy()
        assert selection.mode == scheme + "-portable"
        assert selection.policy.root == docs.resolve()
        run.assert_not_called()


def test_nearest_and_conflicts(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceDiscoveryError) as failure:
        discover_policy(tmp_path)
    assert not failure.value.candidates
    assert check_policy(tmp_path, AutoPolicyConfig()).diagnostics[0].code == "workspace-not-found"
    (tmp_path / ".git").mkdir()
    docs = tmp_path / "docs"
    (docs / ".hg").mkdir(parents=True)
    assert discover_workspace(docs).scheme == "mercurial"
    (docs / ".svn").mkdir()
    with pytest.raises(WorkspaceDiscoveryError) as conflict:
        discover_policy(docs)
    assert {w.scheme for w in conflict.value.candidates} == {"mercurial", "subversion"}
    assert check_policy(docs, AutoPolicyConfig()).diagnostics[0].code == "ambiguous-workspace"


def test_config_and_missing_client(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    runtime = PolicyRuntime(git_executable=tmp_path / "missing", environment={})
    data = {"mode": "auto", "execution": "prefer-native"}
    config = load_policy_config(data)
    assert dump_policy_config(config) == data
    assert config.select(tmp_path, runtime=runtime).fallback_reason == "git-executable-missing"
    failure = check_policy(tmp_path, AutoPolicyConfig(execution="native"), runtime=runtime)
    assert not failure.available and failure.diagnostics[0].code == "client-missing"
    with pytest.raises(ValidationError):
        load_policy_config({"mode": "auto", "execution": "unknown"})


@pytest.mark.skipif(not shutil.which("git"), reason="Git unavailable")
def test_nested_git(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-b", "master"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("/docs/*.tmp\n", encoding="utf-8")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "hide.tmp").touch()
    (docs / "keep").touch()
    for execution in ("portable", "native", "prefer-native"):
        selected = discover_policy(docs, execution=execution)
        assert list(IgnoreWalker(selected.policy).iter_files()) == [docs / "keep"]
