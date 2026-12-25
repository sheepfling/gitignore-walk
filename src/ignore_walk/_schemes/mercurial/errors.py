"""Errors raised while loading and evaluating Mercurial ignore sources."""

from ...errors import IgnoreError


class MercurialIgnoreError(IgnoreError):
    """A Mercurial ignore source could not be represented safely.

    Attributes:
        operation: Operation that failed, such as ``"read"``, ``"parse"``, or ``"config"``.
        source: Source path associated with the error, when known.
        line: One-based source line associated with the error, when known.
    """
