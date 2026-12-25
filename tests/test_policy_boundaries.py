"""Shared policy contracts exercised without installing native clients."""

from inspect import signature
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from ignore_walk import IgnoreError, IgnoreWalker
from ignore_walk.breezy import BreezyIgnoreError, BreezyPolicyConfig
from ignore_walk.darcs import DarcsBoringError, DarcsPolicyConfig
from ignore_walk.diagnostics import check_policy
from ignore_walk.fossil import FossilIgnoreError, FossilPolicyConfig
from ignore_walk.git import GitIgnoreError, GitNativePolicyConfig, GitPortablePolicyConfig
from ignore_walk.jujutsu import JujutsuIgnoreError, JujutsuPolicyConfig
from ignore_walk.mercurial import MercurialIgnoreError, MercurialPolicyConfig
from ignore_walk.perforce import PerforceIgnoreError, PerforcePolicyConfig
from ignore_walk.runtime import PolicyRuntime
from ignore_walk.sapling import SaplingIgnoreError, SaplingPolicyConfig
from ignore_walk.selection import PolicyConfig, PolicySelection
from ignore_walk.subversion import SubversionIgnoreError, SubversionPolicyConfig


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
    with pytest.raises(ValueError, match="directory"):
        config().select(file)
    with pytest.raises(ValidationError) as invalid:
        config(timeout=0)
    (issue,) = invalid.value.errors(include_input=False)
    assert issue["loc"] == ("timeout",)
    assert issue["type"] == "greater_than"
    assert issue["ctx"]["gt"] == 0
    with (
        pytest.raises(ValueError) as failure,
        patch.object(Path, "resolve", side_effect=OSError("unavailable")),
    ):
        config().select(tmp_path)
    assert isinstance(failure.value.__cause__, OSError)


@pytest.mark.parametrize(
    ("config", "marker"),
    [
        (BreezyPolicyConfig(), ".bzr"),
        (DarcsPolicyConfig(), "_darcs"),
        (FossilPolicyConfig(), ".fslckout"),
        (GitPortablePolicyConfig(), None),
        (JujutsuPolicyConfig(), ".jj"),
        (SaplingPolicyConfig(), ".sl"),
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
        selection = config.select(str(tmp_path), runtime=PolicyRuntime(environment={}))
        assert isinstance(selection, PolicySelection)
        policy = selection.policy
        targets = ["one", tmp_path / "two"]
        decisions = list(policy.iter_explain(iter(targets), batch_size=1))
        assert [d.path for d in decisions] == [tmp_path / "one", tmp_path / "two"]
        assert policy.is_ignored("one") is decisions[0].ignored
        assert decisions == policy.explain_many(targets)
        assert policy.trace("one").decision == decisions[0]
        with pytest.raises(ValueError, match=r"inside .* root"):
            policy.resolve_target(tmp_path.parent)
        with (
            pytest.raises(
                GitIgnoreError
                if isinstance(
                    config, (GitPortablePolicyConfig, JujutsuPolicyConfig, SaplingPolicyConfig)
                )
                else ValueError,
            ) as failure,
            patch.object(Path, "resolve", side_effect=OSError("unavailable")),
        ):
            policy.resolve_target("one")
        assert isinstance(failure.value.__cause__, OSError)


@pytest.mark.parametrize("topdown", [True, False])
@pytest.mark.parametrize(
    ("config", "rules"),
    [
        (BreezyPolicyConfig(), ".bzrignore"),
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
        policy = config.select(tmp_path, runtime=PolicyRuntime(environment={})).policy
        assert policy.explain("src/child/ignored.tmp").ignored
        rows = list(IgnoreWalker(policy).walk(top, topdown=topdown, selection="all"))
    assert [row.directory for row in rows] == ([top, child] if topdown else [child, top])
    assert set(rows[1 if topdown else 0].file_names) == {"ignored.tmp", "visible"}


@pytest.mark.parametrize("failure", ["unavailable", "timeout", "exit"])
@pytest.mark.parametrize(
    ("config", "marker", "error", "operation"),
    [
        (BreezyPolicyConfig(), ".bzr", BreezyIgnoreError, "default-rules"),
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
            PerforcePolicyConfig(read_client_config=True),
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
    with patch("subprocess.run", side_effect=cause) as run:
        if isinstance(config, (DarcsPolicyConfig, PerforcePolicyConfig)) or (
            isinstance(config, MercurialPolicyConfig) and config.read_client_config
        ):
            run.return_value = CompletedProcess([], 2, "", "client failed")
        else:
            run.return_value = CompletedProcess([], 2, b"", b"client failed")
        result = check_policy(
            tmp_path,
            config,
            runtime=PolicyRuntime(environment={}, allow_network=True),
            target="file",
        )
        assert not result.available
        expected_code = {
            "unavailable": "client-missing",
            "timeout": "client-timeout",
            "exit": "policy-error",
        }[failure]
        assert result.diagnostics[0].code == expected_code
        assert "client failed" not in result.diagnostics[0].message
        with pytest.raises(error) as caught:
            config.select(
                tmp_path, runtime=PolicyRuntime(environment={}, allow_network=True)
            ).policy.explain("file")
    assert caught.value.operation == ("ignore" if marker == ".bzr" and cause else operation)
    assert caught.value.__cause__ is cause
    if cause is not None:
        assert result.client is caught.value.client
        assert result.client in config.capabilities.clients
        if failure == "unavailable":
            assert result.client.remedy in str(caught.value)
    if cause is None and error is GitIgnoreError:
        # Git configuration diagnostics may include private values.
        assert "client failed" not in str(caught.value)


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
        policy = config.select(tmp_path, runtime=PolicyRuntime(environment={})).policy
        run.return_value = CompletedProcess([], 0, output, b"")
        with pytest.raises(IgnoreError) as caught:
            policy.explain("file")
    assert caught.value.operation == "membership"


@pytest.mark.parametrize(
    "config",
    [
        BreezyPolicyConfig(),
        FossilPolicyConfig(),
        JujutsuPolicyConfig(),
        SaplingPolicyConfig(),
        SubversionPolicyConfig(),
    ],
)
def test_missing_workspace(tmp_path: Path, config: PolicyConfig) -> None:
    with pytest.raises(ValueError) as missing:
        config.select(tmp_path, runtime=PolicyRuntime(environment={}))
    assert str(tmp_path.resolve()) in str(missing.value)


@pytest.mark.parametrize(
    ("config", "marker"),
    [
        (PerforcePolicyConfig(), ".p4ignore"),
        (SaplingPolicyConfig(), ".gitignore"),
    ],
)
def test_workspace_case_matching(tmp_path: Path, config: PolicyConfig, marker: str) -> None:
    if isinstance(config, SaplingPolicyConfig):
        (tmp_path / ".sl").mkdir()
    (tmp_path / marker).write_text("*.tmp\ncache/\n", encoding="utf-8")
    (tmp_path / "UPPER.TMP").touch()
    (tmp_path / "CACHE").mkdir()
    insensitive = (tmp_path / "upper.tmp").exists()
    policy = config.select(tmp_path, runtime=PolicyRuntime(environment={})).policy
    assert policy.is_ignored("UPPER.TMP") is insensitive
    assert policy.is_ignored("CACHE/file") is insensitive
    assert policy.is_ignored("missing.tmp")
    assert not policy.is_ignored("other.txt")


@pytest.mark.parametrize(
    ("config", "marker"),
    [
        (BreezyPolicyConfig(), ".bzr"),
        (DarcsPolicyConfig(), "_darcs"),
        (FossilPolicyConfig(), ".fslckout"),
        (JujutsuPolicyConfig(), ".jj"),
        (MercurialPolicyConfig(), ".hg"),
        (PerforcePolicyConfig(), None),
        (SaplingPolicyConfig(), ".sl"),
        (SubversionPolicyConfig(), ".svn"),
    ],
)
def test_file_selections_partition_walk(
    tmp_path: Path, config: PolicyConfig, marker: str | None
) -> None:
    if marker:
        (tmp_path / marker).mkdir()
    child = tmp_path / "cache" / "inside.txt"
    child.parent.mkdir()
    child.touch()
    visible = tmp_path / "visible.txt"
    visible.touch()
    # Exercise real local rules. Supply only the native client observations.
    for name in (".gitignore", ".bzrignore", ".p4ignore"):
        (tmp_path / name).write_text("cache\n", encoding="utf-8")
    (tmp_path / ".hgignore").write_text("syntax: glob\ncache\n", encoding="utf-8")

    def run(
        command: list[str], **kwargs: object
    ) -> CompletedProcess[bytes] | CompletedProcess[str]:
        if command[0] == "darcs":
            return CompletedProcess(
                command, 0, "a ./visible.txt" if "whatsnew" in command else "", ""
            )
        if command[0] == "svn":
            if "info" in command:
                output = (
                    f"<info><entry><wc-info><wcroot-abspath>{tmp_path}"
                    "</wcroot-abspath></wc-info></entry></info>"
                ).encode()
            elif "status" in command:
                output = (
                    b'<status><target><entry path="cache">'
                    b'<wc-status item="ignored"/></entry></target></status>'
                )
            else:
                output = (
                    b'<properties><target path=".">'
                    b'<property name="svn:ignore">cache</property></target></properties>'
                )
        else:
            assert command[0] in ("fossil", "brz")
            output = b"cache"
        return CompletedProcess(command, 0, output, b"")

    with patch("subprocess.run", run):
        walker = IgnoreWalker(config.select(tmp_path, runtime=PolicyRuntime(environment={})).policy)
        for topdown in (True, False):
            included = set(walker.iter_files(topdown=topdown))
            ignored = set(walker.iter_files(topdown=topdown, selection="ignored"))
            assert visible in included and child in ignored
            assert included.isdisjoint(ignored)
            assert included | ignored == set(walker.iter_files(topdown=topdown, selection="all"))


@pytest.mark.parametrize(
    "config",
    [
        GitPortablePolicyConfig(),
        GitNativePolicyConfig(),
        MercurialPolicyConfig(membership_aware=True),
        PerforcePolicyConfig(membership_aware=True),
        SubversionPolicyConfig(membership_aware=True),
        FossilPolicyConfig(membership_aware=True),
        BreezyPolicyConfig(membership_aware=True),
        DarcsPolicyConfig(),
        SaplingPolicyConfig(membership_aware=True),
        JujutsuPolicyConfig(membership_aware=True),
    ],
)
def test_empty_batches_and_argument_errors_do_not_run_clients(
    tmp_path: Path, config: PolicyConfig
) -> None:
    for marker in (".hg", ".svn", ".sl", ".jj", ".bzr", "_darcs"):
        (tmp_path / marker).mkdir()
    (tmp_path / ".fslckout").touch()
    with patch("subprocess.run") as run:
        with pytest.raises(ValidationError) as invalid:
            type(config)(initial_excludes="build")
        (issue,) = invalid.value.errors(include_input=False)
        assert issue["loc"] == ("initial_excludes",)
        assert issue["type"] == "sequence_str"
        run.assert_not_called()
        if isinstance(config, GitNativePolicyConfig):
            output = str(tmp_path).encode() + b"\n"
        elif isinstance(config, SubversionPolicyConfig):
            output = (
                f"<info><entry><wc-info><wcroot-abspath>{tmp_path}"
                "</wcroot-abspath></wc-info></entry></info>"
            ).encode()
        else:
            output = b""
        run.return_value = CompletedProcess([], 0, output, b"")
        policy = config.select(
            tmp_path, runtime=PolicyRuntime(environment={}, allow_network=True)
        ).policy
        assert policy.capabilities is config.capabilities
        options = type(config).model_fields
        constructor = signature(type(policy)).parameters
        for client in policy.capabilities.clients:
            assert signature(PolicyRuntime).parameters[client.option].default == client.command
            assert constructor[client.option].default == client.command
            assert set(client.network_features) <= set(client.features)
            assert set(client.features) <= options.keys()
        run.reset_mock()
        assert policy.explain_many(iter(())) == []
        assert policy.is_ignored_many([]) == []
        assert list(policy.iter_explain(iter(()))) == []
        assert list(policy.iter_ignored([])) == []
        with pytest.raises(TypeError, match="targets"):
            policy.explain_many("one.txt")
        with pytest.raises(TypeError, match="targets"):
            list(policy.iter_explain(tmp_path / "one.txt"))
        run.assert_not_called()


def test_misplaced_single_values_name_the_option(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as invalid:
        MercurialPolicyConfig(ignore_files="extra.ignore")
    (issue,) = invalid.value.errors(include_input=False)
    assert issue["loc"] == ("ignore_files",)
    assert issue["type"] == "sequence_str"
    with pytest.raises(ValidationError) as invalid:
        SubversionPolicyConfig(global_ignores="*.tmp")
    (issue,) = invalid.value.errors(include_input=False)
    assert issue["loc"] == ("global_ignores",)
    assert issue["type"] == "sequence_str"
    with pytest.raises(ValueError, match="p4_executable"):
        PerforcePolicyConfig().select(tmp_path, runtime=PolicyRuntime(p4_executable=""))


def test_explicit_executable_paths_reach_client_as_text(tmp_path: Path) -> None:
    client = tmp_path / "tools with spaces" / "fossil"
    (tmp_path / ".fslckout").touch()
    with patch("subprocess.run", return_value=CompletedProcess([], 0, b"*.log", b"")) as run:
        policy = (
            FossilPolicyConfig()
            .select(tmp_path, runtime=PolicyRuntime(fossil_executable=client))
            .policy
        )
        assert policy.is_ignored("debug.log")
        assert run.call_args.args[0][0] == str(client)
