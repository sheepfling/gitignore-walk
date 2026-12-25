"""Live Perforce membership checks against an isolated disposable server."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import pytest

from ignore_walk import IgnoreWalker
from ignore_walk.runtime import PolicyRuntime
from ignore_walk.selection import discover_policy
from tests.oracles.perforce.workspace import perforce_workspace


def _native_path_matches(output: str, expected: Path) -> bool:
    """Compare tagged native local paths with the host filesystem's path conventions."""
    expected_key = os.path.normcase(os.path.abspath(expected))
    for line in output.splitlines():
        if line.startswith("... path "):
            observed = line[9:]
            if os.path.normcase(os.path.abspath(observed)) == expected_key:
                return True
    return False


def test_perforce_membership_matches_native_have_and_opened(
    tmp_path: Path,
) -> None:
    p4 = shutil.which("p4")
    p4d = shutil.which("p4d")
    if p4 is None or p4d is None:
        pytest.skip("Perforce p4 and p4d are required for native membership checks")

    with perforce_workspace(tmp_path) as client:
        workspace = client.root
        environment = client.environment
        run = client.run
        (workspace / "cache").mkdir()
        submitted = (
            "tracked.tmp",
            "CaseProbe.tmp",
            "modified.txt",
            "missing.txt",
            "deleted.txt",
            "cache/tracked.tmp",
        )
        for name in submitted:
            (workspace / name).write_text(f"initial {name}\n", encoding="utf-8")
        run("add", *submitted)
        run("submit", "-d", "initial membership fixture")

        run("edit", "modified.txt")
        (workspace / "modified.txt").write_text("modified\n", encoding="utf-8")
        missing = workspace / "missing.txt"
        missing.chmod(missing.stat().st_mode | stat.S_IWRITE)
        missing.unlink()
        run("delete", "-k", "deleted.txt")
        (workspace / "pending-add.tmp").write_text("pending add\n", encoding="utf-8")
        run("add", "pending-add.tmp")
        (workspace / "untracked.tmp").write_text("untracked\n", encoding="utf-8")
        (workspace / "cache" / "untracked.tmp").write_text("untracked\n", encoding="utf-8")
        (workspace / ".p4ignore").write_text("cache/\n*.tmp\n", encoding="utf-8")

        have = run("-ztag", "have").stdout
        opened = run("-ztag", "opened").stdout
        where = run("-ztag", "where", "//membership-test/pending-add.tmp").stdout
        assert _native_path_matches(have, workspace / "tracked.tmp")
        assert _native_path_matches(have, workspace / "CaseProbe.tmp")
        assert _native_path_matches(have, workspace / "missing.txt")
        assert _native_path_matches(have, workspace / "cache" / "tracked.tmp")
        assert "... action delete" in opened
        assert "... action edit" in opened
        assert "... action add" in opened
        assert _native_path_matches(where, workspace / "pending-add.tmp")

        runtime = PolicyRuntime(environment=environment, allow_network=True)
        policy = discover_policy(workspace, membership="require-membership", runtime=runtime).policy
        nested = discover_policy(workspace / "cache", runtime=runtime)
        assert list(IgnoreWalker(nested.policy).iter_files()) == [workspace / "cache/tracked.tmp"]
        names = (
            "tracked.tmp",
            "modified.txt",
            "missing.txt",
            "deleted.txt",
            "pending-add.tmp",
            "untracked.tmp",
            "directory",
            "missing-unlisted.txt",
            "caseprobe.tmp",
            "cache",
            "cache/tracked.tmp",
            "cache/untracked.tmp",
        )
        (workspace / "directory").mkdir()
        decisions = policy.explain_many(names)
        try:
            case_alias_exists = os.path.samefile(
                workspace / "CaseProbe.tmp", workspace / "caseprobe.tmp"
            )
        except OSError:
            case_alias_exists = False

        assert {
            name: decision.membership for name, decision in zip(names, decisions, strict=True)
        } == {
            "tracked.tmp": "versioned",
            "modified.txt": "versioned",
            "missing.txt": "versioned",
            "deleted.txt": "versioned",
            "pending-add.tmp": "versioned",
            "untracked.tmp": "unversioned",
            "directory": None,
            "missing-unlisted.txt": None,
            "caseprobe.tmp": "versioned" if case_alias_exists else None,
            "cache": None,
            "cache/tracked.tmp": "versioned",
            "cache/untracked.tmp": "unversioned",
        }
        assert decisions[0].ignored is True
        assert decisions[4].ignored is True
        assert decisions[5].ignored is True
        assert decisions[-3].ignored is True
        assert decisions[-2].ignored is True
        assert decisions[-1].ignored is True

        for topdown in (True, False):
            walker = IgnoreWalker(policy)
            overlap = set(walker.iter_files(selection="tracked-ignored", topdown=topdown))
            assert workspace / "cache" / "tracked.tmp" in overlap
            assert workspace / "cache" / "untracked.tmp" not in overlap
            included = set(walker.iter_files(selection="included", topdown=topdown))
            ignored = set(walker.iter_files(selection="ignored", topdown=topdown))
            assert workspace / "cache" / "tracked.tmp" in included
            assert workspace / "cache" / "tracked.tmp" not in ignored
            assert workspace / "cache" / "untracked.tmp" not in included
            assert workspace / "cache" / "untracked.tmp" in ignored
