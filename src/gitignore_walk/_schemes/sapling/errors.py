"""Errors raised while querying Sapling working-copy state."""

from ...errors import IgnoreError


class SaplingIgnoreError(IgnoreError):
    """A Sapling native query failed or returned an unsupported result.

    Attributes:
        operation: Native operation that failed, such as ``"membership"``.
    """
