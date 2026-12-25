"""Mercurial ignore policies and configuration."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from ._config import (
    IgnoreFiles,
    InitialExcludes,
    MembershipAware,
    PolicyModel,
    Timeout,
)
from ._execution import BackendSelection, ExecutionModel, select_execution
from ._paths import PathInput
from ._schemes.mercurial import MercurialIgnoreError, MercurialIgnorePolicy
from ._schemes.mercurial.native import MercurialNativePolicy
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

__all__ = [
    "MercurialExecutionConfig",
    "MercurialIgnoreError",
    "MercurialIgnorePolicy",
    "MercurialNativePolicy",
    "MercurialPolicyConfig",
    "MercurialPolicySelection",
]


class MercurialPolicyConfig(PolicyModel):
    """Request portable evaluation of Mercurial ignore rules."""

    capabilities: ClassVar[BackendCapabilities] = MercurialIgnorePolicy.capabilities
    mode: Annotated[
        Literal["mercurial"],
        Field(description="Select this ignore policy by its stable mode name."),
    ] = "mercurial"
    ignore_files: Annotated[
        IgnoreFiles, Field(description="Additional ignore files in evaluation order.")
    ] = ()
    read_client_config: Annotated[
        bool, Field(description="Read effective ignore settings from the native client.")
    ] = False
    timeout: Timeout = 30.0
    initial_excludes: InitialExcludes = (".hg",)
    membership_aware: MembershipAware = False

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> MercurialPolicySelection:
        """Resolve the policy once for this working tree."""
        return MercurialPolicySelection(
            policy=MercurialIgnorePolicy(
                root,
                ignore_files=self.ignore_files,
                read_client_config=self.read_client_config,
                hg_executable=runtime.hg_executable,
                environment=runtime.environment,
                timeout=self.timeout,
                initial_excludes=self.initial_excludes,
                membership_aware=self.membership_aware,
            )
        )


@dataclass(frozen=True, slots=True)
class MercurialPolicySelection:
    """Selection of the portable Mercurial ignore evaluator.

    Attributes:
        mode: Always ``"mercurial"`` for this scheme selection.
        backend: The Python implementation of Mercurial ignore semantics.
        policy: Policy used for queries and traversal.
        fallback_reason: Always ``None``; there is no cross-scheme fallback.
    """

    mode: Literal["mercurial"] = field(default="mercurial", init=False)
    backend: Literal["mercurial-python"] = field(default="mercurial-python", init=False)
    policy: MercurialIgnorePolicy
    fallback_reason: None = field(default=None, init=False)


class MercurialExecutionConfig(ExecutionModel):
    """Select client-free or client-backed Mercurial evaluation explicitly."""

    mode: Annotated[
        Literal["mercurial-portable", "mercurial-native", "mercurial-prefer-native"],
        Field(description="Evaluator choice. Prefer-native falls back only for a missing client."),
    ] = "mercurial-native"

    @property
    def capabilities(self) -> BackendCapabilities:
        """Describe the requested evaluator before checking client availability."""
        if self.mode == "mercurial-portable":
            return replace(
                MercurialIgnorePolicy.capabilities,
                client=None,
                configuration_client=None,
                configuration="none",
                membership="none",
            )
        return MercurialNativePolicy.capabilities

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> BackendSelection:
        """Resolve the requested evaluator once for this root."""
        excludes = (".hg",) if self.initial_excludes is None else self.initial_excludes
        return select_execution(
            self.mode,
            runtime,
            lambda: MercurialIgnorePolicy(
                root, environment=runtime.environment, initial_excludes=excludes
            ),
            lambda: MercurialNativePolicy(
                root, runtime=runtime, timeout=self.timeout, initial_excludes=excludes
            ),
        )
