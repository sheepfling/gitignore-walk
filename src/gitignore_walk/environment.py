"""Canonical names for environment variables used by the package and tooling."""

from typing import Final

__all__ = ["EnvVar"]


class EnvVar:
    """Symbolic registry for environment-variable names used by the package.

    Attributes:
        DEBIAN_FRONTEND: Suppresses interactive package-manager prompts in controlled subprocesses.
        GIT_AUTHOR_EMAIL, GIT_AUTHOR_NAME, GIT_COMMITTER_EMAIL, GIT_COMMITTER_NAME: Git identity.
        GIT_COMMON_DIR, GIT_DIR, GIT_INDEX_FILE, GIT_PREFIX, GIT_WORK_TREE: Ambient repository
            selection state, removed before native-policy Git queries.
        GIT_CONFIG_COUNT, GIT_CONFIG_KEY_0, GIT_CONFIG_VALUE_0: Git's command-environment config
            override mechanism.
        GIT_CONFIG_GLOBAL, GIT_CONFIG_NOSYSTEM, GIT_CONFIG_SYSTEM: Git config file controls.
        GIT_TERMINAL_PROMPT: Controls Git's terminal prompting.
        HOME, LOCALAPPDATA, USERPROFILE: User-home locations used by Git and Windows.
        PYTHONHOME, PYTHONPATH: Python runtime import and prefix configuration.
        TEMP, TMP, TMPDIR: Temporary-directory environment variables.
        UV_CACHE_DIR: Override for the UV package-cache location.
        XDG_CONFIG_HOME: User configuration root used for Git's XDG config lookup.
        GIT_PREFIX_FILTER: Prefix used to select Git-related variables in verification tooling.
    """

    # Git process configuration and identity, used by the native policy and its fixtures.
    DEBIAN_FRONTEND: Final[str] = "DEBIAN_FRONTEND"
    GIT_AUTHOR_EMAIL: Final[str] = "GIT_AUTHOR_EMAIL"
    GIT_AUTHOR_NAME: Final[str] = "GIT_AUTHOR_NAME"
    GIT_COMMITTER_EMAIL: Final[str] = "GIT_COMMITTER_EMAIL"
    GIT_COMMITTER_NAME: Final[str] = "GIT_COMMITTER_NAME"
    GIT_COMMON_DIR: Final[str] = "GIT_COMMON_DIR"
    GIT_CONFIG_COUNT: Final[str] = "GIT_CONFIG_COUNT"
    GIT_CONFIG_GLOBAL: Final[str] = "GIT_CONFIG_GLOBAL"
    GIT_CONFIG_KEY_0: Final[str] = "GIT_CONFIG_KEY_0"
    GIT_CONFIG_NOSYSTEM: Final[str] = "GIT_CONFIG_NOSYSTEM"
    GIT_CONFIG_SYSTEM: Final[str] = "GIT_CONFIG_SYSTEM"
    GIT_CONFIG_VALUE_0: Final[str] = "GIT_CONFIG_VALUE_0"
    GIT_DIR: Final[str] = "GIT_DIR"
    GIT_INDEX_FILE: Final[str] = "GIT_INDEX_FILE"
    GIT_PREFIX: Final[str] = "GIT_PREFIX"
    GIT_TERMINAL_PROMPT: Final[str] = "GIT_TERMINAL_PROMPT"
    GIT_WORK_TREE: Final[str] = "GIT_WORK_TREE"

    # User locations used by Git and Windows temporary-directory discovery.
    HOME: Final[str] = "HOME"
    LOCALAPPDATA: Final[str] = "LOCALAPPDATA"
    PYTHONHOME: Final[str] = "PYTHONHOME"
    PYTHONPATH: Final[str] = "PYTHONPATH"
    TEMP: Final[str] = "TEMP"
    TMP: Final[str] = "TMP"
    TMPDIR: Final[str] = "TMPDIR"
    USERPROFILE: Final[str] = "USERPROFILE"
    UV_CACHE_DIR: Final[str] = "UV_CACHE_DIR"
    XDG_CONFIG_HOME: Final[str] = "XDG_CONFIG_HOME"

    # Python runtime and verification-tool settings.
    # GIT_ is a prefix filter used to isolate Git-related environment variables in tests.
    GIT_PREFIX_FILTER: Final[str] = "GIT_"
