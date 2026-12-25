"""Errors raised while discovering and compiling Breezy ignore rules."""

from ...errors import IgnoreError


class BreezyIgnoreError(IgnoreError):
    """Raised when Breezy defaults or ignore sources cannot be loaded.

    Attributes:
        operation: Breezy operation that failed.
        source: Ignore source associated with the failure, when known.
        line: One-based source line associated with the failure, when known.
    """
