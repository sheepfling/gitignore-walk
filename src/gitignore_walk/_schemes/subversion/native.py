"""Client-backed Subversion evaluation."""

from typing import ClassVar
from xml.etree import ElementTree

from ..._execution import Evaluate, NativePolicy, native_capabilities
from ..._paths import PathInput
from ...capabilities import BackendCapabilities
from ...runtime import PolicyRuntime
from .errors import SubversionIgnoreError
from .policy import SUBVERSION_CLIENT


class SubversionNativePolicy(NativePolicy):
    """Read ignored working-copy entries from Subversion status."""

    capabilities: ClassVar[BackendCapabilities] = native_capabilities(
        "subversion",
        SUBVERSION_CLIENT,
        "Read ignored working-copy entries from Subversion status",
        candidates=True,
    )
    _workspace_schemes = ("subversion",)
    _error = SubversionIgnoreError

    def _program(self, runtime: PolicyRuntime) -> PathInput:
        return runtime.svn_executable

    def _snapshot(self) -> Evaluate:
        output = self._run(
            "status", "--no-ignore", "--xml", "--ignore-externals", "--non-interactive", "."
        )
        try:
            status = ElementTree.fromstring(output)
        except ElementTree.ParseError as exc:
            raise self._error("Invalid Subversion status XML", operation="status") from exc
        if status.tag != "status" or status.find("target") is None:
            raise self._error("Missing Subversion status target", operation="status")
        return self._inventory(
            self.workspace_root / entry.attrib["path"]
            for entry in status.iter("entry")
            if entry.find("wc-status[@item='ignored']") is not None
        )
