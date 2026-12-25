"""Integrity checks for committed Fossil native observations."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from gitignore_walk import IgnoreWalker
from gitignore_walk._schemes.fossil import policy as fossil_policy_module
from gitignore_walk._schemes.fossil.policy import _matches_glob, parse_glob_list
from gitignore_walk.fossil import FossilIgnorePolicy, FossilPortablePolicy
from tests.oracles.cases import ORACLES, load_inventory

ORACLE_ROOT = ORACLES / "fossil"

CASES = load_inventory(ORACLE_ROOT / "cases.json")["cases"]
TOKENIZER_CASES = tuple(case for case in CASES if "probes" in case["setup"])
TOKENIZER_PROBES = tuple(
    (case, probe) for case in TOKENIZER_CASES for probe in case["setup"]["probes"]
)


def _windows_unrepresentable_query_reason(query: str) -> str | None:
    """Return why Win32 cannot create an oracle query as a filesystem entry."""
    components = query.split("/")
    if any("\\" in component for component in components):
        return "Windows paths cannot represent a POSIX filename containing backslash"
    if any(any(ord(character) < 32 for character in component) for component in components):
        return "Windows filenames cannot contain ASCII control characters"
    if any(
        any(character in component for character in '<>:"|?*') or component.endswith((" ", "."))
        for component in components
    ):
        return "Windows cannot represent this Fossil oracle filename"
    return None


def _skip_unrepresentable_windows_query(query: str) -> None:
    """Skip oracle paths that Win32 cannot create as filesystem entries."""
    if os.name == "nt":
        reason = _windows_unrepresentable_query_reason(query)
        if reason is not None:
            pytest.skip(reason)


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("one\x1ctwo", "Windows filenames cannot contain ASCII control characters"),
        (r"one\two", "Windows paths cannot represent a POSIX filename containing backslash"),
        ("visible.txt", None),
    ],
)
def test_windows_oracle_query_representability(query: str, reason: str | None) -> None:
    assert _windows_unrepresentable_query_reason(query) == reason


@pytest.mark.parametrize(
    "case",
    [case for case in CASES if isinstance(case["expected_candidate"], bool)],
    ids=lambda case: case["id"],
)
def test_fossil_policy_matches_captured_ignore_decisions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: dict[str, Any],
) -> None:
    _skip_unrepresentable_windows_query(case["query"])
    setup = case["setup"]
    setting = setup.get(
        "versioned_ignore_glob",
        setup.get(
            "local_ignore_glob",
            setup.get("ignore_glob", setup.get("global_ignore_glob", "")),
        ),
    )
    root = tmp_path / "checkout"
    root.mkdir()
    (root / ".fslckout").touch()
    for relative, contents in setup.get("files", {}).items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    query = case["query"]
    query_path = root / query
    query_path.parent.mkdir(parents=True, exist_ok=True)
    query_path.write_text("oracle fixture\n", encoding="utf-8")

    def captured_setting(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        assert command[1:] == ["settings", "ignore-glob", "--value"]
        assert Path(kwargs["cwd"]) == root
        return subprocess.CompletedProcess(command, 0, setting.encode(), b"")

    monkeypatch.setattr(fossil_policy_module.subprocess, "run", captured_setting)
    policy = FossilIgnorePolicy(root, environment={"PATH": ""})

    assert policy.explain(query).ignored is case["expected_candidate"]
    portable = FossilPortablePolicy(root, ignore_glob=setting)
    assert portable.is_ignored(query) is case["expected_candidate"]


@pytest.mark.parametrize(
    ("case", "probe"),
    TOKENIZER_PROBES,
    ids=[f"{case['id']}:{probe['value']}->{probe['query']}" for case, probe in TOKENIZER_PROBES],
)
def test_fossil_policy_matches_captured_tokenizer_decisions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: dict[str, Any],
    probe: dict[str, Any],
) -> None:
    _skip_unrepresentable_windows_query(probe["query"])
    root = tmp_path / "checkout"
    root.mkdir()
    (root / ".fslckout").touch()
    query_path = root / probe["query"]
    query_path.parent.mkdir(parents=True, exist_ok=True)
    query_path.write_text("oracle fixture\n", encoding="utf-8")

    def captured_setting(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        assert command[1:] == ["settings", "ignore-glob", "--value"]
        assert Path(kwargs["cwd"]) == root
        return subprocess.CompletedProcess(command, 0, probe["value"].encode(), b"")

    monkeypatch.setattr(fossil_policy_module.subprocess, "run", captured_setting)
    policy = FossilIgnorePolicy(root, environment={"PATH": ""})

    assert policy.is_ignored(probe["query"]) is probe["expected_candidate"]


def test_fossil_walker_matches_captured_extras_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = next(case for case in CASES if case["id"] == "fossil.directory-inheritance")
    root = tmp_path / "checkout"
    root.mkdir()
    (root / ".fslckout").touch()
    setup = case["setup"]
    for relative, contents in setup["files"].items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    query_path = root / case["query"]
    query_path.parent.mkdir(parents=True, exist_ok=True)
    query_path.write_text("oracle fixture\n", encoding="utf-8")

    def captured_setting(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        assert command[1:] == ["settings", "ignore-glob", "--value"]
        assert Path(kwargs["cwd"]) == root
        return subprocess.CompletedProcess(command, 0, setup["ignore_glob"].encode(), b"")

    monkeypatch.setattr(fossil_policy_module.subprocess, "run", captured_setting)
    policy = FossilIgnorePolicy(root, environment={"PATH": ""})
    walker = IgnoreWalker(policy)
    native_extras = {"cacheable/visible.txt", "visible.txt"}
    included = {
        path.relative_to(root).as_posix() for path in walker.iter_files(selection="included")
    }
    ignored = {path.relative_to(root).as_posix() for path in walker.iter_files(selection="ignored")}
    expected_paths = set(setup["files"]) | {case["query"], ".fslckout"}

    assert included == native_extras
    assert ignored == expected_paths - native_extras
    assert ".fslckout" in ignored
    assert "cache/nested/second.tmp" in ignored
    assert "cacheable/visible.txt" in included


@pytest.mark.parametrize("case", TOKENIZER_CASES, ids=lambda case: case["id"])
def test_fossil_tokenizer_probes_match_captured_observations(case: dict[str, Any]) -> None:
    for probe in case["setup"]["probes"]:
        patterns = parse_glob_list(probe["value"])
        assert (
            any(_matches_glob(probe["query"], pattern) for pattern in patterns)
            is probe["expected_candidate"]
        )
