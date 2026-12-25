"""Check explicit execution modes through the consumer API and installed clients."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from ignore_walk import IgnoreError, IgnoreWalker
from ignore_walk.diagnostics import check_policy, inspect_workspace
from ignore_walk.runtime import PolicyRuntime
from ignore_walk.selection import discover_policy, load_policy_config

_CLIENTS = {
    "git": "git",
    "mercurial": "hg",
    "sapling": "sl",
    "jujutsu": "jj",
    "subversion": "svn",
    "perforce": "p4",
    "breezy": "brz",
    "fossil": "fossil",
    "darcs": "darcs",
}


def test_execution_matrix_covers_all_schemes(tmp_path: Path) -> None:
    backends = inspect_workspace(tmp_path).backends
    schemes = {item.capabilities.scheme for item in backends}
    assert schemes == set(_CLIENTS)
    modes = {item.config.mode for item in backends}
    assert {
        f"{scheme}-{execution}" for scheme in schemes for execution in ("portable", "native")
    } <= modes


def _rules(root: Path, scheme: str, *, suffix: str = "tmp") -> None:
    files = {
        "git": ".gitignore",
        "mercurial": ".hgignore",
        "sapling": ".gitignore",
        "jujutsu": ".gitignore",
        "perforce": ".p4ignore",
        "breezy": ".bzrignore",
        "fossil": ".fossil-settings/ignore-glob",
        "darcs": "_darcs/prefs/boring",
    }
    if scheme in files:
        path = root / files[scheme]
        path.parent.mkdir(parents=True, exist_ok=True)
        pattern = {"mercurial": f"glob:*.{suffix}", "darcs": rf"\.{suffix}$"}.get(
            scheme, f"*.{suffix}"
        )
        path.write_text(pattern + "\n", encoding="utf-8")
    (root / "hide me.tmp").touch()
    (root / "keep.md").touch()


def _settings(scheme: str, kind: str) -> dict[str, object]:
    settings: dict[str, object] = {"mode": f"{scheme}-{kind}"}
    if scheme == "subversion" and kind != "native":
        settings["ignore-properties"] = {".": ["*.tmp"]}
    return settings


@pytest.mark.parametrize("scheme", _CLIENTS)
def test_client_free_walk_and_missing_only_fallback(tmp_path: Path, scheme: str) -> None:
    for marker in (".jj", ".sl"):
        (tmp_path / marker).mkdir()
    _rules(tmp_path, scheme)
    native = load_policy_config(_settings(scheme, "native"))
    client = native.capabilities.client
    assert client is not None and client.command == _CLIENTS[scheme]
    runtime = PolicyRuntime(environment={}, **{client.option: tmp_path / "missing-client"})
    failed = check_policy(tmp_path, native, runtime=runtime)
    assert not failed.available
    assert failed.diagnostics[0].code == "client-missing"
    assert failed.client == client
    preferred = load_policy_config(_settings(scheme, "prefer-native"))
    fallback = preferred.select(tmp_path, runtime=runtime)
    assert fallback.backend == scheme + "-portable"
    assert fallback.fallback_reason == (
        "git-executable-missing" if scheme == "git" else "executable-missing"
    )
    portable = load_policy_config(_settings(scheme, "portable"))
    with patch("subprocess.run") as run:
        selected = portable.select(tmp_path, runtime=runtime)
        assert selected.fallback_reason is None
        for policy in (selected.policy, fallback.policy):
            assert policy.is_ignored_many(["keep.md", "hide me.tmp", "keep.md"]) == [
                False,
                True,
                False,
            ]
            walker = IgnoreWalker(policy)
            for topdown in (True, False):
                ignored = set(walker.iter_files(selection="ignored", topdown=topdown))
                assert tmp_path / "hide me.tmp" in ignored
                assert tmp_path / "keep.md" not in ignored
            with pytest.raises(ValueError):
                policy.explain(tmp_path.parent)
        run.assert_not_called()


@pytest.mark.parametrize("scheme", _CLIENTS)
def test_client_failure_is_not_fallback(tmp_path: Path, scheme: str) -> None:
    config = load_policy_config(_settings(scheme, "prefer-native"))
    with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 2, b"", b"private")):
        with pytest.raises(IgnoreError) as caught:
            config.select(tmp_path)
        assert caught.value.client == config.capabilities.client
        assert "private" not in str(caught.value)


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable with a missing interpreter")
def test_existing_broken_program_does_not_fall_back(tmp_path: Path) -> None:
    program = tmp_path / "broken"
    program.write_text("#!/missing/interpreter\n", encoding="utf-8")
    program.chmod(0o700)
    config = load_policy_config({"mode": "mercurial-prefer-native"})
    with pytest.raises(IgnoreError) as caught:
        config.select(tmp_path, runtime=PolicyRuntime(hg_executable=program))
    assert isinstance(caught.value.__cause__, FileNotFoundError)


def test_portable_property_scope(tmp_path: Path) -> None:
    policy = (
        load_policy_config(
            {
                "mode": "subversion-portable",
                "ignore-properties": {"src": ["local.*"]},
                "inherited-properties": {"src": ["shared.*"]},
                "global-ignores": [],
            }
        )
        .select(tmp_path)
        .policy
    )
    assert policy.is_ignored_many(
        ["src/local.txt", "src/nested/local.txt", "src/nested/shared.txt", "shared.txt"]
    ) == [True, False, True, False]
    assert policy.explain("src/nested/shared.txt").property_name == "svn:global-ignores"


@pytest.mark.parametrize("scheme", _CLIENTS)
def test_native_walk_matches_client_free_fixture(
    tmp_path: Path, scheme: str, pytestconfig: pytest.Config
) -> None:
    client = _CLIENTS[scheme]
    if not shutil.which(client) or (client == "svn" and not shutil.which("svnadmin")):
        if pytestconfig.getoption("--require-vcs"):
            pytest.fail(
                f"{scheme} requires {client}" + (" and svnadmin" if client == "svn" else "")
            )
        pytest.skip(f"{client} integration tools unavailable")
    root = tmp_path / "tree"
    root.mkdir()
    env = dict(
        os.environ,
        HOME=str(tmp_path),
        USERPROFILE=str(tmp_path),
        HGRCPATH="",
        HGPLAIN="1",
        P4IGNORE=".p4ignore",
        XDG_CONFIG_HOME=str(tmp_path / "config"),
    )

    def run(*args: str) -> bytes:
        result = subprocess.run(
            args, cwd=root, env=env, capture_output=True, timeout=30, check=True
        )
        return result.stdout

    if client == "svn":
        repo = tmp_path / "repo"
        run("svnadmin", "create", str(repo))
        run("svn", "checkout", repo.as_uri(), ".")
        run("svn", "propset", "svn:ignore", "*.tmp", ".")
    elif client == "fossil":
        db = str(tmp_path / "db.fossil")
        run("fossil", "init", db)
        run("fossil", "open", db)
    elif client == "jj":
        run(client, "git", "init", "--colocate")
        before = run("jj", "--ignore-working-copy", "op", "log", "-T", "id")
    elif client == "git":
        run("git", "init", "-b", "master")
    elif client != "p4":
        run(client, "init")
    _rules(root, scheme)
    runtime = PolicyRuntime(environment=env)
    preferred = load_policy_config(_settings(scheme, "prefer-native")).select(root, runtime=runtime)
    assert preferred.backend == scheme + "-native"
    assert preferred.fallback_reason is None
    native = load_policy_config(_settings(scheme, "native")).select(root, runtime=runtime).policy
    portable = (
        load_policy_config(_settings(scheme, "portable")).select(root, runtime=runtime).policy
    )
    with patch("subprocess.run") as command:
        assert native.explain_many([]) == []
        command.assert_not_called()
    targets = ["keep.md", "hide me.tmp", "keep.md"]
    assert (
        native.is_ignored_many(targets) == portable.is_ignored_many(targets) == [False, True, False]
    )
    for policy in (native, portable):
        assert policy.explain("hide me.tmp").ignored
        assert not policy.explain("keep.md").ignored
    for order in (True, False):
        included = set(IgnoreWalker(native).iter_files(topdown=order))
        assert included == set(IgnoreWalker(portable).iter_files(topdown=order))
        assert root / "keep.md" in included
        assert root / "hide me.tmp" not in included
    nested = root / "docs"
    nested.mkdir()
    (nested / "readme.md").touch()
    if client != "svn":
        (nested / "skip.tmp").touch()
    if client == "brz":
        # The client inventory skips descendants of unversioned directories.
        detected = discover_policy(nested, execution="native", runtime=runtime)
        assert detected.policy.is_ignored("skip.tmp") == bool(run("brz", "ls", "--ignored", "docs"))
        run("brz", "add", "docs", "--no-recurse")
    for execution in ("portable", "native"):
        selected = discover_policy(nested, execution=execution, runtime=runtime)
        assert selected.backend == f"{scheme}-{execution}"
        assert list(IgnoreWalker(selected.policy).iter_files()) == [nested / "readme.md"]
    if client == "jj":
        assert run("jj", "--ignore-working-copy", "op", "log", "-T", "id") == before
        assert not any(p.is_relative_to(root / ".git") for p in included)

    if client == "p4":
        # Connected membership uses the disposable server in test_perforce_membership.
        assert discover_policy(root, runtime=runtime).fallback_reason == "network-disabled"
        return
    tracked = root / "keep.md"
    if client == "jj":
        run("jj", "status")
    else:
        run(client, "add", tracked.name)
    if client == "svn":
        run("svn", "propset", "svn:ignore", "*.md", ".")
    else:
        _rules(root, scheme, suffix="md")
    scratch = root / "scratch.md"
    scratch.touch()
    automatic = discover_policy(root, runtime=runtime)
    assert automatic.fallback_reason is None
    assert automatic.policy.explain(tracked).membership == "versioned"
    files = set(IgnoreWalker(automatic.policy).iter_files())
    assert tracked in files and scratch not in files
    walker = IgnoreWalker(automatic.policy)
    assert tracked in walker.iter_files(selection="tracked")
    assert scratch in walker.iter_files(selection="untracked")
    assert automatic.policy.explain(tracked).tracked_ignored
    assert tracked in walker.iter_files(selection="tracked-ignored")


@pytest.mark.parametrize(
    "mode",
    [
        "mercurial-native",
        "sapling-native",
        "perforce-native",
        "fossil-native",
        "breezy-native",
        "subversion-native",
    ],
)
def test_malformed_client_output_is_not_a_negative_decision(tmp_path: Path, mode: str) -> None:
    for marker in (".hg", ".sl", ".bzr", ".svn"):
        (tmp_path / marker).mkdir()
    (tmp_path / ".fslckout").touch()
    with patch(
        "subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"unexpected", b"")
    ):
        policy = load_policy_config({"mode": mode}).select(tmp_path).policy
        with pytest.raises(IgnoreError):
            policy.explain("notes.txt")


def test_mercurial_batch_preserves_order_and_duplicates(tmp_path: Path) -> None:
    (tmp_path / ".hg").mkdir()
    with patch("subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, b"Mercurial", b"")
        policy = load_policy_config({"mode": "mercurial-native"}).select(tmp_path).policy
        run.reset_mock()
        run.return_value = subprocess.CompletedProcess(
            [], 0, b"a is ignored\nb is not ignored\n", b"unrelated warning"
        )
        assert policy.is_ignored_many(["b", "a", "a"]) == [False, True, True]
        run.assert_called_once()


@pytest.mark.parametrize("mode", ["subversion-native", "fossil-native"])
def test_native_modes_reject_unused_rule_sources(mode: str) -> None:
    options = (
        {"ignore-properties": {".": ["*.txt"]}}
        if mode.startswith("subversion")
        else {"ignore-glob": "*.txt"}
    )
    with pytest.raises(ValidationError):
        load_policy_config(dict(mode=mode, **options))


def test_darcs_reports_unsupported_expression_with_valid_rules(tmp_path: Path) -> None:
    _rules(tmp_path, "darcs")
    (tmp_path / "_darcs/prefs/boring").write_text(
        "invalid[\n[[:digit:]]+\\.log$\n", encoding="utf-8"
    )
    policy = (
        load_policy_config({"mode": "darcs-portable"})
        .select(tmp_path, runtime=PolicyRuntime(environment={}))
        .policy
    )
    decision = policy.explain("2026.log")
    assert decision.ignored and decision.line == 2
    assert not decision.discovery_complete
    assert decision.diagnostics[0].code == "unsupported-boring-pattern"


def test_launch_failure_without_filename_checks_configured_program(tmp_path: Path) -> None:
    config = load_policy_config({"mode": "mercurial-prefer-native"})
    program = tmp_path / "custom-hg"
    runtime = PolicyRuntime(hg_executable=program)
    # CreateProcess supplies winerror=2 without a filename.
    missing = FileNotFoundError(2, "missing", None, 2)
    assert missing.filename is None
    with patch("subprocess.run", side_effect=missing):
        assert config.select(tmp_path, runtime=runtime).fallback_reason == "executable-missing"
        program.touch()
        with pytest.raises(IgnoreError):
            config.select(tmp_path, runtime=runtime)


@pytest.mark.parametrize(
    "results", [b"0 keep.md\n1 1 file.tmp\n", b"0 0 keep.md\n1 1 1 file.tmp\n"]
)
def test_fossil_glob_output_preserves_numeric_filename_prefixes(
    tmp_path: Path, results: bytes
) -> None:
    (tmp_path / ".fslckout").touch()
    responses = [
        subprocess.CompletedProcess([], 0, output, b"") for output in (b"fossil", b"*.tmp", results)
    ]
    with patch("subprocess.run", side_effect=responses):
        policy = load_policy_config({"mode": "fossil-native"}).select(tmp_path).policy
        assert policy.is_ignored_many(["keep.md", "1 file.tmp"]) == [False, True]
