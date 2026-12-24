"""Client-backed Fossil evaluation."""

import os
from pathlib import Path
from typing import ClassVar

from ..._execution import QueryPolicy, native_capabilities
from ..._paths import PathInput
from ...capabilities import BackendCapabilities
from ...runtime import PolicyRuntime
from .errors import FossilIgnoreError
from .policy import FOSSIL_CLIENT, path_prefixes


class FossilNativePolicy(QueryPolicy):
    """Match path prefixes with Fossil test-glob and the effective ignore-glob."""

    capabilities: ClassVar[BackendCapabilities] = native_capabilities(
        "fossil",
        FOSSIL_CLIENT,
        "Match path prefixes with Fossil test-glob and the effective ignore-glob",
    )
    _workspace_schemes = ("fossil",)
    _error = FossilIgnoreError

    def _program(self, runtime: PolicyRuntime) -> PathInput:
        return runtime.fossil_executable

    _version_args = ("version",)

    def _query(self, paths: list[Path]) -> set[Path]:
        if not self._run("settings", "ignore-glob", "--value").strip():
            return set()
        prefixes = {p: path_prefixes(p.relative_to(self.workspace_root).as_posix()) for p in paths}
        names = dict.fromkeys(prefix for parts in prefixes.values() for prefix in parts)
        lines = self._run("test-glob", "@ignore-glob", *names).splitlines()
        results = lines[-len(names) :]
        if len(results) != len(names):
            raise self._error("Missing Fossil glob results", operation="test-glob")
        ignored: set[str] = set()
        for name, line in zip(names, results, strict=True):
            match, _, rest = line.partition(b" ")
            second, _, reported = rest.partition(b" ")
            if not match.isdigit() or not second.isdigit() or reported != os.fsencode(name):
                raise self._error(
                    "Unrecognized Fossil glob result", operation="test-glob", path=name
                )
            if int(match):
                ignored.add(name)
        return {p for p, parts in prefixes.items() if not ignored.isdisjoint(parts)}
