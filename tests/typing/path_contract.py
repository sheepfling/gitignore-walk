"""Downstream path inputs and normalized output types checked by strict Pyright."""

from __future__ import annotations

from collections.abc import Iterator
from os import PathLike
from pathlib import Path

from typing_extensions import assert_type

from gitignore_walk import (
    GitIgnoreDecision,
    GitIgnoreError,
    GitIgnoreMatch,
    GitIgnoreMatcher,
    GitIgnoreParseError,
    GitIgnorePattern,
    GitIgnorePolicy,
    GitIgnoreSpec,
    GitIgnoreTrace,
    GitIgnoreWalkEntry,
    GitIgnoreWalker,
    GitStandardPolicy,
    IgnorePolicy,
    PathInput,
    RegexMatcher,
    WalkSelection,
    is_gitignored,
    matches_gitignore,
)


def check_policy(policy: IgnorePolicy, target: PathInput) -> None:
    assert_type(policy.root, Path)
    assert_type(policy.resolve_target(target), Path)
    assert_type(policy.trace(target), GitIgnoreTrace)
    assert_type(policy.explain(target).path, Path)
    assert_type(policy.is_ignored(target), bool)
    targets = [target, "other", Path("nested/file")]
    assert_type(policy.explain_many(targets), list[GitIgnoreDecision])
    assert_type(policy.is_ignored_many(targets), list[bool])
    assert_type(policy.iter_explain(iter(targets)), Iterator[GitIgnoreDecision])
    assert_type(policy.iter_ignored(iter(targets)), Iterator[bool])


def check_inputs(
    path: str | PathLike[str], spec: GitIgnoreSpec, matcher: GitIgnoreMatcher[GitIgnoreSpec]
) -> None:
    # Keep the input union independent of the alias so narrowing it fails this fixture.
    check_policy(GitIgnorePolicy(path, initial_excludes=iter([".git"])), path)
    native = GitStandardPolicy(path, git_executable=path, initial_excludes=iter([".git"]))
    check_policy(native, path)
    assert_type(native.git_executable, str)
    walker = GitIgnoreWalker(path, initial_excludes=iter([".git"]))
    assert_type(walker.walk(path), Iterator[GitIgnoreWalkEntry])
    assert_type(walker.iter_files(path), Iterator[Path])
    assert_type(is_gitignored(path, path), bool)
    assert_type(matches_gitignore(spec, path, is_directory=False), bool)
    assert_type(spec.patterns, tuple[GitIgnorePattern, ...])
    assert_type(spec.candidate_patterns(["a"]), tuple[GitIgnorePattern, ...])
    assert_type(spec.patterns[0].matches(path, is_directory=False), bool)
    assert_type(spec.patterns[0].matches_entry(path, is_directory=False), bool)
    for backend in (matcher, RegexMatcher()):
        assert_type(
            backend.match(spec, path, source="fixture", is_directory=False), GitIgnoreMatch | None
        )
    assert_type(GitIgnoreError("read", path=path).path, Path | None)
    assert_type(GitIgnoreError("read").source, str | None)
    assert_type(GitIgnoreDecision(path, False).path, Path)
    row = GitIgnoreWalkEntry(path, [], [])
    assert_type(row.directory, Path)
    directory, names, files = row
    assert_type(directory, Path)
    assert_type(names, list[str])
    assert_type(files, list[str])


def check_diagnostics_and_selection(
    error: GitIgnoreParseError, walker: GitIgnoreWalker, selection: WalkSelection
) -> None:
    assert_type(error.source, str)
    assert_type(error.line, int)
    assert_type(walker.walk(selection=selection), Iterator[GitIgnoreWalkEntry])
    assert_type(walker.iter_files(selection=selection), Iterator[Path])


class CustomEntry(GitIgnoreWalkEntry):
    """A walk row with an inherited constructor."""


assert_type(CustomEntry(".", [], []), CustomEntry)
