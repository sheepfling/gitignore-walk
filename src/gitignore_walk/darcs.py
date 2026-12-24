"""Darcs ignore policies and configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from ._config import InitialExcludes, PolicyModel, Timeout
from ._execution import BackendSelection, ExecutionModel, select_execution
from ._paths import PathInput
from ._schemes.darcs import DarcsBoringError, DarcsBoringPolicy
from ._schemes.darcs.portable import DarcsPortablePolicy
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

__all__ = [
    "DarcsBoringError",
    "DarcsBoringPolicy",
    "DarcsExecutionConfig",
    "DarcsPolicyConfig",
    "DarcsPolicySelection",
    "DarcsPortablePolicy",
]


class DarcsPolicyConfig(PolicyModel):
    """Request native, membership-aware Darcs boring-file decisions."""

    capabilities: ClassVar[BackendCapabilities] = DarcsBoringPolicy.capabilities
    mode: Annotated[
        Literal["darcs"], Field(description="Select this ignore policy by its stable mode name.")
    ] = "darcs"
    timeout: Timeout = 30.0
    initial_excludes: InitialExcludes = ("_darcs",)

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> DarcsPolicySelection:
        """Resolve the policy once for this working tree."""
        return DarcsPolicySelection(
            policy=DarcsBoringPolicy(
                root,
                darcs_executable=runtime.darcs_executable,
                environment=runtime.environment,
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


class DarcsExecutionConfig(ExecutionModel):
    """Select client-free or client-backed Darcs evaluation explicitly."""

    mode: Annotated[
        Literal["darcs-portable", "darcs-native", "darcs-prefer-native"],
        Field(description="Evaluator choice. Prefer-native falls back only for a missing client."),
    ] = "darcs-native"

    @property
    def capabilities(self) -> BackendCapabilities:
        """Describe the requested evaluator before checking client availability."""
        if self.mode == "darcs-portable":
            return DarcsPortablePolicy.capabilities
        return DarcsBoringPolicy.capabilities

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> BackendSelection:
        """Resolve the requested evaluator once for this root."""
        excludes = ("_darcs",) if self.initial_excludes is None else self.initial_excludes

        def native() -> DarcsBoringPolicy:
            policy = DarcsBoringPolicy(
                root,
                environment=runtime.environment,
                darcs_executable=runtime.darcs_executable,
                timeout=self.timeout,
                initial_excludes=excludes,
            )
            policy.check_client()
            return policy

        return select_execution(
            self.mode,
            runtime,
            lambda: DarcsPortablePolicy(
                root, environment=runtime.environment, initial_excludes=excludes
            ),
            native,
        )
