"""Breezy ignore policies and configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from ._config import ConfigPath, InitialExcludes, MembershipAware, PolicyModel, Timeout
from ._paths import PathInput
from ._schemes.breezy import BreezyIgnoreError, BreezyIgnorePolicy
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

__all__ = ["BreezyIgnoreError", "BreezyIgnorePolicy", "BreezyPolicyConfig", "BreezyPolicySelection"]


class BreezyPolicyConfig(PolicyModel):
    """Request Breezy's native default and working-tree ignore rules."""

    capabilities: ClassVar[BackendCapabilities] = BreezyIgnorePolicy.capabilities
    mode: Annotated[
        Literal["breezy"], Field(description="Select this ignore policy by its stable mode name.")
    ] = "breezy"
    global_ignore_file: Annotated[
        ConfigPath | None, Field(description="Path to the user-wide ignore file.")
    ] = None
    timeout: Timeout = 30.0
    membership_aware: MembershipAware = False
    initial_excludes: InitialExcludes = (".bzr",)

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> BreezyPolicySelection:
        """Resolve the policy once for this working tree."""
        return BreezyPolicySelection(
            policy=BreezyIgnorePolicy(
                root,
                brz_executable=runtime.brz_executable,
                environment=runtime.environment,
                global_ignore_file=self.global_ignore_file,
                timeout=self.timeout,
                membership_aware=self.membership_aware,
                initial_excludes=self.initial_excludes,
            )
        )


@dataclass(frozen=True, slots=True)
class BreezyPolicySelection:
    """Selection of the Breezy native-default and local-rule policy."""

    mode: Literal["breezy"] = field(default="breezy", init=False)
    backend: Literal["breezy-native-defaults"] = field(default="breezy-native-defaults", init=False)
    policy: BreezyIgnorePolicy
    fallback_reason: None = field(default=None, init=False)
