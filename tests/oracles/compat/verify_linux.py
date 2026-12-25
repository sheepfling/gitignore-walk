"""Check Debian Sapling and Jujutsu release captures on either Linux architecture."""

import argparse
import json
from pathlib import Path
from typing import Any

from scripts.ci_native import inspect_capture
from tests.oracles.compat.run import configuration_matches
from tests.oracles.compat.sapling_release_profiles import _EXPECTED


def verify(directory: Path, arch: str) -> None:
    """Check the shared Linux profiles and each architecture's additional probes."""

    def read(name: str, *, check: bool = False) -> dict[str, Any]:
        path = directory / f"{name}-debian13-{arch}.json"
        if check:
            result = inspect_capture(path)
            assert result["passed"], result
        return json.loads(path.read_bytes())

    current = "sapling-0.2.20261103-jj-0.47.1"
    capture = read(current, check=True)
    fixed = read("sapling-0.2.20261102-jj-0.47.1", check=True)
    prior = read("sapling-0.2.20261028-jj-0.47.1")
    assert fixed["status"] == "captured"
    assert prior["excluded_probes"] == ["sapling.sl-mode.pattern_discovery"]
    for data, release in ((capture, "20261103"), (fixed, "20261102"), (prior, "20261028")):
        assert data["clients"]["sapling"].startswith(f"Sapling 0.2.{release}")
        assert data["clients"]["jujutsu"].startswith("jj 0.47.1")
        assert len(data["cases"]) == 4
        assert all(case["candidate_matches"] for case in data["cases"])
    for case in capture["cases"]:
        override = case["conditional_gitdir_override"]
        assert override["git_config_matches"] and not override["native_matches_git_config"]
        assert configuration_matches(case)
        assert case["symlinked_gitignore"]["candidate_matches"]
        nosystem = case["configured_system"]["nosystem_probe"]
        assert nosystem["config_environment_variable"] == "GIT_CONFIG_NOSYSTEM"
        assert nosystem["candidate_matches"] and nosystem["ignored"] == []
    for case in prior["cases"]:
        if case["vcs"] == "sapling":
            assert case["source_discovery"]["candidate_matches"] and configuration_matches(case)
        if case["id"] == "sapling.sl-mode":
            assert case["pattern_discovery"]["native_status"] == "skipped"
        else:
            assert case["pattern_discovery"]["candidate_matches"]
        if arch == "x86_64":
            nosystem = case["configured_system"]["nosystem_probe"]
            assert nosystem["candidate_matches"] and nosystem["ignored"] == []

    legacy = read("sapling-0.2.20261028-sl-patterns")
    assert legacy["client"].startswith("Sapling 0.2.20261028")
    assert legacy["conformance"] == "client-error-observed"
    assert legacy["probes"]
    for probe in legacy["probes"]:
        assert probe["native_status"] == "client-error" and probe["candidate_matches"] is None
        assert probe["status_exit_code"] == 101 and "StripPrefixError" in probe["status_stderr"]

    linked = read(f"linked-worktree-{current}")
    assert [case["ignored"] for case in linked["cases"]] == [
        ["probe.commonignore"],
        ["probe.commonignore"],
        ["probe.worktreeignore"],
    ]
    assert all(case["candidate_matches"] for case in linked["cases"])
    boundary = read(f"workspace-boundaries-{current}")
    assert boundary["clients"]["sapling"].startswith("Sapling 0.2.20261103")
    assert boundary["clients"]["jujutsu"].startswith("jj 0.47.1")
    assert len(boundary["cases"]) == 8
    assert {case["id"] for case in boundary["cases"]} == {
        f"{client}.{parent}-parent-{child}-child"
        for client, modes in (("sapling", ("sl", "git")), ("jj", ("colocated", "noncolocated")))
        for parent in modes
        for child in modes
    }
    assert all(case["candidate_matches"] for case in boundary["cases"])

    if arch == "arm64":
        for version, expected in _EXPECTED.items():
            profile = read(f"sapling-{version}-behavior")
            assert profile["client"].startswith(f"Sapling {version}")
            assert {c["mode"] for c in profile["cases"]} == set(expected)
            for case in profile["cases"]:
                assert case["candidate_matches"] and case["ignored"] == expected[case["mode"]]
    else:
        jj = read("jj-0.46.0", check=True)
        nested = read("workspace-boundaries-jj-0.46.0")
        for data in (capture, fixed, linked, jj):
            assert "x86_64" in data["platform"]
        for data in (jj, nested):
            assert data["clients"]["jujutsu"].startswith("jj 0.46.0-")
            assert all(case["candidate_matches"] for case in data["cases"])
        assert len(nested["cases"]) == 4
        assert {case["id"] for case in jj["cases"]} == {"jj.colocated", "jj.noncolocated"}
        for case in jj["cases"]:
            assert case["source_discovery"]["candidate_matches"] and configuration_matches(case)
            assert case["symlinked_gitignore"]["candidate_matches"]
            assert case["pattern_discovery"]["candidate_matches"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("arch", choices=("arm64", "x86_64"))
    arguments = parser.parse_args()
    verify(arguments.directory, arguments.arch)
