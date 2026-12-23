"""Path inputs shared by the public API."""

import os
from pathlib import Path
from typing import TypeAlias

PathInput: TypeAlias = str | os.PathLike[str]


def as_path(value: PathInput) -> Path:
    """Keep an existing concrete path, including its subclass identity."""
    return value if isinstance(value, Path) else Path(value)
