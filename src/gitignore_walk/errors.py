"""Common failure contract for all ignore schemes."""

from __future__ import annotations

from os import fspath
from typing import Final

from ._paths import PathInput

__all__ = ["IgnoreError"]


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
