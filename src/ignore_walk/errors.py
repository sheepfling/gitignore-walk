"""Common failure contract for all ignore schemes."""

from __future__ import annotations

from os import fspath
from typing import Final

from ._paths import PathInput
from .capabilities import ClientRequirement

__all__ = ["IgnoreError"]


class IgnoreError(RuntimeError):
    """Raised when an ignore policy cannot be interpreted safely.

    Attributes:
        client: Native executable requirement on launch or timeout failures.
        operation: Operation that failed, such as ``"read"`` or ``"parse"``.
        path: Filesystem path involved in the failure, when available.
        line: One-based source line when available.
        source: Human-readable ignore source involved in the failure, when available.
    """

    def __init__(
        self,
        message: str,
        *,
        client: ClientRequirement | None = None,
        operation: str | None = None,
        path: PathInput | None = None,
        source: str | None = None,
        line: int | None = None,
    ) -> None:
        """Create an error with optional operation, path, and source context."""
        super().__init__(message)
        self.client: Final[ClientRequirement | None] = client
        self.operation: Final[str | None] = operation
        self.path: Final[str | None] = None if path is None else fspath(path)
        self.source: Final[str | None] = source
        self.line: Final[int | None] = line

    def __str__(self) -> str:
        """Include installation guidance when a native client could not be found."""
        message = super().__str__()
        if self.client is not None and isinstance(self.__cause__, FileNotFoundError):
            return f"{message}. {self.client.remedy}"
        return message
