"""Common failure contract for all ignore schemes."""

from __future__ import annotations

from os import fspath
from typing import Final

from ._paths import PathInput

__all__ = ["GitIgnoreError", "GitIgnoreParseError", "IgnoreError"]


class IgnoreError(RuntimeError):
    """Raised when an ignore policy cannot be interpreted safely.

    Attributes:
        operation: Operation that failed, such as ``"read"`` or ``"parse"``.
        path: Filesystem path involved in the failure, when available.
        line: One-based source line when available.
        source: Human-readable ignore source involved in the failure, when available.
    """

    def __init__(
        self,
        message: str,
        *,
        operation: str | None = None,
        path: PathInput | None = None,
        source: str | None = None,
        line: int | None = None,
    ) -> None:
        """Create an error with optional operation, path, and source context."""
        super().__init__(message)
        self.operation: Final[str | None] = operation
        self.path: Final[str | None] = None if path is None else fspath(path)
        self.source: Final[str | None] = source
        self.line: Final[int | None] = line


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
