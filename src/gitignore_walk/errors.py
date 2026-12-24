"""Shared errors for portable and Git-native ignore policies."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from os import fspath
from typing import Final

from ._paths import PathInput
from ._validation import validate_line

__all__ = ["GitIgnoreError", "GitIgnoreParseError"]


class GitIgnoreError(RuntimeError):
    """Raised when an ignore policy cannot be interpreted safely.

    Attributes:
        operation: Operation that failed, such as ``"read"`` or ``"parse"``.
        path: Text spelling of the filesystem path involved in the failure, when available.
        source: Human-readable ignore source involved in the failure, when available.
    """

    def __init__(
        self,
        message: str,
        *,
        operation: str | None = None,
        path: PathInput | None = None,
        source: str | None = None,
    ) -> None:
        """Create an error with optional operation, path, and source context."""
        super().__init__(message)
        self.operation: Final[str | None] = operation
        self.path: Final[str | None] = None if path is None else fspath(path)
        self._source: Final[str | None] = source

    @property
    def source(self) -> str | None:
        """Return the source label, if the failing operation identified one."""
        return self._source

    def __setstate__(self, state: dict[str, object] | None) -> None:
        """Restore older pickle state that stored the source directly."""
        if state is not None and "source" in state:
            state = state.copy()
            state["_source"] = state.pop("source")
        super().__setstate__(state)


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
        super().__init__(message, operation="parse", source=source)
        validate_line(line)
        self.line: Final[int] = line
        self.pattern: Final[str] = pattern
        self.reason: Final[str] = reason

    @property
    def source(self) -> str:
        """Return the label of the source that failed to parse."""
        assert self._source is not None
        return self._source

    def __reduce__(
        self,
    ) -> tuple[Callable[..., GitIgnoreParseError], tuple[object, ...], dict[str, object]]:
        """Preserve keyword-only diagnostics, exception notes and custom state in pickle."""
        constructor = partial(
            type(self), source=self.source, line=self.line, pattern=self.pattern, reason=self.reason
        )
        return constructor, self.args, self.__dict__
