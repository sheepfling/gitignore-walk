"""Parse one ignore file and combine its ordered pattern decisions."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Final, TypeVar

from ..._paths import PathInput
from ._ignore_protocols import GitIgnoreMatch
from ._ignore_types import GitIgnoreFile, GitIgnoreSpec
from ._patterns import (
    GitIgnorePattern,
    match_normalized_entry,
    normalize_relative_path,
    parse_pattern_line,
)

SpecT = TypeVar("SpecT")


@dataclass(frozen=True, slots=True)
class RegexMatcher:
    """The bundled, supported Python-regex matcher and portable default.

    Attributes:
        case_sensitive: Require exact ASCII case when matching path bytes.
        name: Stable identifier reported for this matcher backend.
    """

    name: str = "regex"
    case_sensitive: bool = True

    def parse(self, lines: Iterable[str], *, source: str) -> GitIgnoreSpec:
        """Parse ignore-file lines into the bundled `GitIgnoreSpec`."""
        return parse_gitignore(lines, source=source, case_sensitive=self.case_sensitive)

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


def parse_gitignore(
    lines: Iterable[str], *, source: str, case_sensitive: bool = True
) -> GitIgnoreSpec:
    """Compile ignore lines in order, preserving one-based line numbers.

    Args:
        case_sensitive: Require exact ASCII case when matching path bytes.
        lines: Individual rules, including any comments and blank lines.
        source: A label identifying the input in diagnostics.

    Raises:
        TypeError: The caller passed unsplit text.
        GitIgnoreParseError: A pattern could not be compiled.
    """
    if isinstance(lines, str):
        raise TypeError("pass an iterable of lines such as text.splitlines()")
    patterns: list[GitIgnorePattern] = []
    for source_line, line in enumerate(lines, start=1):
        if source_line == 1:
            line = line.removeprefix("\ufeff")
        pattern = parse_pattern_line(
            line, source=source, source_line=source_line, case_sensitive=case_sensitive
        )
        if pattern is not None:
            patterns.append(pattern)
    return GitIgnoreSpec(tuple(patterns))


def matches_gitignore(
    spec: GitIgnoreSpec,
    relative: PathInput,
    *,
    is_directory: bool,
) -> bool:
    """Return whether the final matching pattern in one file ignores a path."""
    pattern = _last_matching_pattern(spec, relative, is_directory=is_directory)
    return pattern is not None and pattern.include


def match_gitignore_file(
    ignore_file: GitIgnoreFile[SpecT],
    relative: PathInput,
    *,
    is_directory: bool,
    scope: str | None = None,
) -> GitIgnoreMatch | None:
    """Combine a file's ordered rules and return its final matching rule."""

    match = ignore_file.matcher.match(
        ignore_file.spec,
        normalize_relative_path(relative),
        source=ignore_file.source,
        is_directory=is_directory,
    )
    return replace(match, scope=scope) if match is not None else None


def match_ignore_entry(
    ignore_file: GitIgnoreFile[SpecT], relative: PathInput, *, is_directory: bool, scope: str | None
) -> GitIgnoreMatch | None:
    """Match a single entry after the policy has resolved parents across all sources."""
    if type(ignore_file.matcher) is RegexMatcher and isinstance(ignore_file.spec, GitIgnoreSpec):
        path = normalize_relative_path(relative)
        match = _as_match(
            _entry_pattern(ignore_file.spec, path, is_directory=is_directory), ignore_file.source
        )
        return replace(match, scope=scope) if match is not None else None
    return match_gitignore_file(ignore_file, relative, is_directory=is_directory, scope=scope)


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
