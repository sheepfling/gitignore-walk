"""Tests for candidate grouping in the portable pattern matcher."""

from pathlib import Path

from gitignore_walk import (
    GitIgnorePattern,
    GitIgnorePolicy,
    GitIgnoreSpec,
    RegexMatcher,
    parse_gitignore,
)


def _full_scan(spec: GitIgnoreSpec, target: str, *, is_directory: bool) -> GitIgnorePattern | None:
    """Scan all rules in source order for each ancestor and then the target."""
    parts = target.split("/")
    for end in range(1, len(parts) + 1):
        path = "/".join(parts[:end])
        last = end == len(parts)
        winner = None
        for rule in spec.patterns:
            if last and rule.directory_only and not is_directory:
                continue
            candidate = parts[end - 1] if rule.basename_only else path
            if rule.expression.fullmatch(candidate):
                winner = rule
        if last or (winner is not None and winner.include):
            return winner
    return None


def test_candidate_groups_preserve_last_matching_rule_order(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text("z*\n*.tmp\na*\nzoo.tmp\n", encoding="utf-8")
    decision = GitIgnorePolicy(tmp_path, initial_excludes=()).explain("zoo.tmp")
    assert (decision.ignored, decision.pattern, decision.line) == (True, "zoo.tmp", 4)


def test_candidate_groups_match_full_scan_for_quirky_rules() -> None:
    rules = [
        r"\#literal",
        r"\!literal",
        r"\*literal",
        r"\?literal",
        r"\[literal",
        "[^a].txt",
        "[!0-4].txt",
        "[]a].txt",
        r"[a\]b].txt",
        "/root-only.txt",
        "nested/path.txt",
        "folder/",
        "!folder/rescue.txt",
        "src/",
        "!src/",
        "src/*",
        "!src/deep/",
        "a/**/b.txt",
        "**/generated/*.md",
        "?.txt",
        "foo\\ bar",
        "*.txt",
        "!keep.txt",
        "z-literal",
    ]
    targets = [
        "#literal",
        "!literal",
        "*literal",
        "?literal",
        "[literal",
        "b.txt",
        "a.txt",
        "5.txt",
        "].txt",
        "root-only.txt",
        "nested/root-only.txt",
        "nested/path.txt",
        "folder",
        "folder/file.txt",
        "folder/rescue.txt",
        "src/main.py",
        "src/deep/main.py",
        "a/b.txt",
        "a/x/y/b.txt",
        "generated/file.md",
        "deep/generated/file.md",
        "foo bar",
        "keep.txt",
        "z-literal",
        "é-file.txt",
        "line\nbreak.txt",
    ]
    spec = parse_gitignore(rules, source="quirky benchmark corpus")

    matcher = RegexMatcher()
    for target in targets:
        for is_directory in (False, True):
            expected = _full_scan(spec, target, is_directory=is_directory)
            actual = matcher.match(
                spec,
                target,
                source="quirky benchmark corpus",
                is_directory=is_directory,
            )
            if expected is None:
                assert actual is None, target
            else:
                assert actual is not None, target
                assert actual.pattern == expected.pattern, target
                assert actual.line == expected.source_line, target
                assert actual.ignored == expected.include, target
