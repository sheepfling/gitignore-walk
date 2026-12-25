"""Client-backed Sapling evaluation."""

from typing import ClassVar

from ..._execution import DebugIgnorePolicy, native_capabilities
from ...capabilities import BackendCapabilities
from .errors import SaplingIgnoreError
from .policy import SAPLING_CLIENT


class SaplingNativePolicy(DebugIgnorePolicy):
    """Query Git-compatible ignore rules using Sapling debugignore."""

    capabilities: ClassVar[BackendCapabilities] = native_capabilities(
        "sapling", SAPLING_CLIENT, "Query Git-compatible ignore rules using Sapling debugignore"
    )
    _workspace_schemes = ("sapling", "git")
    _error = SaplingIgnoreError

    def _parse_result(self, line: str, decisions: dict[str, bool]) -> None:
        if line.endswith(": not ignored"):
            decisions[line.removesuffix(": not ignored")] = False
        elif ": ignored by " in line or ": ignored because " in line:
            decisions[line.partition(": ignored ")[0]] = True
