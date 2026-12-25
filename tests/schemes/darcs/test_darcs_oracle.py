"""Integrity checks for captured Darcs boring-file behavior."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from gitignore_walk.darcs import DarcsPortablePolicy
from tests.oracles.cases import load_inventory
from tests.oracles.darcs.run import _global_boring_path, _paths_from_annotated_lines
from tests.oracles.expectations import ORACLES, load_profiles

ORACLE_ROOT = ORACLES / "darcs"
EXPECTED = load_profiles(ORACLE_ROOT)
CASES = load_inventory(ORACLE_ROOT / "cases.json")["cases"]
CAPTURE_FILES = (
    "darcs-2.18.5-macos-arm64.json",
    "darcs-2.18.5-debian-sid-x86_64.json",
    "darcs-2.18.5-debian-sid-aarch64.json",
    "darcs-debian13-x86_64.json",
    "darcs-debian13-arm64.json",
)
NESTED_WALK_CAPTURE_PROFILES = {
    "darcs-nested-repository-walk-2.18.5-macos-arm64.json": {
        "architecture": "arm64",
        "container_image": None,
    },
    "darcs-nested-repository-walk-2.18.5-debian-sid-x86_64.json": {
        "architecture": "x86_64",
        "container_image": (
            "debian@sha256:c0f83151fe951f044562d40a54235ca650a5300edb92e856727bd5619c26d315"
        ),
    },
    "darcs-nested-repository-walk-2.18.5-debian-sid-aarch64.json": {
        "architecture": "aarch64",
        "container_image": (
            "debian@sha256:9f592561cd54eb4b2ab02115788a6559c52d0de9c8efe04975c5e7ca5467ee6a"
        ),
    },
}
SID_CAPTURE_ARCHITECTURES = {
    "darcs-2.18.5-debian-sid-x86_64.json": "x86_64",
    "darcs-2.18.5-debian-sid-aarch64.json": "aarch64",
}
CAPTURES = {profile: EXPECTED[profile] for profile in CAPTURE_FILES}
OBSERVATIONS = {
    profile: {case["id"]: case for case in capture["cases"]}
    for profile, capture in CAPTURES.items()
}
LEGACY_WINDOWS_CAPTURE = EXPECTED["darcs-2.16.3-windows-x64.json"]
LEGACY_WINDOWS_OBSERVATIONS = {case["id"]: case for case in LEGACY_WINDOWS_CAPTURE["cases"]}
NESTED_WALK_CAPTURES = {profile: EXPECTED[profile] for profile in NESTED_WALK_CAPTURE_PROFILES}


@pytest.mark.parametrize(
    ("windows", "environment", "expected"),
    [
        (False, {"HOME": "/tmp/home", "APPDATA": "/tmp/appdata"}, "/tmp/home/.darcs/boring"),
        (True, {"HOME": "/tmp/home", "APPDATA": "/tmp/appdata"}, "/tmp/appdata/darcs/boring"),
        (
            True,
            {
                "APPDATA": "/tmp/appdata",
                "DARCS_TESTING_PREFS_DIR": "/tmp/darcs-test-prefs",
            },
            "/tmp/darcs-test-prefs/boring",
        ),
    ],
)
def test_darcs_global_boring_path_uses_platform_configuration_directory(
    windows: bool, environment: dict[str, str], expected: str
) -> None:
    assert _global_boring_path(environment, windows=windows) == Path(expected)


def test_darcs_candidate_parser_preserves_filename_whitespace() -> None:
    assert _paths_from_annotated_lines("a ./ leading\na ./plain", "a") == {
        " leading",
        "plain",
    }


@pytest.mark.parametrize(
    "profile", NESTED_WALK_CAPTURE_PROFILES, ids=lambda name: name.removesuffix(".json")
)
def test_darcs_nested_repository_walk_captures_match_native_candidates(profile: str) -> None:
    capture = NESTED_WALK_CAPTURES[profile]
    expected_profile = NESTED_WALK_CAPTURE_PROFILES[profile]
    case = capture["case"]
    expected_file_paths = ["nested/inner.txt", "outer.txt"]

    assert capture["status"] == "captured"
    assert capture["client"]["darcs"] == "2.18.5 (release)"
    assert expected_profile["architecture"] in capture["client"]["platform"]
    assert case["id"] == "darcs.walk-follows-nested-repository-candidates"
    assert case["exit_code"] == 0
    assert case["expected_native_paths"] == ["nested/", *expected_file_paths]
    assert case["observed_native_paths"] == case["expected_native_paths"]
    assert case["expected_file_paths"] == expected_file_paths
    assert case["observed_native_file_paths"] == expected_file_paths
    assert case["candidate_matches_native"] is True
    assert case["native_matches_expected"] is True
    assert case["nested_metadata_excluded"] is True
    assert case["observed_policy_paths"] == {
        "topdown": expected_file_paths,
        "bottomup": expected_file_paths,
    }

    image = expected_profile["container_image"]
    if image is None:
        assert capture["client"]["platform"].startswith("macOS-")
        assert "capture_environment" not in capture
    else:
        assert capture["client"]["distribution"].startswith("Debian GNU/Linux")
        assert capture["capture_environment"]["container_image"] == image
        assert "not a native host profile" in capture["capture_environment"]["note"]


@pytest.mark.parametrize("profile", CAPTURE_FILES, ids=lambda name: name.removesuffix(".json"))
def test_darcs_capture_profiles_are_isolated_and_complete(profile: str) -> None:
    capture = CAPTURES[profile]
    assert capture["status"] == "captured"
    assert capture["client"]["version"].startswith("2.18.")
    assert {case["id"] for case in capture["cases"]} == {case["id"] for case in CASES}
    assert all(case["setup_isolated"] is True for case in capture["cases"])


@pytest.mark.parametrize("profile,architecture", SID_CAPTURE_ARCHITECTURES.items())
def test_debian_sid_captures_cover_current_darcs_on_both_architectures(
    profile: str, architecture: str
) -> None:
    capture = CAPTURES[profile]

    assert capture["client"]["version"] == "2.18.5 (release)"
    assert architecture in capture["client"]["platform"]
    assert len(capture["cases"]) == len(CASES)
    assert all(
        case["expected_boring"] is None or case["observed_boring"] is case["expected_boring"]
        for case in capture["cases"]
    )


def test_historical_windows_profile_retains_its_version_specific_precedence() -> None:
    assert LEGACY_WINDOWS_CAPTURE["status"] == "captured"
    assert LEGACY_WINDOWS_CAPTURE["client"]["version"].startswith("2.16.3")
    assert LEGACY_WINDOWS_CAPTURE["client"]["platform"].startswith("Windows-")
    legacy_ids = set(LEGACY_WINDOWS_OBSERVATIONS)
    current_ids = {case["id"] for case in CASES}
    assert legacy_ids - {"darcs.comments-and-invalid-regex"} < current_ids
    closed = [
        case for case in CASES if case["expected_boring"] is not None and case["id"] in legacy_ids
    ]
    assert (
        sum(
            LEGACY_WINDOWS_OBSERVATIONS[case["id"]]["observed_boring"] == case["expected_boring"]
            for case in closed
        )
        == 17
    )
    assert (
        LEGACY_WINDOWS_OBSERVATIONS["darcs.boringfile-replaces-local"]["observed_boring"] is False
    )
    assert (
        LEGACY_WINDOWS_OBSERVATIONS["darcs.comments-and-invalid-regex"]["observed_boring"] is None
    )
    assert all(
        LEGACY_WINDOWS_OBSERVATIONS[case["id"]]["observed_boring"] is case["expected_boring"]
        for case in closed
        if case["id"] != "darcs.boringfile-replaces-local"
    )


@pytest.mark.parametrize("profile", CAPTURE_FILES, ids=lambda name: name.removesuffix(".json"))
@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_darcs_captured_boring_decisions_match_closed_candidates(
    profile: str, case: dict[str, Any]
) -> None:
    observation = OBSERVATIONS[profile][case["id"]]
    if case["expected_boring"] is None:
        pytest.skip("native observation is retained as an open contract question")
    assert case["native_status"] == "captured"
    assert observation["observed_boring"] is case["expected_boring"]


@pytest.mark.parametrize("profile", CAPTURE_FILES, ids=lambda name: name.removesuffix(".json"))
def test_darcs_local_global_and_configured_sources_are_additive(profile: str) -> None:
    observations = OBSERVATIONS[profile]
    assert observations["darcs.boringfile-selects-versioned-source"]["observed_boring"] is True
    assert observations["darcs.boringfile-replaces-local"]["observed_boring"] is True
    assert observations["darcs.global-additive"]["observed_boring"] is True
    assert observations["darcs.global-remains-active-with-local-rules"]["observed_boring"] is True
    assert (
        observations["darcs.global-remains-active-with-configured-boringfile"]["observed_boring"]
        is True
    )


@pytest.mark.parametrize("profile", CAPTURE_FILES, ids=lambda name: name.removesuffix(".json"))
def test_darcs_invalid_regex_is_skipped_with_a_warning(profile: str) -> None:
    observation = OBSERVATIONS[profile]["darcs.invalid-regex-is-ignored"]
    assert observation["observed_boring"] is False
    assert "invalid[" in observation["whatsnew_stderr"]


@pytest.mark.parametrize("profile", CAPTURE_FILES, ids=lambda name: name.removesuffix(".json"))
def test_darcs_leading_space_pattern_matches_leading_space_filename(profile: str) -> None:
    observation = OBSERVATIONS[profile]["darcs.leading-space-pattern-matches-leading-space-name"]
    assert observation["observed_boring"] is False
    assert " #space" not in observation["candidate_paths"]
    assert " unignored" in observation["candidate_paths"]


@pytest.mark.parametrize(
    "case", [c for c in CASES if not c["setup"].get("tracked")], ids=lambda c: c["id"]
)
def test_portable_rules_against_untracked_candidates(tmp_path: Path, case: dict[str, Any]) -> None:
    setup = case["setup"]
    prefs = tmp_path / "_darcs/prefs"
    prefs.mkdir(parents=True)
    (prefs / "boring").write_text(setup["local_boring"], encoding="utf-8")
    if "boringfile" in setup:
        (prefs / "prefs").write_text("boringfile " + setup["boringfile"] + "\n", encoding="utf-8")
    for name, content in setup.get("files", {}).items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    env = {"HOME": str(tmp_path), "APPDATA": str(tmp_path)}
    if "global_boring" in setup:
        path = _global_boring_path(env)
        path.parent.mkdir(parents=True)
        path.write_text(setup["global_boring"], encoding="utf-8")
    result = DarcsPortablePolicy(tmp_path, environment=env).explain(case["query"])
    assert result.ignored is case["expected_boring"]
