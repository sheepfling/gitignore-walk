"""Path inputs shared by the public API."""

import os
import shutil
from collections.abc import Mapping
from os import PathLike, fspath
from pathlib import Path
from typing import TypeAlias

from ._util import is_windows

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


def executable_missing(
    executable: str, environment: Mapping[str, str], error: FileNotFoundError | None = None
) -> bool:
    # ENOENT can also mean an existing script's interpreter or binary's loader is
    # missing. Likewise, which() conflates absence with lack of execute permission.
    # Conservatively require every candidate to be absent, including dangling links.
    if is_windows():
        # CreateProcess reports missing programs as ERROR_FILE_NOT_FOUND (2).
        # Missing DLLs (126), bad images (193), and access errors (5) must not fall
        # back. Also reject an identifiable existing executable or script.
        if error is not None and getattr(error, "winerror", None) != 2:
            return False
        if shutil.which(executable, path=os.pathsep.join(os.get_exec_path(environment))):
            return False
        candidates = [Path(executable), Path(executable + ".exe")]
    elif os.path.dirname(executable):
        candidates = [Path(executable)]
    else:
        candidates = [Path(directory) / executable for directory in os.get_exec_path(environment)]
    for candidate in candidates:
        try:
            candidate.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return False
        return False
    return True
