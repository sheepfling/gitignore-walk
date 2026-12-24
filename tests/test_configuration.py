"""Consumer contracts for decoded application settings and trusted runtime options."""

import json
from pathlib import Path
from types import MappingProxyType
from unittest.mock import patch

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from gitignore_walk import IgnoreWalker
from gitignore_walk.diagnostics import check_policy
from gitignore_walk.git import GitPortablePolicyConfig
from gitignore_walk.runtime import PolicyRuntime
from gitignore_walk.selection import PolicyConfig, dump_policy_config, load_policy_config


class _RepoSettings(BaseModel):
    ignore: PolicyConfig


def test_all_policy_modes_round_trip_through_consumer_schema() -> None:
    schema = TypeAdapter(PolicyConfig).json_schema()
    modes = schema["discriminator"]["mapping"]
    for scheme in (
        "git",
        "mercurial",
        "subversion",
        "perforce",
        "breezy",
        "darcs",
        "fossil",
        "sapling",
        "jujutsu",
    ):
        assert {
            f"{scheme}-{kind}" for kind in ("native", "portable", "prefer-native")
        } <= modes.keys()
    for mode in modes:
        config = load_policy_config(MappingProxyType({"mode": mode}))
        assert config.mode == mode
        assert all(field.description for field in type(config).model_fields.values())
        data = dump_policy_config(config)
        assert data["mode"] == mode
        assert all("_" not in key for key in data)
        settings = _RepoSettings.model_validate_json(json.dumps({"ignore": data}))
        assert settings.ignore == config


def test_decoded_table_selects_once_and_snapshots_inputs(tmp_path: Path) -> None:
    patterns = ["generated"]
    config = load_policy_config(
        {"mode": "git-portable", "initial-excludes": patterns, "case_sensitive": False}
    )
    assert isinstance(config, GitPortablePolicyConfig)
    patterns.clear()
    assert dump_policy_config(config) == {
        "mode": "git-portable",
        "initial-excludes": ["generated"],
        "case-sensitive": False,
    }
    environment = {"TOKEN": "private-value"}
    runtime = PolicyRuntime(environment=environment)
    environment.clear()
    assert "private-value" not in repr(runtime)
    assert runtime.environment == {"TOKEN": "private-value"}
    (tmp_path / "generated").mkdir()
    (tmp_path / "generated/index.md").touch()
    keep = tmp_path / "README.md"
    keep.touch()
    selection = config.select(tmp_path, runtime=runtime)
    assert not hasattr(selection, "__dict__")
    with patch.object(GitPortablePolicyConfig, "model_validate", side_effect=AssertionError):
        assert list(IgnoreWalker(selection.policy).iter_files()) == [keep]


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"mode": "git"},
        {"mode": "git-native", "timeout": 0},
        {"mode": "git-native", "timeout": float("inf")},
        {"mode": "git-portable", "case-sensitive": "false"},
        {"mode": "git-portable", "case-sensitive": True, "case_sensitive": False},
        {"mode": "git-portable", "membership-aware": True},
        {"mode": "perforce", "client-view-aware": True},
        {"mode": "perforce", "allow-network": True},
        {"mode": "git-native", "git-executable": "private-value"},
        {"mode": "git-native", "environment": {"TOKEN": "private-value"}},
    ],
)
def test_invalid_tables_fail_before_selection(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError) as error:
        load_policy_config(data)
    assert "private-value" not in str(error.value)
    with pytest.raises(ValidationError):
        _RepoSettings.model_validate({"ignore": data})


def test_connected_perforce_requires_host_permission(tmp_path: Path) -> None:
    config = load_policy_config({"mode": "perforce", "membership-aware": True})
    with patch("subprocess.run") as client:
        result = check_policy(tmp_path, config)
        assert not result.available
        assert "allow_network=True" in result.diagnostics[0].message
        client.assert_not_called()


def test_path_inputs_dump_as_text() -> None:
    class CustomPath:
        def __fspath__(self) -> str:
            return "other"

    class BytePath:
        def __fspath__(self) -> bytes:
            return b"rules"

    with pytest.raises(ValidationError) as invalid:
        load_policy_config({"mode": "mercurial", "ignore-files": [BytePath()]})
    (issue,) = invalid.value.errors(include_input=False)
    assert issue["loc"] == ("mercurial", "ignore-files", 0)
    config = load_policy_config(
        {"mode": "mercurial", "ignore-files": [Path("rules"), CustomPath()]}
    )
    assert dump_policy_config(config)["ignore-files"] == ["rules", "other"]
