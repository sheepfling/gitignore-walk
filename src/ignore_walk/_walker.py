"""Scheme-neutral directory traversal driven by an ignore policy."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Container, Iterator
from dataclasses import dataclass
from errno import ENOTDIR
from pathlib import Path
from typing import Literal, TypeAlias, get_args

from ._paths import PathInput
from ._policy import IgnorePolicy, IgnoreWalkEntry, TrackingSelection
from .discovery import WORKSPACE_MARKER_NAMES

WalkSelection: TypeAlias = Literal["included", "ignored", "all", TrackingSelection]


@dataclass(frozen=True, slots=True)
class IgnoreWalker:
    """Walk the root of one policy, using a fresh policy session per traversal.

    Pass a configured policy. The policy owns its root, source discovery, workspace
    boundaries and pruning rules.
    """

    policy: IgnorePolicy

    def __post_init__(self) -> None:
        if isinstance(self.policy, (str, os.PathLike)):
            raise TypeError(
                "IgnoreWalker requires a policy instance. Pass IgnoreWalker(policy) "
                "or IgnoreWalker(config.select(root).policy)"
            )

    @property
    def root(self) -> Path:
        """Return the traversal root established by the policy."""
        return self.policy.root

    def iter_files(
        self,
        top: PathInput | None = None,
        *,
        topdown: bool = True,
        onerror: Callable[[OSError], object] | None = None,
        selection: WalkSelection = "included",
        exclude_names: Container[str] | None = None,
    ) -> Iterator[Path]:
        """Yield files from :meth:`walk` without exposing directory lists."""

        for directory, _, filenames in self.walk(
            top,
            topdown=topdown,
            onerror=onerror,
            selection=selection,
            exclude_names=exclude_names,
        ):
            yield from (directory / filename for filename in filenames)

    def walk(
        self,
        top: PathInput | None = None,
        *,
        topdown: bool = True,
        onerror: Callable[[OSError], object] | None = None,
        selection: WalkSelection = "included",
        exclude_names: Container[str] | None = None,
    ) -> Iterator[IgnoreWalkEntry]:
        """Walk regular entries using this policy's evaluation and pruning rules.

        Select included entries by default, ignored entries with ``selection="ignored"``, or both
        with ``selection="all"``. Symlinks and special files are always omitted. An ignored-only
        walk includes files under safely pruned directories and searches unignored parents.
        Included walks retain ignored directories when the policy cannot prune them safely.
        If a policy reports membership, known versioned entries are selected as included even when
        their ignore rules match. The policy decision itself remains unchanged.

        Tracking selections (``tracked``, ``untracked``, ``tracked-ignored``) filter files only.
        They visit ignored directories, skip workspace markers by default and raise IgnoreError
        for unknown file membership. Directory lists describe traversal, not membership.

        Skip basenames in ``exclude_names`` before policy evaluation in every selection.
        Skipped directories are never entered. The supplied walk root is unaffected.

        Filesystem errors propagate unless an ``onerror`` callback handles them. On
        top-down included and unfiltered walks, edit ``dir_names`` to prune or reorder
        traversal. Only directories approved by the policy can be visited.
        """

        choices = get_args(WalkSelection)
        if selection not in choices:
            raise ValueError(
                f"unknown walk selection {selection!r}. Choose from {', '.join(choices)}"
            )
        tracking = selection if selection not in ("included", "ignored", "all") else None
        if exclude_names is None:
            exclude_names = WORKSPACE_MARKER_NAMES if tracking else ()
        ignored = selection == "ignored" if selection in ("included", "ignored") else None
        # Built-in policies share the internal session hook.
        session = self.policy._open_walk()  # pyright: ignore[reportPrivateUsage]
        top_path = session.walk_top(self.root if top is None else top)
        if top_path != self.root and not session.should_descend_directory(top_path):
            return
        try:
            if not stat.S_ISDIR(top_path.lstat().st_mode):
                raise NotADirectoryError(ENOTDIR, os.strerror(ENOTDIR), str(top_path))
        except OSError as error:
            if onerror is None:
                raise
            onerror(error)
            return
        # If inclusion can skip a whole subtree, its files belong to the ignored
        # selection even when individual basenames do not match a rule.
        excluded_subtrees: set[Path] = set()
        if ignored is not None and top_path != self.root:
            ancestors = [top_path]
            for parent in top_path.parents:
                if parent == self.root:
                    break
                ancestors.append(parent)
            if any(
                decision.ignored_for_walk
                and session.can_prune_ignored_directory(decision.path, decision)
                for decision in session.explain_many(reversed(ancestors))
            ):
                if not ignored:
                    return
                excluded_subtrees.add(top_path)

        # A pending path needs scanning. A completed row is emitted after its children.
        stack: list[Path | IgnoreWalkEntry] = [top_path]
        while stack:
            current = stack.pop()
            if isinstance(current, IgnoreWalkEntry):
                yield current
                continue
            directories: dict[str, Path] = {}
            files: dict[str, Path] = {}
            try:
                with os.scandir(current) as entries:
                    for entry in entries:
                        if entry.name in exclude_names:
                            continue
                        is_dir = entry.is_dir(follow_symlinks=False)
                        if not is_dir and not entry.is_file(follow_symlinks=False):
                            continue
                        path = session.resolve_target(current / entry.name)
                        if is_dir:
                            if session.should_descend_directory(path):
                                directories[entry.name] = path
                        elif session.should_select_file(path):
                            files[entry.name] = path
            except OSError as error:
                if onerror is None:
                    raise
                onerror(error)
                continue

            if tracking is not None:
                file_decisions = session.explain_many(files.values()) if files else []
                selected_files = [
                    name
                    for name, decision in zip(files, file_decisions, strict=True)
                    if decision.matches_tracking(tracking)
                ]
                row = IgnoreWalkEntry(current, list(directories), selected_files)
            elif ignored is None or current in excluded_subtrees:
                if ignored:
                    excluded_subtrees.remove(current)
                    excluded_subtrees.update(directories.values())
                row = IgnoreWalkEntry(current, list(directories), list(files))
            else:
                batch = session.explain_many([*directories.values(), *files.values()])
                if len(batch) != len(directories) + len(files):
                    raise ValueError("policy must return exactly one decision per target")
                decisions = iter(batch)
                selected_dirs: list[str] = []
                for name in list(directories):
                    decision = next(decisions)
                    if decision.ignored_for_walk and session.can_prune_ignored_directory(
                        directories[name], decision
                    ):
                        if not ignored:
                            del directories[name]
                            continue
                        excluded_subtrees.add(directories[name])
                    if not ignored or decision.ignored_for_walk:
                        selected_dirs.append(name)
                selected_files = [
                    name
                    for name, decision in zip(files, decisions, strict=True)
                    if decision.ignored_for_walk is ignored
                ]
                row = IgnoreWalkEntry(current, selected_dirs, selected_files)

            if topdown:
                yield row
            else:
                stack.append(row)
            # Ignored files can live below included directories.
            descend = reversed(directories) if ignored else reversed(row.dir_names)
            for name in descend:
                if name in directories and not (current / name).is_symlink():
                    stack.append(current / name)
