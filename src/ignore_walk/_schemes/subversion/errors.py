"""Errors raised by the Subversion ignore policy."""

from ...errors import IgnoreError


class SubversionIgnoreError(IgnoreError):
    """Raised when Subversion workspace or ignore-property discovery fails.

    Attributes:
        operation: Native Subversion operation that failed.
        path: Working-copy path associated with the failed operation, when known.
    """
