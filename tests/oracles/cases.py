"""Load native probe inputs with shared metadata, including in minimal client containers."""

import json
from pathlib import Path
from typing import Any


def load_inventory(path: Path) -> dict[str, Any]:
    """Expand file-level metadata before running or inspecting individual probes."""
    inventory = json.loads(path.read_bytes())
    defaults = inventory.pop("case_defaults", {})
    if "id" in defaults:
        raise ValueError("Case IDs must be explicit")
    inventory["cases"] = [{**defaults, **case} for case in inventory["cases"]]
    return inventory
