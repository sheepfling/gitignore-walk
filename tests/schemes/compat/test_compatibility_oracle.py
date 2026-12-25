"""Regression tests for native client output handling."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.oracles.compat.run import _sapling_status_paths
from tests.oracles.compat.sapling_pattern_profile import _capture_probe


def test_legacy_sapling_pattern_client_errors_are_not_candidate_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = subprocess.CompletedProcess(
        args=["sl", "status"],
        returncode=101,
        stdout="",
        stderr="thread panicked: StripPrefixError",
    )
    monkeypatch.setattr(
        "tests.oracles.compat.sapling_pattern_profile._run", lambda *args, **kwargs: result
    )

    observation = _capture_probe(
        "sl",
        root=tmp_path,
        environment={},
        probe_id="sapling.sl-mode.pattern_discovery",
        query_files=["nested/file.txt"],
        expected_ignored=["nested/file.txt"],
    )

    assert observation["native_status"] == "client-error"
    assert observation["status_exit_code"] == 101
    assert observation["candidate_matches"] is None


def test_sapling_status_paths_normalize_windows_separators_without_rewriting_posix_names() -> None:
    """Interpret native Windows separators while preserving literal POSIX backslashes."""
    output = "? root.txt\0I nested\\probe.txt\0I literal\\name.txt\0"

    assert _sapling_status_paths(output, windows_paths=True) == (
        {"root.txt"},
        {"nested/probe.txt", "literal/name.txt"},
    )
    assert _sapling_status_paths(output, windows_paths=False) == (
        {"root.txt"},
        {"nested\\probe.txt", "literal\\name.txt"},
    )
