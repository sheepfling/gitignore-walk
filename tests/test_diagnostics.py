"""Application-facing workspace discovery and policy checks."""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from ignore_walk import IgnoreWalker
from ignore_walk.diagnostics import check_policy, inspect_workspace
from ignore_walk.discovery import discover_workspaces
from ignore_walk.git import (
    GitNativePolicyConfig,
    GitPortablePolicyConfig,
    GitPreferNativePolicyConfig,
)
from ignore_walk.jujutsu import JujutsuPolicyConfig
from ignore_walk.mercurial import MercurialPolicyConfig
from ignore_walk.runtime import PolicyRuntime
from ignore_walk.subversion import SubversionPolicyConfig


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
        patch("ignore_walk.diagnostics.which", return_value=None),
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
    assert all(not mode.endswith("-prefer-native") for mode in backends)
    assert {mode for mode, b in backends.items() if b.available} == {
        *(mode for mode in backends if mode.endswith("-portable")),
        "mercurial",
        "perforce",
        "sapling",
        "jujutsu",
    }
    assert backends["git-native"].scheme == "git"
    assert backends["subversion"].diagnostics[0].source == "svn"
    for mode in (
        "git-native",
        "mercurial",
        "subversion",
        "fossil",
        "breezy",
        "perforce",
        "sapling",
        "jujutsu",
    ):
        assert backends[mode].membership == "optional"
    assert backends["darcs"].membership == "intrinsic"


def test_application_uses_one_selection_for_explanation_and_scan(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text("draft.md\n", encoding="utf-8")
    (tmp_path / ".hgignore").write_text("syntax: glob\npublic.md\n", encoding="utf-8")
    for name in ("draft.md", "public.md"):
        (tmp_path / name).touch()
    for config in (GitPortablePolicyConfig(), MercurialPolicyConfig()):
        result = check_policy(
            str(tmp_path), config, runtime=PolicyRuntime(environment={}), target=Path("draft.md")
        )
        assert result.available
        assert result.decision.ignored is isinstance(config, GitPortablePolicyConfig)
        assert result.diagnostics == result.decision.diagnostics
        files = IgnoreWalker(result.selection.policy).iter_files()
        expected = "public.md" if result.decision.ignored else "draft.md"
        assert [p.name for p in files if p.suffix == ".md"] == [expected]


def test_check_distinguishes_missing_client_fallback_and_invalid_root(tmp_path: Path) -> None:
    missing = tmp_path / "missing-git"
    result = check_policy(
        tmp_path, GitNativePolicyConfig(), runtime=PolicyRuntime(git_executable=missing)
    )
    assert not result.available
    assert result.operation == "rev-parse"
    assert result.diagnostics[0].code == "client-missing"
    fallback = check_policy(
        tmp_path, GitPreferNativePolicyConfig(), runtime=PolicyRuntime(git_executable=missing)
    )
    assert fallback.available
    assert fallback.selection.backend == "git-portable"
    assert fallback.selection.policy.capabilities is GitPortablePolicyConfig.capabilities
    assert fallback.selection.fallback_reason == "git-executable-missing"
    invalid = check_policy(missing, GitPortablePolicyConfig())
    assert not invalid.available
    assert invalid.diagnostics[0].code == "invalid-input"


def test_sqlite_free_python_can_inspect_other_schemes(tmp_path: Path) -> None:
    script = """
import sys
sys.modules['sqlite3'] = None
from ignore_walk.diagnostics import check_policy, inspect_workspace
from ignore_walk.fossil import FossilPolicyConfig
from ignore_walk.git import GitPortablePolicyConfig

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


def test_optional_git_is_independent_of_membership(tmp_path: Path) -> None:
    (tmp_path / ".jj").mkdir()
    with patch(
        "ignore_walk.diagnostics.which",
        side_effect=lambda name: "/bin/git" if name == "git" else None,
    ):
        report = inspect_workspace(tmp_path)
    jj = next(b for b in report.backends if b.scheme == "jujutsu")
    assert jj.available and not jj.client_required and jj.executable is None
    assert {c.requirement.command: c.executable for c in jj.clients} == {
        "jj": None,
        "git": Path("/bin/git"),
    }
    config = JujutsuPolicyConfig(read_git_config=True)
    failure = check_policy(
        tmp_path, config, runtime=PolicyRuntime(git_executable=tmp_path / "missing")
    )
    assert not failure.available
    assert failure.client is jj.capabilities.configuration_client
    assert failure.client.option == "git_executable"
    assert "git_executable" in failure.diagnostics[0].message
    assert "jujutsu_executable" not in failure.diagnostics[0].message


def test_subversion_setup_advice_is_available_offline_and_on_failure(tmp_path: Path) -> None:
    (tmp_path / ".svn").mkdir()
    with patch("ignore_walk.diagnostics.which", return_value=None):
        report = inspect_workspace(tmp_path)
    svn = next(b for b in report.backends if b.scheme == "subversion")
    assert svn.client == "svn" and svn.client_required and not svn.available
    config = SubversionPolicyConfig()
    failure = check_policy(
        tmp_path, config, runtime=PolicyRuntime(svn_executable=tmp_path / "missing")
    )
    assert not failure.available
    assert failure.client is svn.capabilities.client
    for diagnostic in (failure.diagnostics[0], svn.diagnostics[0]):
        assert diagnostic.code == "client-missing"
        assert "svn_executable" in diagnostic.message
    assert "svn_executable" in failure.client.remedy
    assert "Subversion" in failure.client.product
    assert "properties" in failure.client.purpose
    assert svn.capabilities.provenance == "property"


def test_client_features_distinguish_local_and_server_operations(tmp_path: Path) -> None:
    modes = {b.config.mode: b.capabilities for b in inspect_workspace(tmp_path).backends}
    assert {name for name, c in modes.items() if c.matching == "native"} == {
        "darcs",
        *(name for name in modes if name.endswith("-native")),
    }
    assert {name for name, c in modes.items() if not c.experimental} == {
        "git-native",
        "git-portable",
    }
    assert not modes["git-portable"].clients
    assert modes["git-native"].workspace_required
    assert modes["perforce"].case_matching == "workspace"
    p4 = modes["perforce"].client
    assert "read_client_config" in p4.features
    assert "read_client_config" not in p4.network_features
    assert "membership_aware" in p4.network_features
