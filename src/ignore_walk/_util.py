"""Small package utilities shared by implementation modules."""

from __future__ import annotations

import os
from pathlib import Path


def is_windows() -> bool:
    """Return whether the current Python process runs on Windows."""
    return os.name == "nt"


def is_case_sensitive(root: Path) -> bool:
    """Probe an existing entry without creating files or changing workspace metadata."""
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                alternate = entry.name.swapcase()
                if alternate != entry.name and entry.name.isascii():
                    return not os.path.samestat(
                        (root / entry.name).lstat(), (root / alternate).lstat()
                    )
    except FileNotFoundError:
        return True
    except OSError:
        pass
    # Empty or unreadable roots have no usable child name.
    try:
        if root.name and root.name.swapcase() != root.name:
            return not root.samefile(root.with_name(root.name.swapcase()))
    except OSError:
        return True
    return not is_windows()


def lexical_target_path(root: Path, target: str | os.PathLike[str]) -> Path:
    """Return a normalized absolute target path without following symbolic links."""
    target_path = Path(target).expanduser()
    if not target_path.is_absolute():
        target_path = root / target_path
    return Path(os.path.abspath(target_path))


def is_nested_workspace_directory(
    target: Path, workspace_root: Path, markers: tuple[str, ...]
) -> bool:
    """Return whether a descendant directory contains another workspace's marker."""
    if target == workspace_root or not target.is_relative_to(workspace_root):
        return False
    return any((target / marker).exists() for marker in markers)
