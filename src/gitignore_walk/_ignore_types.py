"""Data records and matcher protocol shared by ignore parsing and policy code."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from itertools import chain
from types import MappingProxyType
from typing import Generic, TypeVar

from ._ignore_protocols import GitIgnoreMatcher
from ._patterns import GitIgnorePattern

SpecT = TypeVar("SpecT")


@dataclass(frozen=True, slots=True)
class GitIgnoreSpec:
    """The ordered patterns parsed from a single ignore file.

    Attributes:
        patterns: Parsed rules in source order. Matching uses their line numbers to preserve
            Git's last-match-wins behavior.
    """

    patterns: tuple[GitIgnorePattern, ...]
    _first_character_groups: Mapping[str, tuple[GitIgnorePattern, ...]] = field(
        init=False, repr=False, compare=False, hash=False
    )
    _fallback_patterns: tuple[GitIgnorePattern, ...] = field(
        init=False, repr=False, compare=False, hash=False
    )

    def __init__(self, patterns: Iterable[GitIgnorePattern]) -> None:
        """Freeze the input before indexing. Source lines must increase strictly."""
        object.__setattr__(self, "patterns", tuple(patterns))
        groups: dict[str, list[GitIgnorePattern]] = {}
        fallback: list[GitIgnorePattern] = []
        previous = 0
        for pattern in self.patterns:
            if pattern.source_line <= previous:
                raise ValueError("patterns must have strictly increasing source lines")
            previous = pattern.source_line
            if pattern.first_literal is None:
                fallback.append(pattern)
            else:
                groups.setdefault(pattern.first_literal, []).append(pattern)
        object.__setattr__(
            self,
            "_first_character_groups",
            MappingProxyType({key: tuple(value) for key, value in groups.items()}),
        )
        object.__setattr__(self, "_fallback_patterns", tuple(fallback))

    def candidate_patterns(self, first_characters: Iterable[str]) -> tuple[GitIgnorePattern, ...]:
        """Return rules that could match candidates beginning with these characters."""
        groups = (self._first_character_groups.get(char, ()) for char in first_characters)
        return tuple(chain(self._fallback_patterns, chain.from_iterable(groups)))


@dataclass(frozen=True, slots=True, kw_only=True)
class GitIgnoreFile(Generic[SpecT]):
    """An ignore file's provenance, backend-specific compiled rules, and matcher.

    Attributes:
        source: Human-readable description of the ignore-file origin.
        spec: Compiled rule set produced by ``matcher``; its type is preserved by this generic.
        matcher: Backend that compiled ``spec`` and can evaluate paths against it.
    """

    source: str
    spec: SpecT
    matcher: GitIgnoreMatcher[SpecT]
