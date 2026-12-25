"""Integrity checks for captured Perforce ignore observations."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from gitignore_walk import IgnoreWalker
from gitignore_walk._schemes.perforce import policy as perforce_policy_module
from gitignore_walk.perforce import PerforceIgnorePolicy
from tests.oracles.cases import ORACLES, load_inventory
from tests.oracles.perforce.run import _add_ignored

ORACLE_ROOT = ORACLES / "perforce"

CASES = load_inventory(ORACLE_ROOT / "cases.json")["cases"]


@pytest.mark.parametrize(
    ("status", "output", "error", "unmapped", "ignored"),
    [
        (0, "... action add", None, False, False),
        (1, "... action add\n... type ignored", None, False, True),
        (0, "... code0 554768751", None, True, None),
        (1, "... code0 805378130", "wildcards", False, None),
        (1, "... code0 822155270", "Non-printable characters not allowed", False, None),
    ],
)
def test_preview_uses_tags_independently_of_diagnostic_wording(
    status: int, output: str, error: str | None, unmapped: bool, ignored: bool | None
) -> None:
    preview = subprocess.CompletedProcess(["p4"], status, output, "avis du client")
    assert _add_ignored(preview, expected_error=error, expect_unmapped=unmapped) is ignored


@pytest.mark.parametrize(
    ("status", "output", "error", "unmapped"),
    [
        (1, "... action add", None, False),
        (0, "... action add\n... type ignored", None, False),
        (0, "opened for add", None, False),
        (1, "... code0 822155270", "wildcards", False),
        (0, "... code0 123", None, True),
    ],
)
def test_preview_rejects_unrecognized_or_inconsistent_results(
    status: int, output: str, error: str | None, unmapped: bool
) -> None:
    preview = subprocess.CompletedProcess(["p4"], status, output, "")
    with pytest.raises(RuntimeError):
        _add_ignored(preview, expected_error=error, expect_unmapped=unmapped)


@pytest.mark.parametrize("topdown", [True, False], ids=["topdown", "bottomup"])
def test_perforce_walker_matches_recursive_native_add_preview(
    tmp_path: Path, topdown: bool
) -> None:
    case_id = "p4.walk-exception-keeps-parent-traversable"
    case = next(case for case in CASES if case["id"] == case_id)
    root = tmp_path / "workspace"
    root.mkdir()
    for relative, contents in case["setup"]["files"].items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    policy = PerforceIgnorePolicy(root, environment={})
    walker = IgnoreWalker(policy)
    native_candidates = {".p4ignore", "build/keep.txt", "notes.txt"}
    all_files = set(case["setup"]["files"])
    included = {
        path.relative_to(root).as_posix()
        for path in walker.iter_files(selection="included", topdown=topdown)
    }
    ignored = {
        path.relative_to(root).as_posix()
        for path in walker.iter_files(selection="ignored", topdown=topdown)
    }

    assert included == native_candidates
    assert ignored == all_files - native_candidates


# Only these tagged settings influence rule discovery.
_CONFIG_OUTPUT = {
    "p4.parent-p4config-scope-outside-client-root": (
        "P4CONFIG=.p4config (config '<temp>/.p4config' )\n"
        "P4IGNORE=.p4ignore (config '<temp>/.p4config')\n"
    ),
    "p4.p4config-discovers-ignore-source": (
        "P4CONFIG=.p4config (config '<workspace>/.p4config' )\n"
        "P4IGNORE=custom.ignore (config '<workspace>/.p4config')\n"
    ),
    "p4.p4config-ignore-overrides-environment": (
        "P4CONFIG=.p4config (config '<workspace>/.p4config' )\n"
        "P4IGNORE=config.ignore (config '<workspace>/.p4config')\n"
    ),
    "p4.nested-p4config-selects-nested-ignore-source": (
        "P4CONFIG=.p4config (config '<workspace>/sub/.p4config', '<workspace>/.p4config' )\n"
        "P4IGNORE=child.ignore (config '<workspace>/sub/.p4config')\n"
    ),
}


@pytest.mark.parametrize("case_id", _CONFIG_OUTPUT)
def test_perforce_policy_matches_captured_p4config_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case_id: str,
) -> None:
    case = next(case for case in CASES if case["id"] == case_id)
    root = tmp_path / "workspace"
    root.mkdir()
    for relative, contents in case["setup"].get("parent_files", {}).items():
        path = root.parent / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    for relative, contents in case["setup"].get("files", {}).items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    query = root / case["query"]
    query.parent.mkdir(parents=True, exist_ok=True)
    query.touch(exist_ok=True)
    query_cwd = query.parent if case.get("query_cwd") == "parent" else root
    p4_set_output = (
        _CONFIG_OUTPUT[case_id]
        .replace("<workspace>", str(root))
        .replace("<temp>", str(root.parent))
    )
    client_root_output = (
        f"... clientRoot {root}\n"
        if case_id == "p4.parent-p4config-scope-outside-client-root"
        else None
    )
    policy_root = query.parent if client_root_output is not None else root

    def captured_p4_set(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if command[1:] == ["-ztag", "info"]:
            assert Path(kwargs["cwd"]) == policy_root
            assert client_root_output is not None
            return subprocess.CompletedProcess(command, 0, client_root_output, "")
        assert command[1:] == ["set"]
        assert Path(kwargs["cwd"]) == query_cwd
        return subprocess.CompletedProcess(command, 0, p4_set_output, "")

    monkeypatch.setattr(perforce_policy_module.subprocess, "run", captured_p4_set)
    environment = {
        "PATH": os.environ.get("PATH", ""),
        "P4CONFIG": case["setup"]["P4CONFIG"],
    }
    if "P4IGNORE" in case["setup"]:
        environment["P4IGNORE"] = case["setup"]["P4IGNORE"]
    policy = PerforceIgnorePolicy(
        policy_root,
        environment=environment,
        read_client_config=True,
        discover_client_workspace=client_root_output is not None,
    )

    assert policy.is_ignored(query) is case["expected_candidate"]
    if case_id == "p4.parent-p4config-scope-outside-client-root":
        trace = policy.trace(query)
        assert trace.decision.ignored is True
        assert trace.matches[0].scope == ".."


def test_perforce_workspace_root_matches_captured_native_client_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "workspace"
    caller_root = workspace / "sub"
    caller_root.mkdir(parents=True)
    (workspace / ".p4ignore").write_text("*.tmp\n", encoding="utf-8")
    (caller_root / "a.tmp").touch()
    captured_root = f"... clientRoot {workspace}\n"

    def captured_p4_info(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert command[1:] == ["-ztag", "info"]
        assert Path(kwargs["cwd"]) == caller_root
        return subprocess.CompletedProcess(command, 0, captured_root, "")

    monkeypatch.setattr(perforce_policy_module.subprocess, "run", captured_p4_info)
    policy = PerforceIgnorePolicy(caller_root, environment={}, discover_client_workspace=True)

    assert policy.workspace_root == workspace
    assert policy.root == caller_root
    assert policy.explain("a.tmp").ignored is True


def test_perforce_config_settings_are_resolved_once_per_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    (root / ".p4config").write_text("P4IGNORE=.p4ignore\n", encoding="utf-8")
    (root / ".p4ignore").write_text("*.tmp\n", encoding="utf-8")
    output = f"P4IGNORE=.p4ignore (config '{root}/.p4config')\n"
    calls = 0

    def captured_p4_set(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        nonlocal calls
        calls += 1
        return subprocess.CompletedProcess(command, 0, output, "")

    monkeypatch.setattr(perforce_policy_module.subprocess, "run", captured_p4_set)
    policy = PerforceIgnorePolicy(
        root, environment={"P4CONFIG": ".p4config"}, read_client_config=True
    )

    decisions = policy.explain_many(["one.tmp", "two.tmp"])

    assert [decision.ignored for decision in decisions] == [True, True]
    assert calls == 1


def test_custom_p4config_filename_is_a_builtin_exclusion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    config_name = "client.settings"
    (root / config_name).write_text("", encoding="utf-8")

    def captured_p4_set(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert command[1:] == ["set"]
        assert Path(kwargs["cwd"]) == root
        output = f"P4CONFIG={config_name} (enviro)\n"
        return subprocess.CompletedProcess(command, 0, output, "")

    monkeypatch.setattr(perforce_policy_module.subprocess, "run", captured_p4_set)
    policy = PerforceIgnorePolicy(root, environment={"PATH": ""}, read_client_config=True)

    decision = policy.explain(config_name)

    assert decision.ignored is True
    assert decision.source == "Perforce built-in defaults"
    assert decision.pattern == config_name
