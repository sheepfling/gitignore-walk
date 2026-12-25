"""Git-specific ignore failures."""

from typing import Final

from ...errors import IgnoreError


class GitIgnoreError(IgnoreError):
    """A portable or native Git ignore operation failed."""


class GitIgnoreParseError(GitIgnoreError):
    """Raised when an ignore source contains a malformed pattern.

    Attributes:
        source: Ignore source containing the invalid pattern.
        line: One-based line number of the invalid pattern.
        pattern: Original text of the invalid pattern.
        reason: Explanation of why the pattern is invalid.
    """

    def __init__(
        self,
        message: str,
        *,
        source: str,
        line: int,
        pattern: str,
        reason: str,
    ) -> None:
        """Create a parse error with source location and pattern details."""
        super().__init__(message, operation="parse", source=source, line=line)
        self.pattern: Final[str] = pattern
        self.reason: Final[str] = reason
