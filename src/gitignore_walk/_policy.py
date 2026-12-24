"""Policy contract, decision records and baseline rules shared by both backends."""

from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from sys import maxsize
from typing import Any, Final, TypeVar

from ._configuration import DEFAULT_INITIAL_EXCLUDES
from ._ignore_file import RegexMatcher
from ._ignore_protocols import GitIgnoreMatch, GitIgnoreMatcher
from ._ignore_types import GitIgnoreFile
from ._paths import PathInput, as_path
from ._validation import validate_line
from .errors import GitIgnoreError

_SpecT = TypeVar("_SpecT")
_INITIAL_SOURCE: Final[str] = "initial Git-ignore exclusions"


@dataclass(frozen=True, slots=True)
class GitIgnoreDecision:
    """Explain one target's effective Git-ignore decision.

    Attributes:
        path: Target converted to a Path. Policy queries supply a resolved path.
        ignored: Whether the effective rule excludes the target.
        source: Origin of the effective rule, or ``None`` when no rule matched.
        pattern: Text of the effective rule, or ``None`` when no rule matched.
        line: One-based line number of the rule, or ``None`` when unavailable.
    """

    path: Path
    ignored: bool
    source: str | None = None
    pattern: str | None = None
    line: int | None = None

    def __init__(
        self,
        path: PathInput,
        ignored: bool,
        source: str | None = None,
        pattern: str | None = None,
        line: int | None = None,
    ) -> None:
        """Accept general path inputs while keeping the frozen path field concrete."""
        if line is not None:
            validate_line(line)
            if source is None:
                raise ValueError("a decision line requires a source")
        object.__setattr__(self, "path", as_path(path))
        object.__setattr__(self, "ignored", ignored)
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "pattern", pattern)
        object.__setattr__(self, "line", line)


@dataclass(frozen=True, slots=True)
class GitIgnoreTraceMatch:
    """One matching rule in an ignore-policy trace.

    Attributes:
        source: Origin of the ignore file containing the rule.
        pattern: Pattern text as written in the ignore file.
        line: One-based source line number.
        ignored: Whether this rule excludes the target.
        effective: Whether this rule determines the final policy decision.
    """

    source: str
    pattern: str
    line: int
    ignored: bool
    effective: bool

    def __post_init__(self) -> None:
        validate_line(self.line)


@dataclass(frozen=True, slots=True)
class GitIgnoreTrace:
    """Effective decision plus matching rules ordered from lowest to highest precedence.

    Attributes:
        decision: Final decision for the target.
        matches: Applicable matching rules in precedence order.
        complete: Whether the backend could enumerate every applicable matching rule.
    """

    decision: GitIgnoreDecision
    matches: tuple[GitIgnoreTraceMatch, ...]
    complete: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "matches", tuple(self.matches))
        decision = self.decision
        if not self.matches:
            if self.complete and (
                decision.ignored or decision.source is not None or decision.pattern is not None
            ):
                raise ValueError("a complete trace requires the rule behind the decision")
            return
        winners = [match for match in self.matches if match.effective]
        if len(winners) != 1:
            raise ValueError("a nonempty trace requires exactly one effective match")
        winner = winners[0]
        if (
            winner.ignored != decision.ignored
            or winner.source != decision.source
            or winner.pattern != decision.pattern
            or winner.line != decision.line
        ):
            raise ValueError("the effective match must agree with the decision")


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
        if not isinstance(targets, PathLike):
            raise
        raise TypeError(message) from error


def validate_batch_size(batch_size: object) -> None:
    if isinstance(batch_size, bool) or not isinstance(batch_size, int):
        raise TypeError("batch_size must be an integer")
    if not 1 <= batch_size <= maxsize:
        raise ValueError(f"batch_size must be between 1 and {maxsize}")


class IgnorePolicy(ABC):
    """Shared interface for portable and Git-backed ignore policies.

    Attributes:
        root: Resolved root that bounds every target handled by the policy.
        matcher: Backend used to parse and evaluate ignore rules.
    """

    def __init__(
        self,
        root: PathInput,
        *,
        initial_excludes: Iterable[str] = DEFAULT_INITIAL_EXCLUDES,
        matcher: GitIgnoreMatcher[_SpecT] | None = None,
    ) -> None:
        """Set the policy root, baseline exclusions, and optional matcher backend."""
        if isinstance(initial_excludes, str):
            raise TypeError(
                "initial_excludes must be an iterable of rules such as ('.git', '*.log')"
            )
        # A policy accepts any backend's compiled spec. Each GitIgnoreFile keeps
        # the parsed value paired with the matcher that produced it.
        self.matcher: GitIgnoreMatcher[Any] = RegexMatcher() if matcher is None else matcher
        self.root: Path = resolve_root(root)
        self._initial_excludes: GitIgnoreFile[Any] = GitIgnoreFile(
            source=_INITIAL_SOURCE,
            spec=self.matcher.parse(initial_excludes, source=_INITIAL_SOURCE),
            matcher=self.matcher,
        )

    @abstractmethod
    def explain(self, target: PathInput) -> GitIgnoreDecision:
        """Explain one target."""

    @abstractmethod
    def iter_explain(
        self, targets: Iterable[PathInput], *, batch_size: int = 256
    ) -> Iterator[GitIgnoreDecision]:
        """Lazily explain targets in input order.

        Implementations may group queries into batches. The built-in policies require
        an integer batch size between 1 and sys.maxsize, excluding booleans.
        """

    def explain_many(self, targets: Iterable[PathInput]) -> list[GitIgnoreDecision]:
        """Explain targets in input order."""
        return list(self.iter_explain(targets))

    def trace(self, target: PathInput) -> GitIgnoreTrace:
        """Return the decision and matching-rule trace for one target.

        Backends that cannot enumerate every matching rule return their winning rule with
        ``complete=False``. A decision without complete rule provenance has no trace match.
        """
        decision = self.explain(target)
        matches = (
            ()
            if decision.source is None or decision.pattern is None or decision.line is None
            else (
                GitIgnoreTraceMatch(
                    source=decision.source,
                    pattern=decision.pattern,
                    line=decision.line,
                    ignored=decision.ignored,
                    effective=True,
                ),
            )
        )
        return GitIgnoreTrace(decision=decision, matches=matches, complete=False)

    def is_ignored(self, target: PathInput) -> bool:
        """Return whether one target is ignored by this policy."""
        return self.explain(target).ignored

    def is_ignored_many(self, targets: Iterable[PathInput]) -> list[bool]:
        """Return ignore decisions in the same order as ``targets``."""
        return [decision.ignored for decision in self.explain_many(targets)]

    def iter_ignored(
        self, targets: Iterable[PathInput], *, batch_size: int = 256
    ) -> Iterator[bool]:
        """Yield ignore decisions lazily in input order, querying bounded batches."""
        return (decision.ignored for decision in self.iter_explain(targets, batch_size=batch_size))

    @abstractmethod
    def resolve_target(self, target: PathInput) -> Path:
        """Resolve a target inside the policy root."""


def resolve_root(root: PathInput) -> Path:
    try:
        root_path = as_path(root).expanduser().resolve()
        if not root_path.is_dir():
            raise ValueError(f"repository root must be a directory: {root_path}")
    except (OSError, RuntimeError) as error:
        raise GitIgnoreError(
            f"unable to resolve Git-ignore path: {error}", operation="resolve", path=root
        ) from error
    return root_path


def decision_from_match(*, path: Path, match: GitIgnoreMatch) -> GitIgnoreDecision:
    return GitIgnoreDecision(
        path=path,
        ignored=match.ignored,
        source=match.source,
        pattern=match.pattern,
        line=match.line,
    )
