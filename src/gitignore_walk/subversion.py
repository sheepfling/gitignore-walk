"""Subversion ignore policies and configuration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Literal

from ._paths import PathInput
from ._schemes.subversion import SubversionIgnoreError, SubversionIgnorePolicy
from ._schemes.subversion.policy import SUBVERSION_CLIENT
from .capabilities import BackendCapabilities

__all__ = [
    "SubversionIgnoreError",
    "SubversionIgnorePolicy",
    "SubversionPolicyConfig",
    "SubversionPolicySelection",
]


@dataclass(frozen=True, slots=True)
class SubversionPolicyConfig:
    """Request native discovery of Subversion working-copy ignore properties.

    Attributes:
        svn_executable: Subversion client used to discover working-copy properties.
        config_dir: Optional runtime configuration directory passed to the native client. Its
            ``config`` file overrides standard config sources; without it, standard system and
            per-user files are discovered from ``environment``.
        environment: Optional complete environment passed to ``svn``.
        timeout: Maximum duration in seconds for each Subversion command.
        membership_aware: Query native status to report whether each path is versioned.
        global_ignores: Additional runtime ``global-ignores`` patterns supplied by the caller.
        initial_excludes: Walker baseline exclusions, defaulting to Subversion's ``.svn`` metadata.
    """

    capabilities: ClassVar[BackendCapabilities] = SubversionIgnorePolicy.capabilities
    mode: Literal["subversion"] = field(default="subversion", init=False)
    svn_executable: PathInput = SUBVERSION_CLIENT.command
    config_dir: PathInput | None = None
    environment: Mapping[str, str] | None = field(default=None, repr=False)
    timeout: float = 30.0
    membership_aware: bool = False
    global_ignores: Sequence[str] = ()
    initial_excludes: Sequence[str] = (".svn",)

    def select(self, root: PathInput) -> SubversionPolicySelection:
        """Resolve the policy once for this working tree."""
        return SubversionPolicySelection(
            policy=SubversionIgnorePolicy(
                root,
                svn_executable=self.svn_executable,
                config_dir=self.config_dir,
                environment=self.environment,
                timeout=self.timeout,
                membership_aware=self.membership_aware,
                global_ignores=self.global_ignores,
                initial_excludes=self.initial_excludes,
            )
        )


@dataclass(frozen=True, slots=True)
class SubversionPolicySelection:
    """Selection of the native-property-discovery Subversion policy.

    Attributes:
        mode: Always ``"subversion"`` for this scheme selection.
        backend: The native Subversion property-discovery implementation.
        policy: Policy used for queries and traversal.
        fallback_reason: Always ``None``; there is no cross-scheme fallback.
    """

    mode: Literal["subversion"] = field(default="subversion", init=False)
    backend: Literal["subversion-native-properties"] = field(
        default="subversion-native-properties", init=False
    )
    policy: SubversionIgnorePolicy
    fallback_reason: None = field(default=None, init=False)
