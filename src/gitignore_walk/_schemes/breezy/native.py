"""Client-backed Breezy evaluation."""

import os
from typing import ClassVar

from ..._execution import Evaluate, NativePolicy, native_capabilities
from ..._paths import PathInput
from ...capabilities import BackendCapabilities
from ...runtime import PolicyRuntime
from .errors import BreezyIgnoreError
from .policy import BREEZY_CLIENT


class BreezyNativePolicy(NativePolicy):
    """List ignored working-tree entries using Breezy."""

    capabilities: ClassVar[BackendCapabilities] = native_capabilities(
        "breezy", BREEZY_CLIENT, "List ignored working-tree entries using Breezy", candidates=True
    )
    _workspace_schemes = ("breezy",)
    _error = BreezyIgnoreError

    def _program(self, runtime: PolicyRuntime) -> PathInput:
        return runtime.brz_executable

    def _snapshot(self) -> Evaluate:
        output = self._run("ls", "--ignored", "--null", "--recursive", "--no-plugins")
        if output and not output.endswith(b"\0"):
            raise self._error("Incomplete Breezy inventory", operation="ls")
        return self._inventory(
            self.workspace_root / os.fsdecode(name) for name in output.split(b"\0") if name
        )
