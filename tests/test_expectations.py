"""Contracts shared by the reviewed native-client fixtures."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from tests.oracles.expectations import ORACLES, Expectations


@pytest.mark.parametrize(
    "path", sorted(ORACLES.glob("*/expected.json")), ids=lambda p: p.parent.name
)
def test_compact_profiles_round_trip(path: Path) -> None:
    raw = path.read_bytes()
    fixtures = Expectations.from_json(raw)
    fixtures.expanded()
    assert json.loads(fixtures.to_json()) == json.loads(raw)


def test_shared_cases_allow_per_profile_overrides_in_input_order() -> None:
    fixtures = Expectations.model_validate(
        {
            "shared_cases": {"one": {"ignored": True}, "two": {"ignored": False}},
            "profiles": {
                "linux.json": {"cases": ["two", "one"]},
                "windows.json": {"cases": [{"id": "one", "skipped": True}, "two"]},
            },
        }
    )
    profiles = fixtures.expanded()
    assert profiles["linux.json"]["cases"] == [
        {"id": "two", "ignored": False},
        {"id": "one", "ignored": True},
    ]
    assert profiles["windows.json"]["cases"] == [
        {"id": "one", "skipped": True},
        {"id": "two", "ignored": False},
    ]


@pytest.mark.parametrize(
    "cases",
    [
        ["missing"],
        ["one", "one"],
        ["one", {"id": "one"}],
        [{}],
        [False],
        "one",
    ],
)
def test_invalid_cases_are_rejected(cases: object) -> None:
    with pytest.raises(ValidationError):
        Expectations.model_validate(
            {
                "shared_cases": {"one": {"ignored": True}},
                "profiles": {"client.json": {"cases": cases}},
            }
        )


def test_defaults_follow_the_case_definition() -> None:
    fixtures = Expectations.model_validate(
        {
            "shared_defaults": {"status": "common", "line": 1},
            "shared_cases": {"one": {"line": None}},
            "profiles": {
                "client.json": {
                    "case_defaults": {"status": "local"},
                    "cases": ["one", {"id": "two"}],
                }
            },
        }
    )
    assert fixtures.expanded()["client.json"] == {
        "cases": [{"id": "one", "status": "common", "line": None}, {"id": "two", "status": "local"}]
    }
