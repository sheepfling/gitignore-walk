"""Compatibility checks from the perspective of a package consumer."""

from __future__ import annotations

import inspect
from typing import TypeAliasType, get_args, get_origin, get_type_hints

import gitignore_walk as api
from gitignore_walk import environment, errors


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
    assert expected <= set(api.__all__)
    # Bind representative existing calls without executing Git or touching the filesystem.
    inspect.signature(api.GitIgnoreDecision).bind("a", True, "rules", "*", 1)
    inspect.signature(api.GitIgnoreWalkEntry).bind(".", [], [])
    inspect.signature(api.GitIgnoreSpec).bind(patterns=())
    inspect.signature(api.GitIgnorePattern).bind(True, "x", 1, False, True, None, "x")
    inspect.signature(api.GitIgnoreError).bind(
        "message", operation="read", path="a", source="rules"
    )
    inspect.signature(api.GitIgnoreParseError).bind(
        "message", source="rules", line=1, pattern="x", reason="bad"
    )
    for policy in (api.GitIgnorePolicy, api.GitStandardPolicy):
        inspect.signature(policy).bind(".")
        for query in (policy.explain, policy.is_ignored, policy.trace, policy.resolve_target):
            inspect.signature(query).bind(None, target="a")
        for batch in (policy.iter_explain, policy.iter_ignored):
            inspect.signature(batch).bind(None, targets=["a"], batch_size=1)
    for walk in (api.GitIgnoreWalker.walk, api.GitIgnoreWalker.iter_files):
        inspect.signature(walk).bind(None, ".", topdown=False, selection="all", onerror=None)


def test_package_types_in_public_annotations_have_public_imports() -> None:
    exported = {
        getattr(module, name) for module in (api, environment, errors) for name in module.__all__
    }

    def check_type(annotation: object) -> None:
        if isinstance(annotation, TypeAliasType):
            check_type(annotation.__value__)
            return
        # Callable parameter lists are represented as lists inside get_args().
        if isinstance(annotation, list):
            for parameter in annotation:
                check_type(parameter)
            return
        origin = get_origin(annotation) or annotation
        if inspect.isclass(origin) and origin.__module__.startswith("gitignore_walk."):
            assert origin in exported, origin
        for argument in get_args(annotation):
            check_type(argument)

    def check_annotations(symbol: object) -> None:
        for name, annotation in get_type_hints(symbol).items():
            if not name.startswith("_"):
                check_type(annotation)

    for symbol in exported:
        if inspect.isclass(symbol) or inspect.isfunction(symbol):
            check_annotations(symbol)
        else:
            check_type(symbol)
        if inspect.isclass(symbol):
            for name, member in inspect.getmembers(symbol):
                if name.startswith("_") and name not in ("__init__", "__new__"):
                    continue
                if isinstance(member, property):
                    member = member.fget
                if inspect.isfunction(member) and member.__module__.startswith("gitignore_walk."):
                    check_annotations(member)
