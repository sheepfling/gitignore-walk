"""Regression checks for local and hosted native-CI orchestration."""

from __future__ import annotations

import json
import platform
import subprocess
from pathlib import Path

import pytest

from scripts import ci, ci_native
from tests.oracles._platform import distribution


def write_capture(path: Path, **data: object) -> None:
    path.write_text(
        json.dumps({"status": "captured", "cases": [{"id": "fixture"}], **data}), encoding="utf-8"
    )


def test_prerequisites_are_explicit_and_selected(monkeypatch: pytest.MonkeyPatch) -> None:
    missing = {"p4d", "svnserve"}
    monkeypatch.setattr(ci_native.shutil, "which", lambda tool: None if tool in missing else tool)
    ci_native.require_tools(["hg", "svn", "brz"], include_git=True)
    with pytest.raises(RuntimeError, match="p4d"):
        ci_native.require_tools(ci_native.BACKENDS)


@pytest.mark.parametrize("backends", [[], ["unknown"]])
def test_invalid_backend_selection_is_rejected(backends: list[str]) -> None:
    with pytest.raises(ValueError):
        ci_native.require_tools(backends)


def test_git_is_required_for_pre_push(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ci_native.shutil, "which", lambda tool: None if tool == "git" else tool)
    with pytest.raises(RuntimeError, match="git"):
        ci_native.require_tools(["hg"], include_git=True)


def test_compat_backend_requires_git_sapling_and_jujutsu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing = {"sl", "jj"}
    monkeypatch.setattr(ci_native.shutil, "which", lambda tool: None if tool in missing else tool)
    with pytest.raises(RuntimeError) as caught:
        ci_native.require_tools(["compat"])
    for tool in missing:
        assert tool in str(caught.value)


def test_compat_backend_accepts_explicit_client_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    resolved: list[str] = []
    monkeypatch.setattr(ci_native.shutil, "which", lambda name: resolved.append(name) or name)

    ci_native.require_tools(["compat"], sl="/clients/sl", jj="/clients/jj")

    assert set(resolved) == {"git", "/clients/sl", "/clients/jj"}


def test_svn_config_backend_requires_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ci_native.shutil, "which", lambda _tool: None)
    with pytest.raises(RuntimeError, match="docker"):
        ci_native.require_tools(["svn-config"])


@pytest.mark.parametrize("status", ["skipped", "failed", "unknown", None])
def test_uncaptured_primary_oracle_is_not_a_pass(tmp_path: Path, status: object) -> None:
    path = tmp_path / "capture.json"
    write_capture(path, status=status)
    assert not ci_native.inspect_capture(path)["passed"]


def test_explicit_auxiliary_skip_is_visible(tmp_path: Path) -> None:
    path = tmp_path / "capture.json"
    write_capture(path, status="skipped", reason="unsupported platform")
    result = ci_native.inspect_capture(path, allow_skip=True)
    assert result["passed"]
    assert result["status"] == "skipped"
    assert result["reason"] == "unsupported platform"


@pytest.mark.parametrize("contents", ["not json", "[]", '{"cases": [1]}'])
def test_malformed_capture_fails(tmp_path: Path, contents: str) -> None:
    path = tmp_path / "capture.json"
    path.write_text(contents, encoding="utf-8")
    assert not ci_native.inspect_capture(path)["passed"]


def test_empty_primary_capture_fails(tmp_path: Path) -> None:
    path = tmp_path / "capture.json"
    write_capture(path, cases=[])
    assert not ci_native.inspect_capture(path)["passed"]


def test_missing_capture_fails(tmp_path: Path) -> None:
    assert not ci_native.inspect_capture(tmp_path / "absent.json")["passed"]


def test_candidate_mismatches_fail_but_open_cases_do_not(tmp_path: Path) -> None:
    path = tmp_path / "capture.json"
    write_capture(path, cases=[{"id": "research", "candidate_matches": None}])
    assert ci_native.inspect_capture(path)["passed"]
    write_capture(path, cases=[{"id": "regression", "candidate_matches": False}])
    result = ci_native.inspect_capture(path)
    assert not result["passed"]
    assert result["mismatches"] == ["regression"]


def test_darcs_boolean_mismatch_fails(tmp_path: Path) -> None:
    path = tmp_path / "capture.json"
    write_capture(path, cases=[{"id": "darcs", "expected_boring": True, "observed_boring": False}])
    assert not ci_native.inspect_capture(path)["passed"]


def test_case_skips_remain_visible(tmp_path: Path) -> None:
    path = tmp_path / "capture.json"
    write_capture(path, cases=[{"id": "platform-only", "native_status": "skipped"}])
    result = ci_native.inspect_capture(path)
    assert result["passed"]
    assert result["skipped_cases"] == ["platform-only"]


def test_hg_captures_matching_walking_trust_and_sparse_refresh(tmp_path: Path) -> None:
    arguments, paths = ci_native.capture_arguments("hg", tmp_path)
    assert len(paths) == 4
    assert "--walk-output" in arguments
    assert "--trust-output" in arguments
    assert "--sparse-refresh-output" in arguments
    assert paths[-1] == tmp_path / "hg-sparse-refresh-oracle.json"


def test_sparse_refresh_capture_uses_the_single_candidate_contract(tmp_path: Path) -> None:
    path = tmp_path / "sparse-refresh.json"
    path.write_text(json.dumps({"status": "captured", "candidate_matches": True}), encoding="utf-8")
    assert ci_native.inspect_capture(path)["passed"]
    path.write_text(
        json.dumps({"status": "captured", "candidate_matches": False}), encoding="utf-8"
    )
    assert not ci_native.inspect_capture(path)["passed"]


def test_svn_captures_rule_cases_and_status_transitions(tmp_path: Path) -> None:
    arguments, paths = ci_native.capture_arguments("svn", tmp_path)
    assert arguments == ["oracle-svn", "--output", str(tmp_path / "svn-oracle.json")]
    assert paths == [
        tmp_path / "svn-oracle.json",
        tmp_path / "svn-oracle.transitions.json",
    ]


def test_fossil_captures_ignore_cases_and_membership_transitions(tmp_path: Path) -> None:
    arguments, paths = ci_native.capture_arguments("fossil", tmp_path)
    membership = tmp_path / "fossil-membership-oracle.json"
    assert arguments == [
        "oracle-fossil",
        "--output",
        str(tmp_path / "fossil-oracle.json"),
        "--membership-output",
        str(membership),
    ]
    assert paths == [tmp_path / "fossil-oracle.json", membership]


def test_compat_backend_uses_existing_scheme_specific_capture(tmp_path: Path) -> None:
    arguments, paths = ci_native.capture_arguments("compat", tmp_path)
    assert arguments == ["oracle-compat", "--output", str(tmp_path / "compat-oracle.json")]
    assert paths == [tmp_path / "compat-oracle.json"]


def test_compat_capture_arguments_accept_pinned_executables(tmp_path: Path) -> None:
    arguments, paths = ci_native.capture_arguments(
        "compat", tmp_path, sl="/clients/sl", jj="/clients/jj"
    )

    assert arguments == [
        "oracle-compat",
        "--output",
        str(tmp_path / "compat-oracle.json"),
        "--sl",
        "/clients/sl",
        "--jj",
        "/clients/jj",
    ]
    assert paths == [tmp_path / "compat-oracle.json"]


def test_svn_config_backend_uses_docker_capture(tmp_path: Path) -> None:
    arguments, paths = ci_native.capture_arguments("svn-config", tmp_path)
    assert arguments == [
        "oracle-svn-config",
        "--output",
        str(tmp_path / "svn-config-oracle.json"),
    ]
    assert paths == [tmp_path / "svn-config-oracle.json"]


def test_capture_summary_preserves_multi_client_profile(tmp_path: Path) -> None:
    path = tmp_path / "capture.json"
    write_capture(
        path,
        clients={"sapling": "Sapling 1", "jujutsu": "jj 2"},
        platform="profile-platform",
    )

    result = ci_native.inspect_capture(path)

    assert result["client"] == {"sapling": "Sapling 1", "jujutsu": "jj 2"}
    assert result["platform"] == "profile-platform"


def test_inspect_single_observation_capture_and_derive_nested_platform(tmp_path: Path) -> None:
    path = tmp_path / "svn-config.json"
    path.write_text(
        json.dumps(
            {
                "status": "captured",
                "candidate_matches": True,
                "expected_ignored_paths": ["hidden.tmp"],
                "client": {"svn_version": "1.14.5", "platform": "linux-profile"},
            }
        ),
        encoding="utf-8",
    )

    result = ci_native.inspect_capture(path)

    assert result["passed"]
    assert result["case_count"] == 1
    assert result["mismatches"] == []
    assert result["client"] == {"svn_version": "1.14.5", "platform": "linux-profile"}
    assert result["platform"] == "linux-profile"


def test_inspect_single_observation_mismatch_fails(tmp_path: Path) -> None:
    path = tmp_path / "svn-config.json"
    path.write_text(
        json.dumps({"status": "captured", "candidate_matches": False}), encoding="utf-8"
    )

    result = ci_native.inspect_capture(path)

    assert not result["passed"]
    assert result["mismatches"] == ["svn-config"]


def test_native_continues_after_failure_and_uses_fresh_captures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ci_native.shutil, "which", lambda tool: tool)
    calls: list[str] = []

    def run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(command[3])
        path = Path(command[command.index("--output") + 1])
        if command[3] == "oracle-fossil":
            write_capture(path)
            membership_path = Path(command[command.index("--membership-output") + 1])
            write_capture(
                membership_path,
                cases=[{"id": "membership", "candidate_matches": True}],
            )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(ci_native.subprocess, "run", run)
    monkeypatch.setattr(ci_native.platform, "platform", lambda: "test-platform")
    for _ in range(2):
        assert ci_native.run_native(tmp_path, ["svn", "fossil"], tmp_path / "runs") == 1
    summaries = sorted((tmp_path / "runs").glob("native-*/summary.json"))
    assert len(summaries) == 2
    assert calls == ["oracle-svn", "oracle-fossil"] * 2
    for path in summaries:
        result = json.loads(path.read_text())
        assert result["status"] == "failed"
        assert [backend["passed"] for backend in result["backends"]] == [False, True]


def test_command_failure_cannot_be_hidden_by_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ci_native.shutil, "which", lambda tool: tool)

    def run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        write_capture(Path(command[command.index("--output") + 1]))
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(ci_native.subprocess, "run", run)
    monkeypatch.setattr(ci_native.platform, "platform", lambda: "test-platform")
    assert ci_native.run_native(tmp_path, ["svn"], tmp_path / "runs") == 1


def test_summary_distinguishes_pass_with_skips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ci_native.shutil, "which", lambda tool: tool)

    def run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        output = Path(command[command.index("--output") + 1])
        paths = [output, output.with_name(f"{output.stem}.transitions.json")]
        for path in paths:
            write_capture(
                path,
                cases=[{"id": "platform-only", "native_status": "skipped"}],
            )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(ci_native.subprocess, "run", run)
    monkeypatch.setattr(ci_native.platform, "platform", lambda: "test-platform")
    assert ci_native.run_native(tmp_path, ["svn"], tmp_path / "runs") == 0
    result = json.loads(next((tmp_path / "runs").glob("native-*/summary.json")).read_text())
    assert result["status"] == "passed_with_skips"


def test_pre_push_runs_core_before_native(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    steps: list[str] = []
    monkeypatch.setattr(ci, "setup_env", lambda: None)
    monkeypatch.setattr(ci, "require_tools", lambda *_args, **_kwargs: steps.append("tools"))
    monkeypatch.setattr(ci, "_test", lambda _python: steps.append("tests") or 0)
    monkeypatch.setattr(ci, "_quality", lambda: steps.append("quality") or 0)
    monkeypatch.setattr(ci, "_package", lambda: steps.append("package") or 0)
    monkeypatch.setattr(ci, "run_native", lambda *_args, **_kwargs: steps.append("native") or 0)
    assert ci.main(["pre-push", "--backends", "svn", "--output-dir", str(tmp_path)]) == 0
    assert steps == ["tools", "tests", "quality", "package", "native"]


@pytest.mark.parametrize("backend", ci_native.OPTIONAL_BACKENDS)
def test_native_cli_accepts_optional_backend(
    backend: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    selected: list[str] = []
    run_args: list[tuple[str, str]] = []
    monkeypatch.setattr(ci, "setup_env", lambda: None)
    monkeypatch.setattr(ci, "require_tools", lambda backends, **_kwargs: selected.extend(backends))
    monkeypatch.setattr(
        ci,
        "run_native",
        lambda *_args, sl, jj, **_kwargs: run_args.append((sl, jj)) or 0,
    )

    assert (
        ci.main(
            [
                "native",
                "--backends",
                backend,
                "--sl",
                "/clients/sl",
                "--jj",
                "/clients/jj",
                "--output-dir",
                str(tmp_path),
            ]
        )
        == 0
    )
    assert selected == [backend]
    assert run_args == [("/clients/sl", "/clients/jj")]


def test_pre_push_stops_when_core_checks_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ci, "setup_env", lambda: None)
    monkeypatch.setattr(ci, "require_tools", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(ci, "_test", lambda _python: 3)
    monkeypatch.setattr(ci, "_quality", lambda: pytest.fail("must not run after failed tests"))
    assert ci.main(["pre-push"]) == 3


def test_pytest_runs_have_distinct_temporary_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roots: list[str] = []
    monkeypatch.setattr(ci, "test_temp", lambda: tmp_path)
    monkeypatch.setattr(ci, "_python_version", lambda _python: "3.12")

    def run(command: list[str], **_kwargs: object) -> int:
        roots.append(command[command.index("--basetemp") + 1])
        return 0

    monkeypatch.setattr(ci, "_run", run)
    assert ci._test("python") == ci._test("python") == 0
    assert roots[0] != roots[1]
    assert all(Path(root).parent == tmp_path for root in roots)


@pytest.mark.parametrize(
    "case",
    [
        {
            "expected_candidate": False,
            "observed_ignored": None,
            "candidate_matches": None,
            "exit_code": 255,
        },
        {"expected_candidate": {"ignored": True}, "candidate_matches": None},
        {"expected_ignored_paths": [], "candidate_matches": None},
        {
            "expected_candidate": False,
            "candidate_matches": True,
            "ignored_exit_code": 3,
            "status_exit_code": 3,
        },
    ],
)
def test_closed_query_errors_do_not_pass(tmp_path: Path, case: dict[str, object]) -> None:
    path = tmp_path / "capture.json"
    write_capture(path, cases=[{"id": "closed", **case}])
    assert not ci_native.inspect_capture(path)["passed"]


def test_open_invalid_pattern_probe_is_not_a_boolean_failure(tmp_path: Path) -> None:
    path = tmp_path / "capture.json"
    write_capture(
        path,
        cases=[
            {
                "id": "open",
                "expected_candidate": None,
                "candidate_matches": None,
                "ignored_exit_code": 3,
            }
        ],
    )
    assert ci_native.inspect_capture(path)["passed"]


def test_observed_hg_fallback_is_not_rejected_for_debug_command_exit(tmp_path: Path) -> None:
    path = tmp_path / "capture.json"
    write_capture(
        path,
        cases=[
            {
                "id": "fallback",
                "expected_candidate": False,
                "candidate_matches": True,
                "exit_code": 1,
                "observation_method": "status-membership",
            }
        ],
    )
    assert ci_native.inspect_capture(path)["passed"]


@pytest.mark.parametrize("exit_code", [0, 1])
def test_pytest_retains_only_failed_run_temporary_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exit_code: int
) -> None:
    monkeypatch.setattr(ci, "test_temp", lambda: tmp_path)
    monkeypatch.setattr(ci, "_python_version", lambda _python: "3.12")
    monkeypatch.setattr(ci, "_run", lambda *_args, **_kwargs: exit_code)
    assert ci._test("python") == exit_code
    assert bool(list(tmp_path.iterdir())) is bool(exit_code)


def test_privileged_trust_probe_is_explicitly_opt_in(tmp_path: Path) -> None:
    local, _ = ci_native.capture_arguments("hg", tmp_path)
    hosted, _ = ci_native.capture_arguments("hg", tmp_path, include_trust=True)
    assert "--skip-trust" in local
    assert "--skip-trust" not in hosted


def test_skipping_trust_records_skip_without_launching_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runners: list[str] = []

    def run(command: list[str], **_kwargs: object) -> int:
        assert command[1] == "-m"
        runners.append(command[2])
        return 0

    monkeypatch.setattr(ci, "_run", run)
    trust = tmp_path / "trust.json"
    sparse_refresh = tmp_path / "sparse-refresh.json"
    assert (
        ci._oracle_hg(
            "hg",
            tmp_path / "match.json",
            tmp_path / "walk.json",
            trust,
            sparse_refresh,
            skip_trust=True,
        )
        == 0
    )
    assert runners == [
        "tests.oracles.hg.run",
        "tests.oracles.hg.walk",
        "tests.oracles.hg.sparse_refresh",
    ]
    assert json.loads(trust.read_text())["status"] == "skipped"


@pytest.mark.parametrize(
    ("system", "label"),
    [("Linux", "Debian 13"), ("Darwin", "macOS 15.2"), ("Windows", "Windows-11")],
)
def test_capture_distribution(monkeypatch: pytest.MonkeyPatch, system: str, label: str) -> None:
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "freedesktop_os_release", lambda: {"PRETTY_NAME": "Debian 13"})
    monkeypatch.setattr(platform, "mac_ver", lambda: ("15.2", (), "arm64"))
    monkeypatch.setattr(platform, "platform", lambda: "Windows-11")
    assert distribution() == label


def test_linux_capture_without_release_file(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable() -> None:
        raise OSError("no release file")

    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform, "freedesktop_os_release", unavailable)
    monkeypatch.setattr(platform, "platform", lambda: "Linux-fallback")
    assert distribution() == "Linux-fallback"
