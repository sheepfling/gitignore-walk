"""Git ignore dialect implementations and their public Git-facing helpers."""

from ._ignore_file import (
    RegexMatcher,
    matches_gitignore,
    parse_gitignore,
)
from ._ignore_protocols import GitIgnoreMatcher
from ._ignore_types import GitIgnoreMatch, GitIgnoreSpec
from ._patterns import GitIgnorePattern
from .native import GitNativePolicy
from .portable import GitPortablePolicy, is_gitignored

__all__ = [
    "GitIgnoreMatch",
    "GitIgnoreMatcher",
    "GitIgnorePattern",
    "GitIgnoreSpec",
    "GitNativePolicy",
    "GitPortablePolicy",
    "RegexMatcher",
    "is_gitignored",
    "matches_gitignore",
    "parse_gitignore",
]
