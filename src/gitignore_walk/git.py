"""Git ignore policies and configuration."""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from ._config import InitialExcludes, PolicyModel, Timeout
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
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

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


class GitPortablePolicyConfig(PolicyModel):
    """Request portable ignore evaluation."""

    capabilities: ClassVar[BackendCapabilities] = GitPortablePolicy.capabilities
    mode: Annotated[
        Literal["git-portable"],
        Field(description="Select this ignore policy by its stable mode name."),
    ] = "git-portable"
    initial_excludes: InitialExcludes = DEFAULT_INITIAL_EXCLUDES
    case_sensitive: Annotated[bool, Field(description="Match ASCII letter case exactly.")] = True

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> GitPortablePolicySelection:
        """Resolve the policy once for this working tree."""
        return GitPortablePolicySelection(
            mode=self.mode,
            policy=GitPortablePolicy(
                root,
                initial_excludes=self.initial_excludes,
                environment=runtime.environment,
                case_sensitive=self.case_sensitive,
            ),
        )


class _GitClientConfig(PolicyModel):
    capabilities: ClassVar[BackendCapabilities] = GitNativePolicy.capabilities
    initial_excludes: InitialExcludes = DEFAULT_INITIAL_EXCLUDES
    timeout: Timeout = 30.0

    def _native(
        self, root: PathInput, runtime: PolicyRuntime, environment: Mapping[str, str] | None
    ) -> GitNativePolicy:
        return GitNativePolicy(
            root,
            initial_excludes=self.initial_excludes,
            git_executable=runtime.git_executable,
            environment=environment,
            timeout=self.timeout,
        )


class GitNativePolicyConfig(_GitClientConfig):
    """Require native Git."""

    mode: Annotated[
        Literal["git-native"],
        Field(description="Select this ignore policy by its stable mode name."),
    ] = "git-native"

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> GitNativePolicySelection:
        """Resolve native Git and propagate configuration and execution failures."""
        return GitNativePolicySelection(
            mode=self.mode, policy=self._native(root, runtime, runtime.environment)
        )


class GitPreferNativePolicyConfig(_GitClientConfig):
    """Prefer native Git and allow fallback only when its executable is absent."""

    mode: Annotated[
        Literal["git-prefer-native"],
        Field(description="Select this ignore policy by its stable mode name."),
    ] = "git-prefer-native"

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> GitNativePolicySelection | GitPortablePolicySelection:
        """Use native Git unless its executable is missing. Propagate other failures."""
        effective_environment = dict(
            os.environ if runtime.environment is None else runtime.environment
        )
        try:
            policy = self._native(root, runtime, effective_environment)
        except GitIgnoreError as error:
            cause = error.__cause__
            if not (
                isinstance(cause, FileNotFoundError)
                and _executable_missing(
                    os.fspath(runtime.git_executable), effective_environment, cause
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
                environment=runtime.environment,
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
