"""Errors raised while discovering Fossil ignore settings."""

from ...errors import IgnoreError


class FossilIgnoreError(IgnoreError):
    """Raised when Fossil workspace or effective setting discovery fails.

    Attributes:
        operation: Native Fossil operation that failed.
        path: Workspace path associated with the failure, when known.
    """
