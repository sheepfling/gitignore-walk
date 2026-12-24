"""Sapling ignore policies and configuration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Literal

from ._paths import PathInput
from ._schemes.git._configuration import GIT_CONFIG_CLIENT
from ._schemes.sapling import SaplingIgnoreError, SaplingIgnorePolicy
from ._schemes.sapling.policy import SAPLING_CLIENT
from .capabilities import BackendCapabilities

__all__ = [
    "SaplingIgnoreError",
    "SaplingIgnorePolicy",
    "SaplingPolicyConfig",
    "SaplingPolicySelection",
]


@dataclass(frozen=True, slots=True)
class SaplingPolicyConfig:
    """Request portable evaluation of captured Sapling Git-ignore behavior.

    Attributes:
        environment: Optional complete environment used to locate the conventional XDG Git ignore
            file in Sapling `.git` storage mode. When ``read_git_config`` is enabled, it is also
            passed to Git; include PATH and any Git config environment variables it needs.
        global_excludes_file: Optional explicit path for a configured ``core.excludesFile``. This
            overrides both discovered config and the conventional XDG path in `.git` storage mode.
        read_git_config: Ask Git to resolve effective system/global/repository
            ``core.excludesFile`` values, including conditional includes.
            Requires the configured Git executable; when unset, evaluation stays client-independent.
        git_executable: Executable name or path used for optional global config discovery.
        git_config_timeout: Maximum duration in seconds for Git config discovery.
        initial_excludes: Optional hard baseline replacing the storage-mode default (`.sl` or
            `.git`).
        membership_aware: Query Sapling status to annotate known versioned and unversioned paths.
        sapling_executable: Sapling executable used for status queries.
        timeout: Maximum duration in seconds for each Sapling query.
    """

    capabilities: ClassVar[BackendCapabilities] = SaplingIgnorePolicy.capabilities
    mode: Literal["sapling"] = field(default="sapling", init=False)
    environment: Mapping[str, str] | None = field(default=None, repr=False)
    initial_excludes: Sequence[str] | None = None
    global_excludes_file: PathInput | None = None
    read_git_config: bool = False
    git_executable: PathInput = GIT_CONFIG_CLIENT.command
    git_config_timeout: float = 30.0
    membership_aware: bool = False
    sapling_executable: PathInput = SAPLING_CLIENT.command
    timeout: float = 30.0

    def select(self, root: PathInput) -> SaplingPolicySelection:
        """Resolve the policy once for this working tree."""
        return SaplingPolicySelection(
            policy=SaplingIgnorePolicy(
                root,
                environment=self.environment,
                global_excludes_file=self.global_excludes_file,
                read_git_config=self.read_git_config,
                git_executable=self.git_executable,
                git_config_timeout=self.git_config_timeout,
                initial_excludes=self.initial_excludes,
                membership_aware=self.membership_aware,
                sapling_executable=self.sapling_executable,
                timeout=self.timeout,
            )
        )


@dataclass(frozen=True, slots=True)
class SaplingPolicySelection:
    """Selection of the read-only Sapling Git-ignore compatibility policy."""

    mode: Literal["sapling"] = field(default="sapling", init=False)
    backend: Literal["sapling-gitignore-portable"] = field(
        default="sapling-gitignore-portable", init=False
    )
    policy: SaplingIgnorePolicy
    fallback_reason: None = field(default=None, init=False)
