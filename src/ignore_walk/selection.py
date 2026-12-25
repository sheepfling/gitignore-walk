"""Discriminated unions for applications that accept every built-in scheme.

Import individual scheme modules and call config.select(root) for isolated use.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Annotated, Final, Literal, TypeAlias

from pydantic import ConfigDict, Field, TypeAdapter, model_validator
from typing_extensions import Self

from ._config import PolicyModel
from ._execution import BackendSelection, client_program
from ._paths import PathInput, executable_missing
from ._schemes.darcs.policy import DarcsHybridPolicy
from ._schemes.git.native import GitHybridPolicy
from .breezy import BreezyExecutionConfig, BreezyPolicyConfig, BreezyPolicySelection
from .darcs import DarcsExecutionConfig, DarcsPolicyConfig, DarcsPolicySelection
from .discovery import Workspace, discover_workspace
from .errors import IgnoreError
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
    "MembershipMode",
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


MembershipMode: TypeAlias = Literal["rules-only", "prefer-membership", "require-membership"]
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
        Execution | None,
        Field(description="Explicit rule evaluator, instead of automatic membership selection."),
    ] = None
    membership: Annotated[
        MembershipMode | None,
        Field(description="Prefer membership unless an evaluator is selected."),
    ] = None

    @model_validator(mode="after")
    def _one_strategy(self) -> Self:
        if self.execution is not None and self.membership is not None:
            raise ValueError("Choose either membership or execution for automatic selection")
        return self

    def select(
        self, root: PathInput = ".", *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> PolicySelection:
        """Bind the detected scheme to the requested scan directory."""
        workspace = discover_workspace(root)
        if self.execution is None and self.membership != "rules-only":
            return _select_membership(
                workspace, root, runtime, required=self.membership == "require-membership"
            )
        return _select_execution(workspace, root, runtime, self.execution or "portable")


def _select_execution(
    workspace: Workspace, root: PathInput, runtime: PolicyRuntime, execution: Execution
) -> PolicySelection:
    settings: dict[str, object] = {"mode": f"{workspace.scheme}-{execution}"}
    if workspace.scheme == "git" and execution != "portable":
        settings["allow-subdirectory"] = True
    config = load_policy_config(settings)
    if isinstance(config, PerforceExecutionConfig):
        return config.select(root, runtime=runtime, rule_root=workspace.root)
    return config.select(root, runtime=runtime)


def _select_membership(
    workspace: Workspace, root: PathInput, runtime: PolicyRuntime, *, required: bool
) -> PolicySelection:
    scheme = workspace.scheme
    if scheme == "git":
        config = GitNativePolicyConfig(allow_subdirectory=True, membership_aware=True)
    elif scheme == "perforce":
        config = PerforcePolicyConfig(discover_client_workspace=True, membership_aware=True)
    elif scheme == "darcs":
        config = DarcsPolicyConfig()
    else:
        config = load_policy_config({"mode": scheme, "membership-aware": True})
        assert not isinstance(config, AutoPolicyConfig)

    client = config.capabilities.client
    assert client is not None
    fallback: Literal["client-missing", "network-disabled"] | None = None
    if "membership_aware" in client.network_features and not runtime.allow_network:
        fallback = "network-disabled"
        message = "Perforce membership requires PolicyRuntime(allow_network=True)"
    elif executable_missing(
        client_program(runtime, client),
        os.environ if runtime.environment is None else runtime.environment,
    ):
        fallback = "client-missing"
        message = client.remedy
    else:
        if isinstance(config, GitNativePolicyConfig):
            git = config.select(root, runtime=runtime).policy
            selected = BackendSelection(mode="auto", policy=GitHybridPolicy(git))
        elif isinstance(config, DarcsPolicyConfig):
            selected = BackendSelection(
                mode="auto",
                policy=DarcsHybridPolicy(
                    root,
                    darcs_executable=runtime.darcs_executable,
                    environment=runtime.environment,
                    initial_excludes=config.initial_excludes,
                    timeout=config.timeout,
                ),
            )
        else:
            selected = config.select(root, runtime=runtime)
        selected.policy.membership_required = required
        return selected
    if required:
        raise IgnoreError(message, operation=fallback, client=client, path=root)
    portable = _select_execution(workspace, root, runtime, "portable")
    return BackendSelection(mode=portable.mode, policy=portable.policy, fallback_reason=fallback)


def discover_policy(
    root: PathInput = ".",
    *,
    membership: MembershipMode | None = None,
    execution: Execution | None = None,
    runtime: PolicyRuntime = DEFAULT_RUNTIME,
) -> PolicySelection:
    """Select a policy for the nearest workspace, preferring tracked-file membership.

    Choose a membership guarantee or an explicit evaluator. Rules-only uses
    portable matching. Preferred membership reports missing clients or disabled
    network access via fallback_reason. Client and workspace errors propagate.
    Required membership also rejects unknown status for regular files.
    """
    return AutoPolicyConfig(execution=execution, membership=membership).select(
        root, runtime=runtime
    )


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
