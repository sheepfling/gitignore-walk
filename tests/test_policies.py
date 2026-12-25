"""Portable compatibility and isolated comparisons with Git's actual evaluator."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import replace
from pathlib import Path, PureWindowsPath
from typing import ClassVar, Literal
from unittest.mock import patch

import pytest

from ignore_walk import IgnoreDecision, IgnoreDiagnostic, IgnoreError, IgnorePolicy, IgnoreWalker
from ignore_walk._environment import EnvVar
from ignore_walk._schemes.git import portable as _portable
from ignore_walk.git import (
    GitIgnoreError,
    GitIgnoreSpec,
    GitNativePolicy,
    GitNativePolicyConfig,
    GitPortablePolicy,
    GitPortablePolicyConfig,
    GitPreferNativePolicyConfig,
    matches_gitignore,
    parse_gitignore,
)
from ignore_walk.mercurial import MercurialIgnoreError
from ignore_walk.runtime import PolicyRuntime
from ignore_walk.selection import discover_policy


class RepositoryCase:
    @pytest.fixture(autouse=True)
    def setup_repository(self, tmp_path: Path) -> Iterator[None]:
        self.base = tmp_path.resolve()
        self.root = self.base / "repo"
        self.root.mkdir()
        self.home = self.base / "home"
        self.home.mkdir()
        self.environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(EnvVar.GIT_PREFIX_FILTER)
        }
        self.environment.update(
            {
                EnvVar.HOME: str(self.home),
                EnvVar.USERPROFILE: str(self.home),
                EnvVar.XDG_CONFIG_HOME: str(self.home / "xdg"),
                EnvVar.GIT_CONFIG_NOSYSTEM: "1",
                EnvVar.GIT_CONFIG_GLOBAL: str(self.home / "config"),
                EnvVar.GIT_AUTHOR_NAME: "Test",
                EnvVar.GIT_AUTHOR_EMAIL: "test@example.invalid",
                EnvVar.GIT_COMMITTER_NAME: "Test",
                EnvVar.GIT_COMMITTER_EMAIL: "test@example.invalid",
                EnvVar.GIT_TERMINAL_PROMPT: "0",
            }
        )
        self.environment_patch = patch.dict(os.environ, self.environment, clear=True)
        self.environment_patch.start()
        try:
            yield
        finally:
            self.environment_patch.stop()

    def write(self, relative: str, text: str = "content\n") -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def git(self, *arguments: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["git", "-C", str(self.root), *arguments],
            env=self.environment,
            capture_output=True,
            check=True,
        )

    def init(self) -> None:
        if not shutil.which("git"):
            pytest.skip("Git is required for oracle comparisons")
        self.git("init", "--quiet")

    def native(self, **kwargs: object) -> GitNativePolicy:
        return GitNativePolicy(self.root, environment=self.environment, **kwargs)

    def symlink(self, target: Path, name: str) -> Path:
        path = self.root / name
        try:
            path.symlink_to(target, target_is_directory=target.is_dir())
        except OSError as error:
            pytest.skip(f"symlinks unavailable: {error}")
        return path


class NonPruningPolicy(IgnorePolicy):
    """Small scheme-neutral policy fixture whose ignored parents may have included children."""

    @property
    def scheme(self) -> str:
        return "test"

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def resolve_target(self, target: str | os.PathLike[str]) -> Path:
        path = Path(target)
        resolved = path.resolve() if path.is_absolute() else (self.root / path).resolve()
        if not resolved.is_relative_to(self.root):
            raise ValueError("target outside policy root")
        return resolved

    def explain(self, target: str | os.PathLike[str]) -> IgnoreDecision:
        path = self.resolve_target(target)
        return IgnoreDecision(
            path=path,
            ignored=path.relative_to(self.root).as_posix() == "ignored",
            scheme=self.scheme,
            source="test-ignore-property",
            pattern="allow visible descendants",
            property_name="test-ignore-property",
            scope="repository-root",
            reason="test-include-rule",
            discovery_complete=True,
        )

    def iter_explain(
        self,
        targets: Iterable[str | os.PathLike[str]],
        *,
        batch_size: int = 256,
    ) -> Iterator[IgnoreDecision]:
        del batch_size
        yield from (self.explain(target) for target in targets)


class MembershipPolicy(NonPruningPolicy):
    """Scheme-neutral fixture whose rule matches and membership results are independent."""

    memberships: ClassVar[dict[str, Literal["versioned", "unversioned"] | None]] = {
        "tracked-ignored.tmp": "versioned",
        "loose-ignored.tmp": "unversioned",
        "unknown-ignored.tmp": None,
        "visible.tmp": "unversioned",
    }

    def explain(self, target: str | os.PathLike[str]) -> IgnoreDecision:
        decision = super().explain(target)
        membership = self.memberships.get(decision.path.name)
        if decision.path.name not in self.memberships:
            return decision
        return replace(
            decision,
            ignored=decision.path.name != "visible.tmp",
            membership=membership,
        )


class TestPolicyContract(RepositoryCase):
    def test_decision_model_carries_neutral_provenance_and_diagnostics(self) -> None:
        diagnostic = IgnoreDiagnostic(
            code="source-unavailable",
            message="One configured ignore source could not be read.",
            source="working-copy ignore property",
        )
        decision = IgnoreDecision(
            path=self.root / "child.txt",
            ignored=False,
            scheme="future-scheme",
            source="svn:ignore",
            property_name="svn:ignore",
            line=None,
            scope="parent-directory",
            reason="no-matching-rule",
            discovery_complete=False,
            diagnostics=(diagnostic,),
        )

        assert decision.scheme == "future-scheme"
        assert decision.property_name == "svn:ignore"
        assert decision.scope == "parent-directory"
        assert not decision.discovery_complete
        assert decision.diagnostics == (diagnostic,)

    @pytest.mark.parametrize("topdown", [True, False])
    def test_walker_keeps_ignored_directories_when_policy_cannot_prune(self, topdown: bool) -> None:
        ignored = self.root / "ignored"
        ignored.mkdir()
        visible = ignored / "visible.txt"
        visible.write_text("visible\n", encoding="utf-8")
        walker = IgnoreWalker(NonPruningPolicy(self.root))

        assert list(walker.iter_files(topdown=topdown)) == [visible]
        rows = list(walker.walk(topdown=topdown))
        root_entry = next(entry for entry in rows if entry.directory == self.root)
        assert root_entry.dir_names == ["ignored"]
        child_decision = walker.policy.explain(visible)
        assert child_decision.scheme == "test"
        assert child_decision.property_name == "test-ignore-property"
        assert child_decision.discovery_complete
        assert not child_decision.diagnostics
        trace = walker.policy.trace(visible)
        assert trace.matches[0].scheme == "test"
        assert trace.matches[0].property_name == "test-ignore-property"
        assert trace.matches[0].line is None

    @pytest.mark.parametrize("topdown", [True, False])
    def test_walker_selects_by_membership_without_changing_ignore_decisions(
        self, topdown: bool
    ) -> None:
        for name in MembershipPolicy.memberships:
            self.write(name)
        policy = MembershipPolicy(self.root)
        walker = IgnoreWalker(policy)
        tracked_ignored = self.root / "tracked-ignored.tmp"
        loose_ignored = self.root / "loose-ignored.tmp"
        unknown_ignored = self.root / "unknown-ignored.tmp"
        visible = self.root / "visible.tmp"

        assert policy.explain(tracked_ignored).ignored
        assert policy.explain(tracked_ignored).membership == "versioned"
        assert set(walker.iter_files(topdown=topdown, selection="included")) == {
            tracked_ignored,
            visible,
        }
        assert set(walker.iter_files(topdown=topdown, selection="ignored")) == {
            loose_ignored,
            unknown_ignored,
        }
        assert set(walker.iter_files(topdown=topdown, selection="all")) == {
            tracked_ignored,
            loose_ignored,
            unknown_ignored,
            visible,
        }

    @pytest.mark.parametrize("native", [False, True])
    def test_directory_negation_only_reopens_parent(self, native: bool) -> None:
        if native:
            self.init()
        self.write(".gitignore", "*.log\n!src/\n")
        log = self.write("src/debug.log")
        plain = self.write("src/main.py")
        policy = self.native() if native else GitPortablePolicy(self.root)
        assert policy.explain(log).pattern == "*.log"
        assert policy.explain(plain).pattern is None
        assert policy.trace(log).decision == policy.explain(log)
        assert policy.is_ignored_many([log, plain]) == [True, False]
        walker = IgnoreWalker(policy)
        assert list(walker.iter_files("src")) == [plain]
        assert list(walker.iter_files("src", selection="ignored")) == [log]

    def test_single_spec_resolves_each_parent_before_child(self) -> None:
        for rules in (["*.log", "!src/"], ["src/", "!src/debug.log"]):
            spec = parse_gitignore(rules, source="test")
            assert matches_gitignore(spec, "src/debug.log", is_directory=False)

    def test_reopened_parent_does_not_block_lower_priority_file_rule(self) -> None:
        self.write(".git/info/exclude", "src/\n*.log\n")
        self.write(".gitignore", "!src/\n")
        plain = self.write("src/main.py")
        policy = GitPortablePolicy(self.root)
        assert policy.explain(plain).pattern is None
        assert policy.explain("src/debug.log").pattern == "*.log"

    @pytest.mark.parametrize("native", [False, True])
    def test_baseline_parent_blocks_child_negation(self, native: bool) -> None:
        if native:
            self.init()
        target = self.write("src/debug.log")
        rules = [".git", "src/", "!src/debug.log"]
        factory = GitNativePolicy if native else GitPortablePolicy
        policy = factory(self.root, initial_excludes=rules)
        decision = policy.explain(target)
        assert decision.ignored and decision.pattern == "src/"
        assert policy.trace(target).decision == decision
        walker = IgnoreWalker(policy)
        for topdown in (True, False):
            included = set(walker.iter_files(topdown=topdown))
            ignored = set(walker.iter_files(selection="ignored", topdown=topdown))
            assert target in ignored and not included.intersection(ignored)
            assert included | ignored == set(walker.iter_files(selection="all", topdown=topdown))
        reopened = factory(self.root, initial_excludes=[*rules, "!src/"])
        assert not reopened.is_ignored(target)
        assert target in IgnoreWalker(reopened).iter_files()

    @pytest.mark.skipif(os.name == "nt", reason="Windows disallows colons in ordinary filenames")
    def test_native_colon_names_are_literal(self) -> None:
        self.init()
        self.write(".gitignore", "*.log\nplain.txt\n")
        log = self.write(":(literal)debug.log")
        plain = self.write(":plain.txt")
        policy = self.native()
        assert policy.explain(log).pattern == "*.log"
        assert policy.is_ignored_many([plain, log]) == [False, True]
        assert set(IgnoreWalker(policy).iter_files()) == {
            plain,
            self.root / ".gitignore",
        }

    @pytest.mark.parametrize("native", [False, True])
    def test_negation_provenance(self, native: bool) -> None:
        if native:
            self.init()
        self.write(".gitignore", "*.log\n")
        self.write("src/.gitignore", "!keep.log\n")
        policy = self.native() if native else GitPortablePolicy(self.root)
        target = "src/keep.log"
        decision = policy.explain(target)
        assert (decision.ignored, decision.pattern, decision.line) == (False, "!keep.log", 1)
        assert decision.source and Path(decision.source).as_posix().endswith("src/.gitignore")
        assert policy.explain_many([target]) == [decision]
        trace = policy.trace(target)
        assert trace.decision == decision
        assert [m.pattern for m in trace.matches if m.effective] == ["!keep.log"]

    def test_trace_omits_parent_negation_after_reinclusion(self) -> None:
        self.write(".gitignore", "src/\n!src/\n")
        self.write("src/.gitignore", "*.log\n")
        policy = GitPortablePolicy(self.root)
        trace = policy.trace("src/debug.log")
        assert [match.pattern for match in trace.matches] == ["*.log"]
        assert trace.decision == policy.explain("src/debug.log")
        assert trace.decision.ignored

    @pytest.mark.parametrize("native", [False, True])
    @pytest.mark.parametrize("topdown", [False, True])
    def test_invalid_walk_start(self, native: bool, topdown: bool) -> None:
        if native:
            self.init()
        policy = self.native() if native else GitPortablePolicy(self.root)
        walker = IgnoreWalker(policy)
        self.write("file.txt")
        (self.root / "empty").mkdir()
        assert list(walker.iter_files("empty")) == []
        for top, expected in {"missing": FileNotFoundError, "file.txt": NotADirectoryError}.items():
            with pytest.raises(expected):
                list(walker.iter_files(top, topdown=topdown))
            errors: list[OSError] = []
            assert list(walker.walk(top, topdown=topdown, onerror=errors.append)) == []
            assert len(errors) == 1 and isinstance(errors[0], expected)
            assert Path(errors[0].filename) == self.root / top

    @pytest.mark.parametrize("native", [False, True])
    def test_batch_inputs(self, native: bool) -> None:
        if native:
            self.init()
        policy = self.native() if native else GitPortablePolicy(self.root)
        with pytest.raises(TypeError, match="targets"):
            policy.explain_many("a.log")
        with pytest.raises(TypeError, match="targets"):
            policy.explain_many(self.root / "a.log")
        with pytest.raises(TypeError, match="text paths"):
            policy.explain_many(b"a.log")
        with pytest.raises(TypeError):
            policy.explain_many(None)
        with pytest.raises(TypeError, match="batch_size"):
            list(policy.iter_explain([], batch_size=True))

    @pytest.mark.parametrize("native", [False, True])
    def test_batch_and_lazy_contract(self, native: bool) -> None:
        if native:
            self.init()
        self.write(".gitignore", "*.tmp\n")
        policy: IgnorePolicy = self.native() if native else GitPortablePolicy(self.root)
        assert isinstance(policy, IgnorePolicy)
        if native:
            assert not isinstance(policy, GitPortablePolicy)
        targets = ["a.tmp", "keep.txt", "b.tmp"]
        decisions = policy.explain_many(targets)
        assert isinstance(decisions, list)
        assert [item.ignored for item in decisions] == [True, False, True]
        decisions.pop()
        flags = policy.is_ignored_many(targets)
        assert flags == [True, False, True]
        flags.append(False)
        consumed: list[str] = []

        def source() -> Iterator[str]:
            for target in targets:
                consumed.append(target)
                yield target

        lazy = policy.iter_explain(source(), batch_size=2)
        assert consumed == []
        assert next(lazy).ignored
        assert len(consumed) == (2 if native else 1)
        assert [item.ignored for item in lazy] == [False, True]
        assert list(policy.iter_ignored(iter(targets), batch_size=2)) == [True, False, True]
        assert policy.explain_many([]) == []
        assert policy.is_ignored_many([]) == []
        with pytest.raises(ValueError, match="batch_size"):
            list(policy.iter_explain([], batch_size=0))

    def test_portable_lazy_iteration_shares_snapshot(self) -> None:
        ignore = self.write(".gitignore", "*.tmp\n")
        policy = GitPortablePolicy(self.root)
        lazy = policy.iter_ignored(["a.tmp", "b.tmp"])
        assert next(lazy)
        ignore.write_text("", encoding="utf-8")
        assert list(lazy) == [True]
        assert not policy.is_ignored("b.tmp")


class TestPortable(RepositoryCase):
    def test_parser_preserves_source_lines_and_escaped_literals(self) -> None:
        spec = parse_gitignore(
            ["# ignored comment", "", r"\#literal", r"\!literal", "space\\ ", "*.tmp"],
            source="test",
        )
        assert isinstance(spec, GitIgnoreSpec)
        assert [pattern.source_line for pattern in spec.patterns] == [3, 4, 5, 6]
        assert matches_gitignore(spec, "#literal", is_directory=False)
        assert matches_gitignore(spec, "!literal", is_directory=False)
        assert matches_gitignore(spec, "space ", is_directory=False)
        assert matches_gitignore(spec, "nested/drop.tmp", is_directory=False)
        assert not (matches_gitignore(spec, "space", is_directory=False))

    def test_parser_handles_slash_scope_double_star_and_directory_inheritance(self) -> None:
        spec = parse_gitignore(
            ["/root-only", "docs/draft.md", "**/generated/*.json", "cache/", "a/**/b.txt"],
            source="test",
        )
        assert matches_gitignore(spec, "root-only", is_directory=False)
        assert not (matches_gitignore(spec, "nested/root-only", is_directory=False))
        assert matches_gitignore(spec, "docs/draft.md", is_directory=False)
        assert not (matches_gitignore(spec, "nested/docs/draft.md", is_directory=False))
        assert matches_gitignore(spec, "one/generated/data.json", is_directory=False)
        assert matches_gitignore(spec, "cache/nested/file", is_directory=False)
        assert not (matches_gitignore(spec, "cache", is_directory=False))
        assert matches_gitignore(spec, "a/x/y/b.txt", is_directory=False)
        assert matches_gitignore(spec, "a/b.txt", is_directory=False)

    def test_public_matcher_normalizes_pathlike_edges(self) -> None:
        spec = parse_gitignore(["nested/drop.tmp"], source="test")
        assert matches_gitignore(spec, Path("nested/drop.tmp"), is_directory=False)
        assert matches_gitignore(spec, PureWindowsPath(r"nested\drop.tmp"), is_directory=False)
        for path in (Path("../drop.tmp"), Path("/drop.tmp"), PureWindowsPath(r"C:\drop.tmp")):
            with pytest.raises(ValueError):
                matches_gitignore(spec, path, is_directory=False)

    def test_character_class_negation_and_escaped_closing_bracket(self) -> None:
        caret_negated = parse_gitignore(["[^a].txt"], source="test")
        assert not matches_gitignore(caret_negated, "a.txt", is_directory=False)
        assert matches_gitignore(caret_negated, "b.txt", is_directory=False)

        escaped_close = parse_gitignore([r"[a\]b].txt"], source="test")
        assert all(
            matches_gitignore(escaped_close, name, is_directory=False)
            for name in ("a.txt", "].txt", "b.txt")
        )
        assert not matches_gitignore(escaped_close, "c.txt", is_directory=False)

    def test_recursive_trailing_double_star_matches_newlines(self) -> None:
        spec = parse_gitignore(["a/**"], source="test")
        assert matches_gitignore(spec, "a/line\nbreak", is_directory=False)

    def test_global_excludes_fall_back_to_home_config(self) -> None:
        os.environ.pop(EnvVar.XDG_CONFIG_HOME)
        global_excludes = self.home / ".config" / "git" / "ignore"
        global_excludes.parent.mkdir(parents=True)
        global_excludes.write_text("*.user-global\n", encoding="utf-8")

        policy = GitPortablePolicy(self.root)
        decision = policy.explain("generated.user-global")
        assert decision.ignored
        assert decision.source == f"user-global excludes {global_excludes}"

    def test_default_global_excludes_and_repository_precedence(self) -> None:
        global_excludes = self.home / "xdg" / "git" / "ignore"
        global_excludes.parent.mkdir(parents=True)
        global_excludes.write_text("*.tmp\n*.global\n", encoding="utf-8")
        self.write(".gitignore", "!keep.tmp\n")

        policy = GitPortablePolicy(self.root)
        assert policy.is_ignored("drop.tmp")
        drop_decision = policy.explain("drop.tmp")
        assert drop_decision.source is not None
        assert str(global_excludes) in drop_decision.source
        assert not (policy.is_ignored("keep.tmp"))
        assert policy.is_ignored("file.global")

    def test_global_info_and_repository_ignore_precedence(self) -> None:
        global_excludes = self.home / "xdg" / "git" / "ignore"
        global_excludes.parent.mkdir(parents=True)
        global_excludes.write_text(
            "*.tmp\n!info.tmp\n/nested/global-root.tmp\n",
            encoding="utf-8",
        )
        self.write(".git/info/exclude", "info.tmp\n!repo.tmp\n")
        self.write(".gitignore", "repo.tmp\n")
        nested_root = self.root / "nested"
        nested_root.mkdir()
        self.write("nested/.gitignore", "!nested.tmp\n")

        policy = GitPortablePolicy(nested_root)
        info_decision = policy.explain("info.tmp")
        repo_decision = policy.explain("repo.tmp")
        nested_decision = policy.explain("nested.tmp")
        anchored_global_decision = policy.explain("global-root.tmp")

        assert info_decision.ignored
        assert info_decision.source is not None
        assert "info/exclude" in info_decision.source
        assert repo_decision.ignored
        assert repo_decision.source is not None
        assert "repository .gitignore" in repo_decision.source
        assert not nested_decision.ignored
        assert anchored_global_decision.ignored
        assert anchored_global_decision.source is not None
        assert "user-global excludes" in anchored_global_decision.source

    def test_upward_discovery_reads_repository_and_info_excludes(self) -> None:
        self.write(".gitignore", "*.tmp\n!repo-keep.tmp\n")
        self.write(".git/info/exclude", "*.cache\n!keep.cache\n")
        nested_root = self.root / "packages" / "project"
        nested_root.mkdir(parents=True)
        self.write("packages/project/.gitignore", "!nested-keep.tmp\n")

        policy = GitPortablePolicy(nested_root)
        assert policy.is_ignored("drop.tmp")
        assert not (policy.is_ignored("repo-keep.tmp"))
        assert not (policy.is_ignored("nested-keep.tmp"))
        assert policy.is_ignored("drop.cache")
        assert not (policy.is_ignored("keep.cache"))
        cache_decision = policy.explain("drop.cache")
        assert cache_decision.source is not None
        assert "info/exclude" in cache_decision.source

    def test_upward_discovery_reads_worktree_gitfile_common_excludes(self) -> None:
        git_dir = self.base / "worktrees" / "checkout"
        common_dir = self.base / "shared-git-dir"
        git_dir.mkdir(parents=True)
        (git_dir / "commondir").write_text(str(common_dir), encoding="utf-8")
        info = common_dir / "info"
        info.mkdir(parents=True)
        (info / "exclude").write_text("*.worktree\n", encoding="utf-8")
        self.write(".git", f"gitdir: {git_dir}\n")
        nested_root = self.root / "src" / "package"
        nested_root.mkdir(parents=True)

        policy = GitPortablePolicy(nested_root)
        assert policy.is_ignored("ignored.worktree")
        worktree_decision = policy.explain("ignored.worktree")
        assert worktree_decision.source is not None
        assert "info/exclude" in worktree_decision.source

    def test_point_batch_and_helpers(self) -> None:
        self.write(".gitignore", "# comment\n*.tmp\n!keep.tmp\n")
        drop = self.write("drop.tmp")
        keep = self.write("keep.tmp")
        policy = GitPortablePolicy(self.root)
        assert policy.is_ignored("drop.tmp")
        assert policy.is_ignored_many([drop, keep, "missing.txt"]) == [True, False, False]
        decision = policy.explain(drop)
        assert (decision.path, decision.pattern, decision.line) == (drop, "*.tmp", 2)
        assert decision.scheme == policy.scheme == "git"
        assert decision.reason == "matched-rule"
        assert decision.discovery_complete
        assert not decision.diagnostics
        assert decision.source is not None
        assert str(self.root / ".gitignore") in decision.source
        included = policy.explain(keep)
        assert not included.ignored
        assert included.pattern == "!keep.tmp"
        assert included.line == 3 and included.scope == "."
        assert included == policy.trace(keep).decision
        spec = parse_gitignore(["cache/"], source="test")
        assert matches_gitignore(spec, "cache", is_directory=True)
        assert not (matches_gitignore(spec, "cache", is_directory=False))

    def test_pattern_entry_and_inherited_match(self) -> None:
        pattern = parse_gitignore(["cache/"], source="test").patterns[0]
        assert pattern.matches("cache/file", is_directory=False)
        assert not pattern.matches(".", is_directory=True)
        assert not pattern.matches_entry("cache/file", is_directory=False)
        assert pattern.matches_entry(Path("cache"), is_directory=True)
        with pytest.raises(ValueError, match="metadata"):
            replace(pattern, directory_only=False)
        with pytest.raises(ValueError, match="positive integer"):
            replace(pattern, source_line=0)
        with pytest.raises(TypeError, match="iterable of lines"):
            parse_gitignore("cache/", source="test")

    def test_baseline_is_authoritative(self) -> None:
        self.write(".gitignore", "!drop.tmp\n")
        policy = GitPortablePolicy(self.root, initial_excludes=["*.tmp"])
        assert policy.is_ignored("drop.tmp")
        assert policy.explain("drop.tmp").source == "initial Git-ignore exclusions"

    def test_parent_exclusion_cannot_be_undone(self) -> None:
        self.write(".gitignore", "build/\n!build/keep.md\n")
        self.write("build/.gitignore", "!keep.md\n")
        assert GitPortablePolicy(self.root).is_ignored("build/keep.md")

    def test_nested_rule_reports_its_effective_scope(self) -> None:
        self.write("src/.gitignore", "*.tmp\n")
        policy = GitPortablePolicy(self.root)

        decision = policy.explain("src/drop.tmp")
        trace = policy.trace("src/drop.tmp")

        assert decision.scope == "src"
        assert trace.matches[-1].scope == "src"

    def test_nested_override_after_parent_unignored(self) -> None:
        self.write(".gitignore", "*.tmp\n")
        self.write("docs/.gitignore", "!keep.tmp\n")
        policy = GitPortablePolicy(self.root)
        assert not (policy.is_ignored("docs/keep.tmp"))
        assert policy.is_ignored("docs/drop.tmp")

    def test_missing_descendant_under_ignored_parent(self) -> None:
        self.write(".gitignore", "build/\n")
        (self.root / "build").mkdir()
        decision = GitPortablePolicy(self.root).explain("build/not-created/sub/file.txt")
        assert decision.ignored
        assert decision.pattern == "build/"

    def test_fresh_batch_reads_changed_policy(self) -> None:
        ignore = self.write(".gitignore", "*.tmp\n")
        policy = GitPortablePolicy(self.root)
        assert policy.is_ignored_many(["file.tmp"]) == [True]
        ignore.write_text("!*.tmp\n", encoding="utf-8")
        assert policy.is_ignored_many(["file.tmp"]) == [False]

    def test_invalid_encoding_raises(self) -> None:
        self.write("docs/.gitignore").write_bytes(b"\xff\n*.tmp\n")
        with pytest.raises(GitIgnoreError):
            GitPortablePolicy(self.root).is_ignored("docs/drop.tmp")

    def test_outside_root_rejected(self) -> None:
        with pytest.raises(ValueError):
            GitPortablePolicy(self.root).is_ignored("../outside")
        with pytest.raises(ValueError):
            GitPortablePolicy(self.root / "missing")

    def test_symlink_escape_rejected(self) -> None:
        outside = self.base / "outside"
        outside.mkdir()
        self.symlink(outside, "escape")
        with pytest.raises(ValueError):
            GitPortablePolicy(self.root).is_ignored("escape/file")

    def test_walk_default_filter_and_ignored_descendants(self) -> None:
        self.write(".gitignore", "*.tmp\nbuild/\n")
        self.write("docs/keep.md")
        self.write("docs/drop.tmp")
        self.write("build/output")
        walker = IgnoreWalker(GitPortablePolicy(self.root))
        all_files = {
            p.relative_to(self.root).as_posix() for p in walker.iter_files(selection="all")
        }
        selected = {p.relative_to(self.root).as_posix() for p in walker.iter_files()}
        ignored = {
            p.relative_to(self.root).as_posix() for p in walker.iter_files(selection="ignored")
        }
        assert selected == {".gitignore", "docs/keep.md"}
        assert ignored == {"docs/drop.tmp", "build/output"}
        assert all_files == selected | ignored
        with pytest.raises(ValueError):
            list(walker.walk(selection="invalid"))  # type: ignore[arg-type]

    def test_topdown_directory_pruning(self) -> None:
        self.write("docs/keep.md")
        self.write("build/output")
        walker = IgnoreWalker(GitPortablePolicy(self.root))
        rows = walker.walk(selection="all")
        _, directories, _ = next(rows)
        directories.remove("build")
        assert [directory.name for directory, _, _ in rows] == ["docs"]

    @pytest.mark.parametrize("native", [False, True])
    @pytest.mark.parametrize("topdown", [False, True])
    def test_git_metadata_follows_policy_selection(self, native: bool, topdown: bool) -> None:
        if native:
            self.init()
        metadata = self.write(".git/walker-probe")
        nested_marker = self.write("nested/.git", "gitdir: elsewhere\n")
        normal = self.write("normal.txt")
        policy = self.native() if native else GitPortablePolicy(self.root)
        walker = IgnoreWalker(policy)
        assert policy.is_ignored(metadata)
        selected = set(walker.iter_files(topdown=topdown))
        assert normal in selected
        assert metadata not in selected and nested_marker not in selected
        ignored = set(walker.iter_files(selection="ignored", topdown=topdown))
        assert {metadata, nested_marker} <= ignored
        all_files = set(walker.iter_files(selection="all", topdown=topdown))
        assert {metadata, nested_marker, normal} <= all_files
        assert selected.isdisjoint(ignored)
        assert selected | ignored == all_files
        assert list(walker.iter_files(self.root / ".git")) == []
        assert metadata in set(walker.iter_files(self.root / ".git", selection="all"))

    @pytest.mark.parametrize("native", [False, True])
    def test_bottom_up_prunes_ignored_directories_before_scanning(self, native: bool) -> None:
        if native:
            self.init()
        self.write(".git/walker-probe")
        self.write("nested/.git/config")
        self.write("nested/file.txt")
        self.write(".gitignore", "build/\n")
        self.write("build/output")
        scanned: list[Path] = []
        scandir = os.scandir

        def record_scandir(path: object) -> object:
            scanned.append(Path(os.fsdecode(path)))  # type: ignore[arg-type]
            return scandir(path)  # type: ignore[call-overload]

        policy = self.native() if native else GitPortablePolicy(self.root)
        walker = IgnoreWalker(policy)
        with patch("os.scandir", side_effect=record_scandir):
            list(walker.iter_files(topdown=False))
        assert not any(".git" in path.parts for path in scanned)
        assert not any("build" in path.parts for path in scanned)

        scanned.clear()
        with patch("os.scandir", side_effect=record_scandir):
            list(walker.iter_files(topdown=False, selection="all"))
        assert any(".git" in path.parts for path in scanned)
        assert any("build" in path.parts for path in scanned)

    @pytest.mark.parametrize("native", [False, True])
    def test_empty_initial_excludes_allows_git_metadata(self, native: bool) -> None:
        if native:
            self.init()
        metadata = self.write(".git/walker-probe")
        policy = (
            self.native(initial_excludes=())
            if native
            else GitPortablePolicy(self.root, initial_excludes=())
        )
        assert metadata in set(IgnoreWalker(policy).iter_files())

    def test_discovered_symlinks_and_special_files_omitted(self) -> None:
        file = self.write("real.txt")
        self.symlink(file, "link.txt")
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.root / "fifo")
        assert list(IgnoreWalker(GitPortablePolicy(self.root)).iter_files()) == [file]

    def test_walker_uses_only_the_policy_root(self) -> None:
        policy = GitPortablePolicy(self.root, initial_excludes=["build/"])
        self.write("build/result")
        keep = self.write("keep")
        walker = IgnoreWalker(policy)
        assert walker.root is policy.root
        assert list(walker.iter_files()) == [keep]

    def test_walk_filesystem_errors_are_scheme_independent(self) -> None:
        walker = IgnoreWalker(GitPortablePolicy(self.root))
        failure = PermissionError("cannot scan")
        with patch("os.scandir", side_effect=failure):
            with pytest.raises(PermissionError) as caught:
                list(walker.walk())
            assert caught.value is failure
            errors: list[OSError] = []
            assert list(walker.walk(onerror=errors.append)) == []
            assert errors == [failure]

    def test_unapproved_directory_cannot_be_injected_into_walk(self) -> None:
        self.write(".gitignore", "private/\n")
        self.write("private/secret")
        rows = IgnoreWalker(GitPortablePolicy(self.root)).walk()
        next(rows).dir_names.extend(["private", ".."])
        assert list(rows) == []

    @pytest.mark.parametrize("kind", [GitIgnoreError, MercurialIgnoreError])
    def test_policy_error_contract(self, kind: type[IgnoreError]) -> None:
        with pytest.raises(IgnoreError) as caught:
            raise kind("failed", operation="read", source="rules", line=2)
        assert caught.value.operation == "read"
        assert caught.value.source == "rules"
        assert caught.value.line == 2

    def test_bottom_up_prunes_ignored_rows(self) -> None:
        self.write(".gitignore", "build/\n")
        self.write("build/ignored")
        rows = list(IgnoreWalker(GitPortablePolicy(self.root)).walk(topdown=False))
        assert all(directory != self.root / "build" for directory, _, _ in rows)

    def test_explicit_internal_symlink_top_legacy_behavior(self) -> None:
        file = self.write("docs/keep.md")
        link = self.symlink(file.parent, "docs-link")
        assert list(IgnoreWalker(GitPortablePolicy(self.root)).iter_files(link)) == [file]

    def test_read_failure_not_silenced(self) -> None:
        self.write(".gitignore", "*.tmp\n")
        with (
            patch.object(Path, "read_text", side_effect=PermissionError("denied")),
            pytest.raises(GitIgnoreError),
        ):
            GitPortablePolicy(self.root).is_ignored("drop.tmp")


class TestNative(RepositoryCase):
    @pytest.fixture(autouse=True)
    def setup_native_repository(self, setup_repository: None) -> None:
        self.init()

    def global_excludes(self, text: str, filename: str = "global ignore") -> Path:
        path = self.home / filename
        path.write_text(text, encoding="utf-8")
        self.git("config", "--global", "core.excludesFile", str(path))
        return path

    def test_native_nested_rule_reports_its_effective_scope(self) -> None:
        self.write("src/.gitignore", "*.tmp\n")
        decision = self.native().explain("src/drop.tmp")

        assert decision.scheme == "git"
        assert decision.scope == "src"

    def test_global_and_repository_precedence_with_provenance(self) -> None:
        source = self.global_excludes("*.tmp\n")
        self.write(".gitignore", "!keep.tmp\n")
        policy = self.native()
        drop, keep, unmatched = policy.explain_many(["drop.tmp", "keep.tmp", "plain.txt"])
        assert drop.ignored
        assert (Path(drop.source or ""), drop.line, drop.pattern) == (source, 1, "*.tmp")
        assert not keep.ignored
        assert (keep.source, keep.line, keep.pattern) == (".gitignore", 1, "!keep.tmp")
        assert unmatched == IgnoreDecision(
            self.root / "plain.txt",
            False,
            scheme="git",
            reason="no-matching-rule",
            discovery_complete=True,
        )
        assert not (GitPortablePolicy(self.root).is_ignored("drop.tmp"))

    def test_info_exclude_and_root_override(self) -> None:
        self.write(".git/info/exclude", "*.cache\n")
        self.write(".gitignore", "!keep.cache\n")
        policy = self.native()
        assert policy.is_ignored_many(["drop.cache", "keep.cache"]) == [True, False]
        assert policy.explain("drop.cache").source == ".git/info/exclude"

    def test_quoted_config_value_spaces(self) -> None:
        path = self.home / "quoted ignore file"
        path.write_text("*.tmp\n", encoding="utf-8")
        (self.home / "config").write_text(
            f'[core]\n excludesFile = "{path.as_posix()}"\n', encoding="utf-8"
        )
        assert self.native().is_ignored("drop.tmp")

    def test_config_include(self) -> None:
        source = self.home / "patterns"
        source.write_text("*.tmp\n", encoding="utf-8")
        (self.home / "included").write_text(
            f'[core]\n excludesFile = "{source.as_posix()}"\n', encoding="utf-8"
        )
        (self.home / "config").write_text("[include]\n path = included\n", encoding="utf-8")
        assert self.native().is_ignored("drop.tmp")

    def test_conditional_include(self) -> None:
        source = self.home / "patterns"
        source.write_text("*.tmp\n", encoding="utf-8")
        (self.home / "included").write_text(
            f'[core]\n excludesFile = "{source.as_posix()}"\n', encoding="utf-8"
        )
        gitdir = (self.root / ".git").as_posix()
        (self.home / "config").write_text(
            f'[includeIf "gitdir:{gitdir}"]\n path = included\n', encoding="utf-8"
        )
        assert self.native().is_ignored("drop.tmp")

    def test_last_value_wins_and_unrelated_section_is_ignored(self) -> None:
        first = self.home / "first"
        second = self.home / "second"
        first.write_text("*.first\n", encoding="utf-8")
        second.write_text("*.second\n", encoding="utf-8")
        (self.home / "config").write_text(
            f'[core]\n excludesFile = "{first.as_posix()}"\n'
            f' excludesFile = "{second.as_posix()}"\n'
            f'[unrelated]\n excludesFile = "{first.as_posix()}"\n',
            encoding="utf-8",
        )
        assert self.native().is_ignored_many(["x.first", "x.second"]) == [False, True]

    def test_local_configuration_overrides_global(self) -> None:
        self.global_excludes("*.global\n")
        source = self.home / "local"
        source.write_text("*.local\n", encoding="utf-8")
        self.git("config", "--local", "core.excludesFile", str(source))
        assert self.native().is_ignored_many(["x.global", "x.local"]) == [False, True]

    def test_git_config_global_override(self) -> None:
        source = self.home / "patterns"
        source.write_text("*.tmp\n", encoding="utf-8")
        custom = self.home / "custom-config"
        custom.write_text(f'[core]\n excludesFile = "{source.as_posix()}"\n', encoding="utf-8")
        self.environment[EnvVar.GIT_CONFIG_GLOBAL] = str(custom)
        assert self.native().is_ignored("drop.tmp")

    def test_xdg_fallback(self) -> None:
        xdg = self.home / "xdg" / "git"
        xdg.mkdir(parents=True)
        (xdg / "ignore").write_text("*.tmp\n", encoding="utf-8")
        assert self.native().is_ignored("drop.tmp")

    def test_default_home_config_location(self) -> None:
        self.environment.pop(EnvVar.GIT_CONFIG_GLOBAL)
        source = self.home / "patterns"
        source.write_text("*.tmp\n", encoding="utf-8")
        (self.home / ".gitconfig").write_text(
            f'[core]\n excludesFile = "{source.as_posix()}"\n', encoding="utf-8"
        )
        assert self.native().is_ignored("drop.tmp")

    def test_missing_configured_excludes_does_not_fall_back(self) -> None:
        xdg = self.home / "xdg" / "git"
        xdg.mkdir(parents=True)
        (xdg / "ignore").write_text("*.tmp\n", encoding="utf-8")
        self.git("config", "--global", "core.excludesFile", str(self.home / "missing"))
        assert not (self.native().is_ignored("drop.tmp"))

    def test_tilde_excludes_file(self) -> None:
        (self.home / "patterns").write_text("*.tmp\n", encoding="utf-8")
        self.git("config", "--global", "core.excludesFile", "~/patterns")
        assert self.native().is_ignored("drop.tmp")

    def test_system_config_and_environment_count_override(self) -> None:
        source = self.home / "patterns"
        source.write_text("*.tmp\n", encoding="utf-8")
        system = self.home / "system-config"
        system.write_text(f'[core]\n excludesFile = "{source.as_posix()}"\n', encoding="utf-8")
        self.environment.pop(EnvVar.GIT_CONFIG_NOSYSTEM)
        self.environment[EnvVar.GIT_CONFIG_SYSTEM] = str(system)
        assert self.native().is_ignored("drop.tmp")
        self.environment.update(
            **{
                EnvVar.GIT_CONFIG_COUNT: "1",
                EnvVar.GIT_CONFIG_KEY_0: "core.excludesFile",
                EnvVar.GIT_CONFIG_VALUE_0: str(self.home / "missing"),
            },
        )
        assert not (self.native().is_ignored("drop.tmp"))

    def test_global_anchoring_uses_root_not_process_cwd(self) -> None:
        self.global_excludes("/drop.tmp\n")
        self.write("nested/drop.tmp")
        assert self.native().is_ignored_many(["drop.tmp", "nested/drop.tmp"]) == [True, False]

    def test_invalid_encoding_preserves_following_rules(self) -> None:
        self.write("nested/.gitignore").write_bytes(b"\xff\n*.tmp\n")
        decision = self.native().explain("nested/drop.tmp")
        assert (decision.ignored, decision.line, decision.pattern) == (True, 2, "*.tmp")

    def test_null_safe_paths_duplicates_and_empty_batch(self) -> None:
        self.write(".gitignore", "*.tmp\n")
        policy = self.native()
        names = ["space name.tmp", "unicodé.tmp", "tab\tname.tmp", "line\nname.tmp"]
        assert policy.is_ignored_many(names + names) == [True] * 8
        assert policy.explain_many([]) == []

    def test_lazy_git_queries_use_bounded_batches(self) -> None:
        self.write(".gitignore", "*.tmp\n")
        policy = self.native()
        with patch.object(policy, "_run", wraps=policy._run) as run:
            decisions = policy.iter_explain(["a.tmp", "b.tmp", "c.tmp"], batch_size=2)
            assert run.call_count == 0
            assert next(decisions).ignored
            assert run.call_count == 1
            assert [item.ignored for item in decisions] == [True, True]
            assert run.call_count == 2

    def test_baseline_paths_are_not_sent_to_git(self) -> None:
        self.write(".gitignore", "*.tmp\n")
        policy = self.native()
        with patch.object(policy, "_run", wraps=policy._run) as run:
            decisions = policy.explain_many([".git/config", "file.tmp", ".git/config"])
            assert [decision.ignored for decision in decisions] == [True, True, True]
            assert decisions[0].source == decisions[2].source == "initial Git-ignore exclusions"
            assert run.call_count == 1
            assert run.call_args.kwargs["data"] == b"file.tmp\0"
            run.reset_mock()
            assert policy.is_ignored_many([".git/config"]) == [True]
            run.assert_not_called()

    def test_tracked_paths_are_evaluated_without_index(self) -> None:
        self.write("tracked.tmp")
        self.git("add", "tracked.tmp")
        self.write(".gitignore", "*.tmp\n")
        assert self.native().is_ignored("tracked.tmp")
        result = subprocess.run(
            ["git", "-C", str(self.root), "check-ignore", "tracked.tmp"],
            env=self.environment,
            capture_output=True,
            check=False,
        )
        assert result.returncode == 1

    @pytest.mark.parametrize("topdown", [True, False])
    def test_git_membership_preserves_rules_and_keeps_tracked_descendants(
        self, topdown: bool
    ) -> None:
        tracked = self.write("cache/deep/kept.md")
        staged = self.write("staged space.tmp")
        visible = self.write("new.md")
        hidden = self.write("cache/deep/new.md")
        self.git("add", "cache/deep/kept.md")
        self.git("commit", "-qm", "Track guide")
        self.git("add", "staged space.tmp")
        rules = self.write(".gitignore", "cache/\n*.tmp\n")
        native = GitNativePolicyConfig(membership_aware=True).select(self.root).policy
        portable = GitPortablePolicy(self.root, index=native.read_index())
        for policy in (native, portable):
            match = policy.trace(tracked).decision
            assert match.ignored and match.pattern == "cache/"
            assert match.membership == "versioned" and not match.ignored_for_walk
            assert match.tracked_ignored is True
            assert policy.explain(hidden).membership == "unversioned"
            assert policy.is_ignored_many([tracked, staged, hidden]) == [True] * 3
            walker = IgnoreWalker(policy)
            assert set(walker.iter_files(topdown=topdown)) == {tracked, staged, visible, rules}
            assert list(walker.iter_files("cache", topdown=topdown)) == [tracked]
            assert list(walker.iter_files("cache", selection="ignored", topdown=topdown)) == [
                hidden
            ]
            assert set(walker.iter_files("cache", selection="all")) == {tracked, hidden}
            assert set(walker.iter_files(selection="tracked-ignored", topdown=topdown)) == {
                tracked,
                staged,
            }
            assert set(walker.iter_files(selection="untracked", topdown=topdown)) == {
                hidden,
                rules,
                visible,
            }
            assert list(walker.iter_files("cache", selection="tracked")) == [tracked]
        rules_only = GitPortablePolicy(self.root)
        assert rules_only.explain(tracked).tracked_ignored is None
        with pytest.raises(IgnoreError) as error:
            list(IgnoreWalker(rules_only).iter_files(selection="tracked-ignored"))
        assert error.value.operation == "membership-unknown"
        assert GitPortablePolicy(self.root).explain(tracked).membership is None
        assert self.native().explain(tracked).membership is None

    def test_git_index_snapshot_refresh_and_subdirectory_scope(self) -> None:
        tracked = self.write("docs/output/renamed.tmp")
        self.write("outside.tmp")
        self.git("add", ".")
        self.write(".gitignore", "*.tmp\n")
        policy = (
            GitPreferNativePolicyConfig(membership_aware=True, allow_subdirectory=True)
            .select(self.root / "docs")
            .policy
        )
        assert isinstance(policy, GitNativePolicy)
        index = policy.read_index()
        assert index.paths == {tracked}
        with pytest.raises(ValueError):
            GitPortablePolicy(self.root, index=index)
        portable = GitPortablePolicy(policy.root, index=index)
        with patch.object(policy, "read_index", wraps=policy.read_index) as read:
            assert list(IgnoreWalker(policy).iter_files()) == [tracked]
            read.assert_called_once_with()
            read.reset_mock()
            stream = policy.iter_explain([tracked, tracked], batch_size=1)
            assert next(stream).membership == "versioned"
            self.git("rm", "--cached", "docs/output/renamed.tmp")
            assert next(stream).membership == "versioned"
            read.assert_called_once_with()
        assert not list(IgnoreWalker(policy).iter_files())
        assert policy.explain(tracked).membership == "unversioned"
        assert list(IgnoreWalker(portable).iter_files()) == [tracked]

    def test_git_membership_respects_hard_exclusions(self) -> None:
        tracked = self.write("private/secret.md")
        self.git("add", "private/secret.md")
        native = self.native(membership_aware=True, initial_excludes=["private/", ".git"])
        portable = GitPortablePolicy(
            self.root, index=native.read_index(), initial_excludes=["private/", ".git"]
        )
        for policy in (native, portable):
            assert policy.explain(tracked).ignored_for_walk
            assert not list(IgnoreWalker(policy).iter_files())

    @pytest.mark.parametrize("output", [b"partial", b"../outside\0", b"/absolute\0", b"\0"])
    def test_invalid_git_index_response_is_an_error(self, output: bytes) -> None:
        policy = self.native(membership_aware=True)
        with (
            patch.object(policy, "_run", return_value=subprocess.CompletedProcess([], 0, output)),
            pytest.raises(GitIgnoreError) as caught,
        ):
            policy.read_index()
        assert caught.value.operation == "ls-files"

    def test_hard_baseline_and_batched_walker(self) -> None:
        self.global_excludes("*.tmp\n")
        self.write(".gitignore", "!keep.tmp\n")
        keep = self.write("docs/keep.md")
        self.write("docs/drop.tmp")
        self.write("keep.tmp")
        policy = self.native(initial_excludes=[".git/", "keep.tmp"])
        assert policy.is_ignored("keep.tmp")
        with patch.object(policy, "_run", wraps=policy._run) as run:
            files = set(IgnoreWalker(policy).iter_files())
        assert files == {self.root / ".gitignore", keep}
        assert run.call_count == 2

    def test_fresh_queries_see_changes(self) -> None:
        source = self.global_excludes("*.tmp\n")
        policy = self.native()
        assert policy.is_ignored("file.tmp")
        source.write_text("*.log\n", encoding="utf-8")
        assert not (policy.is_ignored("file.tmp"))

    def test_worktree_uses_common_info_exclude(self) -> None:
        self.write("tracked")
        self.git("add", "tracked")
        self.git("commit", "--quiet", "-m", "fixture")
        worktree = self.base / "linked"
        self.git("worktree", "add", "--quiet", "--detach", str(worktree))
        self.write(".git/info/exclude", "*.tmp\n")
        linked = GitNativePolicy(worktree, environment=self.environment, membership_aware=True)
        assert linked.is_ignored("x.tmp")
        self.git("rm", "--cached", "tracked")
        assert linked.explain("tracked").membership == "versioned"
        assert self.native(membership_aware=True).explain("tracked").membership == "unversioned"

    def test_repository_selection_env_cannot_redirect_root(self) -> None:
        self.global_excludes("*.tmp\n")
        self.environment.update(GIT_DIR=str(self.base / "missing"), GIT_WORK_TREE=str(self.base))
        assert self.native().is_ignored("file.tmp")

    def test_outside_root_and_subdirectory_root_rejected(self) -> None:
        policy = self.native()
        with pytest.raises(ValueError):
            policy.is_ignored("../outside")
        child = self.root / "nested"
        child.mkdir()
        with pytest.raises(ValueError):
            GitNativePolicy(child, environment=self.environment)

    def test_git_failure_and_timeout_raise(self) -> None:
        policy = self.native()
        with (
            patch("subprocess.run", side_effect=subprocess.TimeoutExpired("git", 1)),
            pytest.raises(GitIgnoreError),
        ):
            policy.is_ignored("x")
        with pytest.raises(GitIgnoreError):
            self.native(git_executable=str(self.base / "missing-git"))
        with pytest.raises(ValueError):
            self.native(timeout=0)

    def test_nonzero_or_warning_never_returns_partial_result(self) -> None:
        policy = self.native()
        for result in [
            subprocess.CompletedProcess([], 128, b"", b"fatal: failure"),
            subprocess.CompletedProcess([], 0, b"", b"warning: could not read rules"),
            subprocess.CompletedProcess([], 0, b"partial", b""),
            subprocess.CompletedProcess([], 0, b".gitignore\x00x\x00*.tmp\x00x.tmp\x00", b""),
            subprocess.CompletedProcess([], 0, b".gitignore\x001\x00*.tmp\x00wrong\x00", b""),
        ]:
            with (
                patch("subprocess.run", return_value=result),
                pytest.raises(GitIgnoreError),
            ):
                policy.is_ignored("x.tmp")

    def test_final_symlink_matches_its_own_git_path(self) -> None:
        actual = self.write("actual")
        link = self.symlink(actual, "alias")
        self.write(".gitignore", "alias\n")
        decision = self.native().explain(link)
        assert decision.ignored
        assert decision.path == link
        assert not (self.native().is_ignored(actual))

    def test_directory_only_baseline_does_not_follow_final_symlink(self) -> None:
        actual = self.root / "actual-directory"
        actual.mkdir()
        link = self.symlink(actual, "alias")
        self.write(".gitignore", "alias/\n")
        policy = self.native(initial_excludes=["alias/"])
        assert not (policy.is_ignored(link))

    def test_broken_and_outside_final_symlinks_use_link_identity(self) -> None:
        outside = self.base / "outside-directory"
        outside.mkdir()
        outside_link = self.symlink(outside, "outside-link")
        broken = self.symlink(self.base / "absent", "broken-link")
        self.write(".gitignore", "*-link\n")
        decisions = self.native().explain_many([outside_link, broken])
        assert tuple(item.path for item in decisions) == (outside_link, broken)
        assert tuple(item.ignored for item in decisions) == (True, True)
        (self.root / ".gitignore").write_text("", encoding="utf-8")
        policy = self.native(initial_excludes=["outside-link/", "broken-link/"])
        assert policy.is_ignored_many([outside_link, broken]) == [False, False]

    def test_intermediate_symlink_and_symlink_walk_top_rejected(self) -> None:
        actual = self.write("docs/file")
        link = self.symlink(actual.parent, "alias")
        policy = self.native()
        with pytest.raises(ValueError):
            policy.is_ignored(link / "file")
        with pytest.raises(ValueError):
            list(IgnoreWalker(policy).iter_files(link))

    @pytest.mark.skipif(
        os.name == "nt", reason="Windows disallows trailing CR/LF in directory names"
    )
    @pytest.mark.parametrize("suffix", ["\n", "\r"])
    def test_root_with_trailing_newline_or_carriage_return(self, suffix: str) -> None:
        self.root = self.base / ("repo" + suffix)
        self.root.mkdir()
        self.init()
        self.write(".gitignore", "*.tmp\n")
        assert self.native().is_ignored("drop.tmp")

    def test_worktree_specific_configuration(self) -> None:
        self.write("tracked")
        self.git("add", "tracked")
        self.git("commit", "--quiet", "-m", "fixture")
        worktree = self.base / "linked"
        self.git("worktree", "add", "--quiet", "--detach", str(worktree))
        self.git("config", "extensions.worktreeConfig", "true")
        patterns = self.home / "worktree-patterns"
        patterns.write_text("*.tmp\n", encoding="utf-8")
        subprocess.run(
            [
                "git",
                "-C",
                str(worktree),
                "config",
                "--worktree",
                "core.excludesFile",
                str(patterns),
            ],
            env=self.environment,
            capture_output=True,
            check=True,
        )
        assert not (self.native().is_ignored("x.tmp"))
        policy = GitNativePolicy(worktree, environment=self.environment)
        assert policy.is_ignored("x.tmp")

    def test_separate_git_directory(self) -> None:
        metadata = self.base / "git-metadata"
        self.git("init", "--quiet", f"--separate-git-dir={metadata}")
        assert (self.root / ".git").is_file()
        (metadata / "info" / "exclude").write_text("*.tmp\n", encoding="utf-8")
        assert self.native().is_ignored("drop.tmp")

    def test_relative_excludes_file_resolves_with_git_cwd(self) -> None:
        self.write("local-ignore", "*.tmp\n")
        self.git("config", "--local", "core.excludesFile", "local-ignore")
        assert self.native().is_ignored("drop.tmp")

    @pytest.mark.parametrize("timeout", [float("nan"), float("inf"), -float("inf")])
    def test_nonfinite_timeout_rejected(self, timeout: float) -> None:
        with pytest.raises(ValueError):
            self.native(timeout=timeout)

    def test_undecodable_git_provenance_is_preserved(self) -> None:
        policy = self.native()
        result = subprocess.CompletedProcess([], 0, b".gitignore\x001\x00\xff\x00file\x00", b"")
        with patch("subprocess.run", return_value=result):
            decision = policy.explain("file")
        assert decision.pattern == "\udcff"
        assert decision.ignored

    def test_malformed_git_config_raises(self) -> None:
        (self.home / "config").write_text("[invalid\n", encoding="utf-8")
        with pytest.raises(GitIgnoreError):
            self.native()


class TestDifferential(RepositoryCase):
    def test_trailing_space_paths_follow_platform_semantics(self) -> None:
        self.init()
        self.write(".gitignore", "trailing   \nspace\\ \n")
        targets = ["trailing", "trailing   ", "space ", "space"]
        # Win32 cannot represent the trailing-space names as distinct ordinary
        # files. Git for Windows normalizes them; the portable legacy API does not.
        portable = [True, False, True, False]
        native = [True, True, False, False] if os.name == "nt" else portable
        assert GitPortablePolicy(self.root).is_ignored_many(targets) == portable
        assert self.native().is_ignored_many(targets) == native

    @pytest.mark.parametrize(
        ("patterns", "targets"),
        [
            ("*.tmp\n!keep.tmp\n", ["drop.tmp", "keep.tmp", "docs/drop.tmp", "plain"]),
            ("/root.tmp\n", ["root.tmp", "docs/root.tmp"]),
            ("docs/**/draft.md\n", ["docs/draft.md", "docs/a/b/draft.md", "draft.md"]),
            ("**/generated/*.md\n", ["generated/a.md", "a/generated/b.md", "generated/a.txt"]),
            ("a/**/b.txt\n", ["a/b.txt", "a/x/b.txt", "a/x/y/b.txt", "x/a/b.txt"]),
            ("abc/**\n", ["abc", "abc/x", "abc/x/y", "x/abc/y"]),
            ("/build/\n", ["build", "a/build", "build/sub/file"]),
            ("foo\n!nested/foo\n", ["foo", "a/foo", "nested/foo", "nested/a/foo"]),
            ("dir/**\n!dir/keep\n", ["dir", "dir/keep", "dir/drop", "dir/sub/file"]),
            ("dir/\n!dir/keep\n", ["dir", "dir/keep", "dir/drop"]),
            ("\\#literal\n\\!literal\n", ["#literal", "!literal", "other"]),
            ("[ab]?.tmp\n", ["a1.tmp", "b2.tmp", "c1.tmp", "a.tmp"]),
            ("[]a].txt\n", ["].txt", "a.txt", "b.txt"]),
            ("file[!0-4].txt\n", ["file5.txt", "file0.txt", "nested/file9.txt"]),
            ("[^a].txt\n", ["a.txt", "b.txt", "nested/c.txt"]),
        ],
    )
    def test_portable_pattern_corpus_against_git(self, patterns: str, targets: list[str]) -> None:
        self.init()
        (self.root / "dir").mkdir()
        self.write(".gitignore", patterns)
        expected = self.native().is_ignored_many(targets)
        assert GitPortablePolicy(self.root).is_ignored_many(targets) == expected

    def test_escaped_closing_bracket_class_matches_git(self) -> None:
        self.init()
        self.write(".gitignore", "[a\\]b].txt\n")
        targets = ["a.txt", "].txt", "b.txt", "c.txt"]
        expected = self.native().is_ignored_many(targets)
        assert expected == [True, True, True, False]
        assert GitPortablePolicy(self.root).is_ignored_many(targets) == expected


class TestPolicySelection(RepositoryCase):
    def select(self, *, mode="portable", **kwargs):
        runtime = PolicyRuntime(
            environment=kwargs.pop("environment", self.environment),
            git_executable=kwargs.pop("git_executable", "git"),
        )
        config_types = {
            "portable": GitPortablePolicyConfig,
            "git": GitNativePolicyConfig,
            "prefer-git": GitPreferNativePolicyConfig,
        }
        try:
            config_type = config_types[mode]
        except KeyError as error:
            raise TypeError(f"unsupported policy mode: {mode}") from error
        return config_type(**kwargs).select(self.root, runtime=runtime)

    def test_missing_git_fallback_is_explicit_and_quiet(self, capsys):
        missing = str(self.base / "missing-git")
        selection = self.select(mode="prefer-git", git_executable=missing)
        assert selection.backend == "git-portable"
        assert selection.fallback_reason == "git-executable-missing"
        assert isinstance(selection.policy, GitPortablePolicy)
        assert capsys.readouterr() == ("", "")
        with pytest.raises(GitIgnoreError):
            self.select(mode="git", git_executable=missing)
        with pytest.raises(GitIgnoreError):
            GitNativePolicy(self.root, git_executable=missing)

    @pytest.mark.parametrize(
        "error",
        [PermissionError("denied"), subprocess.TimeoutExpired("git", 1), OSError("failed")],
    )
    def test_nonmissing_process_errors_propagate(self, error):
        with patch("subprocess.run", side_effect=error), pytest.raises(GitIgnoreError):
            self.select(mode="prefer-git")

    def test_existing_executable_with_missing_interpreter_is_not_absence(self):
        executable = self.base / "git-script"
        executable.write_text("#!/nonexistent/interpreter\n", encoding="utf-8")
        executable.chmod(0o755)
        with (
            patch("subprocess.run", side_effect=FileNotFoundError("loader missing")),
            pytest.raises(GitIgnoreError),
        ):
            self.select(mode="prefer-git", git_executable=str(executable))

    def test_bad_repo_and_config_do_not_fall_back(self):
        if not shutil.which("git"):
            pytest.skip("Git is required")
        with pytest.raises(GitIgnoreError):
            self.select(mode="prefer-git")
        self.init()
        (self.home / "config").write_text("[broken\n", encoding="utf-8")
        with pytest.raises(GitIgnoreError):
            self.select(mode="prefer-git")

    def test_selection_is_eager_and_never_changes_midstream(self):
        self.init()
        selection = self.select(mode="prefer-git")
        assert selection.backend == "git-native"
        assert selection.fallback_reason is None
        decisions = selection.policy.iter_explain(["first", "second"], batch_size=1)
        assert next(decisions).path.name == "first"
        with (
            patch("subprocess.run", side_effect=FileNotFoundError("removed")),
            pytest.raises(GitIgnoreError),
        ):
            next(decisions)
        assert selection.backend == "git-native"

    def test_fallback_sources_and_complete_environment(self):
        self.write(".git/info/exclude", "*.local\n")
        self.write(".gitignore", "*.log\n")
        self.write("nested/.gitignore", "!keep.log\n")
        global_ignore = self.home / "xdg/git/ignore"
        global_ignore.parent.mkdir(parents=True)
        global_ignore.write_text("*.global\n", encoding="utf-8")
        with patch.dict(os.environ, {EnvVar.XDG_CONFIG_HOME: str(self.base / "wrong")}):
            selection = self.select(mode="prefer-git", git_executable=str(self.base / "absent"))
        assert selection.policy.is_ignored_many(
            ["nested/a.log", "nested/keep.log", "a.local", "a.global", "plain"]
        ) == [True, False, True, True, False]

    def test_supplied_home_is_used_without_ambient_xdg(self):
        ignore = self.home / ".config/git/ignore"
        ignore.parent.mkdir(parents=True)
        ignore.write_text("*.home\n", encoding="utf-8")
        selection = GitPreferNativePolicyConfig().select(
            self.root,
            runtime=PolicyRuntime(
                git_executable=str(self.base / "absent"),
                environment={EnvVar.HOME: str(self.home), EnvVar.USERPROFILE: str(self.home)},
            ),
        )
        assert selection.policy.is_ignored("a.home")
        assert (
            not GitPortablePolicyConfig()
            .select(self.root, runtime=PolicyRuntime(environment={}))
            .policy.is_ignored("a.home")
        )

    def test_custom_config_difference_is_preserved(self):
        self.init()
        custom = self.home / "custom-ignore"
        custom.write_text("*.custom\n", encoding="utf-8")
        self.git("config", "core.excludesFile", str(custom))
        native = self.select(mode="prefer-git")
        fallback = self.select(mode="prefer-git", git_executable=str(self.base / "absent"))
        assert native.policy.is_ignored("a.custom")
        assert not fallback.policy.is_ignored("a.custom")

    def test_portable_default_does_not_launch_git(self):
        with patch("subprocess.run", side_effect=AssertionError("must not execute")):
            selection = self.select()
        assert selection.backend == "git-portable"
        assert selection.fallback_reason is None

    def test_invalid_timeout(self) -> None:
        with pytest.raises(ValueError):
            self.select(mode="prefer-git", timeout=0)

    def test_missing_name_uses_supplied_search_path(self):
        empty_path = self.base / "empty-bin"
        empty_path.mkdir()
        selection = GitPreferNativePolicyConfig().select(
            self.root,
            runtime=PolicyRuntime(
                git_executable="ignore-walk-missing-test-program",
                environment={"PATH": str(empty_path)},
            ),
        )
        assert selection.fallback_reason == "git-executable-missing"

    def test_fallback_never_retries_git_and_keeps_baseline(self):
        selection = self.select(
            mode="prefer-git",
            git_executable=str(self.base / "absent"),
            initial_excludes=(".git", "private"),
        )
        with patch("subprocess.run", side_effect=AssertionError("must not retry")):
            assert selection.policy.is_ignored("private")
            assert not selection.policy.is_ignored("public")

    def test_ancestor_rules_with_subdirectory_fallback(self):
        self.write(".git/info/exclude", "*.local\n")
        self.write(".gitignore", "*.log\n")
        nested = self.write("nested/.gitignore", "!keep.log\n").parent
        selection = GitPreferNativePolicyConfig().select(
            nested, runtime=PolicyRuntime(git_executable=str(self.base / "absent"), environment={})
        )
        assert selection.policy.is_ignored_many(["a.log", "keep.log", "a.local"]) == [
            True,
            False,
            True,
        ]

    @pytest.mark.parametrize("returncode, stderr", [(128, b"bad config"), (0, b"warning")])
    def test_native_diagnostics_do_not_fall_back(self, returncode, stderr):
        result = subprocess.CompletedProcess([], returncode, b"", stderr)
        with patch("subprocess.run", return_value=result), pytest.raises(GitIgnoreError) as caught:
            self.select(mode="prefer-git")
        assert stderr.decode() not in str(caught.value)
        assert caught.value.operation == "rev-parse"

    @pytest.mark.parametrize("explicit", [False, True])
    def test_global_ignore_path_is_bound_at_construction(
        self, monkeypatch: pytest.MonkeyPatch, explicit: bool
    ) -> None:
        config = self.home / "xdg" / "git"
        config.mkdir(parents=True)
        monkeypatch.chdir(self.home)
        monkeypatch.setenv(EnvVar.XDG_CONFIG_HOME, "xdg")
        environment = {EnvVar.XDG_CONFIG_HOME: "xdg"} if explicit else None
        policy = GitPortablePolicy(self.root, environment=environment)
        monkeypatch.chdir(self.root)
        (config / "ignore").write_text("*.tmp\n", encoding="utf-8")
        assert policy.is_ignored("output.tmp")
        assert not GitPortablePolicy(self.root, environment=environment).is_ignored("output.tmp")

    def test_explicit_home_precedes_windows_userprofile(self):
        profile = self.base / "different-profile"
        with patch("ignore_walk._util.is_windows", return_value=True):
            path = _portable._default_global_excludes_path(
                {EnvVar.HOME: str(self.home), EnvVar.USERPROFILE: str(profile)}
            )
        assert path == self.home / ".config/git/ignore"

    def test_omitted_environment_preserves_ambient_home_discovery(self):
        ignore = self.home / ".config/git/ignore"
        ignore.parent.mkdir(parents=True)
        ignore.write_text("*.home\n", encoding="utf-8")
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(Path, "home", return_value=self.home),
        ):
            assert GitPortablePolicy(self.root).is_ignored("a.home")
            assert GitPortablePolicyConfig().select(self.root).policy.is_ignored("a.home")
            assert (
                GitPreferNativePolicyConfig()
                .select(self.root, runtime=PolicyRuntime(git_executable=str(self.base / "absent")))
                .policy.is_ignored("a.home")
            )
            assert (
                not GitPortablePolicyConfig()
                .select(self.root, runtime=PolicyRuntime(environment={}))
                .policy.is_ignored("a.home")
            )


@pytest.mark.parametrize(
    ("module", "expected"),
    [
        ("", set()),
        ("discovery", set()),
        ("git", {"git"}),
        ("mercurial", {"mercurial"}),
        ("perforce", {"perforce"}),
        ("fossil", {"fossil"}),
        ("darcs", {"darcs"}),
        ("breezy", {"breezy"}),
        ("subversion", {"subversion"}),
        ("sapling", {"sapling", "git"}),
        ("jujutsu", {"jujutsu", "git"}),
    ],
)
def test_scheme_imports_are_isolated(module: str, expected: set[str]) -> None:
    """Import in a fresh interpreter so earlier tests cannot mask backend coupling."""
    script = """
import importlib
import sys

module = importlib.import_module(sys.argv[1])
for name in module.__all__:
    getattr(module, name)
prefix = "ignore_walk._schemes."
loaded = {
    name.removeprefix(prefix).split(".")[0] for name in sys.modules if name.startswith(prefix)
}
assert loaded == set(sys.argv[2:]), loaded
"""
    target = f"ignore_walk.{module}" if module else "ignore_walk"
    subprocess.run(
        [sys.executable, "-c", script, target, *sorted(expected)],
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
            "PATH": "",
        },
        check=True,
    )


@pytest.mark.parametrize("count", [0, 2], ids=["missing", "extra"])
def test_walk_rejects_incorrect_decision_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    target = tmp_path / "file"
    target.touch()
    policy = NonPruningPolicy(tmp_path)
    walker = IgnoreWalker(policy)
    assert list(walker.iter_files()) == [target]
    decision = policy.explain(target)
    monkeypatch.setattr(NonPruningPolicy, "explain_many", lambda self, targets: [decision] * count)
    with pytest.raises(ValueError, match="decision"):
        list(walker.walk())


def test_portable_case_matching_preserves_rule_order_and_spelling(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text(
        "cache/\n*.TMP\n!Keep.tmp\nkEEP.TMP\n[ab].dat\n", encoding="utf-8"
    )
    assert not GitPortablePolicy(tmp_path, environment={}).is_ignored("CACHE/file")
    config = GitPortablePolicyConfig(case_sensitive=False)
    policy = config.select(tmp_path, runtime=PolicyRuntime(environment={})).policy
    assert policy.is_ignored("CACHE/file")
    assert policy.is_ignored("A.DAT")
    assert policy.is_ignored(".GIT/config")
    decision = policy.explain("Keep.tmp")
    assert (decision.ignored, decision.pattern, decision.line) == (True, "kEEP.TMP", 4)
    assert policy.trace("Keep.tmp").decision == decision
    assert GitPortablePolicy(tmp_path, case_sensitive=False).is_ignored("CACHE/child")
    with pytest.raises(ValueError, match="custom matcher"):
        GitPortablePolicy(tmp_path, matcher=policy.matcher, case_sensitive=False)


def test_walker_usage_errors_offer_valid_arguments(tmp_path: Path) -> None:
    with pytest.raises(TypeError, match="policy instance"):
        IgnoreWalker(tmp_path)
    walker = IgnoreWalker(GitPortablePolicy(tmp_path))
    with pytest.raises(ValueError) as caught:
        list(walker.walk(selection="include"))
    for choice in ("included", "ignored", "all"):
        assert choice in str(caught.value)


def test_automatic_git_keeps_configuration_errors_private(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    runtime = PolicyRuntime(git_executable=sys.executable)
    responses = [
        subprocess.CompletedProcess([], 0, os.fsencode(tmp_path.resolve()), b""),
        subprocess.CompletedProcess([], 0, b"false\n", b""),
        subprocess.CompletedProcess([], 1, b"", b"private-config-value"),
    ]
    with patch("subprocess.run", side_effect=responses), pytest.raises(GitIgnoreError) as failure:
        discover_policy(tmp_path, runtime=runtime)
    assert failure.value.operation == "configuration"
    assert "private-config-value" not in str(failure.value)


def test_excluded_names_prune_directories_before_scanning(tmp_path: Path) -> None:
    hidden = tmp_path / "cache"
    hidden.mkdir()
    (hidden / "entry").touch()
    (tmp_path / "skip").touch()
    keep = tmp_path / "keep"
    keep.touch()
    walker = IgnoreWalker(GitPortablePolicy(tmp_path))
    assert list(walker.iter_files(selection="all", exclude_names={"cache", "skip"})) == [keep]
    assert {row.directory for row in walker.walk(selection="ignored", exclude_names={"cache"})} == {
        tmp_path
    }
    assert hidden / "entry" in walker.iter_files(selection="all")
