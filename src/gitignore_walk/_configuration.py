"""Resolve policy configuration once at construction, without process-wide snapshots."""

import os
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Final

from .environment import EnvVar

# Both policy constructors and the walker share this immutable baseline.
DEFAULT_INITIAL_EXCLUDES: Final[tuple[str, ...]] = (".git",)


# Repository selection must come from root, not an unrelated invoking Git process.
_REPOSITORY_ENVIRONMENT: Final[tuple[str, ...]] = (
    EnvVar.GIT_DIR,
    EnvVar.GIT_WORK_TREE,
    EnvVar.GIT_COMMON_DIR,
    EnvVar.GIT_INDEX_FILE,
    EnvVar.GIT_PREFIX,
)


def git_environment(environment: Mapping[str, str] | None) -> Mapping[str, str]:
    """Snapshot the complete child environment without ambient worktree selectors."""
    values = os.environ if environment is None else environment
    return MappingProxyType(
        {
            name: value
            for name, value in values.items()
            if (name.upper() if os.name == "nt" else name) not in _REPOSITORY_ENVIRONMENT
        }
    )


def global_excludes_path() -> Path | None:
    """Return Git's conventional XDG/home global-ignore path, without reading Git config."""
    if xdg_config_home := os.environ.get(EnvVar.XDG_CONFIG_HOME):
        return Path(xdg_config_home).expanduser().absolute() / "git" / "ignore"
    try:
        return Path.home() / ".config" / "git" / "ignore"
    except (OSError, RuntimeError):
        return None
