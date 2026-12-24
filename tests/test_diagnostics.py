"""Application-facing workspace discovery and policy checks."""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from gitignore_walk import IgnoreWalker
from gitignore_walk.diagnostics import check_policy, inspect_workspace
from gitignore_walk.discovery import discover_workspaces
from gitignore_walk.git import (
    GitNativePolicyConfig,
    GitPortablePolicyConfig,
    GitPreferNativePolicyConfig,
)
from gitignore_walk.mercurial import MercurialPolicyConfig


def test_colocated_and_enclosing_workspaces(tmp_path: Path) -> None:
    docs = tmp_path / "inner" / "docs"
    docs.mkdir(parents=True)
    (tmp_path / ".git").mkdir()
    (docs.parent / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    (docs.parent / ".jj").mkdir()
    for name in (".hgignore", ".p4ignore", ".gitignore", ".svn"):
        (docs / name).touch()
    workspaces = [w for w in discover_workspaces(str(docs)) if w.root.is_relative_to(tmp_path)]
    assert [w.scheme for w in workspaces] == ["git", "jujutsu", "git"]
    assert [w.root for w in workspaces] == [docs.parent, docs.parent, tmp_path]
    with pytest.raises(ValueError, match="directory"):
        discover_workspaces(docs / ".gitignore")


def test_inspection_is_offline_and_distinguishes_optional_clients(tmp_path: Path) -> None:
    for name in (".bzr", "_darcs", ".hg", ".sl", ".svn"):
        (tmp_path / name).mkdir()
    for name in (".fslckout", "_FOSSIL_"):
        (tmp_path / name).touch()
    with (
        patch("subprocess.run") as run,
        patch("gitignore_walk.diagnostics.which", return_value=None),
    ):
        report = inspect_workspace(tmp_path)
        run.assert_not_called()
    assert [w.scheme for w in report.workspaces if w.root == tmp_path] == [
        "breezy",
        "darcs",
        "fossil",
        "mercurial",
        "sapling",
        "subversion",
    ]
    backends = {b.config.mode: b for b in report.backends}
    assert len(backends) == 10
    assert {mode for mode, b in backends.items() if b.available} == {
        "git-portable",
        "mercurial",
        "perforce",
        "sapling",
        "jujutsu",
    }
    assert backends["git-native"].scheme == "git"
    assert backends["subversion"].diagnostics[0].source == "svn"
    assert backends["mercurial"].membership == "optional"
    assert backends["darcs"].membership == "intrinsic"


def test_application_uses_one_selection_for_explanation_and_scan(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text("draft.md\n", encoding="utf-8")
    (tmp_path / ".hgignore").write_text("syntax: glob\npublic.md\n", encoding="utf-8")
    for name in ("draft.md", "public.md"):
        (tmp_path / name).touch()
    for config in (GitPortablePolicyConfig(environment={}), MercurialPolicyConfig(environment={})):
        result = check_policy(str(tmp_path), config, target=Path("draft.md"))
        assert result.available
        assert result.decision.ignored is isinstance(config, GitPortablePolicyConfig)
        assert result.diagnostics == result.decision.diagnostics
        files = IgnoreWalker(result.selection.policy).iter_files()
        expected = "public.md" if result.decision.ignored else "draft.md"
        assert [p.name for p in files if p.suffix == ".md"] == [expected]


def test_check_distinguishes_missing_client_fallback_and_invalid_root(tmp_path: Path) -> None:
    missing = tmp_path / "missing-git"
    result = check_policy(tmp_path, GitNativePolicyConfig(git_executable=missing))
    assert not result.available
    assert result.operation == "rev-parse"
    assert result.diagnostics[0].code == "client-missing"
    fallback = check_policy(tmp_path, GitPreferNativePolicyConfig(git_executable=missing))
    assert fallback.available
    assert fallback.selection.backend == "git-portable"
    assert fallback.selection.fallback_reason == "git-executable-missing"
    invalid = check_policy(missing, GitPortablePolicyConfig())
    assert not invalid.available
    assert invalid.diagnostics[0].code == "invalid-input"


def test_sqlite_free_python_can_inspect_other_schemes(tmp_path: Path) -> None:
    script = """
import sys
sys.modules['sqlite3'] = None
from gitignore_walk.diagnostics import check_policy, inspect_workspace
from gitignore_walk.fossil import FossilPolicyConfig
from gitignore_walk.git import GitPortablePolicyConfig

report = inspect_workspace(".")
status = next(item for item in report.backends if item.scheme == "fossil")
assert any(d.code == "sqlite-unavailable" for d in status.diagnostics)
assert check_policy(".", FossilPolicyConfig()).diagnostics[0].code == "sqlite-unavailable"
assert check_policy(".", GitPortablePolicyConfig()).available
"""
    subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
        check=True,
    )
