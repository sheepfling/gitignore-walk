"""Perforce ignore policies and configuration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Literal

from ._paths import PathInput
from ._schemes.perforce import PerforceIgnoreError, PerforceIgnorePolicy
from ._schemes.perforce.policy import PERFORCE_CLIENT
from .capabilities import BackendCapabilities

__all__ = [
    "PerforceIgnoreError",
    "PerforceIgnorePolicy",
    "PerforcePolicyConfig",
    "PerforcePolicySelection",
]


@dataclass(frozen=True, slots=True)
class PerforcePolicyConfig:
    """Request portable P4IGNORE evaluation within a caller-selected traversal root.

    Attributes:
        p4ignore: Optional semicolon-delimited list overriding ``P4IGNORE`` from the environment.
            When neither is set, the evaluator checks `.p4ignore` and `p4ignore.txt`.
        environment: Optional complete environment replacing the process environment. The current
            evaluator reads ``P4IGNORE`` only unless ``read_client_config`` is enabled.
        read_client_config: Ask the P4 client for effective ``P4IGNORE`` settings at each target.
        discover_client_workspace: Ask a connected P4 client with ``p4 -ztag info`` for its root.
            The caller's root remains the traversal and target boundary.
        client_view_aware: Ask the configured client whether files are mapped in its view when
            walking. Requires ``discover_client_workspace=True``; this does not change P4IGNORE
            decisions or versioned membership. Directories remain traversable because unmapped
            directories can contain mapped descendants.
        membership_aware: Query native have-list and opened-file state to report known membership.
        p4_executable: P4 client used for optional configuration, workspace, and membership
            queries.
        timeout: Maximum duration in seconds for each P4 configuration, workspace, client-view, or
            membership query.
        initial_excludes: Hard walker baseline exclusions, defaulting to none.
    """

    capabilities: ClassVar[BackendCapabilities] = PerforceIgnorePolicy.capabilities
    mode: Literal["perforce"] = field(default="perforce", init=False)
    p4ignore: str | None = None
    environment: Mapping[str, str] | None = field(default=None, repr=False)
    read_client_config: bool = False
    discover_client_workspace: bool = False
    client_view_aware: bool = False
    membership_aware: bool = False
    p4_executable: PathInput = PERFORCE_CLIENT.command
    timeout: float = 30.0
    initial_excludes: Sequence[str] = ()

    def select(self, root: PathInput) -> PerforcePolicySelection:
        """Resolve the policy once for this working tree."""
        return PerforcePolicySelection(
            policy=PerforceIgnorePolicy(
                root,
                environment=self.environment,
                p4ignore=self.p4ignore,
                read_client_config=self.read_client_config,
                discover_client_workspace=self.discover_client_workspace,
                client_view_aware=self.client_view_aware,
                membership_aware=self.membership_aware,
                p4_executable=self.p4_executable,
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
