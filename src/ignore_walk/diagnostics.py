"""Offline client inventory and explicit, single-policy checks for consuming applications."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from shutil import which
from subprocess import TimeoutExpired
from typing import Literal, TypeAlias, get_args

from . import IgnoreDecision, IgnoreDiagnostic, IgnoreError, PathInput
from ._execution import ExecutionModel
from ._schemes.fossil.policy import SQLITE_AVAILABLE, SQLITE_REMEDY
from .capabilities import BackendCapabilities, ClientRequirement, MembershipSupport
from .discovery import Workspace, WorkspaceDiscoveryError, discover_workspaces
from .git import GitPreferNativePolicyConfig
from .runtime import DEFAULT_RUNTIME, PolicyRuntime
from .selection import (
    AutoPolicyConfig,
    ExplicitPolicyConfig,
    PolicyConfig,
    PolicySelection,
    load_policy_config,
)

__all__ = [
    "BackendStatus",
    "ClientStatus",
    "MembershipSupport",
    "PolicyCheck",
    "PolicyFailure",
    "PolicyReady",
    "WorkspaceReport",
    "check_policy",
    "inspect_workspace",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class ClientStatus:
    """One native requirement and the executable found on the current PATH."""

    requirement: ClientRequirement
    executable: Path | None


@dataclass(frozen=True, slots=True, kw_only=True)
class BackendStatus:
    """Local prerequisites for a default policy, independent of workspace validity.

    Attributes:
        config: Default configuration suitable for an explicit selection.
        clients: Required and optional executables, including secondary clients.
        diagnostics: Remedies for missing default prerequisites.
    """

    config: ExplicitPolicyConfig
    clients: tuple[ClientStatus, ...]
    diagnostics: tuple[IgnoreDiagnostic, ...]

    @property
    def capabilities(self) -> BackendCapabilities:
        """Return the backend's supported behavior regardless of installed clients."""
        return self.config.capabilities

    @property
    def scheme(self) -> str:
        """Return the dialect shared by policy variants."""
        return self.capabilities.scheme

    @property
    def membership(self) -> MembershipSupport:
        """Return the backend's membership support."""
        return self.capabilities.membership

    @property
    def client(self) -> str | None:
        """Return the primary command name, if any."""
        client = self.capabilities.client
        return client.command if client else None

    @property
    def client_required(self) -> bool:
        """Return whether default matching needs the primary command."""
        client = self.capabilities.client
        return client is not None and client.required

    @property
    def executable(self) -> Path | None:
        """Return the primary client's location when installed."""
        for status in self.clients:
            if status.requirement == self.capabilities.client:
                return status.executable
        return None

    @property
    def available(self) -> bool:
        """Return whether the default client requirement is satisfied locally."""
        return not self.diagnostics


@dataclass(frozen=True, slots=True, kw_only=True)
class WorkspaceReport:
    """Snapshot of enclosing markers and default client availability for this process."""

    workspaces: tuple[Workspace, ...]
    backends: tuple[BackendStatus, ...]


def _missing_client(client: ClientRequirement, attempted: str | None = None) -> IgnoreDiagnostic:
    return IgnoreDiagnostic(
        code="client-missing",
        message=f"{client.purpose}. {client.remedy}",
        source=attempted or client.command,
        severity="error",
    )


def _status(config: ExplicitPolicyConfig) -> BackendStatus:
    issues: list[IgnoreDiagnostic] = []
    clients: list[ClientStatus] = []
    for requirement in config.capabilities.clients:
        location = which(requirement.command)
        clients.append(
            ClientStatus(requirement=requirement, executable=Path(location) if location else None)
        )
        if requirement.required and location is None:
            issues.append(_missing_client(requirement))
    if (
        config.capabilities.scheme == "fossil"
        and config.capabilities.matching == "local"
        and not SQLITE_AVAILABLE
    ):
        issues.append(
            IgnoreDiagnostic(code="sqlite-unavailable", message=SQLITE_REMEDY, severity="error")
        )
    return BackendStatus(config=config, clients=tuple(clients), diagnostics=tuple(issues))


def inspect_workspace(root: PathInput) -> WorkspaceReport:
    """Inspect local markers and PATH without selecting policies or invoking clients.

    This does not test checkout validity, credentials, custom executables or
    optional features. Use check_policy for a specific configured query.
    """
    workspaces = discover_workspaces(root)
    # The union owns the built-in list. Prefer-native is a selection strategy.
    backends: list[BackendStatus] = []
    for config_type in get_args(ExplicitPolicyConfig):
        if config_type is GitPreferNativePolicyConfig:
            continue
        if issubclass(config_type, ExecutionModel):
            for mode in get_args(config_type.model_fields["mode"].annotation):
                if not mode.endswith("-prefer-native"):
                    config = load_policy_config({"mode": mode})
                    assert not isinstance(config, AutoPolicyConfig)
                    backends.append(_status(config))
        else:
            backends.append(_status(config_type()))
    return WorkspaceReport(workspaces=tuple(workspaces), backends=tuple(backends))


@dataclass(frozen=True, slots=True, kw_only=True)
class PolicyReady:
    """A successful query with its reusable selection and original rule decision."""

    selection: PolicySelection = field(repr=False)
    decision: IgnoreDecision
    available: Literal[True] = field(default=True, init=False)

    @property
    def diagnostics(self) -> tuple[IgnoreDiagnostic, ...]:
        """Return any nonfatal issues reported by the policy."""
        reason = self.selection.fallback_reason
        if reason in ("client-missing", "network-disabled"):
            return (
                *self.decision.diagnostics,
                IgnoreDiagnostic(
                    code=reason,
                    message="Using portable rules without tracked-file membership.",
                    source=self.selection.policy.scheme,
                ),
            )
        return self.decision.diagnostics


@dataclass(frozen=True, slots=True, kw_only=True)
class PolicyFailure:
    """A failed selection or query, with the backend operation when known."""

    operation: str | None
    client: ClientRequirement | None = None
    diagnostics: tuple[IgnoreDiagnostic, ...]
    available: Literal[False] = field(default=False, init=False)


PolicyCheck: TypeAlias = PolicyReady | PolicyFailure


def check_policy(
    root: PathInput,
    config: PolicyConfig,
    *,
    runtime: PolicyRuntime = DEFAULT_RUNTIME,
    target: PathInput = ".",
) -> PolicyCheck:
    """Select one policy and explain a single path relative to its root.

    Uses the same clients and permissions as the requested configuration, including
    server access for connected Perforce options. Success covers only this query.
    Inspect selection.fallback_reason and decision.discovery_complete separately.
    """
    client = None
    try:
        selection = config.select(root, runtime=runtime)
        decision = selection.policy.explain(target)
        if (
            isinstance(config, AutoPolicyConfig)
            and config.execution is None
            and config.membership in (None, "prefer-membership")
            and selection.fallback_reason is None
            and decision.membership is None
            and decision.reason not in ("baseline-exclusion", "built-in-exclusion")
            and decision.path.is_file()
        ):
            issue = IgnoreDiagnostic(
                code="membership-unknown",
                message="The client did not report membership. This file follows ignore rules.",
                source=str(decision.path),
            )
            decision = replace(decision, diagnostics=(*decision.diagnostics, issue))
        return PolicyReady(selection=selection, decision=decision)
    except IgnoreError as error:
        operation = error.operation
        cause = error.__cause__
        client = error.client
        if operation in ("membership-unknown", "client-missing", "network-disabled"):
            diagnostic = IgnoreDiagnostic(
                code=operation, message=str(error), source=error.path, severity="error"
            )
        elif isinstance(cause, FileNotFoundError) and client is not None:
            diagnostic = _missing_client(client, cause.filename)
        elif isinstance(cause, TimeoutExpired):
            diagnostic = IgnoreDiagnostic(
                code="client-timeout",
                message="Check the client and its timeout setting.",
                severity="error",
            )
        elif operation == "sqlite3":
            diagnostic = IgnoreDiagnostic(
                code="sqlite-unavailable", message=str(error), severity="error"
            )
        else:
            # Native stderr can include credentials or other private configuration.
            diagnostic = IgnoreDiagnostic(
                code="policy-error",
                message="Check the workspace root, rule sources and client configuration.",
                source=error.source or error.path,
                severity="error",
            )
    except WorkspaceDiscoveryError as error:
        operation = "discovery"
        diagnostic = IgnoreDiagnostic(
            code="ambiguous-workspace" if error.candidates else "workspace-not-found",
            message=str(error),
            severity="error",
        )
    except (ValueError, OSError) as error:
        operation = None
        diagnostic = IgnoreDiagnostic(
            code="invalid-input" if isinstance(error, ValueError) else "filesystem-error",
            message=str(error),
            severity="error",
        )
    return PolicyFailure(client=client, operation=operation, diagnostics=(diagnostic,))
