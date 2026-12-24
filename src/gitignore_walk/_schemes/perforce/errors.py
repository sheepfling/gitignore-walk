"""Errors raised while loading or evaluating Perforce ignore files."""

from ...errors import IgnoreError


class PerforceIgnoreError(IgnoreError):
    """Raised when a configured Perforce ignore source cannot be read safely.

    Attributes:
        operation: Failed operation, such as ``"read"``, ``"parse"``, ``"config"``, or
            ``"workspace"``.
        source: Ignore source associated with the failure.
        line: One-based source line when a pattern failed to compile.
    """
