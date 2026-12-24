"""Darcs ignore policies and configuration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Literal

from ._paths import PathInput
from ._schemes.darcs import DarcsBoringError, DarcsBoringPolicy
from ._schemes.darcs.policy import DARCS_CLIENT
from .capabilities import BackendCapabilities

__all__ = ["DarcsBoringError", "DarcsBoringPolicy", "DarcsPolicyConfig", "DarcsPolicySelection"]


@dataclass(frozen=True, slots=True)
class DarcsPolicyConfig:
    """Request native, membership-aware Darcs boring-file decisions.

    Attributes:
        darcs_executable: Darcs client used to query add candidates and managed paths.
        environment: Optional complete environment passed to Darcs. It controls home-directory
            preference discovery as well as process settings.
        timeout: Maximum duration in seconds for each native query.
        initial_excludes: Walker baseline exclusions, defaulting to Darcs' ``_darcs`` metadata.
    """

    capabilities: ClassVar[BackendCapabilities] = DarcsBoringPolicy.capabilities
    mode: Literal["darcs"] = field(default="darcs", init=False)
    darcs_executable: PathInput = DARCS_CLIENT.command
    environment: Mapping[str, str] | None = field(default=None, repr=False)
    timeout: float = 30.0
    initial_excludes: Sequence[str] = ("_darcs",)

    def select(self, root: PathInput) -> DarcsPolicySelection:
        """Resolve the policy once for this working tree."""
        return DarcsPolicySelection(
            policy=DarcsBoringPolicy(
                root,
                darcs_executable=self.darcs_executable,
                environment=self.environment,
                timeout=self.timeout,
                initial_excludes=self.initial_excludes,
            )
        )


@dataclass(frozen=True, slots=True)
class DarcsPolicySelection:
    """Selection of the native, membership-aware Darcs candidate policy.

    Attributes:
        mode: Always ``"darcs"`` for this scheme selection.
        backend: Native add-candidate and managed-path inventory backend.
        policy: Policy used for queries and traversal.
        fallback_reason: Always ``None``; there is no cross-scheme fallback.
    """

    mode: Literal["darcs"] = field(default="darcs", init=False)
    backend: Literal["darcs-native-candidates"] = field(
        default="darcs-native-candidates", init=False
    )
    policy: DarcsBoringPolicy
    fallback_reason: None = field(default=None, init=False)
