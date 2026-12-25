"""Automatic selection keeps discovery, evaluation and scan scope separate."""

import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from ignore_walk import IgnoreWalker
from ignore_walk.diagnostics import check_policy
from ignore_walk.discovery import WorkspaceDiscoveryError, discover_workspace
from ignore_walk.runtime import PolicyRuntime
from ignore_walk.selection import (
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
        selection = discover_policy(membership="rules-only")
        assert selection.mode == scheme + "-portable"
        assert selection.policy.root == docs.resolve()
        run.assert_not_called()

    missing = tmp_path / "missing"
    runtime = PolicyRuntime(
        git_executable=missing,
        hg_executable=missing,
        jujutsu_executable=missing,
        sapling_executable=missing,
        svn_executable=missing,
        fossil_executable=missing,
        darcs_executable=missing,
        brz_executable=missing,
        p4_executable=missing,
    )
    reason = "network-disabled" if scheme == "perforce" else "client-missing"
    with patch("subprocess.run") as run:
        preferred = check_policy(docs, AutoPolicyConfig(), runtime=runtime)
        assert preferred.available and preferred.selection.fallback_reason == reason
        assert preferred.diagnostics[0].code == reason
        required = check_policy(
            docs, AutoPolicyConfig(membership="require-membership"), runtime=runtime
        )
        assert not required.available and required.operation == reason
        assert required.client is not None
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
    with pytest.raises(ValidationError):
        AutoPolicyConfig(execution="portable", membership="require-membership")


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


@pytest.mark.skipif(not shutil.which("git"), reason="Git unavailable")
def test_default_keeps_tracked_file_and_rules_only_skips_it(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-b", "master"], cwd=tmp_path, check=True)
    docs = tmp_path / "docs"
    docs.mkdir()
    tracked = docs / "tracked.md"
    tracked.touch()
    subprocess.run(["git", "add", "docs/tracked.md"], cwd=tmp_path, check=True)
    (docs / "scratch.md").touch()
    (tmp_path / ".gitignore").write_text("docs/\n", encoding="utf-8")
    assert list(IgnoreWalker(discover_policy(docs).policy).iter_files()) == [tracked]
    assert not list(
        IgnoreWalker(discover_policy(docs, membership="rules-only").policy).iter_files()
    )
    config = load_policy_config({"mode": "auto", "membership": "require-membership"})
    ready = check_policy(docs, config, target=tracked)
    assert ready.available and ready.decision.ignored and not ready.decision.ignored_for_walk


@pytest.mark.skipif(not shutil.which("git"), reason="Git unavailable")
def test_hybrid_uses_git_settings_and_one_fresh_index_per_operation(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True)

    git("init", "-b", "master")
    nested = tmp_path / "docs"
    cache = nested / "cache"
    cache.mkdir(parents=True)
    tracked = cache / "guide.md"
    tracked.touch()
    git("add", "docs/cache/guide.md")
    (cache / "draft.md").touch()
    (nested / "scratch.TMP").touch()
    (tmp_path / ".gitignore").write_text("cache/\n", encoding="utf-8")
    (tmp_path / "custom-ignore").write_text("*.tmp\n", encoding="utf-8")
    git("config", "core.excludesFile", "custom-ignore")
    git("config", "core.ignoreCase", "true")
    selected = discover_policy(nested)
    assert selected.backend == "git-hybrid"
    policy = selected.policy
    assert policy.capabilities.matching == "local"
    assert policy.capabilities.membership == "intrinsic"
    assert policy.explain("scratch.TMP").ignored
    assert policy.trace(tracked).decision == policy.explain(tracked)
    walker = IgnoreWalker(policy)
    with patch("subprocess.run", wraps=subprocess.run) as run:
        assert policy.explain_many([]) == []
        run.assert_not_called()
        assert list(walker.iter_files()) == [tracked]
        run.assert_called_once()
        assert "ls-files" in run.call_args.args[0]
    stream = policy.iter_explain([tracked, tracked], batch_size=1)
    assert next(stream).membership == "versioned"
    git("rm", "--cached", "docs/cache/guide.md")
    assert next(stream).membership == "versioned"
    assert policy.explain(tracked).membership == "unversioned"
    assert not list(walker.iter_files())
