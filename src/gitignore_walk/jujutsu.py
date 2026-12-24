"""Jujutsu ignore policies and configuration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Literal

from ._paths import PathInput
from ._schemes.git._configuration import GIT_CONFIG_CLIENT
from ._schemes.jujutsu import JujutsuIgnoreError, JujutsuIgnorePolicy
from ._schemes.jujutsu.policy import JUJUTSU_CLIENT
from .capabilities import BackendCapabilities

__all__ = [
    "JujutsuIgnoreError",
    "JujutsuIgnorePolicy",
    "JujutsuPolicyConfig",
    "JujutsuPolicySelection",
]


@dataclass(frozen=True, slots=True)
class JujutsuPolicyConfig:
    """Request read-only evaluation of captured Jujutsu Git-ignore behavior.

    Attributes:
        environment: Optional complete environment used to locate the conventional XDG Git ignore
            file. When ``read_git_config`` is enabled, it is also passed to Git; include PATH and
            any Git config environment variables it needs.
        global_excludes_file: Optional explicit path for a configured ``core.excludesFile``. This
            overrides both discovered config and the conventional XDG path.
        read_git_config: Ask Git to resolve effective system/global/repository
            ``core.excludesFile`` values, including conditional includes.
            Requires the configured Git executable; when unset, evaluation stays client-independent.
        git_executable: Executable name or path used for optional global config discovery.
        git_config_timeout: Maximum duration in seconds for Git config discovery.
        initial_excludes: Hard baseline exclusions, defaulting to Jujutsu's `.jj` metadata.
        follow_symlinked_gitignore: Follow nested symlinked `.gitignore` sources, as Jujutsu did
            before version 0.46.0. The default skips these sources, matching 0.46.0 and newer.
        membership_aware: Query Jujutsu's saved working-copy tree without snapshotting changes.
        jujutsu_executable: Jujutsu executable used for saved-tree queries.
        timeout: Maximum duration in seconds for each Jujutsu query.
    """

    capabilities: ClassVar[BackendCapabilities] = JujutsuIgnorePolicy.capabilities
    mode: Literal["jujutsu"] = field(default="jujutsu", init=False)
    environment: Mapping[str, str] | None = field(default=None, repr=False)
    initial_excludes: Sequence[str] = (".jj",)
    global_excludes_file: PathInput | None = None
    read_git_config: bool = False
    git_executable: PathInput = GIT_CONFIG_CLIENT.command
    git_config_timeout: float = 30.0
    follow_symlinked_gitignore: bool = False
    membership_aware: bool = False
    jujutsu_executable: PathInput = JUJUTSU_CLIENT.command
    timeout: float = 30.0

    def select(self, root: PathInput) -> JujutsuPolicySelection:
        """Resolve the policy once for this working tree."""
        return JujutsuPolicySelection(
            policy=JujutsuIgnorePolicy(
                root,
                environment=self.environment,
                global_excludes_file=self.global_excludes_file,
                read_git_config=self.read_git_config,
                git_executable=self.git_executable,
                git_config_timeout=self.git_config_timeout,
                initial_excludes=self.initial_excludes,
                follow_symlinked_gitignore=self.follow_symlinked_gitignore,
                membership_aware=self.membership_aware,
                jujutsu_executable=self.jujutsu_executable,
                timeout=self.timeout,
            )
        )


@dataclass(frozen=True, slots=True)
class JujutsuPolicySelection:
    """Selection of the read-only Jujutsu Git-ignore compatibility policy."""

    mode: Literal["jujutsu"] = field(default="jujutsu", init=False)
    backend: Literal["jujutsu-gitignore-portable"] = field(
        default="jujutsu-gitignore-portable", init=False
    )
    policy: JujutsuIgnorePolicy
    fallback_reason: None = field(default=None, init=False)
