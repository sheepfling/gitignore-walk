"""Read offline expectations shared by native client profiles."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

ORACLES: Final = Path(__file__).parent


def load_profiles(directory: Path) -> dict[str, dict[str, Any]]:
    """Expand shared observation IDs, preserving profile-specific cases and order."""
    profiles = json.loads((directory / "expected.json").read_text(encoding="utf-8"))
    shared = profiles.pop("shared_cases")
    for profile in profiles.values():
        if "cases" in profile:
            profile["cases"] = [
                {"id": case, **shared[case]} if isinstance(case, str) else case
                for case in profile["cases"]
            ]
    return profiles
