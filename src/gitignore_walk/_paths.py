"""Path inputs shared by the public API."""

from os import PathLike, fspath
from pathlib import Path
from typing import TypeAlias

PathInput: TypeAlias = str | PathLike[str]


def executable_path(value: PathInput, name: str) -> str:
    """Keep command names searchable on PATH and preserve explicit paths."""
    path = fspath(value)
    if not path or "\0" in path:
        raise ValueError(f"{name} must be a non-empty executable name or path without NUL")
    return path


def as_path(value: PathInput) -> Path:
    """Keep an existing concrete path, including its subclass identity."""
    return value if isinstance(value, Path) else Path(value)
