"""Shared invariants for rules and their provenance."""


def validate_line(line: object) -> None:
    """Require a one-based integer line number for rule provenance."""
    if not isinstance(line, int) or isinstance(line, bool) or line < 1:
        raise ValueError("line must be a positive integer")
