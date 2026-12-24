"""Client-backed Perforce evaluation."""

import os
from pathlib import Path
from typing import ClassVar

from ..._execution import QueryPolicy, native_capabilities
from ..._paths import PathInput
from ...capabilities import BackendCapabilities
from ...runtime import PolicyRuntime
from .errors import PerforceIgnoreError
from .policy import PERFORCE_CLIENT


class PerforceNativePolicy(QueryPolicy):
    """Check P4IGNORE using local p4 ignores queries."""

    capabilities: ClassVar[BackendCapabilities] = native_capabilities(
        "perforce",
        PERFORCE_CLIENT,
        "Check P4IGNORE using local p4 ignores queries",
        workspace=False,
    )
    _workspace_schemes = ()
    _error = PerforceIgnoreError

    def _program(self, runtime: PolicyRuntime) -> PathInput:
        return runtime.p4_executable

    _version_args = ("-V",)

    def _query(self, paths: list[Path]) -> set[Path]:
        output = self._run("ignores", "-i", *map(str, paths))
        ignored: set[Path] = set()
        for line in os.fsdecode(output).splitlines():
            path = Path(line.removesuffix(" ignored"))
            if path not in paths:
                raise self._error("Unrecognized p4 ignores response", operation="ignores")
            ignored.add(path)
        return ignored
