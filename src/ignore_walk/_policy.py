"""Scheme-neutral decision models and policy interface."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from itertools import chain
from pathlib import Path
from sys import maxsize
from typing import ClassVar, Final, Literal, NamedTuple, Protocol, TypeAlias

from ._paths import PathInput
from .capabilities import BackendCapabilities
from .errors import IgnoreError

TrackingSelection: TypeAlias = Literal["tracked", "untracked", "tracked-ignored"]

DEFAULT_BATCH_SIZE: Final[int] = 256


@dataclass(frozen=True, slots=True)
class IgnoreDiagnostic:
    """A non-fatal discovery or evaluation diagnostic attached to a decision.

    Attributes:
        code: Stable, policy-defined diagnostic identifier.
        message: Human-readable description of the issue.
        source: Source associated with the diagnostic, when known.
        severity: Diagnostic importance, independent of whether the decision is ignored.
    """

    code: str
    message: str
    source: str | None = None
    severity: Literal["info", "warning", "error"] = "warning"


@dataclass(frozen=True, slots=True)
class IgnoreDecision:
    """Explain one target's effective ignore decision.

    Attributes:
        path: Resolved target path.
        ignored: Whether the effective rule excludes the target.
        scheme: Stable identifier of the ignore dialect, when known.
        source: Identifier for the file, property, or configuration containing the rule.
        pattern: Matched rule text or expression, or ``None`` when no rule matched.
        line: One-based source line when available; property-based rules may omit it.
        property_name: Name of a property that supplied the rule, when applicable.
        scope: Effective source scope, when the policy can represent it.
        reason: Policy-defined reason for the decision, such as ``matched-rule``.
        discovery_complete: Whether the policy found all applicable ignore sources.
        diagnostics: Non-fatal discovery or evaluation issues.
        membership: Known version-control membership, independent of ``ignored``. ``None`` means
            the policy did not query or could not determine membership.
    """

    path: Path
    ignored: bool
    scheme: str = field(kw_only=True)
    source: str | None = None
    pattern: str | None = None
    line: int | None = None
    property_name: str | None = None
    scope: str | None = None
    reason: str | None = None
    discovery_complete: bool = field(kw_only=True)
    diagnostics: tuple[IgnoreDiagnostic, ...] = ()
    membership: Literal["versioned", "unversioned"] | None = None

    @property
    def tracked_ignored(self) -> bool | None:
        """Report whether a versioned path matches a rule, or None for unknown membership."""
        if self.membership is None:
            return None
        return self.membership == "versioned" and self.ignored

    def matches_tracking(self, selection: TrackingSelection) -> bool:
        """Match a tracking query or raise IgnoreError when membership is unknown."""
        if self.membership is None:
            raise IgnoreError(
                f"{self.scheme} did not report membership for {self.path}",
                operation="membership-unknown",
                path=self.path,
            )
        if selection == "tracked-ignored":
            return self.tracked_ignored is True
        if selection == "tracked":
            return self.membership == "versioned"
        if selection == "untracked":
            return self.membership == "unversioned"
        raise ValueError(f"Unknown tracking selection {selection!r}")

    @property
    def ignored_for_walk(self) -> bool:
        """Apply membership to traversal without altering the rule match."""
        return self.ignored and self.membership != "versioned"


@dataclass(frozen=True, slots=True)
class IgnoreTraceMatch:
    """One matching rule in an ignore-policy trace.

    Attributes:
        source: Identifier for the file, property, or configuration containing the rule.
        pattern: Rule text or expression as represented by the policy.
        line: One-based source line when available; property-based rules may omit it.
        scheme: Stable identifier of the ignore dialect, when known.
        property_name: Name of a property that supplied the rule, when applicable.
        scope: Effective source scope, when the policy can represent it.
        reason: Policy-defined reason this rule affected the result.
        ignored: Whether this rule excludes the target.
        effective: Whether this rule determines the final policy decision.
    """

    source: str
    pattern: str
    line: int | None
    ignored: bool
    effective: bool
    scheme: str = field(kw_only=True)
    property_name: str | None = None
    scope: str | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class IgnoreTrace:
    """Effective decision plus matching rules ordered by precedence.

    Attributes:
        decision: Final decision for the target.
        matches: Applicable matching rules in precedence order.
        complete: Whether the backend could enumerate every applicable matching rule.
    """

    decision: IgnoreDecision
    matches: tuple[IgnoreTraceMatch, ...]
    complete: bool = True


class IgnoreWalkEntry(NamedTuple):
    """One ``os.walk``-style row with names for each returned value.

    Attributes:
        directory: Directory represented by this row.
        dir_names: Traversal candidates, mutable for top-down pruning. A policy may include
            ignored directories here when it cannot safely prune them.
        file_names: File names selected by the walk's policy.
    """

    directory: Path
    dir_names: list[str]
    file_names: list[str]


def iter_targets(targets: Iterable[PathInput]) -> Iterator[PathInput]:
    """Reject a single path without consuming or materializing a batch."""
    message = "pass targets as an iterable such as [path], or use explain() or is_ignored()"
    if isinstance(targets, bytes):
        raise TypeError('pass targets as text paths, for example ["debug.log"]')
    if isinstance(targets, str):
        raise TypeError(message)
    try:
        return iter(targets)
    except TypeError as error:
        if not isinstance(targets, os.PathLike):
            raise
        raise TypeError(message) from error


def nonempty_targets(targets: Iterable[PathInput]) -> Iterator[PathInput] | None:
    """Check for work before loading native snapshots without materializing a stream."""
    iterator = iter_targets(targets)
    try:
        first = next(iterator)
    except StopIteration:
        return None
    return chain((first,), iterator)


def validate_batch_size(batch_size: object) -> None:
    if isinstance(batch_size, bool) or not isinstance(batch_size, int):
        raise TypeError("batch_size must be an integer")
    if not 1 <= batch_size <= maxsize:
        raise ValueError(f"batch_size must be between 1 and {maxsize}")


class _IgnoreWalkSession(Protocol):
    """One walk's policy evaluation and safe-pruning operations."""

    def resolve_target(self, target: PathInput) -> Path: ...

    def walk_top(self, target: PathInput) -> Path: ...

    def explain_many(self, targets: Iterable[PathInput]) -> list[IgnoreDecision]: ...

    def should_descend_directory(self, target: Path) -> bool: ...

    def should_select_file(self, target: Path) -> bool: ...

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool: ...


class _DefaultIgnoreWalkSession:
    """Live, conservative session used by policies without a snapshot implementation."""

    def __init__(self, policy: IgnorePolicy) -> None:
        self._policy = policy

    def resolve_target(self, target: PathInput) -> Path:
        return self._policy.resolve_target(target)

    def walk_top(self, target: PathInput) -> Path:
        return self.resolve_target(target)

    def explain_many(self, targets: Iterable[PathInput]) -> list[IgnoreDecision]:
        return self._policy.explain_many(targets)

    def should_descend_directory(self, target: Path) -> bool:
        return self._policy.should_descend_directory(target)

    def should_select_file(self, target: Path) -> bool:
        return self._policy.should_select_file(target)

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        return self._policy.can_prune_ignored_directory(target, decision)


class IgnorePolicy(ABC):
    """Scheme-neutral interface for policies used by :class:`IgnoreWalker`.

    Subclasses provide target resolution and decision evaluation. The default walk session uses
    live decisions and conservatively descends into ignored directories unless the policy confirms
    pruning is safe.

    Attributes:
        root: Resolved root that bounds every target handled by the policy.
        scheme: Stable identifier for the ignore dialect implemented by the policy.
        capabilities: Supported behavior and client requirements of the active backend.
        membership_required: Reject unknown membership for in-scope regular files.
    """

    root: Path
    capabilities: ClassVar[BackendCapabilities]
    membership_required: bool = False

    def _check_membership(
        self, path: Path, value: Literal["versioned", "unversioned"] | None
    ) -> None:
        if self.membership_required and value is None and path.is_file():
            raise IgnoreError(
                f"{self.scheme} did not report membership for {path}",
                operation="membership-unknown",
                path=path,
            )

    @property
    def scheme(self) -> str:
        """Return the stable identifier for this policy's ignore dialect."""
        return self.capabilities.scheme

    @abstractmethod
    def explain(self, target: PathInput) -> IgnoreDecision:
        """Explain one target."""

    @abstractmethod
    def iter_explain(
        self, targets: Iterable[PathInput], *, batch_size: int = DEFAULT_BATCH_SIZE
    ) -> Iterator[IgnoreDecision]:
        """Lazily explain targets in input order."""

    @abstractmethod
    def resolve_target(self, target: PathInput) -> Path:
        """Resolve a target according to this policy's path rules."""

    def explain_many(self, targets: Iterable[PathInput]) -> list[IgnoreDecision]:
        """Explain targets in input order."""
        return list(self.iter_explain(targets))

    def should_descend_directory(self, target: Path) -> bool:
        """Return whether traversal may enter a directory, independent of ignore rules.

        Policies can use this hook for workspace boundaries or other traversal barriers that are
        not represented by an ignored decision. The default permits descent.
        """
        del target
        return True

    def should_select_file(self, target: Path) -> bool:
        """Return whether a regular file belongs in this policy's walk scope.

        This scope check is independent of ignore matching and version-control membership. Policies
        may use it for native workspace boundaries, such as client-view exclusions. The default
        keeps every regular file eligible for the caller-selected walk.
        """
        del target
        return True

    def trace(self, target: PathInput) -> IgnoreTrace:
        """Return the decision and matching-rule trace for one target.

        Policies that cannot enumerate every matching rule return their winning rule with
        ``complete=False``.
        """
        decision = self.explain(target)
        matches = (
            ()
            if decision.source is None
            else (
                IgnoreTraceMatch(
                    source=decision.source,
                    pattern=decision.pattern or "",
                    line=decision.line,
                    ignored=decision.ignored,
                    effective=True,
                    scheme=decision.scheme,
                    property_name=decision.property_name,
                    scope=decision.scope,
                    reason=decision.reason,
                ),
            )
        )
        return IgnoreTrace(decision=decision, matches=matches, complete=False)

    def is_ignored(self, target: PathInput) -> bool:
        """Return whether one target is ignored by this policy."""
        return self.explain(target).ignored

    def is_ignored_many(self, targets: Iterable[PathInput]) -> list[bool]:
        """Return ignore decisions in the same order as ``targets``."""
        return [decision.ignored for decision in self.explain_many(targets)]

    def iter_ignored(
        self, targets: Iterable[PathInput], *, batch_size: int = DEFAULT_BATCH_SIZE
    ) -> Iterator[bool]:
        """Yield ignore decisions lazily in input order, querying bounded batches."""
        return (decision.ignored for decision in self.iter_explain(targets, batch_size=batch_size))

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        """Return whether an ignored directory can be skipped without missing included descendants.

        The conservative default is ``False``. Implementations should return ``True`` only when
        their rule semantics guarantee that no descendant can be included by a more specific rule.
        """
        return False

    def _open_walk(self) -> _IgnoreWalkSession:
        """Create the policy evaluation session used for one traversal."""
        return _DefaultIgnoreWalkSession(self)
