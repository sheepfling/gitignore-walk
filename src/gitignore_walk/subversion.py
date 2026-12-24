"""Subversion ignore policies and configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from ._config import ConfigPath, InitialExcludes, MembershipAware, Patterns, PolicyModel, Timeout
from ._paths import PathInput
from ._schemes.subversion import SubversionIgnoreError, SubversionIgnorePolicy
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

__all__ = [
    "SubversionIgnoreError",
    "SubversionIgnorePolicy",
    "SubversionPolicyConfig",
    "SubversionPolicySelection",
]


class SubversionPolicyConfig(PolicyModel):
    """Request native discovery of Subversion working-copy ignore properties."""

    capabilities: ClassVar[BackendCapabilities] = SubversionIgnorePolicy.capabilities
    mode: Annotated[
        Literal["subversion"],
        Field(description="Select this ignore policy by its stable mode name."),
    ] = "subversion"
    config_dir: Annotated[
        ConfigPath | None, Field(description="Directory containing native client configuration.")
    ] = None
    timeout: Timeout = 30.0
    membership_aware: MembershipAware = False
    global_ignores: Annotated[
        Patterns, Field(description="Additional global ignore patterns.")
    ] = ()
    initial_excludes: InitialExcludes = (".svn",)

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> SubversionPolicySelection:
        """Resolve the policy once for this working tree."""
        return SubversionPolicySelection(
            policy=SubversionIgnorePolicy(
                root,
                svn_executable=runtime.svn_executable,
                config_dir=self.config_dir,
                environment=runtime.environment,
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
