"""Fossil ignore policies and configuration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Literal

from ._paths import PathInput
from ._schemes.fossil import FossilIgnoreError, FossilIgnorePolicy
from ._schemes.fossil.policy import FOSSIL_CLIENT
from .capabilities import BackendCapabilities

__all__ = ["FossilIgnoreError", "FossilIgnorePolicy", "FossilPolicyConfig", "FossilPolicySelection"]


@dataclass(frozen=True, slots=True)
class FossilPolicyConfig:
    """Request Fossil's effective ``ignore-glob`` setting for a checkout.

    Attributes:
        fossil_executable: Executable name or path used to query Fossil settings.
        environment: Optional complete environment passed to Fossil subprocesses.
        timeout: Maximum duration in seconds for each Fossil subprocess.
        membership_aware: Query Fossil's structured directory and status commands to report known
            file membership independently from ignore decisions.
        initial_excludes: Hard baseline exclusions, defaulting to Fossil checkout markers.
    """

    capabilities: ClassVar[BackendCapabilities] = FossilIgnorePolicy.capabilities
    mode: Literal["fossil"] = field(default="fossil", init=False)
    fossil_executable: PathInput = FOSSIL_CLIENT.command
    environment: Mapping[str, str] | None = field(default=None, repr=False)
    timeout: float = 30.0
    membership_aware: bool = False
    initial_excludes: Sequence[str] = (".fslckout", "_FOSSIL_")

    def select(self, root: PathInput) -> FossilPolicySelection:
        """Resolve the policy once for this working tree."""
        return FossilPolicySelection(
            policy=FossilIgnorePolicy(
                root,
                fossil_executable=self.fossil_executable,
                environment=self.environment,
                timeout=self.timeout,
                membership_aware=self.membership_aware,
                initial_excludes=self.initial_excludes,
            )
        )


@dataclass(frozen=True, slots=True)
class FossilPolicySelection:
    """Selection of the Fossil effective-setting policy.

    Attributes:
        mode: Always ``"fossil"`` for this scheme selection.
        backend: The Fossil client setting-discovery implementation.
        policy: Policy used for queries and traversal.
        fallback_reason: Always ``None``; there is no cross-scheme fallback.
    """

    mode: Literal["fossil"] = field(default="fossil", init=False)
    backend: Literal["fossil-effective-setting"] = field(
        default="fossil-effective-setting", init=False
    )
    policy: FossilIgnorePolicy
    fallback_reason: None = field(default=None, init=False)
