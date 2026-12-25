"""Validate and serialize reviewed native profiles without expanding shared cases on disk."""

import json
from pathlib import Path
from typing import Annotated, Final, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator
from typing_extensions import Self

ORACLES: Final = Path(__file__).parent
_Observation: TypeAlias = dict[str, JsonValue]
_Reference: TypeAlias = Annotated[str, Field(min_length=1)]


class _Profile(BaseModel):
    """A client profile with ordered cases or a probe-specific observation."""

    model_config = ConfigDict(strict=True, extra="allow")
    status: Literal["captured"] = "captured"
    case_defaults: _Observation = {}
    cases: list[_Reference | _Observation] = []


class Expectations(BaseModel):
    """One expected.json file, keyed by capture name with an optional shared case table.

    Use from_json and to_json to retain the compact fixture representation.
    Backend tests own the semantics of each observation.
    """

    model_config = ConfigDict(strict=True, extra="forbid")
    profiles: Annotated[dict[str, _Profile], Field(min_length=1)]
    shared_defaults: _Observation = {}
    shared_cases: dict[_Reference, _Observation] = {}

    # The stdlib codec preserves surrogate escapes from undecodable POSIX filenames.
    # Pydantic's JSON codec requires Unicode scalar values.
    @classmethod
    def from_json(cls, data: str | bytes) -> Self:
        """Decode the fixture, including escaped filesystem bytes, then validate it."""
        profiles: JsonValue = json.loads(data)
        if not isinstance(profiles, dict):
            raise ValueError("Expected a JSON object keyed by profile name")
        shared = {k: profiles.pop(k) for k in ("shared_cases", "shared_defaults") if k in profiles}
        return cls.model_validate({"profiles": profiles, **shared})

    def to_json(self) -> str:
        """Serialize references and inline observations without adding missing fields."""
        document = self.model_dump(exclude_unset=True)
        document.update(document.pop("profiles"))
        return json.dumps(document, indent=2, allow_nan=False) + "\n"

    @model_validator(mode="after")
    def _check_profiles(self) -> Self:
        for defaults in (self.shared_defaults, *(p.case_defaults for p in self.profiles.values())):
            if "id" in defaults or "mode" in defaults:
                raise ValueError("Case identity must be explicit")
        for key, observation in self.shared_cases.items():
            if "id" in observation:
                raise ValueError(f"Shared case {key!r} already has an ID from its key")
        for name, profile in self.profiles.items():
            if not name.endswith(".json"):
                raise ValueError(f"Invalid profile name {name!r}")
            if not profile.cases and not profile.model_extra:
                raise ValueError(f"{name} has no observations")
            seen: set[str] = set()
            for case in profile.cases:
                if isinstance(case, str):
                    if case not in self.shared_cases:
                        raise ValueError(f"{name} references unknown case {case!r}")
                    key = case
                else:
                    # Sapling's pattern probes identify storage modes rather than case IDs.
                    key = case.get("id", case.get("mode"))
                    if not isinstance(key, str) or not key:
                        raise ValueError(f"{name} needs an inline case ID or mode")
                if key in seen:
                    raise ValueError(f"{name} repeats case {key!r}")
                seen.add(key)
        return self

    def expanded(self) -> dict[str, _Observation]:
        """Resolve references in order for comparison without modifying the compact data."""
        profiles = {
            name: profile.model_dump(exclude_unset=True) for name, profile in self.profiles.items()
        }
        for profile in profiles.values():
            defaults = profile.pop("case_defaults", {})
            if "cases" in profile:
                profile["cases"] = [
                    {"id": case, **self.shared_defaults, **self.shared_cases[case]}
                    if isinstance(case, str)
                    else {**defaults, **case}
                    for case in profile["cases"]
                ]
        return profiles


def load_profiles(directory: Path) -> dict[str, _Observation]:
    """Read and validate an expectation file before resolving its shared case IDs."""
    return Expectations.from_json((directory / "expected.json").read_bytes()).expanded()
