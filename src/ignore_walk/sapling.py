"""Sapling ignore policies and configuration."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from ._config import ConfigPath, MembershipAware, Patterns, PolicyModel, Timeout
from ._execution import BackendSelection, ExecutionModel, select_execution
from ._paths import PathInput
from ._schemes.sapling import SaplingIgnoreError, SaplingIgnorePolicy
from ._schemes.sapling.native import SaplingNativePolicy
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

__all__ = [
    "SaplingExecutionConfig",
    "SaplingIgnoreError",
    "SaplingIgnorePolicy",
    "SaplingNativePolicy",
    "SaplingPolicyConfig",
    "SaplingPolicySelection",
]


class SaplingPolicyConfig(PolicyModel):
    """Request portable evaluation of captured Sapling Git-ignore behavior."""

    capabilities: ClassVar[BackendCapabilities] = SaplingIgnorePolicy.capabilities
    mode: Annotated[
        Literal["sapling"], Field(description="Select this ignore policy by its stable mode name.")
    ] = "sapling"
    initial_excludes: Annotated[
        Patterns | None,
        Field(description="Baseline exclusions applied before workspace ignore rules."),
    ] = None
    global_excludes_file: Annotated[
        ConfigPath | None, Field(description="Explicit path to global Git exclusion rules.")
    ] = None
    read_git_config: Annotated[
        bool, Field(description="Read the global excludes path using Git configuration.")
    ] = False
    git_config_timeout: Timeout = 30.0
    membership_aware: MembershipAware = False
    timeout: Timeout = 30.0

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> SaplingPolicySelection:
        """Resolve the policy once for this working tree."""
        return SaplingPolicySelection(
            policy=SaplingIgnorePolicy(
                root,
                environment=runtime.environment,
                global_excludes_file=self.global_excludes_file,
                read_git_config=self.read_git_config,
                git_executable=runtime.git_executable,
                git_config_timeout=self.git_config_timeout,
                initial_excludes=self.initial_excludes,
                membership_aware=self.membership_aware,
                sapling_executable=runtime.sapling_executable,
                timeout=self.timeout,
            )
        )


@dataclass(frozen=True, slots=True)
class SaplingPolicySelection:
    """Selection of the read-only Sapling Git-ignore compatibility policy."""

    mode: Literal["sapling"] = field(default="sapling", init=False)
    backend: Literal["sapling-gitignore-portable"] = field(
        default="sapling-gitignore-portable", init=False
    )
    policy: SaplingIgnorePolicy
    fallback_reason: None = field(default=None, init=False)


class SaplingExecutionConfig(ExecutionModel):
    """Select client-free or client-backed Sapling evaluation explicitly."""

    mode: Annotated[
        Literal["sapling-portable", "sapling-native", "sapling-prefer-native"],
        Field(description="Evaluator choice. Prefer-native falls back only for a missing client."),
    ] = "sapling-native"

    @property
    def capabilities(self) -> BackendCapabilities:
        """Describe the requested evaluator before checking client availability."""
        if self.mode == "sapling-portable":
            return replace(
                SaplingIgnorePolicy.capabilities,
                client=None,
                configuration_client=None,
                configuration="none",
                membership="none",
            )
        return SaplingNativePolicy.capabilities

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> BackendSelection:
        """Resolve the requested evaluator once for this root."""
        excludes = None if self.initial_excludes is None else self.initial_excludes
        return select_execution(
            self.mode,
            runtime,
            lambda: SaplingIgnorePolicy(
                root, environment=runtime.environment, initial_excludes=excludes
            ),
            lambda: SaplingNativePolicy(
                root, runtime=runtime, timeout=self.timeout, initial_excludes=excludes
            ),
        )
