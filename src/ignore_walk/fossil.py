"""Fossil ignore policies and configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, ClassVar, Literal

from pydantic import Field, model_validator

from ._config import InitialExcludes, MembershipAware, PolicyModel, Timeout
from ._execution import BackendSelection, ExecutionModel, select_execution
from ._paths import PathInput
from ._schemes.fossil import FossilIgnoreError, FossilIgnorePolicy
from ._schemes.fossil.native import FossilNativePolicy
from ._schemes.fossil.portable import FossilPortablePolicy
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

__all__ = [
    "FossilExecutionConfig",
    "FossilIgnoreError",
    "FossilIgnorePolicy",
    "FossilNativePolicy",
    "FossilPolicyConfig",
    "FossilPolicySelection",
    "FossilPortablePolicy",
]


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


class FossilExecutionConfig(ExecutionModel):
    """Select client-free or client-backed Fossil evaluation explicitly."""

    mode: Annotated[
        Literal["fossil-portable", "fossil-native", "fossil-prefer-native"],
        Field(description="Evaluator choice. Prefer-native falls back only for a missing client."),
    ] = "fossil-native"
    ignore_glob: Annotated[
        str | None,
        Field(description="Explicit portable ignore-glob setting overriding the versioned file."),
    ] = None

    @model_validator(mode="after")
    def _validate_sources(self) -> FossilExecutionConfig:
        if self.mode == "fossil-native" and (self.ignore_glob is not None):
            raise ValueError(
                "Explicit portable rule sources require a portable or prefer-native mode"
            )
        return self

    @property
    def capabilities(self) -> BackendCapabilities:
        """Describe the requested evaluator before checking client availability."""
        if self.mode == "fossil-portable":
            return FossilPortablePolicy.capabilities
        return FossilNativePolicy.capabilities

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> BackendSelection:
        """Resolve the requested evaluator once for this root."""
        excludes = (
            (".fslckout", "_FOSSIL_") if self.initial_excludes is None else self.initial_excludes
        )
        return select_execution(
            self.mode,
            runtime,
            lambda: FossilPortablePolicy(
                root, ignore_glob=self.ignore_glob, initial_excludes=excludes
            ),
            lambda: FossilNativePolicy(
                root, runtime=runtime, timeout=self.timeout, initial_excludes=excludes
            ),
        )
