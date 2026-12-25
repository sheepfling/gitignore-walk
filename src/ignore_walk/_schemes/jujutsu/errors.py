"""Errors raised while querying Jujutsu working-copy state."""

from ...errors import IgnoreError


class JujutsuIgnoreError(IgnoreError):
    """A Jujutsu native query failed or returned an invalid saved-tree path.

    Attributes:
        operation: Native operation that failed, such as ``"membership"``.
    """
