"""Offline client inventory and explicit, single-policy checks for consuming applications."""

from __future__ import annotations

from dataclasses import dataclass, field
from os import fspath
from pathlib import Path
from shutil import which
from subprocess import TimeoutExpired
from typing import Literal, TypeAlias

from . import IgnoreDecision, IgnoreDiagnostic, IgnoreError, PathInput
from ._schemes.fossil.policy import SQLITE_AVAILABLE, SQLITE_REMEDY
from .breezy import BreezyPolicyConfig
from .darcs import DarcsPolicyConfig
from .discovery import Workspace, discover_workspaces
from .fossil import FossilPolicyConfig
from .git import GitNativePolicyConfig, GitPortablePolicyConfig
from .jujutsu import JujutsuPolicyConfig
from .mercurial import MercurialPolicyConfig
from .perforce import PerforcePolicyConfig
from .sapling import SaplingPolicyConfig
from .selection import PolicyConfig, PolicySelection
from .subversion import SubversionPolicyConfig

__all__ = [
    "BackendStatus",
    "MembershipSupport",
    "PolicyCheck",
    "PolicyFailure",
    "PolicyReady",
    "WorkspaceReport",
    "check_policy",
    "inspect_workspace",
]


MembershipSupport: TypeAlias = Literal["optional", "intrinsic", "none"]


@dataclass(frozen=True, slots=True, kw_only=True)
class BackendStatus:
    """Local prerequisites for a default policy, independent of workspace validity.

    Attributes:
        config: Default configuration suitable for an explicit selection.
        client: Standard executable name, including optional feature clients.
        executable: Location found on the current PATH, if any.
        client_required: Whether default evaluation needs the client.
        diagnostics: Remedies for missing default prerequisites.
        membership: Whether membership can be enabled or affects matching intrinsically.
    """

    config: PolicyConfig
    client: str | None
    executable: Path | None
    client_required: bool
    membership: MembershipSupport
    diagnostics: tuple[IgnoreDiagnostic, ...]

    @property
    def scheme(self) -> str:
        """Return the dialect shared by policy variants."""
        return "git" if self.config.mode.startswith("git-") else self.config.mode

    @property
    def available(self) -> bool:
        """Return whether the default client requirement is satisfied locally."""
        return not self.diagnostics


@dataclass(frozen=True, slots=True, kw_only=True)
class WorkspaceReport:
    """Snapshot of enclosing markers and default client availability for this process."""

    workspaces: tuple[Workspace, ...]
    backends: tuple[BackendStatus, ...]


def _missing_client(name: str | None) -> IgnoreDiagnostic:
    return IgnoreDiagnostic(
        code="client-missing",
        message=f"Install {name or 'the client'} on PATH or configure an absolute executable path.",
        source=name,
        severity="error",
    )


def _status(
    config: PolicyConfig,
    client: PathInput | None,
    *,
    required: bool = False,
    membership: MembershipSupport = "optional",
) -> BackendStatus:
    name = fspath(client) if client is not None else None
    location = which(name) if name else None
    issues: list[IgnoreDiagnostic] = []
    if required and location is None:
        issues.append(_missing_client(name))
    if isinstance(config, FossilPolicyConfig) and not SQLITE_AVAILABLE:
        issues.append(
            IgnoreDiagnostic(code="sqlite-unavailable", message=SQLITE_REMEDY, severity="error")
        )
    return BackendStatus(
        diagnostics=tuple(issues),
        config=config,
        client=name,
        executable=Path(location) if location else None,
        client_required=required,
        membership=membership,
    )


def inspect_workspace(root: PathInput) -> WorkspaceReport:
    """Inspect local markers and PATH without selecting policies or invoking clients.

    This does not test checkout validity, credentials, custom executables or
    optional features. Use check_policy for a specific configured query.
    """
    workspaces = discover_workspaces(root)
    git = GitNativePolicyConfig()
    hg = MercurialPolicyConfig()
    svn = SubversionPolicyConfig()
    p4 = PerforcePolicyConfig()
    fossil = FossilPolicyConfig()
    brz = BreezyPolicyConfig()
    darcs = DarcsPolicyConfig()
    sl = SaplingPolicyConfig()
    jj = JujutsuPolicyConfig()
    return WorkspaceReport(
        workspaces=tuple(workspaces),
        backends=(
            _status(GitPortablePolicyConfig(), None, membership="none"),
            _status(git, git.git_executable, required=True, membership="none"),
            _status(hg, hg.hg_executable),
            _status(svn, svn.svn_executable, required=True),
            _status(p4, p4.p4_executable),
            _status(fossil, fossil.fossil_executable, required=True),
            _status(brz, brz.brz_executable, required=True),
            _status(darcs, darcs.darcs_executable, required=True, membership="intrinsic"),
            _status(sl, sl.sapling_executable),
            _status(jj, jj.jujutsu_executable),
        ),
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class PolicyReady:
    """A successful query with its reusable selection and original rule decision."""

    selection: PolicySelection = field(repr=False)
    decision: IgnoreDecision
    available: Literal[True] = field(default=True, init=False)

    @property
    def diagnostics(self) -> tuple[IgnoreDiagnostic, ...]:
        """Return any nonfatal issues reported by the policy."""
        return self.decision.diagnostics


@dataclass(frozen=True, slots=True, kw_only=True)
class PolicyFailure:
    """A failed selection or query, with the backend operation when known."""

    operation: str | None
    diagnostics: tuple[IgnoreDiagnostic, ...]
    available: Literal[False] = field(default=False, init=False)


PolicyCheck: TypeAlias = PolicyReady | PolicyFailure


def check_policy(root: PathInput, config: PolicyConfig, *, target: PathInput = ".") -> PolicyCheck:
    """Select one policy and explain a single path relative to its root.

    Uses the same clients and permissions as the requested configuration, including
    server access for connected Perforce options. Success covers only this query.
    Inspect selection.fallback_reason and decision.discovery_complete separately.
    """
    try:
        selection = config.select(root)
        return PolicyReady(selection=selection, decision=selection.policy.explain(target))
    except IgnoreError as error:
        operation = error.operation
        cause = error.__cause__
        if isinstance(cause, FileNotFoundError) and operation not in ("read", "parse"):
            diagnostic = _missing_client(cause.filename)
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
    except (ValueError, OSError) as error:
        operation = None
        diagnostic = IgnoreDiagnostic(
            code="invalid-input" if isinstance(error, ValueError) else "filesystem-error",
            message=str(error),
            severity="error",
        )
    return PolicyFailure(operation=operation, diagnostics=(diagnostic,))
