"""Breezy ignore policies and configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from ._config import ConfigPath, InitialExcludes, MembershipAware, PolicyModel, Timeout
from ._execution import BackendSelection, ExecutionModel, select_execution
from ._paths import PathInput
from ._schemes.breezy import BreezyIgnoreError, BreezyIgnorePolicy
from ._schemes.breezy.native import BreezyNativePolicy
from ._schemes.breezy.policy import BreezyPortablePolicy
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

__all__ = [
    "BreezyExecutionConfig",
    "BreezyIgnoreError",
    "BreezyIgnorePolicy",
    "BreezyNativePolicy",
    "BreezyPolicyConfig",
    "BreezyPolicySelection",
    "BreezyPortablePolicy",
]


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


class BreezyExecutionConfig(ExecutionModel):
    """Select client-free or client-backed Breezy evaluation explicitly."""

    mode: Annotated[
        Literal["breezy-portable", "breezy-native", "breezy-prefer-native"],
        Field(description="Evaluator choice. Prefer-native falls back only for a missing client."),
    ] = "breezy-native"

    @property
    def capabilities(self) -> BackendCapabilities:
        """Describe the requested evaluator before checking client availability."""
        if self.mode == "breezy-portable":
            return BreezyPortablePolicy.capabilities
        return BreezyNativePolicy.capabilities

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> BackendSelection:
        """Resolve the requested evaluator once for this root."""
        excludes = (".bzr",) if self.initial_excludes is None else self.initial_excludes
        return select_execution(
            self.mode,
            runtime,
            lambda: BreezyPortablePolicy(
                root, environment=runtime.environment, initial_excludes=excludes
            ),
            lambda: BreezyNativePolicy(
                root, runtime=runtime, timeout=self.timeout, initial_excludes=excludes
            ),
        )
