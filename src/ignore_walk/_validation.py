"""Shared invariants for rules and their provenance."""

from collections.abc import Iterable
from os import PathLike


def reject_single_value(value: object, name: str) -> None:
    """Reject a single string or path before it can be interpreted as a list of rules."""
    if isinstance(value, (str, bytes, PathLike)):
        raise TypeError(f"pass {name} as an iterable, for example {name}=[value]")


def normalize_excludes(rules: Iterable[str]) -> tuple[str, ...]:
    """Normalize path separators for policies with path-based baseline exclusions."""
    reject_single_value(rules, "initial_excludes")
    return tuple(rule.replace("\\", "/").strip("/") for rule in rules)


def validate_line(line: object) -> None:
    """Require a one-based integer line number for rule provenance."""
    if not isinstance(line, int) or isinstance(line, bool) or line < 1:
        raise ValueError("line must be a positive integer")
