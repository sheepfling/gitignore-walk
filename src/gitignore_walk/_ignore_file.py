"""Parse one ignore file and combine its ordered pattern decisions."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, TypeVar

from ._ignore_protocols import GitIgnoreMatch
from ._ignore_types import GitIgnoreFile, GitIgnoreSpec
from ._paths import PathInput
from ._patterns import (
    GitIgnorePattern,
    GitIgnorePatternError,
    match_normalized_entry,
    normalize_relative_path,
    parse_pattern_line,
)
from .errors import GitIgnoreParseError

SpecT = TypeVar("SpecT")


@dataclass(frozen=True, slots=True)
class RegexMatcher:
    """The bundled, supported Python-regex matcher and portable default.

    Attributes:
        name: Stable identifier reported for this matcher backend.
    """

    name: str = "regex"

    def parse(self, lines: Iterable[str], *, source: str) -> GitIgnoreSpec:
        """Parse ignore-file lines into the bundled `GitIgnoreSpec`."""
        return parse_gitignore(lines, source=source)

    def match(
        self,
        spec: GitIgnoreSpec,
        relative: PathInput,
        *,
        source: str,
        is_directory: bool,
    ) -> GitIgnoreMatch | None:
        """Return the last matching rule, including its decision and provenance."""
        pattern = _last_matching_pattern(spec, relative, is_directory=is_directory)
        return _as_match(pattern, source)


def _as_match(pattern: GitIgnorePattern | None, source: str) -> GitIgnoreMatch | None:
    if pattern is None:
        return None
    return GitIgnoreMatch(
        ignored=pattern.include,
        source=source,
        pattern=pattern.pattern,
        line=pattern.source_line,
    )


DEFAULT_MATCHER: Final = RegexMatcher()
"""Portable default matcher used when no backend is supplied."""


def parse_gitignore(lines: Iterable[str], *, source: str) -> GitIgnoreSpec:
    """Compile ignore lines in order, preserving one-based line numbers.

    Args:
        lines: Individual rules, including any comments and blank lines.
        source: A label identifying the input in diagnostics.

    Raises:
        TypeError: The caller passed unsplit text.
        GitIgnoreParseError: A pattern could not be compiled.
    """
    if isinstance(lines, str):
        raise TypeError("pass an iterable of lines such as text.splitlines()")
    patterns: list[GitIgnorePattern] = []
    try:
        for source_line, line in enumerate(lines, start=1):
            pattern = parse_pattern_line(line, source_line=source_line)
            if pattern is not None:
                patterns.append(pattern)
    except GitIgnorePatternError as error:
        raise GitIgnoreParseError(
            f"invalid Git-ignore pattern in {source}: {error}",
            source=source,
            line=error.line,
            pattern=error.pattern,
            reason=error.reason,
        ) from error
    return GitIgnoreSpec(tuple(patterns))


def matches_gitignore(
    spec: GitIgnoreSpec,
    relative: PathInput,
    *,
    is_directory: bool,
) -> bool:
    """Return whether the final matching pattern in one file ignores a path."""
    matched = DEFAULT_MATCHER.match(
        spec,
        relative,
        source="",
        is_directory=is_directory,
    )
    return matched is not None and matched.ignored


def match_gitignore_file(
    ignore_file: GitIgnoreFile[SpecT],
    relative: PathInput,
    *,
    is_directory: bool,
) -> GitIgnoreMatch | None:
    """Combine a file's ordered rules and return its final matching rule."""
    return ignore_file.matcher.match(
        ignore_file.spec,
        normalize_relative_path(relative),
        source=ignore_file.source,
        is_directory=is_directory,
    )


def match_ignore_entry(
    ignore_file: GitIgnoreFile[SpecT], relative: PathInput, *, is_directory: bool
) -> GitIgnoreMatch | None:
    """Match a single entry after the policy has resolved parents across all sources."""
    if type(ignore_file.matcher) is RegexMatcher and isinstance(ignore_file.spec, GitIgnoreSpec):
        path = normalize_relative_path(relative)
        return _as_match(
            _entry_pattern(ignore_file.spec, path, is_directory=is_directory), ignore_file.source
        )
    return match_gitignore_file(ignore_file, relative, is_directory=is_directory)


def _last_matching_pattern(
    spec: GitIgnoreSpec,
    relative: PathInput,
    *,
    is_directory: bool,
) -> GitIgnorePattern | None:
    """Resolve a standalone spec from the outermost directory down to the target."""
    path = normalize_relative_path(relative)
    for index, char in enumerate(path):
        if char == "/":
            parent = _entry_pattern(spec, path[:index], is_directory=True)
            if parent is not None and parent.include:
                return parent
    return _entry_pattern(spec, path, is_directory=is_directory)


def _entry_pattern(
    spec: GitIgnoreSpec, path: str, *, is_directory: bool
) -> GitIgnorePattern | None:
    if not path:
        return None
    # Anchored patterns start at the scope root, basename patterns at the final component.
    initials = {path[0], path.rpartition("/")[2][0]}
    return max(
        (
            pattern
            for pattern in spec.candidate_patterns(initials)
            if match_normalized_entry(pattern, path, is_directory=is_directory)
        ),
        key=lambda pattern: pattern.source_line,
        default=None,
    )
