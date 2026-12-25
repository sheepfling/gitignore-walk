"""Small, dependency-free parser and matcher for Git-ignore patterns."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from os import fsencode, fspath, sep
from re import Pattern
from typing import Final

from ..._paths import PathInput, as_path
from ..._validation import validate_line
from .errors import GitIgnoreParseError


class _PatternSyntax:
    """Named symbols for the Git-ignore syntax markers handled by this parser."""

    COMMENT: Final[str] = "#"
    NEGATION: Final[str] = "!"
    ANCHOR: Final[str] = "/"
    SEPARATOR: Final[str] = "/"
    ESCAPE: Final[str] = "\\"
    STAR: Final[str] = "*"
    QUESTION: Final[str] = "?"
    CLASS_START: Final[str] = "["
    CLASS_END: Final[str] = "]"
    CLASS_NEGATION: Final[str] = "^"
    SPACE: Final[str] = " "


@dataclass(frozen=True, slots=True)
class GitIgnorePattern:
    """One active rule with its compiled expression and candidate index key.

    Prefer `parse_gitignore` for construction. Direct inputs must describe the same
    rule as `pattern`, including negation, scope and directory-only matching.
    An omitted `first_literal` is derived from the rule.
    """

    include: bool
    pattern: str
    source_line: int
    directory_only: bool
    basename_only: bool
    expression: Pattern[bytes]
    first_literal: str | None = None

    def __post_init__(self) -> None:
        validate_line(self.source_line)
        rule = _compile_rule(self.pattern, not (self.expression.flags & re.IGNORECASE))
        if rule is None or (
            self.include is not rule.include
            or self.directory_only is not rule.directory_only
            or self.basename_only is not rule.basename_only
            or self.expression != rule.expression
            or (self.first_literal is not None and self.first_literal != rule.first_literal)
        ):
            raise ValueError("compiled pattern metadata must agree with the rule text")
        object.__setattr__(self, "first_literal", rule.first_literal)

    def matches(self, relative: PathInput, *, is_directory: bool) -> bool:
        """Return whether this rule matches a path relative to its ignore-file scope."""
        path = normalize_relative_path(relative)
        if not path or path == ".":
            return False
        parts = path.split("/")
        return any(
            match_normalized_entry(
                self, "/".join(parts[:end]), is_directory=end < len(parts) or is_directory
            )
            for end in range(1, len(parts) + 1)
        )

    def matches_entry(self, path: PathInput, *, is_directory: bool) -> bool:
        """Check one relative entry without testing its parents."""
        normalized = normalize_relative_path(path)
        return bool(normalized) and match_normalized_entry(
            self, normalized, is_directory=is_directory
        )


def match_normalized_entry(pattern: GitIgnorePattern, path: str, *, is_directory: bool) -> bool:
    """Match one normalized entry without inheriting a decision from a parent."""
    if pattern.directory_only and not is_directory:
        return False
    candidate = path.rpartition("/")[2] if pattern.basename_only else path
    return pattern.expression.fullmatch(fsencode(candidate)) is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class _CharacterClass:
    expression: str
    end_index: int


def parse_pattern_line(
    line: str, *, source: str, source_line: int, case_sensitive: bool = True
) -> GitIgnorePattern | None:
    """Parse one nonempty source line into a compiled pattern, if it is active."""
    source_pattern = _strip_unescaped_trailing_spaces(line.rstrip("\r\n"))
    try:
        rule = _compile_rule(source_pattern, case_sensitive)
    except re.error as error:
        raise GitIgnoreParseError(
            f"invalid Git-ignore pattern in {source}: line {source_line}: {error}",
            source=source,
            line=source_line,
            pattern=source_pattern,
            reason=str(error),
        ) from error
    if rule is None:
        return None
    return GitIgnorePattern(
        include=rule.include,
        pattern=source_pattern,
        source_line=source_line,
        directory_only=rule.directory_only,
        basename_only=rule.basename_only,
        expression=rule.expression,
        first_literal=rule.first_literal,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class _CompiledRule:
    include: bool
    directory_only: bool
    basename_only: bool
    expression: Pattern[bytes]
    first_literal: str | None


# Parsing and constructor validation request the same immutable metadata back to back.
# Retain only the most recent rule so validation need not compile it twice.
@lru_cache(maxsize=1)
def _compile_rule(pattern: str, case_sensitive: bool) -> _CompiledRule | None:
    if pattern.startswith(_PatternSyntax.COMMENT):
        return None
    negated = pattern.startswith(_PatternSyntax.NEGATION)
    value = pattern.removeprefix(_PatternSyntax.NEGATION)
    anchored = value.startswith(_PatternSyntax.ANCHOR)
    value = value.removeprefix(_PatternSyntax.ANCHOR)
    directory_only = value.endswith(_PatternSyntax.SEPARATOR) and not _is_escaped(
        value, len(value) - 1
    )
    if directory_only:
        value = value[:-1]
    if not value:
        return None
    return _CompiledRule(
        include=not negated,
        directory_only=directory_only,
        basename_only=not anchored and _PatternSyntax.SEPARATOR not in value,
        expression=re.compile(
            _glob_to_regex(value).encode("utf-8", errors="surrogateescape"),
            0 if case_sensitive else re.IGNORECASE,
        ),
        first_literal=_first_literal(value),
    )


def _first_literal(pattern: str) -> str | None:
    """Return a mandatory first character, or None when a glob can match anything."""
    if not pattern:
        return None
    if pattern[0] == _PatternSyntax.ESCAPE:
        return pattern[1] if len(pattern) > 1 else _PatternSyntax.ESCAPE
    if pattern[0] in (_PatternSyntax.STAR, _PatternSyntax.QUESTION, _PatternSyntax.CLASS_START):
        return None
    return pattern[0]


def _strip_unescaped_trailing_spaces(value: str) -> str:
    while value.endswith(_PatternSyntax.SPACE):
        space_index = len(value) - 1
        if _is_escaped(value, space_index):
            value = value[:-2] + " "
            break
        value = value[:-1]
    return value


def _is_escaped(value: str, index: int) -> bool:
    backslashes = 0
    index -= 1
    while index >= 0 and value[index] == _PatternSyntax.ESCAPE:
        backslashes += 1
        index -= 1
    return backslashes % 2 == 1


_BEGIN_ESCAPE_GROUP: Final[frozenset[str]] = frozenset(
    {
        _PatternSyntax.ESCAPE,
        _PatternSyntax.STAR,
        _PatternSyntax.QUESTION,
        _PatternSyntax.CLASS_START,
    }
)


def _glob_to_regex(pattern: str) -> str:
    chunks = ["^"]
    index = 0
    literal_start = 0
    while index < len(pattern):
        char = pattern[index]
        if char not in _BEGIN_ESCAPE_GROUP:
            index += 1
            continue
        if literal_start < index:
            chunks.append(re.escape(pattern[literal_start:index]))
        if char == _PatternSyntax.ESCAPE:
            index += 1
            if index == len(pattern):
                chunks.append("(?!)")
            else:
                chunks.append(re.escape(pattern[index]))
        elif char == _PatternSyntax.STAR:
            end = index + 1
            while end < len(pattern) and pattern[end] == _PatternSyntax.STAR:
                end += 1
            count = end - index
            followed_by_slash = end < len(pattern) and pattern[end] == _PatternSyntax.SEPARATOR
            at_segment_start = index == 0 or pattern[index - 1] == _PatternSyntax.SEPARATOR
            if count >= 2 and at_segment_start and followed_by_slash:
                chunks.append("(?:[\\s\\S]*/)?")
                end += 1
            elif count >= 2 and at_segment_start and end == len(pattern):
                chunks.append("[\\s\\S]*")
            else:
                chunks.append("[^/]*")
            index = end - 1
        elif char == _PatternSyntax.QUESTION:
            chunks.append("[^/]")
        elif char == _PatternSyntax.CLASS_START:
            character_class = _character_class(pattern, index)
            chunks.append(character_class.expression)
            index = character_class.end_index
        index += 1
        literal_start = index
    if literal_start < len(pattern):
        chunks.append(re.escape(pattern[literal_start:]))
    chunks.append("$")
    return "".join(chunks)


def _character_class(pattern: str, start: int) -> _CharacterClass:
    content_start = start + 1
    negate = content_start < len(pattern) and pattern[content_start] in (
        _PatternSyntax.NEGATION,
        _PatternSyntax.CLASS_NEGATION,
    )
    if negate:
        content_start += 1

    close = content_start
    if close < len(pattern) and pattern[close] == _PatternSyntax.CLASS_END:
        close += 1
    while close < len(pattern):
        if pattern[close] == _PatternSyntax.ESCAPE and close + 1 < len(pattern):
            close += 2
            continue
        if pattern[close] == _PatternSyntax.CLASS_END:
            break
        close += 1
    if close >= len(pattern):
        return _CharacterClass(expression="(?!)", end_index=len(pattern) - 1)

    content: list[str] = []
    index = content_start
    if index < close and pattern[index] == _PatternSyntax.CLASS_END:
        content.append(r"\]")
        index += 1
    while index < close:
        char = pattern[index]
        if char == _PatternSyntax.ESCAPE and index + 1 < close:
            content.append(re.escape(pattern[index + 1]))
            index += 2
            continue
        if char == _PatternSyntax.CLASS_NEGATION and not content and not negate:
            content.append(r"\^")
        elif char == _PatternSyntax.CLASS_START:
            content.append(r"\[")
        else:
            content.append(char)
        index += 1
    return _CharacterClass(
        expression=f"(?!/)[{'^' if negate else ''}{''.join(content)}]", end_index=close
    )


def normalize_relative_path(relative: PathInput) -> str:
    """Normalize a relative ignore candidate to slash-separated form.

    Empty paths stay empty. Absolute paths, drive-qualified paths, and parent traversal are
    rejected so matching cannot escape the caller's policy root.
    """
    value = fspath(as_path(relative))
    path = value.replace(sep, _PatternSyntax.SEPARATOR)
    if path.startswith("/") or re.match(r"^[A-Za-z]:", path):
        raise ValueError("path must be relative to the ignore-file scope")
    parts = path.split(_PatternSyntax.SEPARATOR)
    if ".." in parts:
        raise ValueError("relative path cannot escape its ignore-file scope")
    return _PatternSyntax.SEPARATOR.join(part for part in parts if part and part != ".")
