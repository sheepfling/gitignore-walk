"""Explain and traverse Git-ignore policies with explicit policy scope."""

from ._git import GitStandardPolicy
from ._ignore_file import RegexMatcher, matches_gitignore, parse_gitignore
from ._ignore_protocols import GitIgnoreMatch, GitIgnoreMatcher
from ._ignore_types import GitIgnoreSpec
from ._paths import PathInput
from ._patterns import GitIgnorePattern
from ._policy import GitIgnoreDecision, GitIgnoreTrace, GitIgnoreTraceMatch, IgnorePolicy
from ._portable import (
    GitIgnorePolicy,
    GitIgnoreWalkEntry,
    GitIgnoreWalker,
    WalkSelection,
    is_gitignored,
)
from .errors import GitIgnoreError, GitIgnoreParseError

__all__ = [
    "GitIgnoreDecision",
    "GitIgnoreError",
    "GitIgnoreMatch",
    "GitIgnoreMatcher",
    "GitIgnoreParseError",
    "GitIgnorePattern",
    "GitIgnorePolicy",
    "GitIgnoreSpec",
    "GitIgnoreTrace",
    "GitIgnoreTraceMatch",
    "GitIgnoreWalkEntry",
    "GitIgnoreWalker",
    "GitStandardPolicy",
    "IgnorePolicy",
    "PathInput",
    "RegexMatcher",
    "WalkSelection",
    "is_gitignored",
    "matches_gitignore",
    "parse_gitignore",
]
