"""Git ignore policies and configuration."""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ._paths import PathInput
from ._schemes.git import (
    GitIgnoreMatch,
    GitIgnoreMatcher,
    GitIgnorePattern,
    GitIgnoreSpec,
    GitNativePolicy,
    GitPortablePolicy,
    RegexMatcher,
    is_gitignored,
    matches_gitignore,
    parse_gitignore,
)
from ._schemes.git.errors import GitIgnoreError, GitIgnoreParseError
from ._schemes.git.portable import DEFAULT_INITIAL_EXCLUDES
from ._util import is_windows

__all__ = [
    "GitIgnoreError",
    "GitIgnoreMatch",
    "GitIgnoreMatcher",
    "GitIgnoreParseError",
    "GitIgnorePattern",
    "GitIgnoreSpec",
    "GitNativePolicy",
    "GitNativePolicyConfig",
    "GitNativePolicySelection",
    "GitPortablePolicy",
    "GitPortablePolicyConfig",
    "GitPortablePolicySelection",
    "GitPreferNativePolicyConfig",
    "RegexMatcher",
    "is_gitignored",
    "matches_gitignore",
    "parse_gitignore",
]


@dataclass(frozen=True, slots=True)
class GitPortablePolicyConfig:
    """Request portable ignore evaluation.

    Attributes:
        initial_excludes: Hard baseline rules replacing the default ``(".git",)`` baseline.
        environment: Optional complete environment replacing the process environment. In portable
            mode, HOME/USERPROFILE and XDG_CONFIG_HOME locate the conventional global ignore file;
            other variables are not consulted.
    """

    mode: Literal["git-portable"] = field(default="git-portable", init=False)
    initial_excludes: Sequence[str] = DEFAULT_INITIAL_EXCLUDES
    environment: Mapping[str, str] | None = field(default=None, repr=False)

    def select(self, root: PathInput) -> GitPortablePolicySelection:
        """Resolve the policy once for this working tree."""
        return GitPortablePolicySelection(
            mode=self.mode,
            policy=GitPortablePolicy(
                root,
                initial_excludes=self.initial_excludes,
                environment=self.environment,
            ),
        )


@dataclass(frozen=True, slots=True)
class GitNativePolicyConfig:
    """Require native Git and propagate every Git execution or configuration failure.

    Attributes:
        initial_excludes: Hard baseline rules replacing the default ``(".git",)`` baseline.
        git_executable: Executable name or path used to invoke Git.
        environment: Optional complete environment replacing the process environment, not an
            overlay. It is passed to Git subprocesses; include PATH and any required Git settings.
        timeout: Maximum duration in seconds for each Git subprocess.
    """

    mode: Literal["git-native"] = field(default="git-native", init=False)
    initial_excludes: Sequence[str] = DEFAULT_INITIAL_EXCLUDES
    git_executable: PathInput = "git"
    environment: Mapping[str, str] | None = field(default=None, repr=False)
    timeout: float = 30.0

    def select(self, root: PathInput) -> GitNativePolicySelection:
        """Resolve the policy once for this working tree."""
        return GitNativePolicySelection(
            mode=self.mode,
            policy=GitNativePolicy(
                root,
                initial_excludes=self.initial_excludes,
                git_executable=self.git_executable,
                environment=self.environment,
                timeout=self.timeout,
            ),
        )


@dataclass(frozen=True, slots=True)
class GitPreferNativePolicyConfig:
    """Prefer native Git and allow fallback only when its executable is absent.

    Attributes:
        initial_excludes: Hard baseline rules replacing the default ``(".git",)`` baseline.
        git_executable: Executable name or path used to invoke Git.
        environment: Optional complete environment replacing the process environment, not an
            overlay. It is passed to Git subprocesses and supplies HOME/USERPROFILE and
            XDG_CONFIG_HOME for portable fallback; include PATH and any required Git settings.
        timeout: Maximum duration in seconds for each Git subprocess.
    """

    mode: Literal["git-prefer-native"] = field(default="git-prefer-native", init=False)
    initial_excludes: Sequence[str] = DEFAULT_INITIAL_EXCLUDES
    git_executable: PathInput = "git"
    environment: Mapping[str, str] | None = field(default=None, repr=False)
    timeout: float = 30.0

    def select(self, root: PathInput) -> GitNativePolicySelection | GitPortablePolicySelection:
        """Use native Git unless its executable is missing. Propagate other failures."""
        effective_environment = dict(os.environ if self.environment is None else self.environment)
        try:
            policy = GitNativePolicy(
                root,
                initial_excludes=self.initial_excludes,
                git_executable=self.git_executable,
                environment=effective_environment,
                timeout=self.timeout,
            )
        except GitIgnoreError as error:
            cause = error.__cause__
            if not (
                isinstance(cause, FileNotFoundError)
                and _executable_missing(
                    os.fspath(self.git_executable), effective_environment, cause
                )
            ):
                raise
        else:
            return GitNativePolicySelection(mode=self.mode, policy=policy)

        return GitPortablePolicySelection(
            mode=self.mode,
            policy=GitPortablePolicy(
                root,
                initial_excludes=self.initial_excludes,
                environment=self.environment,
            ),
        )


@dataclass(frozen=True, slots=True)
class GitPortablePolicySelection:
    """Portable backend selection, either requested directly or chosen as fallback.

    Attributes:
        mode: Requested selection strategy.
        backend: Actual resolver selected; always ``"git-portable"`` for this variant.
        policy: Portable policy used for queries and traversal.
        fallback_reason: ``"git-executable-missing"`` when prefer-Git selected portable because
            Git could not be found; otherwise ``None``.
    """

    mode: Literal["git-portable", "git-prefer-native"]
    backend: Literal["git-portable"] = field(default="git-portable", init=False)
    policy: GitPortablePolicy

    @property
    def fallback_reason(self) -> Literal["git-executable-missing"] | None:
        """Explain why a request for native Git resolved to the portable backend."""
        return "git-executable-missing" if self.mode == "git-prefer-native" else None


@dataclass(frozen=True, slots=True)
class GitNativePolicySelection:
    """Native Git backend selection, either required or chosen by preference.

    Attributes:
        mode: Requested selection strategy.
        backend: Actual resolver selected; always ``"git-native"`` for this variant.
        policy: Git-backed policy used for queries and traversal.
        fallback_reason: Always ``None`` because native Git was selected.
    """

    mode: Literal["git-native", "git-prefer-native"]
    backend: Literal["git-native"] = field(default="git-native", init=False)
    policy: GitNativePolicy
    fallback_reason: None = field(default=None, init=False)


def _executable_missing(
    executable: str, environment: Mapping[str, str], error: FileNotFoundError
) -> bool:
    # ENOENT can also mean an existing script's interpreter or binary's loader is
    # missing. Likewise, which() conflates absence with lack of execute permission.
    # Conservatively require every candidate to be absent, including dangling links.
    if is_windows():
        # CreateProcess reports missing programs as ERROR_FILE_NOT_FOUND (2).
        # Missing DLLs (126), bad images (193), and access errors (5) must not fall
        # back. Also reject an identifiable existing executable or script.
        if getattr(error, "winerror", None) != 2:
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
