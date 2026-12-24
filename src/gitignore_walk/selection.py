"""Discriminated unions for applications that accept every built-in scheme.

Import individual scheme modules and call config.select(root) for isolated use.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Final, Literal, TypeAlias

from pydantic import ConfigDict, Field, TypeAdapter

from ._config import PolicyModel
from ._execution import BackendSelection
from ._paths import PathInput
from .breezy import BreezyExecutionConfig, BreezyPolicyConfig, BreezyPolicySelection
from .darcs import DarcsExecutionConfig, DarcsPolicyConfig, DarcsPolicySelection
from .discovery import discover_workspace
from .fossil import FossilExecutionConfig, FossilPolicyConfig, FossilPolicySelection
from .git import (
    GitNativePolicyConfig,
    GitNativePolicySelection,
    GitPortablePolicyConfig,
    GitPortablePolicySelection,
    GitPreferNativePolicyConfig,
)
from .jujutsu import JujutsuExecutionConfig, JujutsuPolicyConfig, JujutsuPolicySelection
from .mercurial import MercurialExecutionConfig, MercurialPolicyConfig, MercurialPolicySelection
from .perforce import PerforceExecutionConfig, PerforcePolicyConfig, PerforcePolicySelection
from .runtime import DEFAULT_RUNTIME, PolicyRuntime
from .sapling import SaplingExecutionConfig, SaplingPolicyConfig, SaplingPolicySelection
from .subversion import SubversionExecutionConfig, SubversionPolicyConfig, SubversionPolicySelection

__all__ = [
    "AutoPolicyConfig",
    "BackendSelection",
    "Execution",
    "ExplicitPolicyConfig",
    "PolicyConfig",
    "PolicySelection",
    "discover_policy",
    "dump_policy_config",
    "load_policy_config",
]

ExplicitPolicyConfig: TypeAlias = (
    GitPortablePolicyConfig
    | GitNativePolicyConfig
    | GitPreferNativePolicyConfig
    | MercurialPolicyConfig
    | MercurialExecutionConfig
    | PerforcePolicyConfig
    | PerforceExecutionConfig
    | SubversionPolicyConfig
    | SubversionExecutionConfig
    | FossilPolicyConfig
    | FossilExecutionConfig
    | BreezyPolicyConfig
    | BreezyExecutionConfig
    | DarcsPolicyConfig
    | DarcsExecutionConfig
    | SaplingPolicyConfig
    | SaplingExecutionConfig
    | JujutsuPolicyConfig
    | JujutsuExecutionConfig
)


Execution: TypeAlias = Literal["portable", "native", "prefer-native"]

PolicySelection: TypeAlias = (
    BackendSelection
    | GitPortablePolicySelection
    | GitNativePolicySelection
    | MercurialPolicySelection
    | PerforcePolicySelection
    | SubversionPolicySelection
    | FossilPolicySelection
    | BreezyPolicySelection
    | DarcsPolicySelection
    | SaplingPolicySelection
    | JujutsuPolicySelection
)


class AutoPolicyConfig(PolicyModel):
    """Select a concrete policy from local workspace evidence at scan time."""

    mode: Annotated[
        Literal["auto"], Field(description="Detect the enclosing workspace scheme.")
    ] = "auto"
    execution: Annotated[
        Execution,
        Field(description="How to evaluate rules after detecting the scheme."),
    ] = "portable"

    def select(
        self, root: PathInput = ".", *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> PolicySelection:
        """Bind the detected scheme to the requested scan directory."""
        workspace = discover_workspace(root)
        mode = f"{workspace.scheme}-{self.execution}"
        settings: dict[str, object] = {"mode": mode}
        if workspace.scheme == "git" and self.execution != "portable":
            settings["allow-subdirectory"] = True
        config = load_policy_config(settings)
        if isinstance(config, PerforceExecutionConfig):
            return config.select(root, runtime=runtime, rule_root=workspace.root)
        return config.select(root, runtime=runtime)


def discover_policy(
    root: PathInput = ".",
    *,
    execution: Execution = "portable",
    runtime: PolicyRuntime = DEFAULT_RUNTIME,
) -> PolicySelection:
    """Select a policy for this folder using the nearest enclosing workspace.

    Defaults to client-free evaluation. Raises WorkspaceDiscoveryError when
    discovery cannot select a unique scheme. Native errors propagate.
    """
    return AutoPolicyConfig(execution=execution).select(root, runtime=runtime)


PolicyConfig: TypeAlias = Annotated[
    ExplicitPolicyConfig | AutoPolicyConfig, Field(discriminator="mode")
]

_ADAPTER: Final[TypeAdapter[PolicyConfig]] = TypeAdapter(
    PolicyConfig, config=ConfigDict(hide_input_in_errors=True)
)


def load_policy_config(data: Mapping[str, object]) -> PolicyConfig:
    """Validate a decoded configuration table with an explicit mode.

    Raises:
        pydantic.ValidationError: The mode or its settings are invalid.
    """
    return _ADAPTER.validate_python(data if isinstance(data, dict) else dict(data))


def dump_policy_config(config: PolicyConfig) -> dict[str, object]:
    """Return JSON-compatible settings with hyphenated keys and omitted nulls."""
    return config.model_dump(mode="json", by_alias=True, exclude_none=True)
