"""Repository Git-ignore parsing and policy evaluation."""

import os
import stat
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from errno import ENOTDIR
from itertools import chain, islice
from os import strerror
from pathlib import Path
from typing import Generic, Literal, NamedTuple, TypeAlias, TypeVar, get_args

from ._ignore_file import match_gitignore_file, match_ignore_entry
from ._ignore_loader import load_gitignore
from ._ignore_protocols import GitIgnoreMatch, GitIgnoreMatcher
from ._ignore_types import GitIgnoreFile
from ._paths import PathInput, as_path
from ._policy import (
    DEFAULT_INITIAL_EXCLUDES,
    GitIgnoreDecision,
    GitIgnoreTrace,
    GitIgnoreTraceMatch,
    IgnorePolicy,
    decision_from_match,
    resolve_root,
    validate_batch_size,
    validate_targets,
)
from .environment import EnvVar
from .errors import GitIgnoreError

_SpecT = TypeVar("_SpecT")
_EntryT = TypeVar("_EntryT", bound="GitIgnoreWalkEntry")
WalkSelection: TypeAlias = Literal["included", "ignored", "all"]


class _WalkEntry(NamedTuple):
    directory: Path
    dir_names: list[str]
    file_names: list[str]


class GitIgnoreWalkEntry(_WalkEntry):
    """One ``os.walk``-style row with names for each returned value.

    Attributes:
        directory: Directory represented by this row.
        dir_names: Included child directory names, mutable for top-down pruning.
        file_names: File names selected by the walk's policy.
    """

    __slots__ = ()

    def __new__(
        cls: type[_EntryT], directory: PathInput, dir_names: list[str], file_names: list[str]
    ) -> _EntryT:
        """Normalize the directory and preserve the caller's mutable pruning list."""
        return _WalkEntry.__new__(cls, as_path(directory), dir_names, file_names)


@dataclass(frozen=True, slots=True, kw_only=True)
class _RepositoryMetadata:
    root: Path
    common_dir: Path


@dataclass(frozen=True, slots=True, kw_only=True)
class _IgnoreSourceKey:
    path: Path
    allow_symlink: bool


@dataclass(slots=True, kw_only=True)
class _IgnoreSnapshot(Generic[_SpecT]):
    """Cache only specs compiled by this operation's matcher."""

    matcher: GitIgnoreMatcher[_SpecT]
    specs: dict[_IgnoreSourceKey, GitIgnoreFile[_SpecT] | None] = field(
        default_factory=dict[_IgnoreSourceKey, GitIgnoreFile[_SpecT] | None], init=False
    )

    def load(
        self,
        path: Path,
        *,
        allow_symlink: bool = False,
    ) -> GitIgnoreFile[_SpecT] | None:
        key = _IgnoreSourceKey(path=path, allow_symlink=allow_symlink)
        if key not in self.specs:
            self.specs[key] = load_gitignore(
                path,
                matcher=self.matcher,
                allow_symlink=allow_symlink,
            )
        return self.specs[key]


class GitIgnorePolicy(IgnorePolicy):
    """Evaluate repository ignore policy without invoking Git.

    The policy reads the conventional user-global ignore file when present, a discoverable
    repository ``info/exclude`` file, and applicable repository ``.gitignore`` files. It discovers
    a Git worktree by walking upward from ``root``; it does not need to invoke Git. Git config
    overrides and conditional includes are intentionally outside this portable scope.

    ``initial_excludes`` are applied as a hard baseline before those sources and default to
    ``(".git",)``. An iterable replaces that default. Pass an empty iterable to remove it.
    A matching baseline exclusion remains ignored regardless of later ignore rules.
    """

    def __init__(
        self,
        root: PathInput,
        *,
        initial_excludes: Iterable[str] = DEFAULT_INITIAL_EXCLUDES,
        matcher: GitIgnoreMatcher[_SpecT] | None = None,
    ) -> None:
        """Create a portable policy rooted at ``root`` with optional baseline rules and matcher."""
        super().__init__(root, initial_excludes=initial_excludes, matcher=matcher)
        metadata = _find_repository_metadata(self.root)
        self._repository_root = self.root if metadata is None else metadata.root
        self._repository_excludes = (
            None if metadata is None else metadata.common_dir / "info" / "exclude"
        )
        self._global_excludes = _default_global_excludes_path()

    def explain(self, target: PathInput) -> GitIgnoreDecision:
        """Return the effective decision and matching policy source for one target."""
        resolved_target = self.resolve_target(target)
        return self._decision(
            target=resolved_target, snapshot=_IgnoreSnapshot(matcher=self.matcher)
        )

    def trace(self, target: PathInput) -> GitIgnoreTrace:
        """Return matching rules by source, marking the rule that determines inclusion."""
        resolved = self.resolve_target(target)
        snapshot = _IgnoreSnapshot(matcher=self.matcher)
        relative = resolved.relative_to(self.root).as_posix()
        initial = match_gitignore_file(
            self._initial_excludes, relative, is_directory=resolved.is_dir()
        )
        matches = _gitignore_path_matches(
            root=self._repository_root,
            target=resolved,
            snapshot=snapshot,
            global_excludes=self._global_excludes,
            repository_excludes=self._repository_excludes,
        )
        if initial is not None:
            matches.insert(0, initial)
        effective_index = 0 if initial is not None and initial.ignored else len(matches) - 1
        if matches:
            match = matches[effective_index]
            decision = decision_from_match(path=resolved, match=match)
        else:
            decision = GitIgnoreDecision(path=resolved, ignored=False)
        trace_matches = tuple(
            GitIgnoreTraceMatch(
                source=match.source,
                pattern=match.pattern,
                line=match.line,
                ignored=match.ignored,
                effective=index == effective_index,
            )
            for index, match in enumerate(matches)
        )
        return GitIgnoreTrace(decision=decision, matches=trace_matches)

    def iter_explain(
        self, targets: Iterable[PathInput], *, batch_size: int = 256
    ) -> Iterator[GitIgnoreDecision]:
        """Lazily evaluate targets against a shared per-iteration ignore snapshot."""
        validate_targets(targets)
        validate_batch_size(batch_size)
        snapshot = _IgnoreSnapshot(matcher=self.matcher)
        yield from (
            self._decision(target=self.resolve_target(target), snapshot=snapshot)
            for target in targets
        )

    def _decision(self, *, target: Path, snapshot: _IgnoreSnapshot[_SpecT]) -> GitIgnoreDecision:
        """Evaluate a resolved target using an existing per-operation ignore snapshot."""
        relative = target.relative_to(self.root).as_posix()
        initial_match = match_gitignore_file(
            self._initial_excludes,
            relative,
            is_directory=target.is_dir(),
        )
        if initial_match is not None and initial_match.ignored:
            return decision_from_match(path=target, match=initial_match)

        matches = _gitignore_path_matches(
            root=self._repository_root,
            target=target,
            snapshot=snapshot,
            global_excludes=self._global_excludes,
            repository_excludes=self._repository_excludes,
        )
        if matches:
            return decision_from_match(path=target, match=matches[-1])
        if initial_match is not None:
            return decision_from_match(path=target, match=initial_match)
        return GitIgnoreDecision(path=target, ignored=False)

    def resolve_target(self, target: PathInput) -> Path:
        """Resolve a target through symlinks and reject paths outside this policy root."""
        target_path = as_path(target).expanduser()
        if not target_path.is_absolute():
            target_path = self.root / target_path
        try:
            target_path = target_path.resolve()
        except (OSError, RuntimeError) as error:
            raise GitIgnoreError(
                f"unable to resolve Git-ignore target: {error}",
                operation="resolve",
                path=target_path,
            ) from error
        if not target_path.is_relative_to(self.root):
            raise ValueError(f"target must be inside repository root: {target_path}")
        return target_path


class GitIgnoreWalker:
    """Traverse a root using the supplied policy or an automatically created portable policy.

    Attributes:
        root: Resolved traversal root.
        policy: Policy used to decide which entries are ignored.
    """

    def __init__(
        self,
        root: PathInput,
        *,
        policy: IgnorePolicy | None = None,
        initial_excludes: Iterable[str] | None = None,
        matcher: GitIgnoreMatcher[_SpecT] | None = None,
    ) -> None:
        """Bind a root to a policy, or create a portable policy for that root."""
        resolved_root = resolve_root(root)
        if policy is not None and (matcher is not None or initial_excludes is not None):
            raise ValueError("configure matcher and initial_excludes on the supplied policy")
        if policy is None:
            policy = GitIgnorePolicy(
                resolved_root,
                initial_excludes=(
                    DEFAULT_INITIAL_EXCLUDES if initial_excludes is None else initial_excludes
                ),
                matcher=matcher,
            )
        self.policy: IgnorePolicy = policy
        if self.policy.root != resolved_root:
            raise ValueError("GitIgnoreWalker policy must use the same repository root")
        self.root: Path = resolved_root

    def iter_files(
        self,
        top: PathInput | None = None,
        *,
        topdown: bool = True,
        onerror: Callable[[OSError], object] | None = None,
        selection: WalkSelection = "included",
    ) -> Iterator[Path]:
        """Yield files from `walk` without exposing directory lists."""
        for row in self.walk(
            top,
            topdown=topdown,
            onerror=onerror,
            selection=selection,
        ):
            yield from (row.directory / filename for filename in row.file_names)

    def walk(
        self,
        top: PathInput | None = None,
        *,
        topdown: bool = True,
        onerror: Callable[[OSError], object] | None = None,
        selection: WalkSelection = "included",
    ) -> Iterator[GitIgnoreWalkEntry]:
        """Walk regular repository entries with an ``os.walk``-style result.

        Select included entries by default, ignored entries with ``selection="ignored"``, or both
        with ``selection="all"``. Symlinks and special files are always omitted. An ignored-only
        walk still traverses unignored directories to find ignored descendants.

        Raises:
            ValueError: The selection is unknown or the start is outside the policy root.
            OSError: The start is invalid and no error callback handles the failure.
            GitIgnoreError: Matching or inspecting a discovered entry fails.
        """
        if selection not in get_args(WalkSelection):
            raise ValueError(f"unknown walk selection: {selection!r}")
        ignored = None if selection == "all" else selection == "ignored"
        top_path = self.policy.resolve_target(self.root if top is None else top)
        # Portable resolution follows an explicitly supplied link. Native resolution
        # preserves it, and traversal must never descend through an unresolved link.
        try:
            mode = top_path.stat(follow_symlinks=False).st_mode
            if stat.S_ISLNK(mode):
                raise ValueError(f"{type(self.policy).__name__} walks cannot start at a symlink")
            if not stat.S_ISDIR(mode):
                raise NotADirectoryError(ENOTDIR, strerror(ENOTDIR), str(top_path))
        except OSError as error:
            if onerror is None:
                raise
            onerror(error)
            return
        policy = self.policy
        if isinstance(policy, GitIgnorePolicy):
            # Only the portable evaluator shares a rule snapshot across directories.
            snapshot = _IgnoreSnapshot(matcher=policy.matcher)
            evaluate = policy._decision  # pyright: ignore[reportPrivateUsage]

            def decide(targets: Iterable[Path]) -> list[GitIgnoreDecision]:
                return [evaluate(target=path, snapshot=snapshot) for path in targets]

        else:
            decide = policy.explain_many

        if ignored is False and top_path != self.root and decide((top_path,))[0].ignored:
            return

        def included_directories(parent_path: Path, child_names: list[str]) -> list[str]:
            regular_children = [
                name
                for name in child_names
                if stat.S_ISDIR(_entry_mode(parent_path / name, onerror=onerror))
            ]
            child_paths = [
                self.policy.resolve_target(parent_path / name) for name in regular_children
            ]
            child_decisions = decide(child_paths)
            return [
                name
                for name, decision in zip(regular_children, child_decisions, strict=True)
                if not decision.ignored
            ]

        entries = (
            _walk_pruned_bottom_up(
                top_path, onerror=onerror, included_directories=included_directories
            )
            if not topdown and ignored is False
            else os.walk(top_path, topdown=topdown, onerror=onerror, followlinks=False)
        )
        for directory, dir_names, filenames in entries:
            current = as_path(directory)
            safe_dir_names = [
                name
                for name in dir_names
                if stat.S_ISDIR(_entry_mode(current / name, onerror=onerror))
            ]
            safe_filenames = [
                name
                for name in filenames
                if stat.S_ISREG(_entry_mode(current / name, onerror=onerror))
            ]
            dir_names[:] = safe_dir_names

            if ignored is None:
                yield GitIgnoreWalkEntry(
                    directory=current, dir_names=dir_names, file_names=safe_filenames
                )
                continue

            paths = [
                self.policy.resolve_target(current / name)
                for name in chain(safe_dir_names, safe_filenames)
            ]
            decisions = iter(decide(paths))
            directory_decisions = islice(decisions, len(safe_dir_names))
            matching_dirs = [
                name
                for name, decision in zip(safe_dir_names, directory_decisions, strict=True)
                if decision.ignored is ignored
            ]
            matching_files = [
                name
                for name, decision in zip(safe_filenames, decisions, strict=True)
                if decision.ignored is ignored
            ]
            if not ignored:
                # An ignored parent cannot contain an unignored descendant under Git's traversal
                # rules, so unignored walks can prune those directories safely.
                dir_names[:] = matching_dirs
                yield GitIgnoreWalkEntry(
                    directory=current, dir_names=dir_names, file_names=matching_files
                )
                continue
            yield GitIgnoreWalkEntry(
                directory=current, dir_names=matching_dirs, file_names=matching_files
            )


def _walk_pruned_bottom_up(
    top: Path,
    *,
    onerror: Callable[[OSError], object] | None,
    included_directories: Callable[[Path, list[str]], list[str]],
) -> Iterator[GitIgnoreWalkEntry]:
    """Yield bottom-up rows while pruning excluded directories before descent."""
    stack: list[Path | GitIgnoreWalkEntry] = [top]
    while stack:
        directory = stack.pop()
        if isinstance(directory, GitIgnoreWalkEntry):
            yield directory
            continue
        row = next(os.walk(directory, onerror=onerror, followlinks=False), None)
        if row is None:
            continue
        _, names, files = row
        names = included_directories(directory, names)
        stack.append(GitIgnoreWalkEntry(directory=directory, dir_names=names, file_names=files))
        for name in reversed(names):
            child = directory / name
            if not os.path.islink(child):
                stack.append(child)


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
        return _RepositoryMetadata(root=candidate_root, common_dir=common_dir)
    return None


def _default_global_excludes_path() -> Path | None:
    """Return Git's conventional XDG/home global-ignore path, without reading Git config."""
    if xdg_config_home := os.environ.get(EnvVar.XDG_CONFIG_HOME):
        return Path(xdg_config_home).expanduser() / "git" / "ignore"
    try:
        return Path.home() / ".config" / "git" / "ignore"
    except (OSError, RuntimeError):
        return None


def _entry_mode(path: Path, *, onerror: Callable[[OSError], object] | None) -> int:
    """Inspect the entry itself so symlinks never inherit their target's type."""
    try:
        return path.lstat().st_mode
    except OSError as error:
        if onerror is not None:
            onerror(error)
            return 0
        raise GitIgnoreError(
            f"unable to inspect Git-ignore walk entry: {path}: {error}",
            operation="inspect",
            path=path,
        ) from error


def _ancestor_directories(*, root: Path, target: Path) -> list[Path]:
    """Return target-parent directories from the repository root outward."""
    directories: list[Path] = []
    current = target.parent
    while current.is_relative_to(root):
        directories.append(current)
        if current == root:
            break
        current = current.parent
    directories.reverse()
    return directories


def is_gitignored(
    root: PathInput,
    target: PathInput,
) -> bool:
    """Return whether ``target`` is ignored by the portable policy rooted at ``root``.

    ``root`` and ``target`` may be strings or path-like objects. Relative targets are interpreted
    relative to ``root``. When an enclosing Git worktree is found, its applicable ancestor
    ``.gitignore`` files and ``info/exclude`` are considered along with the conventional user-global
    ignore file.

    Raises:
        ValueError: The root is invalid or the target lies outside it.
        GitIgnoreError: Path resolution, reading or parsing fails.
    """
    return GitIgnorePolicy(root).is_ignored(target)


def _gitignore_path_matches(
    *,
    root: Path,
    target: Path,
    snapshot: _IgnoreSnapshot[_SpecT],
    global_excludes: Path | None,
    repository_excludes: Path | None,
) -> list[GitIgnoreMatch]:
    """Collect each applicable source's final matching rule in precedence order."""
    directories = _ancestor_directories(root=root, target=target)
    for index, directory in enumerate(directories):
        if directory == root:
            continue
        # Only a blocking ancestor determines the result for a descendant.
        ancestor_matches = _gitignore_matches_for_path(
            roots=islice(directories, index),
            path=directory,
            is_directory=True,
            snapshot=snapshot,
            root=root,
            global_excludes=global_excludes,
            repository_excludes=repository_excludes,
        )
        if ancestor_matches and ancestor_matches[-1].ignored:
            return ancestor_matches
    return _gitignore_matches_for_path(
        roots=directories,
        path=target,
        is_directory=target.is_dir(),
        snapshot=snapshot,
        root=root,
        global_excludes=global_excludes,
        repository_excludes=repository_excludes,
    )


def _gitignore_matches_for_path(
    *,
    roots: Iterable[Path],
    path: Path,
    is_directory: bool,
    snapshot: _IgnoreSnapshot[_SpecT],
    root: Path,
    global_excludes: Path | None,
    repository_excludes: Path | None,
) -> list[GitIgnoreMatch]:
    matches: list[GitIgnoreMatch] = []
    relative_to_root = path.relative_to(root).as_posix()
    for exclude_path in (global_excludes, repository_excludes):
        if exclude_path is None:
            continue
        loaded = snapshot.load(exclude_path, allow_symlink=True)
        if loaded is not None:
            matched = match_ignore_entry(loaded, relative_to_root, is_directory=is_directory)
            if matched is not None:
                matches.append(matched)
    for ignore_root in roots:
        loaded = snapshot.load(ignore_root / ".gitignore")
        if loaded is not None:
            matched = match_ignore_entry(
                loaded, path.relative_to(ignore_root).as_posix(), is_directory=is_directory
            )
            if matched is not None:
                matches.append(matched)
    return matches
