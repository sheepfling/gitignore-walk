"""Errors raised while querying Darcs boring-file candidate state."""

from ...errors import IgnoreError


class DarcsBoringError(IgnoreError):
    """Raised when Darcs cannot provide a reliable boring-file inventory.

    Attributes:
        operation: Native operation that failed, such as ``"whatsnew"`` or ``"show-files"``.
    """
