"""Repository Git-ignore parsing and policy evaluation."""

from __future__ import annotations

# Internal implementation modules share private policy hooks, not public APIs.
# pyright: reportPrivateUsage=false
import os
from abc import abstractmethod
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, ClassVar, Final, Generic, NamedTuple, TypeVar

from ..._environment import EnvVar
from ..._paths import PathInput
from ..._policy import (
    DEFAULT_BATCH_SIZE,
    IgnoreDecision,
    IgnorePolicy,
    IgnoreTrace,
    IgnoreTraceMatch,
    _IgnoreWalkSession,
    nonempty_targets,
    validate_batch_size,
)
from ..._util import is_windows
from ..._validation import reject_single_value
from ...capabilities import BackendCapabilities
from ._ignore_file import DEFAULT_MATCHER, RegexMatcher, match_ignore_entry
from ._ignore_file import match_gitignore_file as _match_loaded_ignore
from ._ignore_loader import load_gitignore as _load_gitignore
from ._ignore_protocols import GitIgnoreMatch, GitIgnoreMatcher
from ._ignore_types import GitIgnoreFile as _LoadedIgnore
from .errors import GitIgnoreError

DEFAULT_INITIAL_EXCLUDES: Final = (".git",)
_Membership = TypeVar("_Membership")


@dataclass(frozen=True, slots=True, kw_only=True)
class GitIndex:
    """Snapshot of Git index entries beneath a resolved scan root.

    Obtain one with GitNativePolicy.read_index(). Paths are absolute. The
    snapshot records index membership, not file existence or commit history.
    """

    root: Path
    paths: frozenset[Path]
    _parents: frozenset[Path] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.root.is_absolute() or ".." in self.root.parts:
            raise ValueError("Git index requires an absolute scan root")
        parents: set[Path] = set()
        for path in self.paths:
            if not path.is_relative_to(self.root) or ".." in path.parts or path == self.root:
                raise ValueError(f"Index entry outside scan root: {path}")
            parent = path.parent
            while parent != self.root and parent not in parents:
                parents.add(parent)
                parent = parent.parent
        object.__setattr__(self, "_parents", frozenset(parents))

    def _annotate(self, decision: IgnoreDecision) -> IgnoreDecision:
        if decision.reason == "baseline-exclusion":
            return decision
        if decision.path in self.paths:
            return replace(decision, membership="versioned")
        if decision.path.is_file():
            return replace(decision, membership="unversioned")
        return decision

    def _can_prune(self, decision: IgnoreDecision) -> bool:
        return decision.ignored and (
            decision.reason == "baseline-exclusion" or decision.path not in self._parents
        )


class _RepositoryMetadata(NamedTuple):
    root: Path
    git_dir: Path
    common_dir: Path


class _GitIgnorePolicyBase(IgnorePolicy):
    """Shared Git-dialect implementation behind portable and native evaluators."""

    def __init__(
        self,
        root: PathInput,
        *,
        initial_excludes: Iterable[str] = DEFAULT_INITIAL_EXCLUDES,
        matcher: GitIgnoreMatcher[Any] | None = None,
    ) -> None:
        reject_single_value(initial_excludes, "initial_excludes")
        self.matcher: GitIgnoreMatcher[Any] = DEFAULT_MATCHER if matcher is None else matcher
        self.root: Path = _resolve_root(root)
        self._initial_excludes: _LoadedIgnore[Any] = _LoadedIgnore(
            source="initial Git-ignore exclusions",
            spec=self.matcher.parse(initial_excludes, source="initial Git-ignore exclusions"),
            matcher=self.matcher,
        )

    @abstractmethod
    def _decisions(
        self, targets: Sequence[Path], snapshot: _IgnoreSnapshot
    ) -> Sequence[IgnoreDecision]:
        """Evaluate targets for one walk session."""

    def _walk_top(self, target: PathInput) -> Path:
        return self.resolve_target(target)

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        """Apply Git's rule that an ignored directory cannot contain an unignored descendant."""
        return decision.ignored

    def _open_walk(self) -> _IgnoreWalkSession:
        return _GitIgnoreWalkSession(self)


class GitPortablePolicy(_GitIgnorePolicyBase):
    """Evaluate repository ignore policy without invoking Git.

    Supply an optional fixed ``index`` snapshot to retain tracked files during walks.
    The policy reads the conventional user-global ignore file when present, a discoverable
    repository ``info/exclude`` file, and applicable repository ``.gitignore`` files. It discovers
    a Git worktree by walking upward from ``root``; it does not need to invoke Git. Git config
    overrides and conditional includes are intentionally outside this portable scope.
    An explicit ``environment`` supplies complete HOME/USERPROFILE and XDG_CONFIG_HOME
    locations for global ignores; omitted values never inherit ambient environment settings.

    ``initial_excludes`` are applied as a hard baseline before those sources and default to
    ``(".git",)``. Supplying a sequence replaces that default; use an empty sequence to remove it.
    A matching baseline exclusion remains ignored regardless of later ignore rules.
    """

    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        scheme="git",
        experimental=False,
        configuration="none",
        case_matching="configurable",
        provenance="line",
        workspace_required=False,
        membership="none",
    )

    def __init__(
        self,
        root: PathInput,
        *,
        initial_excludes: Iterable[str] = DEFAULT_INITIAL_EXCLUDES,
        matcher: GitIgnoreMatcher[Any] | None = None,
        environment: Mapping[str, str] | None = None,
        case_sensitive: bool = True,
        index: GitIndex | None = None,
    ) -> None:
        """Match ASCII case exactly by default. A custom matcher owns its case behavior."""
        if not case_sensitive:
            if matcher is not None:
                raise ValueError("configure case sensitivity on the custom matcher instead")
            matcher = RegexMatcher(case_sensitive=False)
        super().__init__(root, initial_excludes=initial_excludes, matcher=matcher)
        if index is not None and index.root != self.root:
            raise ValueError("Git index and portable policy must use the same root")
        self._index = index
        metadata = _find_repository_metadata(self.root)
        self._repository_root = self.root if metadata is None else metadata.root
        self._repository_excludes = (
            None if metadata is None else metadata.common_dir / "info" / "exclude"
        )
        global_excludes = _default_global_excludes_path(environment)
        self._global_excludes = global_excludes.absolute() if global_excludes is not None else None
        self._allow_symlinked_gitignore = False

    def _read_index(self) -> GitIndex | None:
        return self._index

    def _open_walk(self) -> _IgnoreWalkSession:
        return _GitIgnoreWalkSession(self, self._read_index())

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        """Keep ignored parents of indexed paths open during traversal."""
        if self._index is not None:
            return self._index._can_prune(decision)
        return super().can_prune_ignored_directory(target, decision)

    def explain(self, target: PathInput) -> IgnoreDecision:
        """Return the effective decision and matching policy source for one target."""

        resolved_target = self.resolve_target(target)
        decision = self._match_target(resolved_target, _IgnoreSnapshot())
        index = self._read_index()
        return decision if index is None else index._annotate(decision)

    def trace(self, target: PathInput) -> IgnoreTrace:
        """Return matching source rules and identify the effective overlay."""
        resolved = self.resolve_target(target)
        snapshot = _IgnoreSnapshot()
        relative = resolved.relative_to(self.root).as_posix()
        matches: list[GitIgnoreMatch] = []
        initial = _match_loaded_ignore(
            self._initial_excludes, relative, is_directory=resolved.is_dir(), scope="."
        )
        if initial is not None:
            matches.append(initial)
        matches.extend(
            _gitignore_path_matches(
                root=self._repository_root,
                target=resolved,
                snapshot=snapshot,
                global_excludes=self._global_excludes,
                repository_excludes=self._repository_excludes,
                matcher=self.matcher,
                allow_symlinked_gitignore=self._allow_symlinked_gitignore,
            )
        )
        effective_index = next(
            (
                i
                for i, match in enumerate(matches)
                if match.source == "initial Git-ignore exclusions" and match.ignored
            ),
            len(matches) - 1,
        )
        if matches:
            match = matches[effective_index]
            decision = _decision_from_match(path=resolved, match=match, scheme=self.scheme)
        else:
            decision = IgnoreDecision(
                path=resolved,
                ignored=False,
                scheme=self.scheme,
                reason="no-matching-rule",
                discovery_complete=True,
            )
        trace_matches = tuple(
            IgnoreTraceMatch(
                source=match.source,
                pattern=match.pattern,
                line=match.line,
                ignored=match.ignored,
                effective=index == effective_index,
                scheme=self.scheme,
                scope=match.scope,
                reason=(
                    "baseline-exclusion"
                    if match.source == "initial Git-ignore exclusions"
                    else "matched-rule"
                ),
            )
            for index, match in enumerate(matches)
        )
        membership = self._read_index()
        if membership is not None:
            decision = membership._annotate(decision)
        return IgnoreTrace(decision, trace_matches)

    def iter_explain(
        self, targets: Iterable[PathInput], *, batch_size: int = DEFAULT_BATCH_SIZE
    ) -> Iterator[IgnoreDecision]:
        """Lazily evaluate targets against a shared per-iteration ignore snapshot."""
        validate_batch_size(batch_size)
        iterator = nonempty_targets(targets)
        if iterator is None:
            return
        snapshot = _IgnoreSnapshot()
        index = self._read_index()
        for target in iterator:
            decision = self._match_target(self.resolve_target(target), snapshot)
            yield decision if index is None else index._annotate(decision)

    def _match_target(self, target: Path, snapshot: _IgnoreSnapshot) -> IgnoreDecision:
        """Evaluate a resolved target using an existing per-operation ignore snapshot."""
        relative = target.relative_to(self.root).as_posix()
        initial_match = _match_loaded_ignore(
            self._initial_excludes,
            relative,
            is_directory=target.is_dir(),
            scope=".",
        )
        if initial_match is not None and initial_match.ignored:
            return _decision_from_match(path=target, match=initial_match, scheme=self.scheme)

        policy_match = _gitignore_path_decision(
            root=self._repository_root,
            target=target,
            snapshot=snapshot,
            global_excludes=self._global_excludes,
            repository_excludes=self._repository_excludes,
            matcher=self.matcher,
            allow_symlinked_gitignore=self._allow_symlinked_gitignore,
        )
        if policy_match is not None:
            return _decision_from_match(path=target, match=policy_match, scheme=self.scheme)
        if initial_match is not None:
            return _decision_from_match(path=target, match=initial_match, scheme=self.scheme)
        return IgnoreDecision(
            path=target,
            ignored=False,
            scheme=self.scheme,
            reason="no-matching-rule",
            discovery_complete=True,
        )

    def _decisions(
        self, targets: Sequence[Path], snapshot: _IgnoreSnapshot
    ) -> tuple[IgnoreDecision, ...]:
        return tuple(self._match_target(target, snapshot) for target in targets)

    def _walk_top(self, target: PathInput) -> Path:
        return self.resolve_target(target)

    def resolve_target(self, target: PathInput) -> Path:
        """Resolve a target through symlinks and reject paths outside this policy root."""
        target_path = Path(target).expanduser()
        if not target_path.is_absolute():
            target_path = self.root / target_path
        try:
            target_path = target_path.resolve()
        except (OSError, RuntimeError) as error:
            raise GitIgnoreError(f"unable to resolve Git-ignore target: {error}") from error
        if not target_path.is_relative_to(self.root):
            raise ValueError(f"target must be inside repository root: {target_path}")
        return target_path


def _resolve_root(root: PathInput) -> Path:
    try:
        root_path = Path(root).expanduser().resolve()
        if not root_path.is_dir():
            raise ValueError(f"repository root must be a directory: {root_path}")
    except (OSError, RuntimeError) as error:
        raise GitIgnoreError(f"unable to resolve Git-ignore path: {error}") from error
    return root_path


def _find_repository_metadata(start: Path) -> _RepositoryMetadata | None:
    """Find a worktree marker at ``start`` or an ancestor without invoking Git."""

    for candidate_root in (start, *start.parents):
        marker = candidate_root / ".git"
        if marker.is_dir():
            try:
                git_dir = marker.resolve()
            except (OSError, RuntimeError):
                continue
        elif marker.is_file():
            try:
                marker_line = marker.read_text(encoding="utf-8").splitlines()[0]
            except (OSError, UnicodeError, IndexError):
                continue
            prefix = "gitdir: "
            if not marker_line.startswith(prefix):
                continue
            git_dir = Path(marker_line[len(prefix) :])
            if not git_dir.is_absolute():
                git_dir = candidate_root / git_dir
            try:
                git_dir = git_dir.resolve()
            except (OSError, RuntimeError):
                continue
            if not git_dir.is_dir():
                continue
        else:
            continue

        common_dir_file = git_dir / "commondir"
        if common_dir_file.is_file():
            try:
                common_dir_value = common_dir_file.read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError):
                common_dir_value = ""
            if common_dir_value:
                common_dir = Path(common_dir_value)
                if not common_dir.is_absolute():
                    common_dir = git_dir / common_dir
                try:
                    common_dir = common_dir.resolve()
                except (OSError, RuntimeError):
                    common_dir = git_dir
            else:
                common_dir = git_dir
        else:
            common_dir = git_dir
        return _RepositoryMetadata(candidate_root, git_dir, common_dir)
    return None


def _default_global_excludes_path(environment: Mapping[str, str] | None = None) -> Path | None:
    """Return Git's conventional XDG/home global-ignore path, without reading Git config."""

    if environment is not None:
        if xdg := environment.get(EnvVar.XDG_CONFIG_HOME):
            return Path(xdg) / "git" / "ignore"
        home = environment.get(EnvVar.HOME)
        if is_windows():
            home = home or environment.get(EnvVar.USERPROFILE)
        return Path(home) / ".config" / "git" / "ignore" if home else None
    xdg_config_home = os.environ.get(EnvVar.XDG_CONFIG_HOME)
    if xdg_config_home:
        return Path(xdg_config_home).expanduser() / "git" / "ignore"
    try:
        return Path.home() / ".config" / "git" / "ignore"
    except (OSError, RuntimeError):
        return None


def _new_ignore_specs() -> dict[tuple[Path, bool], _LoadedIgnore[Any] | None]:
    return {}


@dataclass(slots=True)
class _IgnoreSnapshot:
    """One consistent, per-operation view of repository ignore files."""

    specs: dict[tuple[Path, bool], _LoadedIgnore[Any] | None] = field(
        default_factory=_new_ignore_specs
    )

    def load(
        self,
        path: Path,
        *,
        matcher: GitIgnoreMatcher[Any] = DEFAULT_MATCHER,
        allow_symlink: bool = False,
    ) -> _LoadedIgnore[Any] | None:
        key = path, allow_symlink
        if key not in self.specs:
            self.specs[key] = _load_gitignore(
                path,
                matcher=matcher,
                allow_symlink=allow_symlink,
            )
        return self.specs[key]


class _GitIgnoreWalkSession:
    """Bind one walk to a Git-policy snapshot and pruning semantics."""

    def __init__(self, policy: _GitIgnorePolicyBase, index: GitIndex | None = None) -> None:
        self._policy = policy
        self._index = index
        self._snapshot = _IgnoreSnapshot()

    def resolve_target(self, target: PathInput) -> Path:
        return self._policy.resolve_target(target)

    def walk_top(self, target: PathInput) -> Path:
        return self._policy._walk_top(target)

    def explain_many(self, targets: Iterable[PathInput]) -> list[IgnoreDecision]:
        resolved = tuple(self.resolve_target(target) for target in targets)
        decisions = self._policy._decisions(resolved, self._snapshot)
        if self._index is not None:
            return [self._index._annotate(decision) for decision in decisions]
        return list(decisions)

    def should_descend_directory(self, target: Path) -> bool:
        return self._policy.should_descend_directory(target)

    def should_select_file(self, target: Path) -> bool:
        return self._policy.should_select_file(target)

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        if self._index is not None:
            return self._index._can_prune(decision)
        return self._policy.can_prune_ignored_directory(target, decision)


# Imported by the Sapling and Jujutsu adapters as their private walk-session implementation.
class _GitIgnoreMembershipWalkSession(  # pyright: ignore[reportUnusedClass]
    _GitIgnoreWalkSession, Generic[_Membership]
):
    """Add one stable scheme-specific membership snapshot to a Git-dialect walk."""

    def __init__(
        self,
        policy: _GitIgnorePolicyBase,
        membership: _Membership | None,
        annotate: Callable[
            [IgnoreDecision, _Membership | None, str | os.PathLike[str]], IgnoreDecision
        ],
    ) -> None:
        super().__init__(policy)
        self._membership = membership
        self._annotate = annotate

    def explain_many(self, targets: Iterable[str | os.PathLike[str]]) -> list[IgnoreDecision]:
        requested = tuple(targets)
        decisions = super().explain_many(requested)
        return [
            self._annotate(decision, self._membership, target)
            for decision, target in zip(decisions, requested, strict=True)
        ]


def _ancestor_directories(*, root: Path, target: Path) -> tuple[Path, ...]:
    """Return target-parent directories from the repository root outward."""

    directories: list[Path] = []
    current = target.parent
    while current.is_relative_to(root):
        directories.append(current)
        if current == root:
            break
        current = current.parent
    directories.reverse()
    return tuple(directories)


def _gitignore_path_decision(
    *,
    root: Path,
    target: Path,
    snapshot: _IgnoreSnapshot | None = None,
    global_excludes: Path | None = None,
    repository_excludes: Path | None = None,
    matcher: GitIgnoreMatcher[Any] = DEFAULT_MATCHER,
    allow_symlinked_gitignore: bool = False,
) -> GitIgnoreMatch | None:
    """Return the effective ignore match for one target, if ignored."""
    matches = _gitignore_path_matches(
        root=root,
        target=target,
        snapshot=snapshot,
        global_excludes=global_excludes,
        repository_excludes=repository_excludes,
        matcher=matcher,
        allow_symlinked_gitignore=allow_symlinked_gitignore,
    )
    return matches[-1] if matches else None


def _gitignore_path_matches(
    *,
    root: Path,
    target: Path,
    snapshot: _IgnoreSnapshot | None,
    global_excludes: Path | None,
    repository_excludes: Path | None,
    matcher: GitIgnoreMatcher[Any],
    allow_symlinked_gitignore: bool,
) -> list[GitIgnoreMatch]:
    """Collect each applicable source's final matching rule in precedence order."""
    directories = _ancestor_directories(root=root, target=target)
    for index, directory in enumerate(directories):
        if directory == root:
            continue
        # Only a blocking ancestor determines the result for a descendant.
        ancestor_matches = _gitignore_matches_for_path(
            roots=directories[:index],
            path=directory,
            is_directory=True,
            snapshot=snapshot,
            matcher=matcher,
            root=root,
            global_excludes=global_excludes,
            repository_excludes=repository_excludes,
            allow_symlinked_gitignore=allow_symlinked_gitignore,
        )
        if ancestor_matches and ancestor_matches[-1].ignored:
            return ancestor_matches
    return _gitignore_matches_for_path(
        roots=directories,
        path=target,
        is_directory=target.is_dir(),
        snapshot=snapshot,
        matcher=matcher,
        root=root,
        global_excludes=global_excludes,
        repository_excludes=repository_excludes,
        allow_symlinked_gitignore=allow_symlinked_gitignore,
    )


def _gitignore_matches_for_path(
    *,
    roots: Sequence[Path],
    path: Path,
    is_directory: bool,
    snapshot: _IgnoreSnapshot | None,
    root: Path,
    global_excludes: Path | None,
    repository_excludes: Path | None,
    matcher: GitIgnoreMatcher[Any],
    allow_symlinked_gitignore: bool,
) -> list[GitIgnoreMatch]:
    matches: list[GitIgnoreMatch] = []
    relative_to_root = path.relative_to(root).as_posix()
    for exclude_path in (global_excludes, repository_excludes):
        if exclude_path is None:
            continue
        loaded = (
            _load_gitignore(exclude_path, matcher=matcher, allow_symlink=True)
            if snapshot is None
            else snapshot.load(exclude_path, matcher=matcher, allow_symlink=True)
        )
        if loaded is not None:
            matched = match_ignore_entry(
                loaded, relative_to_root, is_directory=is_directory, scope="."
            )
            if matched is not None:
                matches.append(matched)
    for ignore_root in roots:
        loaded = (
            _load_gitignore(
                ignore_root / ".gitignore",
                matcher=matcher,
                allow_symlink=allow_symlinked_gitignore,
            )
            if snapshot is None
            else snapshot.load(
                ignore_root / ".gitignore",
                matcher=matcher,
                allow_symlink=allow_symlinked_gitignore,
            )
        )
        if loaded is not None:
            matched = match_ignore_entry(
                loaded,
                path.relative_to(ignore_root).as_posix(),
                is_directory=is_directory,
                scope=ignore_root.relative_to(root).as_posix() or ".",
            )
            if matched is not None:
                matches.append(matched)
    return matches


def _decision_from_match(
    *, path: Path, match: GitIgnoreMatch, scheme: str = "git"
) -> IgnoreDecision:
    return IgnoreDecision(
        path=path,
        ignored=match.ignored,
        scheme=scheme,
        source=match.source,
        pattern=match.pattern,
        line=match.line,
        scope=match.scope,
        reason=(
            "baseline-exclusion"
            if match.source == "initial Git-ignore exclusions"
            else "matched-rule"
        ),
        discovery_complete=True,
    )
