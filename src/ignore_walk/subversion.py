"""Subversion ignore policies and configuration."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Annotated, ClassVar, Literal

from pydantic import Field, model_validator

from ._config import ConfigPath, InitialExcludes, MembershipAware, Patterns, PolicyModel, Timeout
from ._execution import BackendSelection, ExecutionModel, select_execution
from ._paths import PathInput
from ._schemes.subversion import SubversionIgnoreError, SubversionIgnorePolicy
from ._schemes.subversion.native import SubversionNativePolicy
from ._schemes.subversion.policy import DEFAULT_GLOBAL_IGNORES
from ._schemes.subversion.portable import SubversionPortablePolicy
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

__all__ = [
    "SubversionExecutionConfig",
    "SubversionIgnoreError",
    "SubversionIgnorePolicy",
    "SubversionNativePolicy",
    "SubversionPolicyConfig",
    "SubversionPolicySelection",
    "SubversionPortablePolicy",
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


class SubversionExecutionConfig(ExecutionModel):
    """Select client-free or client-backed Subversion evaluation explicitly."""

    mode: Annotated[
        Literal["subversion-portable", "subversion-native", "subversion-prefer-native"],
        Field(description="Evaluator choice. Prefer-native falls back only for a missing client."),
    ] = "subversion-native"
    ignore_properties: Annotated[
        Mapping[str, Patterns] | None,
        Field(description="Portable svn:ignore patterns by relative directory."),
    ] = None
    inherited_properties: Annotated[
        Mapping[str, Patterns] | None,
        Field(description="Portable svn:global-ignores patterns by relative directory."),
    ] = None
    global_ignores: Annotated[
        Patterns, Field(description="Portable runtime basename patterns.")
    ] = DEFAULT_GLOBAL_IGNORES

    @model_validator(mode="after")
    def _validate_sources(self) -> SubversionExecutionConfig:
        if self.mode == "subversion-native" and (
            self.ignore_properties is not None
            or self.inherited_properties is not None
            or self.global_ignores != DEFAULT_GLOBAL_IGNORES
        ):
            raise ValueError(
                "Explicit portable rule sources require a portable or prefer-native mode"
            )
        return self

    @property
    def capabilities(self) -> BackendCapabilities:
        """Describe the requested evaluator before checking client availability."""
        if self.mode == "subversion-portable":
            return SubversionPortablePolicy.capabilities
        return SubversionNativePolicy.capabilities

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> BackendSelection:
        """Resolve the requested evaluator once for this root."""
        excludes = (".svn",) if self.initial_excludes is None else self.initial_excludes
        return select_execution(
            self.mode,
            runtime,
            lambda: SubversionPortablePolicy(
                root,
                ignore_properties=self.ignore_properties,
                inherited_properties=self.inherited_properties,
                global_ignores=self.global_ignores,
                initial_excludes=excludes,
            ),
            lambda: SubversionNativePolicy(
                root, runtime=runtime, timeout=self.timeout, initial_excludes=excludes
            ),
        )
