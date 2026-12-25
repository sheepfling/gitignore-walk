"""Integrity checks for captured Breezy native observations."""

from __future__ import annotations

from pathlib import Path

import pytest

from gitignore_walk import IgnoreWalker
from gitignore_walk.breezy import BreezyPortablePolicy
from tests.oracles.breezy.run import (
    _capture_profile_name,
    _client_python_version,
    _select_cases_for_profile,
)
from tests.oracles.breezy.source_precedence import (
    SOURCE_PRECEDENCE_CASES,
    _cases_for_profile,
)
from tests.oracles.cases import ORACLES, load_inventory

ORACLE_ROOT = ORACLES / "breezy"

CASES = load_inventory(ORACLE_ROOT / "cases.json")["cases"]


@pytest.mark.parametrize(
    ("system", "machine", "python_version", "version_output", "expected"),
    [
        (
            "Darwin",
            "arm64",
            (3, 12),
            "Breezy (brz) 3.3.24",
            "brz-3.3.24-macos-arm64.json",
        ),
        (
            "Linux",
            "aarch64",
            (3, 12),
            "Breezy (brz) 3.3.24",
            "brz-3.3.24-linux-aarch64-py312.json",
        ),
        (
            "Linux",
            "x86_64",
            (3, 13),
            "Breezy (brz) 3.3.11",
            "brz-3.3.11-linux-x86_64-py313.json",
        ),
        (
            "Windows",
            "AMD64",
            (3, 12),
            "Breezy (brz) 3.3.24",
            "brz-3.3.24-windows-x86_64-py312.json",
        ),
    ],
)
def test_breezy_profile_scoping_uses_capture_filename(
    system: str,
    machine: str,
    python_version: tuple[int, int],
    version_output: str,
    expected: str,
) -> None:
    assert (
        _capture_profile_name(
            version_output,
            system=system,
            machine=machine,
            python_version=python_version,
        )
        == expected
    )


def test_breezy_capture_only_runs_cases_declared_for_the_current_profile() -> None:
    cases = [
        {"id": "shared"},
        {"id": "mac-only", "capture_profiles": ["brz-3.3.24-macos-arm64.json"]},
    ]
    selected, excluded = _select_cases_for_profile(cases, "brz-3.3.24-windows-x86_64-py312.json")

    assert [case["id"] for case in selected] == ["shared"]
    assert excluded == [
        {
            "id": "mac-only",
            "required_profiles": ["brz-3.3.24-macos-arm64.json"],
            "current_profile": "brz-3.3.24-windows-x86_64-py312.json",
        }
    ]


def test_breezy_capture_only_runs_cases_for_supported_client_python() -> None:
    cases = [{"id": "new-regex", "capture_python_minimum": [3, 14]}]
    selected, excluded = _select_cases_for_profile(cases, "macos", (3, 13))

    assert selected == []
    assert excluded == [
        {
            "id": "new-regex",
            "required_python_minimum": [3, 14],
            "current_python": [3, 13],
        }
    ]
    assert _client_python_version(
        "Breezy (brz) 3.3.24\n  Python interpreter: /opt/brz 3.15.2\n"
    ) == (3, 15)


def test_breezy_source_precedence_profile_enables_only_three_scoped_cases() -> None:
    profile = "brz-3.3.24-windows-x86_64-py312.json"
    cases_data = _cases_for_profile(
        {"cases": [{"id": case_id} for case_id in SOURCE_PRECEDENCE_CASES]}, profile
    )

    assert all(case["capture_profiles"] == [profile] for case in cases_data["cases"])
    selected, excluded = _select_cases_for_profile(cases_data["cases"], profile)
    assert {case["id"] for case in selected} == set(SOURCE_PRECEDENCE_CASES)
    assert excluded == []


# Native status lists an entirely ignored untracked subtree as one directory.
_WALKS = {
    "brz.walk-ignored-parent-exception-opens-siblings": {
        "unknown_paths": [".bzrignore", "cache/drop.tmp", "cache/sibling.tmp"],
        "ignored_paths": [],
    },
    "brz.walk-deep-exception-opens-ancestor-chain": {
        "unknown_paths": [
            ".bzrignore",
            "cache/deep/drop.tmp",
            "cache/deep/keep.tmp",
            "cache/drop.tmp",
        ],
        "ignored_paths": [],
    },
    "brz.deep-file-exception-unignores-siblings": {
        "unknown_paths": [".bzrignore", "cache/deep/drop.tmp", "cache/deep/keep.tmp"],
        "ignored_paths": ["cache/drop.tmp"],
    },
    "brz.walk-root-anchored-nested-exception": {
        "unknown_paths": [".bzrignore", "cache/keep.tmp"],
        "ignored_paths": ["cache/drop.tmp", "cache/sibling.tmp"],
    },
    "brz.walk-root-anchored-unrelated-exception-keeps-parent-prunable": {
        "unknown_paths": [".bzrignore", "other/keep.tmp"],
        "ignored_paths": ["cache/drop.tmp"],
    },
    "brz.regex-exception-opens-ignored-parent": {
        "unknown_paths": [".bzrignore", "cache/keep.tmp"],
        "ignored_paths": ["cache/drop.tmp", "cache/sibling.tmp"],
    },
    "brz.ignored-parent-without-exception": {
        "unknown_paths": [".bzrignore"],
        "ignored_paths": ["cache/drop.tmp", "cache/keep.tmp", "cache/sibling.tmp"],
    },
    "brz.globbed-file-exception-reopens-scope": {
        "unknown_paths": [".bzrignore", "cache/deep/drop.tmp", "cache/deep/keep.tmp"],
        "ignored_paths": ["cache/drop.tmp"],
    },
    "brz.globstar-file-exception-reopens-scope": {
        "unknown_paths": [
            ".bzrignore",
            "cache/deep/drop.tmp",
            "cache/deep/nested/drop.tmp",
            "cache/deep/nested/keep.tmp",
        ],
        "ignored_paths": [],
    },
    "brz.regex-wildcard-parent-exception-reopens-scope": {
        "unknown_paths": [".bzrignore", "cache/deep/drop.tmp", "cache/deep/keep.tmp"],
        "ignored_paths": ["cache/drop.tmp"],
    },
}


@pytest.mark.parametrize("topdown", [True, False], ids=["topdown", "bottomup"])
@pytest.mark.parametrize("case_id", _WALKS)
def test_breezy_exception_walk(tmp_path: Path, case_id: str, topdown: bool) -> None:
    case = next(c for c in CASES if c["id"] == case_id)
    setup = case["setup"]
    root = tmp_path / "checkout"
    (root / ".bzr").mkdir(parents=True)
    for relative, contents in setup["files"].items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    if "patterns" in setup:
        (root / ".bzrignore").write_text("\n".join(setup["patterns"]) + "\n", encoding="utf-8")
    query = root / case["query"]
    query.parent.mkdir(parents=True, exist_ok=True)
    query.touch(exist_ok=True)
    anchor = query.parent / ".oracle-walk-anchor"
    anchor.touch()
    policy = BreezyPortablePolicy(root, global_ignore_file=tmp_path / "missing-ignore")
    walker = IgnoreWalker(policy)
    included = {
        path.relative_to(root).as_posix()
        for path in walker.iter_files(topdown=topdown)
        if path != anchor
    }
    ignored = {
        path.relative_to(root).as_posix()
        for path in walker.iter_files(selection="ignored", topdown=topdown)
        if path != anchor
    }
    assert included == set(_WALKS[case_id]["unknown_paths"])
    expected = set(_WALKS[case_id]["ignored_paths"])
    assert ignored == expected
    if case_id.startswith("brz.walk-") or case_id in {
        "brz.ignored-parent-without-exception",
        "brz.regex-exception-opens-ignored-parent",
        "brz.deep-file-exception-unignores-siblings",
    }:
        prunable = case_id in {
            "brz.ignored-parent-without-exception",
            "brz.walk-root-anchored-unrelated-exception-keeps-parent-prunable",
        }
        assert (
            policy.can_prune_ignored_directory(root / "cache", policy.explain("cache")) is prunable
        )
    if case_id == "brz.deep-file-exception-unignores-siblings":
        assert policy.explain("cache/deep/drop.tmp").reason == "matched-exception"
