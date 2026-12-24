"""Shared policy contracts exercised without installing native clients."""

from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from unittest.mock import patch

import pytest

from gitignore_walk import IgnoreError, IgnoreWalker
from gitignore_walk.breezy import BreezyIgnoreError, BreezyPolicyConfig
from gitignore_walk.darcs import DarcsBoringError, DarcsPolicyConfig
from gitignore_walk.fossil import FossilIgnoreError, FossilPolicyConfig
from gitignore_walk.git import GitIgnoreError, GitPortablePolicyConfig
from gitignore_walk.jujutsu import JujutsuIgnoreError, JujutsuPolicyConfig
from gitignore_walk.mercurial import MercurialIgnoreError, MercurialPolicyConfig
from gitignore_walk.perforce import PerforceIgnoreError, PerforcePolicyConfig
from gitignore_walk.sapling import SaplingIgnoreError, SaplingPolicyConfig
from gitignore_walk.selection import PolicyConfig, PolicySelection
from gitignore_walk.subversion import SubversionIgnoreError, SubversionPolicyConfig


@pytest.mark.parametrize(
    "config",
    [
        BreezyPolicyConfig,
        DarcsPolicyConfig,
        FossilPolicyConfig,
        MercurialPolicyConfig,
        PerforcePolicyConfig,
        SubversionPolicyConfig,
    ],
)
def test_invalid_policy_inputs(tmp_path: Path, config: type[PolicyConfig]) -> None:
    file = tmp_path / "file"
    file.touch()
    with pytest.raises(ValueError, match="root must be a directory"):
        config().select(file)
    with pytest.raises(ValueError, match="timeout must be finite and positive"):
        config(timeout=0).select(tmp_path)
    with (
        pytest.raises(ValueError, match=r"resolve .* policy root") as failure,
        patch.object(Path, "resolve", side_effect=OSError("unavailable")),
    ):
        config().select(tmp_path)
    assert isinstance(failure.value.__cause__, OSError)


@pytest.mark.parametrize(
    ("config", "marker"),
    [
        (BreezyPolicyConfig(environment={}), ".bzr"),
        (DarcsPolicyConfig(), "_darcs"),
        (FossilPolicyConfig(), ".fslckout"),
        (GitPortablePolicyConfig(), None),
        (MercurialPolicyConfig(), ".hg"),
        (PerforcePolicyConfig(), None),
        (SubversionPolicyConfig(), ".svn"),
    ],
)
def test_selection_and_streaming(tmp_path: Path, config: PolicyConfig, marker: str | None) -> None:
    if marker:
        (tmp_path / marker).mkdir()
    output: bytes | str = b""
    if isinstance(config, SubversionPolicyConfig):
        output = (
            f'<info><entry path="."><wc-info><wcroot-abspath>{tmp_path}'
            "</wcroot-abspath></wc-info></entry></info>"
        ).encode()
    elif isinstance(config, DarcsPolicyConfig):
        output = ""
    with patch("subprocess.run", return_value=CompletedProcess([], 0, output, b"")):
        assert isinstance(config, PolicyConfig)
        selection = config.select(str(tmp_path))
        assert isinstance(selection, PolicySelection)
        policy = selection.policy
        targets = ["one", tmp_path / "two"]
        decisions = list(policy.iter_explain(iter(targets), batch_size=1))
        assert [d.path for d in decisions] == [tmp_path / "one", tmp_path / "two"]
        assert decisions == policy.explain_many(targets)
        assert policy.trace("one").decision == decisions[0]
        with pytest.raises(ValueError, match=r"inside .* root"):
            policy.resolve_target(tmp_path.parent)
        with (
            pytest.raises(
                GitIgnoreError if isinstance(config, GitPortablePolicyConfig) else ValueError,
                match=r"resolve .* target",
            ) as failure,
            patch.object(Path, "resolve", side_effect=OSError("unavailable")),
        ):
            policy.resolve_target("one")
        assert isinstance(failure.value.__cause__, OSError)


@pytest.mark.parametrize("topdown", [True, False])
@pytest.mark.parametrize(
    ("config", "rules"),
    [
        (BreezyPolicyConfig(environment={}), ".bzrignore"),
        (PerforcePolicyConfig(p4ignore=".p4ignore"), ".p4ignore"),
    ],
)
def test_all_walk_includes_ignored_files(
    tmp_path: Path, config: PolicyConfig, rules: str, topdown: bool
) -> None:
    if isinstance(config, BreezyPolicyConfig):
        (tmp_path / ".bzr").mkdir()
    (tmp_path / rules).write_text("*.tmp\n", encoding="utf-8")
    top = tmp_path / "src"
    top.mkdir()
    child = top / "child"
    child.mkdir()
    (child / "ignored.tmp").touch()
    (child / "visible").touch()
    with patch("subprocess.run", return_value=CompletedProcess([], 0, b"", b"")):
        policy = config.select(tmp_path).policy
        assert policy.explain("src/child/ignored.tmp").ignored
        rows = list(IgnoreWalker(policy).walk(top, topdown=topdown, selection="all"))
    assert [row.directory for row in rows] == ([top, child] if topdown else [child, top])
    assert set(rows[1 if topdown else 0].file_names) == {"ignored.tmp", "visible"}


@pytest.mark.parametrize("failure", ["unavailable", "timeout", "exit"])
@pytest.mark.parametrize(
    ("config", "marker", "error", "operation"),
    [
        (BreezyPolicyConfig(environment={}), ".bzr", BreezyIgnoreError, "default-rules"),
        (DarcsPolicyConfig(), "_darcs", DarcsBoringError, "whatsnew"),
        (FossilPolicyConfig(), ".fslckout", FossilIgnoreError, "settings"),
        (SubversionPolicyConfig(), ".svn", SubversionIgnoreError, "info"),
        (JujutsuPolicyConfig(membership_aware=True), ".jj", JujutsuIgnoreError, "membership"),
        (SaplingPolicyConfig(membership_aware=True), ".sl", SaplingIgnoreError, "membership"),
        (JujutsuPolicyConfig(read_git_config=True), ".jj", GitIgnoreError, "configuration"),
        (MercurialPolicyConfig(read_client_config=True), ".hg", MercurialIgnoreError, "config"),
        (MercurialPolicyConfig(membership_aware=True), ".hg", MercurialIgnoreError, "membership"),
        (
            PerforcePolicyConfig(discover_client_workspace=True),
            None,
            PerforceIgnoreError,
            "workspace",
        ),
        (PerforcePolicyConfig(membership_aware=True), None, PerforceIgnoreError, "membership"),
        (
            PerforcePolicyConfig(read_client_config=True, environment={}),
            None,
            PerforceIgnoreError,
            "config",
        ),
    ],
)
def test_native_command_failure(
    tmp_path: Path,
    config: PolicyConfig,
    marker: str | None,
    error: type[IgnoreError],
    operation: str,
    failure: str,
) -> None:
    if marker:
        (tmp_path / marker).mkdir()
    cause = {
        "unavailable": FileNotFoundError("no client"),
        "timeout": TimeoutExpired("client", 1),
        "exit": None,
    }[failure]
    with patch("subprocess.run", side_effect=cause) as run, pytest.raises(error) as caught:
        if isinstance(config, (DarcsPolicyConfig, PerforcePolicyConfig)) or (
            isinstance(config, MercurialPolicyConfig) and config.read_client_config
        ):
            run.return_value = CompletedProcess([], 2, "", "client failed")
        else:
            run.return_value = CompletedProcess([], 2, b"", b"client failed")
        config.select(tmp_path).policy.explain("file")
    assert caught.value.operation == ("ignore" if marker == ".bzr" and cause else operation)
    assert caught.value.__cause__ is cause
    if cause is None:
        assert "client failed" in str(caught.value)


@pytest.mark.parametrize(
    ("config", "marker", "output"),
    [
        (JujutsuPolicyConfig(membership_aware=True), ".jj", b"../escape\0"),
        (SaplingPolicyConfig(membership_aware=True), ".sl", b"C ../escape\0"),
        (SaplingPolicyConfig(membership_aware=True), ".sl", b"C\0"),
        (SaplingPolicyConfig(membership_aware=True), ".sl", b"Z file\0"),
        (MercurialPolicyConfig(membership_aware=True), ".hg", b"C ../escape\0"),
        (MercurialPolicyConfig(membership_aware=True), ".hg", b"C\0"),
        (BreezyPolicyConfig(membership_aware=True), ".bzr", b"../escape\0"),
    ],
)
def test_invalid_membership(
    tmp_path: Path, config: PolicyConfig, marker: str, output: bytes
) -> None:
    (tmp_path / marker).mkdir()
    with patch("subprocess.run", return_value=CompletedProcess([], 0, b"", b"")) as run:
        policy = config.select(tmp_path).policy
        run.return_value = CompletedProcess([], 0, output, b"")
        with pytest.raises(IgnoreError) as caught:
            policy.explain("file")
    assert caught.value.operation == "membership"


@pytest.mark.parametrize(
    "config",
    [
        BreezyPolicyConfig(environment={}),
        FossilPolicyConfig(),
        JujutsuPolicyConfig(),
        SaplingPolicyConfig(),
        SubversionPolicyConfig(),
    ],
)
def test_missing_workspace(tmp_path: Path, config: PolicyConfig) -> None:
    with pytest.raises(ValueError, match=r"no .* found"):
        config.select(tmp_path)
