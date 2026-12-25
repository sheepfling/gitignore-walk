"""Darcs client parsing and portable boring-file behavior."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from gitignore_walk.darcs import DarcsPortablePolicy
from tests.oracles.cases import ORACLES, load_inventory
from tests.oracles.darcs.run import _global_boring_path, _paths_from_annotated_lines

ORACLE_ROOT = ORACLES / "darcs"

CASES = load_inventory(ORACLE_ROOT / "cases.json")["cases"]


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
