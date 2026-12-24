"""Fossil ignore policies and configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from ._config import InitialExcludes, MembershipAware, PolicyModel, Timeout
from ._paths import PathInput
from ._schemes.fossil import FossilIgnoreError, FossilIgnorePolicy
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

__all__ = ["FossilIgnoreError", "FossilIgnorePolicy", "FossilPolicyConfig", "FossilPolicySelection"]


class FossilPolicyConfig(PolicyModel):
    """Request Fossil's effective ``ignore-glob`` setting for a checkout."""

    capabilities: ClassVar[BackendCapabilities] = FossilIgnorePolicy.capabilities
    mode: Annotated[
        Literal["fossil"], Field(description="Select this ignore policy by its stable mode name.")
    ] = "fossil"
    timeout: Timeout = 30.0
    membership_aware: MembershipAware = False
    initial_excludes: InitialExcludes = (".fslckout", "_FOSSIL_")

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> FossilPolicySelection:
        """Resolve the policy once for this working tree."""
        return FossilPolicySelection(
            policy=FossilIgnorePolicy(
                root,
                fossil_executable=runtime.fossil_executable,
                environment=runtime.environment,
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
