"""Environment ownership at the CI command boundary."""

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from gitignore_walk.environment import EnvVar
from scripts import ci


@pytest.mark.parametrize("fail", [False, True])
def test_ci_restores_temp_environment(tmp_path: Path, fail: bool) -> None:
    def quality() -> int:
        assert os.environ[EnvVar.TEMP] == str(tmp_path)
        assert os.environ[EnvVar.TMP] == str(tmp_path)
        if fail:
            raise RuntimeError("simulated failure")
        return 0

    with (
        patch.dict(os.environ, {EnvVar.TEMP: "previous"}),
        patch.object(ci, "_writable_temp_root", return_value=tmp_path) as resolve,
        patch.object(ci, "_quality", side_effect=quality),
    ):
        os.environ.pop(EnvVar.TMP, None)
        before = os.environ.get(EnvVar.TMPDIR)
        assert ci.main(["quality"]) == (1 if fail else 0)
        resolve.assert_called_once()
        assert os.environ[EnvVar.TEMP] == "previous"
        assert EnvVar.TMP not in os.environ
        assert os.environ.get(EnvVar.TMPDIR) == before
