"""Client-backed Mercurial evaluation."""

import os
from typing import ClassVar

from ..._execution import DebugIgnorePolicy, native_capabilities
from ..._paths import PathInput
from ...capabilities import BackendCapabilities
from ...runtime import PolicyRuntime
from .errors import MercurialIgnoreError
from .policy import MERCURIAL_CLIENT


class MercurialNativePolicy(DebugIgnorePolicy):
    """Query .hgignore rules using debugignore."""

    capabilities: ClassVar[BackendCapabilities] = native_capabilities(
        "mercurial", MERCURIAL_CLIENT, "Query .hgignore rules using debugignore"
    )
    _workspace_schemes = ("mercurial",)
    _error = MercurialIgnoreError

    def _program(self, runtime: PolicyRuntime) -> PathInput:
        return runtime.hg_executable

    def _parse_result(self, line: str, decisions: dict[str, bool]) -> None:
        for suffix, ignored in ((" is not ignored", False), (" is ignored", True)):
            if line.endswith(suffix):
                decisions[line.removesuffix(suffix).replace(os.sep, "/")] = ignored
                return
