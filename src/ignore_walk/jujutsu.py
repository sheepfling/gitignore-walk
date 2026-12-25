"""Jujutsu ignore policies and configuration."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from ._config import ConfigPath, InitialExcludes, MembershipAware, PolicyModel, Timeout
from ._execution import BackendSelection, ExecutionModel, select_execution
from ._paths import PathInput
from ._schemes.jujutsu import JujutsuIgnoreError, JujutsuIgnorePolicy
from ._schemes.jujutsu.native import JujutsuNativePolicy
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

__all__ = [
    "JujutsuExecutionConfig",
    "JujutsuIgnoreError",
    "JujutsuIgnorePolicy",
    "JujutsuNativePolicy",
    "JujutsuPolicyConfig",
    "JujutsuPolicySelection",
]


class JujutsuPolicyConfig(PolicyModel):
    """Request read-only evaluation of captured Jujutsu Git-ignore behavior."""

    capabilities: ClassVar[BackendCapabilities] = JujutsuIgnorePolicy.capabilities
    mode: Annotated[
        Literal["jujutsu"], Field(description="Select this ignore policy by its stable mode name.")
    ] = "jujutsu"
    initial_excludes: InitialExcludes = (".jj",)
    global_excludes_file: Annotated[
        ConfigPath | None, Field(description="Explicit path to global Git exclusion rules.")
    ] = None
    read_git_config: Annotated[
        bool, Field(description="Read the global excludes path using Git configuration.")
    ] = False
    git_config_timeout: Timeout = 30.0
    follow_symlinked_gitignore: Annotated[
        bool, Field(description="Follow symbolic links when reading .gitignore files.")
    ] = False
    membership_aware: MembershipAware = False
    timeout: Timeout = 30.0

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> JujutsuPolicySelection:
        """Resolve the policy once for this working tree."""
        return JujutsuPolicySelection(
            policy=JujutsuIgnorePolicy(
                root,
                environment=runtime.environment,
                global_excludes_file=self.global_excludes_file,
                read_git_config=self.read_git_config,
                git_executable=runtime.git_executable,
                git_config_timeout=self.git_config_timeout,
                initial_excludes=self.initial_excludes,
                follow_symlinked_gitignore=self.follow_symlinked_gitignore,
                membership_aware=self.membership_aware,
                jujutsu_executable=runtime.jujutsu_executable,
                timeout=self.timeout,
            )
        )


@dataclass(frozen=True, slots=True)
class JujutsuPolicySelection:
    """Selection of the read-only Jujutsu Git-ignore compatibility policy."""

    mode: Literal["jujutsu"] = field(default="jujutsu", init=False)
    backend: Literal["jujutsu-gitignore-portable"] = field(
        default="jujutsu-gitignore-portable", init=False
    )
    policy: JujutsuIgnorePolicy
    fallback_reason: None = field(default=None, init=False)


class JujutsuExecutionConfig(ExecutionModel):
    """Select client-free or client-backed Jujutsu evaluation explicitly."""

    mode: Annotated[
        Literal["jujutsu-portable", "jujutsu-native", "jujutsu-prefer-native"],
        Field(description="Evaluator choice. Prefer-native falls back only for a missing client."),
    ] = "jujutsu-native"

    @property
    def capabilities(self) -> BackendCapabilities:
        """Describe the requested evaluator before checking client availability."""
        if self.mode == "jujutsu-portable":
            return replace(
                JujutsuIgnorePolicy.capabilities,
                client=None,
                configuration_client=None,
                configuration="none",
                membership="none",
            )
        return JujutsuNativePolicy.capabilities

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> BackendSelection:
        """Resolve the requested evaluator once for this root."""
        excludes = (".jj",) if self.initial_excludes is None else self.initial_excludes
        return select_execution(
            self.mode,
            runtime,
            lambda: JujutsuIgnorePolicy(
                root, environment=runtime.environment, initial_excludes=excludes
            ),
            lambda: JujutsuNativePolicy(
                root, runtime=runtime, timeout=self.timeout, initial_excludes=excludes
            ),
        )
