"""Compatibility checks from the perspective of a package consumer."""

from __future__ import annotations

from inspect import getmembers, isclass, isfunction, signature
from typing import get_args, get_origin, get_type_hints

import gitignore_walk
from gitignore_walk import (
    GitIgnoreDecision,
    GitIgnoreError,
    GitIgnoreParseError,
    GitIgnorePattern,
    GitIgnorePolicy,
    GitIgnoreSpec,
    GitIgnoreWalkEntry,
    GitIgnoreWalker,
    GitStandardPolicy,
    environment,
    errors,
)


def test_supported_imports_and_call_shapes() -> None:
    # These are previously supported names. Additions are compatible.
    expected = {
        "GitIgnoreDecision",
        "GitIgnoreError",
        "GitIgnoreMatch",
        "GitIgnoreMatcher",
        "GitIgnoreParseError",
        "GitIgnorePattern",
        "GitIgnorePolicy",
        "GitIgnoreSpec",
        "GitIgnoreTrace",
        "GitIgnoreTraceMatch",
        "GitIgnoreWalkEntry",
        "GitIgnoreWalker",
        "GitStandardPolicy",
        "IgnorePolicy",
        "PathInput",
        "RegexMatcher",
        "WalkSelection",
        "is_gitignored",
        "matches_gitignore",
        "parse_gitignore",
    }
    assert expected <= set(gitignore_walk.__all__)
    # Bind representative existing calls without executing Git or touching the filesystem.
    signature(GitIgnoreDecision).bind("a", True, "rules", "*", 1)
    signature(GitIgnoreWalkEntry).bind(".", [], [])
    signature(GitIgnoreSpec).bind(patterns=())
    signature(GitIgnorePattern).bind(True, "x", 1, False, True, None, "x")
    signature(GitIgnoreError).bind("message", operation="read", path="a", source="rules")
    signature(GitIgnoreParseError).bind(
        "message", source="rules", line=1, pattern="x", reason="bad"
    )
    for policy in (GitIgnorePolicy, GitStandardPolicy):
        signature(policy).bind(".")
        for query in (policy.explain, policy.is_ignored, policy.trace, policy.resolve_target):
            signature(query).bind(None, target="a")
        for batch in (policy.iter_explain, policy.iter_ignored):
            signature(batch).bind(None, targets=["a"], batch_size=1)
    for walk in (GitIgnoreWalker.walk, GitIgnoreWalker.iter_files):
        signature(walk).bind(None, ".", topdown=False, selection="all", onerror=None)


def test_package_types_in_public_annotations_have_public_imports() -> None:
    exported = {
        getattr(module, name)
        for module in (gitignore_walk, environment, errors)
        for name in module.__all__
    }

    def check_type(annotation: object) -> None:
        # Callable parameter lists are represented as lists inside get_args().
        if isinstance(annotation, list):
            for parameter in annotation:
                check_type(parameter)
            return
        origin = get_origin(annotation) or annotation
        if isclass(origin) and origin.__module__.startswith("gitignore_walk."):
            assert origin in exported, origin
        for argument in get_args(annotation):
            check_type(argument)

    def check_annotations(symbol: object) -> None:
        for name, annotation in get_type_hints(symbol).items():
            if not name.startswith("_"):
                check_type(annotation)

    for symbol in exported:
        if isclass(symbol) or isfunction(symbol):
            check_annotations(symbol)
        else:
            check_type(symbol)
        if isclass(symbol):
            for name, member in getmembers(symbol):
                if name.startswith("_") and name not in ("__init__", "__new__"):
                    continue
                if isinstance(member, property):
                    member = member.fget
                if isfunction(member) and member.__module__.startswith("gitignore_walk."):
                    check_annotations(member)
