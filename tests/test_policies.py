"""Portable compatibility and isolated comparisons with Git's actual evaluator."""

from __future__ import annotations

import os
import pickle
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import replace
from importlib import import_module
from inspect import getdoc, getmembers, isclass, isfunction
from os import DirEntry
from pathlib import Path, PureWindowsPath
from pkgutil import iter_modules
from shutil import which
from subprocess import CompletedProcess, TimeoutExpired
from sys import maxsize
from unittest.mock import patch

import pytest

import gitignore_walk
from gitignore_walk import (
    GitIgnoreDecision,
    GitIgnoreError,
    GitIgnoreMatch,
    GitIgnoreParseError,
    GitIgnorePattern,
    GitIgnorePolicy,
    GitIgnoreSpec,
    GitIgnoreTrace,
    GitIgnoreTraceMatch,
    GitIgnoreWalkEntry,
    GitIgnoreWalker,
    GitStandardPolicy,
    IgnorePolicy,
    PathInput,
    RegexMatcher,
    is_gitignored,
    matches_gitignore,
    parse_gitignore,
)
from gitignore_walk.environment import EnvVar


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

    def git(self, *arguments: str) -> CompletedProcess[bytes]:
        return subprocess.run(
            ["git", "-C", str(self.root), *arguments],
            env=self.environment,
            capture_output=True,
            check=True,
        )

    def init(self) -> None:
        if not which("git"):
            pytest.skip("Git is required for oracle comparisons")
        self.git("init", "--quiet")

    def native(
        self,
        *,
        git_executable: PathInput = "git",
        timeout: float = 30.0,
        initial_excludes: Iterable[str] = (".git",),
    ) -> GitStandardPolicy:
        return GitStandardPolicy(
            self.root,
            environment=self.environment,
            git_executable=git_executable,
            timeout=timeout,
            initial_excludes=initial_excludes,
        )

    def symlink(self, target: Path, name: str) -> Path:
        path = self.root / name
        try:
            path.symlink_to(target, target_is_directory=target.is_dir())
        except OSError as error:
            pytest.skip(f"symlinks unavailable: {error}")
        return path


class TextPath:
    """An os.PathLike that has no pathlib methods or meaningful str conversion."""

    def __init__(self, value: str) -> None:
        self.value = value

    def __fspath__(self) -> str:
        return self.value


@pytest.mark.parametrize("value", ["src/file.log", Path("src/file.log"), TextPath("src/file.log")])
def test_public_path_inputs(value: PathInput) -> None:
    expected = Path("src/file.log")
    assert GitIgnoreDecision(value, True).path == expected
    assert GitIgnoreError("read", path=value).path == os.fspath(value)
    names = ["child"]
    entry = GitIgnoreWalkEntry(directory=value, dir_names=names, file_names=[])
    assert entry.directory == expected
    assert entry == (expected, names, [])
    assert entry.dir_names is names

    matcher = RegexMatcher()
    spec = matcher.parse(["src/*.log"], source="fixture")
    assert matches_gitignore(spec, value, is_directory=False)
    assert spec.patterns[0].matches(value, is_directory=False)
    assert spec.patterns[0].matches_entry(value, is_directory=False)
    match = matcher.match(spec, value, source="fixture", is_directory=False)
    assert match is not None and match.ignored


def test_public_modules_declare_supported_exports() -> None:
    modules = [gitignore_walk]
    for info in iter_modules(gitignore_walk.__path__):
        if not info.name.startswith("_"):
            modules.append(import_module(f"gitignore_walk.{info.name}"))
    for module in modules:
        assert len(module.__all__) == len(set(module.__all__))
        assert getdoc(module)
        for name in module.__all__:
            symbol = getattr(module, name)
            if isfunction(symbol) or isclass(symbol):
                assert getdoc(symbol), name
            if isclass(symbol):
                for member, value in getmembers(symbol):
                    if not member.startswith("_") and (
                        isfunction(value) or isinstance(value, property)
                    ):
                        assert getdoc(value), (name, member)
    assert "EnvVar" in gitignore_walk.environment.__all__
    for error in ("GitIgnoreError", "GitIgnoreParseError"):
        assert error in gitignore_walk.errors.__all__
        assert getattr(gitignore_walk.errors, error) is getattr(gitignore_walk, error)
    assert "GitIgnorePattern" in gitignore_walk.__all__
    assert isinstance(parse_gitignore(["*.log"], source="test").patterns[0], GitIgnorePattern)


def test_walker_accepts_policy_implemented_with_public_api(tmp_path: Path) -> None:
    class LogPolicy(IgnorePolicy):
        def resolve_target(self, target: PathInput) -> Path:
            return self.root / target

        def explain(self, target: PathInput) -> GitIgnoreDecision:
            path = self.resolve_target(target)
            return GitIgnoreDecision(path, ignored=path.suffix == ".log")

        def iter_explain(
            self, targets: Iterable[PathInput], *, batch_size: int = 256
        ) -> Iterator[GitIgnoreDecision]:
            return map(self.explain, targets)

    policy = LogPolicy(tmp_path)
    walker = GitIgnoreWalker(tmp_path, policy=policy)
    (policy.root / "debug.log").touch()
    (policy.root / "main.py").touch()
    assert list(walker.iter_files()) == [policy.root / "main.py"]
    assert list(walker.iter_files(selection="ignored")) == [policy.root / "debug.log"]
    partial = GitIgnoreDecision("debug.log", True, source="external policy")
    with patch.object(policy, "explain", return_value=partial):
        trace = policy.trace("debug.log")
        assert trace.decision == partial
        assert not trace.complete and not trace.matches


def test_parser_raises_public_error_from_regex_failure() -> None:
    with pytest.raises(GitIgnoreParseError) as caught:
        parse_gitignore(["# header", "[z-a]"], source="rules")
    error = caught.value
    assert type(error) is gitignore_walk.errors.GitIgnoreParseError
    assert error.source == "rules"
    assert error.line == 2
    assert error.pattern == "[z-a]"
    assert isinstance(error.__cause__, re.error)
    assert error.reason == str(error.__cause__)
    assert str(error) == f"invalid Git-ignore pattern in rules: line 2: {error.reason}"


def test_exception_diagnostics_preserve_exception_behavior() -> None:
    error = GitIgnoreParseError("bad rule", source="rules", line=3, pattern="[", reason="unclosed")
    assert (error.operation, error.source, error.line) == ("parse", "rules", 3)
    assert (error.pattern, error.reason) == ("[", "unclosed")
    if sys.version_info >= (3, 11):
        error.add_note("generated fixture")
        assert error.__notes__ == ["generated fixture"]
    with pytest.raises(GitIgnoreError) as caught:
        raise error
    assert caught.value.__traceback__ is not None


def test_error_restores_legacy_source_state() -> None:
    error = GitIgnoreError("read failed")
    error.__setstate__({"source": "rules", "operation": "read"})
    restored = pickle.loads(pickle.dumps(error))
    assert (restored.source, restored.operation) == ("rules", "read")


@pytest.mark.parametrize("protocol", [0, pickle.HIGHEST_PROTOCOL])
def test_exception_round_trip(protocol: int) -> None:
    error = GitIgnoreParseError("bad rule", source="rules", line=3, pattern="[", reason="bad")
    if sys.version_info >= (3, 11):
        error.add_note("context")
    restored = pickle.loads(pickle.dumps(error, protocol=protocol))
    assert type(restored) is GitIgnoreParseError
    assert restored.args == error.args
    assert restored.operation == "parse"
    assert (restored.source, restored.line, restored.pattern, restored.reason) == (
        "rules",
        3,
        "[",
        "bad",
    )
    if sys.version_info >= (3, 11):
        assert restored.__notes__ == ["context"]
    with pytest.raises(AttributeError):
        restored.source = "new"


def test_records_reuse_paths_and_keep_pruning_lists_live(tmp_path: Path) -> None:
    directories = ["src"]
    files = ["README.md"]
    row = GitIgnoreWalkEntry(tmp_path, directories, files)
    assert row.directory is tmp_path
    assert row.dir_names is directories
    assert row.file_names is files
    assert GitIgnoreDecision(tmp_path, False).path is tmp_path
    assert GitIgnoreError("read failed", path=tmp_path).path == str(tmp_path)
    assert GitIgnoreError("read", path="./a").path == "./a"


def test_snapshots_reuse_immutable_rules_and_matches() -> None:
    rules = parse_gitignore(["*.tmp"], source="rules").patterns
    assert GitIgnoreSpec(iter(rules)).patterns[0] is rules[0]
    decision = GitIgnoreDecision("x.tmp", True, "rules", "*.tmp", 1)
    match = GitIgnoreTraceMatch("rules", "*.tmp", 1, True, True)
    trace = GitIgnoreTrace(decision, (match,))
    assert trace.matches[0] is match
    assert trace.decision is decision
    assert replace(trace, complete=False).matches is trace.matches


def test_spec_owns_its_rules_and_requires_source_order() -> None:
    rules = list(parse_gitignore(["*.log", "!keep.log"], source="test").patterns)
    spec = GitIgnoreSpec(rules)
    rules.clear()
    assert len(spec.patterns) == 2
    assert matches_gitignore(spec, "debug.log", is_directory=False)
    assert not matches_gitignore(spec, "keep.log", is_directory=False)
    with pytest.raises(ValueError, match="increasing"):
        GitIgnoreSpec(reversed(spec.patterns))
    with pytest.raises(ValueError, match="increasing"):
        GitIgnoreSpec([spec.patterns[0], spec.patterns[0]])


def test_pattern_metadata_cannot_contradict_rule_text() -> None:
    rule = parse_gitignore(["/src/*.log"], source="test").patterns[0]
    assert replace(rule, first_literal=None).first_literal == "s"
    with pytest.raises(ValueError, match="metadata"):
        replace(rule, first_literal="z")
    with pytest.raises(ValueError, match="metadata"):
        replace(rule, expression=re.compile(".*"))
    with pytest.raises(ValueError, match="metadata"):
        replace(rule, basename_only=True)
    with pytest.raises(ValueError, match="metadata"):
        replace(rule, directory_only=True)
    with pytest.raises(ValueError, match="metadata"):
        replace(rule, include=False)


@pytest.mark.parametrize("line", [0, -1, True, 1.5])
def test_provenance_lines_are_positive_integers(line: int) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        GitIgnoreDecision("x", True, "rules", "x", line)
    with pytest.raises(ValueError, match="positive integer"):
        GitIgnoreTraceMatch("rules", "x", line, True, True)
    with pytest.raises(ValueError, match="positive integer"):
        GitIgnoreMatch(True, "rules", "x", line)
    with pytest.raises(ValueError, match="positive integer"):
        GitIgnoreParseError("bad", source="rules", line=line, pattern="x", reason="bad")
    with pytest.raises(ValueError, match="positive integer"):
        replace(parse_gitignore(["x"], source="test").patterns[0], source_line=line)


def test_trace_requires_one_consistent_winner() -> None:
    with pytest.raises(ValueError, match="source"):
        GitIgnoreDecision("x", True, line=1)
    decision = GitIgnoreDecision("x", True, "rules", "x", 1)
    match = GitIgnoreTraceMatch("rules", "x", 1, True, True)
    assert GitIgnoreTrace(decision, (match,)).decision == decision
    with pytest.raises(ValueError, match="complete trace"):
        GitIgnoreTrace(decision, ())
    for matches in ((match, match), (replace(match, effective=False),)):
        with pytest.raises(ValueError, match="exactly one"):
            GitIgnoreTrace(decision, matches)
    for other in (
        replace(match, ignored=False),
        replace(match, line=2),
        replace(match, pattern="*"),
        replace(match, source="other"),
    ):
        with pytest.raises(ValueError, match="agree"):
            GitIgnoreTrace(decision, (other,), complete=False)


class TestReadme(RepositoryCase):
    def test_python_examples(self) -> None:
        """Run each snippet independently against the documented project tree."""
        self.init()
        self.write(".gitignore", "*.log\n")
        self.write("src/.gitignore", "!keep.log\n")
        for name in ("build/output.log", "src/debug.log", "src/keep.log"):
            self.write(name)

        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        examples = re.findall(r"```python\n(.*?)```(?:\s*```text\n(.*?)```)?", readme, re.DOTALL)
        assert examples
        self.environment[EnvVar.PYTHONPATH] = str(
            Path(gitignore_walk.__file__).resolve().parents[1]
        )
        for code, expected in examples:
            result = subprocess.run(
                [sys.executable, "-c", code],
                cwd=self.root,
                env=self.environment,
                capture_output=True,
                text=True,
                check=False,
            )
            assert result.returncode == 0, f"{code}\n{result.stderr}"
            assert result.stdout.strip(), code
            if expected:
                assert result.stdout == expected, code


class TestPolicyContract(RepositoryCase):
    @pytest.mark.parametrize("native", [False, True])
    def test_backend_returns_exported_domain_types(self, native: bool) -> None:
        if native:
            self.init()
        self.write(".gitignore", "*.tmp\n")
        self.write("src/output.tmp")
        policy = self.native() if native else GitIgnorePolicy(self.root)
        assert isinstance(policy, IgnorePolicy)
        decision = policy.explain("src/output.tmp")
        trace = policy.trace("src/output.tmp")
        assert type(decision) is GitIgnoreDecision
        assert type(trace) is GitIgnoreTrace
        assert type(trace.decision) is GitIgnoreDecision
        assert trace.decision == decision
        assert len(trace.matches) == 1
        assert type(trace.matches[0]) is GitIgnoreTraceMatch
        walker = GitIgnoreWalker(self.root, policy=policy)
        for topdown in (True, False):
            assert type(next(walker.walk(topdown=topdown))) is GitIgnoreWalkEntry

    def test_walk_entry_error_identifies_operation_and_path(self) -> None:
        target = self.write("file.txt")
        walker = GitIgnoreWalker(self.root)
        with patch.object(Path, "lstat", side_effect=PermissionError("denied")):
            with pytest.raises(GitIgnoreError) as caught:
                list(walker.iter_files(selection="all"))
            errors: list[OSError] = []
            assert list(walker.iter_files(selection="all", onerror=errors.append)) == []
        assert caught.value.operation == "inspect"
        assert caught.value.path == str(target)
        assert isinstance(caught.value.__cause__, PermissionError)
        assert len(errors) == 1 and isinstance(errors[0], PermissionError)

    @pytest.mark.parametrize("native", [False, True])
    def test_exclusions_accept_one_shot_iterables(self, native: bool) -> None:
        if native:
            self.init()
        factory = GitStandardPolicy if native else GitIgnorePolicy
        policy = factory(self.root, initial_excludes=iter([".git", "*.log", "!keep.log"]))
        assert policy.is_ignored_many(["a.log", "keep.log"]) == [True, False]
        assert policy.explain("a.log").line == 2
        self.write("a.log")
        self.write("keep.log")
        walker = GitIgnoreWalker(self.root, initial_excludes=iter([".git", "*.log", "!keep.log"]))
        assert list(walker.iter_files()) == [self.root / "keep.log"]

    @pytest.mark.parametrize("native", [False, True])
    def test_pathlike_inputs_and_path_outputs(self, native: bool) -> None:
        root = TextPath(str(self.root))
        if native:
            self.init()
            executable = which("git")
            assert executable is not None
            policy = GitStandardPolicy(root, git_executable=TextPath(executable))
            assert policy.git_executable == executable
        else:
            policy = GitIgnorePolicy(root)
        self.write(".gitignore", "*.log\n")
        log = self.write("src/a.log")
        keep = self.write("src/b.py")
        target = TextPath("src/a.log")
        assert is_gitignored(root, target)
        assert policy.trace(target).decision.path == log
        assert policy.explain(target).path == log
        assert policy.is_ignored_many([target, "src/b.py", log]) == [True, False, True]
        assert [d.path for d in policy.iter_explain([target, keep])] == [log, keep]
        walker = GitIgnoreWalker(root, policy=policy)
        assert list(walker.iter_files(TextPath("src"))) == [keep]
        assert next(walker.walk(TextPath("src"))).directory == keep.parent

    @pytest.mark.parametrize("native", [False, True])
    def test_directory_negation_only_reopens_parent(self, native: bool) -> None:
        if native:
            self.init()
        self.write(".gitignore", "*.log\n!src/\n")
        log = self.write("src/debug.log")
        plain = self.write("src/main.py")
        policy = self.native() if native else GitIgnorePolicy(self.root)
        assert policy.explain(log).pattern == "*.log"
        assert policy.explain(plain).pattern is None
        assert policy.trace(log).decision == policy.explain(log)
        assert policy.is_ignored_many([log, plain]) == [True, False]
        walker = GitIgnoreWalker(self.root, policy=policy)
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
        policy = GitIgnorePolicy(self.root)
        assert policy.explain(plain).pattern is None
        assert policy.explain("src/debug.log").pattern == "*.log"

    @pytest.mark.parametrize("native", [False, True])
    def test_baseline_parent_blocks_child_negation(self, native: bool) -> None:
        if native:
            self.init()
        target = self.write("src/debug.log")
        rules = [".git", "src/", "!src/debug.log"]
        factory = GitStandardPolicy if native else GitIgnorePolicy
        policy = factory(self.root, initial_excludes=rules)
        decision = policy.explain(target)
        assert decision.ignored and decision.pattern == "src/"
        assert policy.trace(target).decision == decision
        walker = GitIgnoreWalker(self.root, policy=policy)
        for topdown in (True, False):
            included = set(walker.iter_files(topdown=topdown))
            ignored = set(walker.iter_files(selection="ignored", topdown=topdown))
            assert target in ignored and not included.intersection(ignored)
            assert included | ignored == set(walker.iter_files(selection="all", topdown=topdown))
        reopened = factory(self.root, initial_excludes=[*rules, "!src/"])
        assert not reopened.is_ignored(target)
        assert target in GitIgnoreWalker(self.root, policy=reopened).iter_files()

    @pytest.mark.skipif(os.name == "nt", reason="Windows disallows colons in ordinary filenames")
    def test_native_colon_names_are_literal(self) -> None:
        self.init()
        self.write(".gitignore", "*.log\nplain.txt\n")
        log = self.write(":(literal)debug.log")
        plain = self.write(":plain.txt")
        policy = self.native()
        assert policy.explain(log).pattern == "*.log"
        assert policy.is_ignored_many([plain, log]) == [False, True]
        assert set(GitIgnoreWalker(self.root, policy=policy).iter_files()) == {
            plain,
            self.root / ".gitignore",
        }

    @pytest.mark.parametrize("native", [False, True])
    def test_batch_size_requires_positive_integer(self, native: bool) -> None:
        if native:
            self.init()
        policy = self.native() if native else GitIgnorePolicy(self.root)
        for query in (policy.iter_explain, policy.iter_ignored):
            for invalid in (1.5, True, "2", None):
                with pytest.raises(TypeError, match="batch_size"):
                    list(query([], batch_size=invalid))
            for invalid_size in (0, -1, maxsize + 1):
                with pytest.raises(ValueError, match="batch_size"):
                    list(query([], batch_size=invalid_size))

    @pytest.mark.parametrize("native", [False, True])
    def test_collections_reject_single_paths(self, native: bool) -> None:
        if native:
            self.init()
        factory = GitStandardPolicy if native else GitIgnorePolicy
        with pytest.raises(TypeError, match="initial_excludes"):
            factory(self.root, initial_excludes="*.log")
        policy = factory(self.root)
        for query in (
            policy.explain_many,
            policy.is_ignored_many,
            policy.iter_explain,
            policy.iter_ignored,
        ):
            for single in ("debug.log", Path("debug.log"), TextPath("debug.log")):
                with pytest.raises(TypeError, match=r"targets.*\[path\].*is_ignored"):
                    list(query(single))
            with pytest.raises(TypeError, match="targets as text paths"):
                list(query(b"debug.log"))

    def test_parser_rejects_unsplit_text(self) -> None:
        with pytest.raises(TypeError, match="splitlines"):
            parse_gitignore("*.log", source="test")

    @pytest.mark.parametrize("native", [False, True])
    def test_negation_provenance(self, native: bool) -> None:
        if native:
            self.init()
        self.write(".gitignore", "*.log\n")
        self.write("src/.gitignore", "!keep.log\n")
        policy = self.native() if native else GitIgnorePolicy(self.root)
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
        policy = GitIgnorePolicy(self.root)
        trace = policy.trace("src/debug.log")
        assert [match.pattern for match in trace.matches] == ["*.log"]
        assert trace.decision == policy.explain("src/debug.log")
        assert trace.decision.ignored

    @pytest.mark.parametrize("native", [False, True])
    @pytest.mark.parametrize("topdown", [False, True])
    def test_invalid_walk_start(self, native: bool, topdown: bool) -> None:
        if native:
            self.init()
        policy = self.native() if native else GitIgnorePolicy(self.root)
        walker = GitIgnoreWalker(self.root, policy=policy)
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
    def test_batch_and_lazy_contract(self, native: bool) -> None:
        if native:
            self.init()
        self.write(".gitignore", "*.tmp\n")
        policy: IgnorePolicy = self.native() if native else GitIgnorePolicy(self.root)
        assert isinstance(policy, IgnorePolicy)
        if native:
            assert not isinstance(policy, GitIgnorePolicy)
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
        policy = GitIgnorePolicy(self.root)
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

    def test_global_path_is_bound_at_construction(self, monkeypatch: pytest.MonkeyPatch) -> None:
        config = self.home / "xdg" / "git"
        config.mkdir(parents=True)
        monkeypatch.chdir(self.home)
        monkeypatch.setenv(EnvVar.XDG_CONFIG_HOME, "xdg")
        policy = GitIgnorePolicy(self.root)
        monkeypatch.chdir(self.root)
        monkeypatch.setenv(EnvVar.XDG_CONFIG_HOME, str(self.home / "another"))
        (config / "ignore").write_text("*.tmp\n", encoding="utf-8")
        assert policy.is_ignored("output.tmp")
        assert not GitIgnorePolicy(self.root).is_ignored("output.tmp")

    def test_global_excludes_fall_back_to_home_config(self) -> None:
        os.environ.pop(EnvVar.XDG_CONFIG_HOME)
        global_excludes = self.home / ".config" / "git" / "ignore"
        global_excludes.parent.mkdir(parents=True)
        global_excludes.write_text("*.user-global\n", encoding="utf-8")

        policy = GitIgnorePolicy(self.root)
        decision = policy.explain("generated.user-global")
        assert decision.ignored
        assert decision.source == f"user-global excludes {global_excludes}"

    def test_default_global_excludes_and_repository_precedence(self) -> None:
        global_excludes = self.home / "xdg" / "git" / "ignore"
        global_excludes.parent.mkdir(parents=True)
        global_excludes.write_text("*.tmp\n*.global\n", encoding="utf-8")
        self.write(".gitignore", "!keep.tmp\n")

        policy = GitIgnorePolicy(self.root)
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

        policy = GitIgnorePolicy(nested_root)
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

        policy = GitIgnorePolicy(nested_root)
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

        policy = GitIgnorePolicy(nested_root)
        assert policy.is_ignored("ignored.worktree")
        worktree_decision = policy.explain("ignored.worktree")
        assert worktree_decision.source is not None
        assert "info/exclude" in worktree_decision.source

    def test_point_batch_and_helpers(self) -> None:
        self.write(".gitignore", "# comment\n*.tmp\n!keep.tmp\n")
        drop = self.write("drop.tmp")
        keep = self.write("keep.tmp")
        policy = GitIgnorePolicy(self.root)
        assert is_gitignored(self.root, "drop.tmp")
        assert policy.is_ignored_many([drop, keep, "missing.txt"]) == [True, False, False]
        decision = policy.explain(drop)
        assert (decision.path, decision.pattern, decision.line) == (drop, "*.tmp", 2)
        assert decision.source is not None
        assert str(self.root / ".gitignore") in decision.source
        assert policy.explain(keep) == GitIgnoreDecision(
            keep, False, decision.source, "!keep.tmp", 3
        )
        spec = parse_gitignore(["cache/"], source="test")
        assert matches_gitignore(spec, "cache", is_directory=True)
        assert not (matches_gitignore(spec, "cache", is_directory=False))

    def test_baseline_is_authoritative(self) -> None:
        self.write(".gitignore", "!drop.tmp\n")
        policy = GitIgnorePolicy(self.root, initial_excludes=["*.tmp"])
        assert policy.is_ignored("drop.tmp")
        assert policy.explain("drop.tmp").source == "initial Git-ignore exclusions"

    def test_parent_exclusion_cannot_be_undone(self) -> None:
        self.write(".gitignore", "build/\n!build/keep.md\n")
        self.write("build/.gitignore", "!keep.md\n")
        assert GitIgnorePolicy(self.root).is_ignored("build/keep.md")

    def test_nested_override_after_parent_unignored(self) -> None:
        self.write(".gitignore", "*.tmp\n")
        self.write("docs/.gitignore", "!keep.tmp\n")
        policy = GitIgnorePolicy(self.root)
        assert not (policy.is_ignored("docs/keep.tmp"))
        assert policy.is_ignored("docs/drop.tmp")

    def test_missing_descendant_under_ignored_parent(self) -> None:
        self.write(".gitignore", "build/\n")
        (self.root / "build").mkdir()
        decision = GitIgnorePolicy(self.root).explain("build/not-created/sub/file.txt")
        assert decision.ignored
        assert decision.pattern == "build/"

    def test_fresh_batch_reads_changed_policy(self) -> None:
        ignore = self.write(".gitignore", "*.tmp\n")
        policy = GitIgnorePolicy(self.root)
        assert policy.is_ignored_many(["file.tmp"]) == [True]
        ignore.write_text("!*.tmp\n", encoding="utf-8")
        assert policy.is_ignored_many(["file.tmp"]) == [False]

    def test_invalid_encoding_raises(self) -> None:
        self.write("docs/.gitignore").write_bytes(b"\xff\n*.tmp\n")
        with pytest.raises(GitIgnoreError):
            GitIgnorePolicy(self.root).is_ignored("docs/drop.tmp")

    def test_outside_root_rejected(self) -> None:
        with pytest.raises(ValueError):
            GitIgnorePolicy(self.root).is_ignored("../outside")
        with pytest.raises(ValueError):
            GitIgnorePolicy(self.root / "missing")

    def test_symlink_escape_rejected(self) -> None:
        outside = self.base / "outside"
        outside.mkdir()
        self.symlink(outside, "escape")
        with pytest.raises(ValueError):
            GitIgnorePolicy(self.root).is_ignored("escape/file")

    def test_walk_reuses_rules_until_the_next_walk(self) -> None:
        self.write(".gitignore", "*.tmp\n")
        target = self.write("src/sub/output.tmp")
        walker = GitIgnoreWalker(self.root)
        rows = walker.walk()
        assert next(rows).directory == self.root
        self.write(".gitignore", "")
        assert all(target.name not in row.file_names for row in rows)
        assert target in walker.iter_files()

    def test_walk_default_filter_and_ignored_descendants(self) -> None:
        self.write(".gitignore", "*.tmp\nbuild/\n")
        self.write("docs/keep.md")
        self.write("docs/drop.tmp")
        self.write("build/output")
        walker = GitIgnoreWalker(self.root)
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
        with pytest.raises(ValueError, match=r"invalid.*included, ignored, all"):
            list(walker.walk(selection="invalid"))  # type: ignore[arg-type]

    def test_topdown_directory_pruning(self) -> None:
        self.write("docs/keep.md")
        self.write("build/output")
        walker = GitIgnoreWalker(self.root)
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
        policy = self.native() if native else GitIgnorePolicy(self.root)
        walker = GitIgnoreWalker(self.root, policy=policy)
        assert policy.is_ignored(metadata)
        selected = set(walker.iter_files(topdown=topdown))
        assert normal in selected
        assert metadata not in selected and nested_marker not in selected
        ignored = set(walker.iter_files(selection="ignored", topdown=topdown))
        assert {metadata, nested_marker} <= ignored
        all_files = set(walker.iter_files(selection="all", topdown=topdown))
        assert {metadata, nested_marker, normal} <= all_files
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

        def record_scandir(path: PathInput) -> Iterator[DirEntry[str]]:
            scanned.append(Path(path))
            return scandir(path)

        policy = self.native() if native else GitIgnorePolicy(self.root)
        walker = GitIgnoreWalker(self.root, policy=policy)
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
            else GitIgnorePolicy(self.root, initial_excludes=())
        )
        assert metadata in set(GitIgnoreWalker(self.root, policy=policy).iter_files())

    def test_discovered_symlinks_and_special_files_omitted(self) -> None:
        file = self.write("real.txt")
        self.symlink(file, "link.txt")
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.root / "fifo")
        assert list(GitIgnoreWalker(self.root).iter_files()) == [file]

    def test_supplied_policy_root_must_match(self) -> None:
        child = self.root / "child"
        child.mkdir()
        with pytest.raises(ValueError):
            GitIgnoreWalker(child, policy=GitIgnorePolicy(self.root))

    def test_supplied_policy_rejects_walker_excludes(self) -> None:
        policy = GitIgnorePolicy(self.root)
        with pytest.raises(ValueError, match="initial_excludes"):
            GitIgnoreWalker(self.root, policy=policy, initial_excludes=())

    def test_bottom_up_prunes_ignored_rows(self) -> None:
        self.write(".gitignore", "build/\n")
        self.write("build/ignored")
        rows = list(GitIgnoreWalker(self.root).walk(topdown=False))
        assert all(directory != self.root / "build" for directory, _, _ in rows)

    def test_explicit_internal_symlink_top_legacy_behavior(self) -> None:
        file = self.write("docs/keep.md")
        link = self.symlink(file.parent, "docs-link")
        assert list(GitIgnoreWalker(self.root).iter_files(link)) == [file]

    def test_read_failure_not_silenced(self) -> None:
        self.write(".gitignore", "*.tmp\n")
        with (
            patch.object(Path, "read_text", side_effect=PermissionError("denied")),
            pytest.raises(GitIgnoreError) as caught,
        ):
            GitIgnorePolicy(self.root).is_ignored("drop.tmp")
        assert caught.value.operation == "read"
        assert caught.value.path == str(self.root / ".gitignore")
        assert isinstance(caught.value.__cause__, PermissionError)


class TestNative(RepositoryCase):
    @pytest.fixture(autouse=True)
    def setup_native_repository(self, setup_repository: None) -> None:
        self.init()

    def global_excludes(self, text: str, filename: str = "global ignore") -> Path:
        path = self.home / filename
        path.write_text(text, encoding="utf-8")
        self.git("config", "--global", "core.excludesFile", str(path))
        return path

    def test_global_and_repository_precedence_with_provenance(self) -> None:
        source = self.global_excludes("*.tmp\n")
        self.write(".gitignore", "!keep.tmp\n")
        policy = self.native()
        drop, keep, unmatched = policy.explain_many(["drop.tmp", "keep.tmp", "plain.txt"])
        assert drop.ignored
        assert (Path(drop.source or ""), drop.line, drop.pattern) == (source, 1, "*.tmp")
        assert not keep.ignored
        assert (keep.source, keep.line, keep.pattern) == (".gitignore", 1, "!keep.tmp")
        assert unmatched == GitIgnoreDecision(self.root / "plain.txt", False)
        assert not (GitIgnorePolicy(self.root).is_ignored("drop.tmp"))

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

    def test_git_batch_preserves_interleaved_query_order(self) -> None:
        self.write(".gitignore", "*.tmp\n")
        names = ["keep", ".git/config", "drop.tmp", "keep", ".git/HEAD"]
        decisions = self.native().explain_many(iter(names))
        assert [item.path for item in decisions] == [self.root / name for name in names]
        assert [item.ignored for item in decisions] == [False, True, True, False, True]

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

    def test_hard_baseline_and_batched_walker(self) -> None:
        self.global_excludes("*.tmp\n")
        self.write(".gitignore", "!keep.tmp\n")
        keep = self.write("docs/keep.md")
        self.write("docs/drop.tmp")
        self.write("keep.tmp")
        policy = self.native(initial_excludes=[".git/", "keep.tmp"])
        assert policy.is_ignored("keep.tmp")
        with patch.object(policy, "_run", wraps=policy._run) as run:
            files = set(GitIgnoreWalker(self.root, policy=policy).iter_files())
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
        assert GitStandardPolicy(worktree, environment=self.environment).is_ignored("x.tmp")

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
        with pytest.raises(ValueError, match="iter_files"):
            GitStandardPolicy(child, environment=self.environment)

    @pytest.mark.parametrize("explicit", [False, True])
    def test_git_environment_is_an_isolated_snapshot(self, explicit: bool) -> None:
        supplied = self.environment if explicit else os.environ
        supplied[EnvVar.GIT_DIR] = "wrong-repository"
        supplied[EnvVar.GIT_WORK_TREE] = "wrong-tree"
        supplied[EnvVar.GIT_AUTHOR_NAME] = "original"
        policy = GitStandardPolicy(self.root, environment=supplied if explicit else None)
        supplied[EnvVar.GIT_AUTHOR_NAME] = "changed"
        with patch("subprocess.run", wraps=subprocess.run) as run:
            assert not policy.is_ignored("plain")
        child = run.call_args.kwargs["env"]
        assert child[EnvVar.GIT_AUTHOR_NAME] == "original"
        assert EnvVar.GIT_DIR not in child
        assert EnvVar.GIT_WORK_TREE not in child
        assert supplied[EnvVar.GIT_DIR] == "wrong-repository"
        with pytest.raises(TypeError):
            child[EnvVar.GIT_AUTHOR_NAME] = "changed"

    def test_git_diagnostics_withhold_configuration_values(self) -> None:
        token = "synthetic-test-credential"
        self.environment[EnvVar.GIT_CONFIG_VALUE_0] = token
        policy = self.native()
        assert token not in repr(policy)
        failure = CompletedProcess([], 128, b"", f"fatal: {token}".encode())
        with patch("subprocess.run", return_value=failure), pytest.raises(GitIgnoreError) as caught:
            policy.is_ignored("plain")
        assert token not in str(caught.value)
        assert "exit status 128" in str(caught.value)
        assert caught.value.operation == "check-ignore"
        timeout = TimeoutExpired("git", 1, output=token.encode(), stderr=token.encode())
        with patch("subprocess.run", side_effect=timeout), pytest.raises(GitIgnoreError) as caught:
            policy.is_ignored("plain")
        assert caught.value.__cause__ is timeout
        assert timeout.output is None and timeout.stderr is None
        assert token not in str(caught.value)

    def test_git_failure_and_timeout_raise(self) -> None:
        policy = self.native()
        with (
            patch("subprocess.run", side_effect=TimeoutExpired("git", 1)),
            pytest.raises(GitIgnoreError) as caught,
        ):
            policy.is_ignored("x")
        assert caught.value.operation == "check-ignore"
        assert caught.value.path == str(self.root)
        assert isinstance(caught.value.__cause__, TimeoutExpired)
        with pytest.raises(GitIgnoreError) as missing:
            self.native(git_executable=str(self.base / "missing-git"))
        assert missing.value.operation == "rev-parse"
        assert missing.value.path == str(self.root)
        assert isinstance(missing.value.__cause__, OSError)
        with pytest.raises(ValueError):
            self.native(timeout=0)

    def test_nonzero_or_warning_never_returns_partial_result(self) -> None:
        policy = self.native()
        for result in [
            CompletedProcess([], 128, b"", b"fatal: failure"),
            CompletedProcess([], 0, b"", b"warning: could not read rules"),
            CompletedProcess([], 0, b"partial", b""),
            CompletedProcess([], 0, b".gitignore\x00x\x00*.tmp\x00x.tmp\x00", b""),
            CompletedProcess([], 0, b".gitignore\x001\x00*.tmp\x00wrong\x00", b""),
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
            list(GitIgnoreWalker(self.root, policy=policy).iter_files(link))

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
        policy = GitStandardPolicy(worktree, environment=self.environment)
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
        result = CompletedProcess([], 0, b".gitignore\x001\x00\xff\x00file\x00", b"")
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
        assert GitIgnorePolicy(self.root).is_ignored_many(targets) == portable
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
        assert GitIgnorePolicy(self.root).is_ignored_many(targets) == expected

    def test_escaped_closing_bracket_class_matches_git(self) -> None:
        self.init()
        self.write(".gitignore", "[a\\]b].txt\n")
        targets = ["a.txt", "].txt", "b.txt", "c.txt"]
        expected = self.native().is_ignored_many(targets)
        assert expected == [True, True, True, False]
        assert GitIgnorePolicy(self.root).is_ignored_many(targets) == expected
