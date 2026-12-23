"""Compare full ordered rule scans with first-character candidate groups.

Run from the repository root with ``PYTHONPATH=src python
benchmarks/compare_pattern_candidates.py``. The generated corpora intentionally separate selective
literal prefixes from wildcard-first rules.
"""

from __future__ import annotations

from argparse import ArgumentParser, ArgumentTypeError
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import median
from timeit import repeat
from typing import Final

from gitignore_walk import parse_gitignore

_DEFAULT_RULE_COUNT: Final[int] = 2_000
_DEFAULT_TARGET_COUNT: Final[int] = 1_000
_DEFAULT_REPEATS: Final[int] = 5


@dataclass(frozen=True, slots=True, kw_only=True)
class _Timings:
    full: float
    indexed: float


def _compare(patterns: Iterable[str], targets: Sequence[str], *, repeats: int) -> _Timings:
    spec = parse_gitignore(patterns, source="synthetic benchmark")

    def full_scan() -> int:
        last_line = 0
        for target in targets:
            decision = None
            for pattern in spec.patterns:
                if pattern.matches(target, is_directory=False):
                    decision = pattern
            if decision is not None:
                last_line += decision.source_line
        return last_line

    def candidate_scan() -> int:
        last_line = 0
        for target in targets:
            characters = {part[0] for part in target.split("/") if part}
            decision = None
            for pattern in spec.candidate_patterns(characters):
                if pattern.matches(target, is_directory=False) and (
                    decision is None or pattern.source_line > decision.source_line
                ):
                    decision = pattern
            if decision is not None:
                last_line += decision.source_line
        return last_line

    full = median(repeat(full_scan, number=1, repeat=repeats))
    indexed = median(repeat(candidate_scan, number=1, repeat=repeats))
    return _Timings(full=full, indexed=indexed)


def _positive_count(text: str) -> int:
    count = int(text)
    if count < 1:
        raise ArgumentTypeError("must be positive")
    return count


def main(argv: Sequence[str] | None = None) -> int:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--rules", type=_positive_count, default=_DEFAULT_RULE_COUNT)
    parser.add_argument("--targets", type=_positive_count, default=_DEFAULT_TARGET_COUNT)
    parser.add_argument("--repeats", type=_positive_count, default=_DEFAULT_REPEATS)
    arguments = parser.parse_args(argv)

    rule_count = arguments.rules
    target_count = arguments.targets
    selective_patterns = [
        f"{chr(97 + index % 26)}group-{index:04d}/artifact-{index:04d}.tmp"
        for index in range(rule_count)
    ]
    selective_targets = [f"qqq-{index:05d}/keep-{index:05d}.bin" for index in range(target_count)]
    wildcard_patterns = [f"*.ext{index:04d}" for index in range(rule_count)]
    wildcard_targets = [f"path-{index:05d}/keep-{index:05d}.bin" for index in range(target_count)]

    def report(name: str, *, patterns: Iterable[str], targets: Sequence[str]) -> None:
        times = _compare(patterns, targets, repeats=arguments.repeats)
        print(
            f"{name}: {rule_count} rules / {target_count} targets; "
            f"full={times.full:.3f}s; indexed={times.indexed:.3f}s; "
            f"speedup={times.full / times.indexed:.2f}x"
        )

    report("selective literal prefixes", patterns=selective_patterns, targets=selective_targets)
    report("wildcard-first extensions", patterns=wildcard_patterns, targets=wildcard_targets)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
