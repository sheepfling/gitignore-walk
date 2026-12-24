"""Perforce ignore policies and configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, ClassVar, Literal

from pydantic import Field, model_validator
from typing_extensions import Self

from ._config import InitialExcludes, MembershipAware, PolicyModel, Timeout
from ._paths import PathInput
from ._schemes.perforce import PerforceIgnoreError, PerforceIgnorePolicy
from ._schemes.perforce.policy import validate_client_view
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

__all__ = [
    "PerforceIgnoreError",
    "PerforceIgnorePolicy",
    "PerforcePolicyConfig",
    "PerforcePolicySelection",
]


class PerforcePolicyConfig(PolicyModel):
    """Request portable P4IGNORE evaluation within a caller-selected traversal root."""

    capabilities: ClassVar[BackendCapabilities] = PerforceIgnorePolicy.capabilities
    mode: Annotated[
        Literal["perforce"], Field(description="Select this ignore policy by its stable mode name.")
    ] = "perforce"
    p4ignore: Annotated[
        str | None, Field(description="Semicolon-separated list overriding the P4IGNORE setting.")
    ] = None
    read_client_config: Annotated[
        bool, Field(description="Read effective ignore settings from the native client.")
    ] = False
    discover_client_workspace: Annotated[
        bool, Field(description="Query the connected Perforce client for its workspace root.")
    ] = False
    client_view_aware: Annotated[
        bool, Field(description="Restrict walked files to the discovered Perforce client view.")
    ] = False
    membership_aware: MembershipAware = False
    timeout: Timeout = 30.0
    initial_excludes: InitialExcludes = ()

    @model_validator(mode="after")
    def _validate_view(self) -> Self:
        validate_client_view(
            client_view_aware=self.client_view_aware,
            discover_client_workspace=self.discover_client_workspace,
        )
        return self

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> PerforcePolicySelection:
        """Select a policy, requiring runtime network permission for connected queries."""
        if (self.discover_client_workspace or self.membership_aware) and not runtime.allow_network:
            raise ValueError("Connected Perforce queries require PolicyRuntime(allow_network=True)")
        return PerforcePolicySelection(
            policy=PerforceIgnorePolicy(
                root,
                environment=runtime.environment,
                p4ignore=self.p4ignore,
                read_client_config=self.read_client_config,
                discover_client_workspace=self.discover_client_workspace,
                client_view_aware=self.client_view_aware,
                membership_aware=self.membership_aware,
                p4_executable=runtime.p4_executable,
                timeout=self.timeout,
                initial_excludes=self.initial_excludes,
            )
        )


@dataclass(frozen=True, slots=True)
class PerforcePolicySelection:
    """Selection of the portable P4IGNORE evaluator.

    Attributes:
        mode: Always ``"perforce"`` for this scheme selection.
        backend: The local Python P4IGNORE evaluator.
        policy: Policy used for queries and traversal.
        fallback_reason: Always ``None``; there is no cross-scheme fallback.
    """

    mode: Literal["perforce"] = field(default="perforce", init=False)
    backend: Literal["perforce-python"] = field(default="perforce-python", init=False)
    policy: PerforceIgnorePolicy
    fallback_reason: None = field(default=None, init=False)
