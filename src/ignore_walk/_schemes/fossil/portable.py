"""Local Fossil versioned settings."""

from collections.abc import Sequence
from pathlib import Path
from typing import ClassVar

from ..._execution import Evaluate, ScopedPolicy
from ..._paths import PathInput
from ..._policy import IgnoreDecision
from ...capabilities import BackendCapabilities
from .errors import FossilIgnoreError
from .policy import (
    DEFAULT_INITIAL_EXCLUDES,
    SQLITE_AVAILABLE,
    SQLITE_REMEDY,
    matching_patterns,
    parse_glob_list,
    path_prefixes,
)


class FossilPortablePolicy(ScopedPolicy):
    """Use .fossil-settings/ignore-glob or an explicit setting without opening a repository."""

    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        scheme="fossil",
        configuration="none",
        case_matching="sensitive",
        provenance="setting",
        workspace_required=False,
        membership="none",
    )
    _workspace_schemes = ("fossil",)
    _error = FossilIgnoreError

    def __init__(
        self,
        root: PathInput,
        *,
        ignore_glob: str | None = None,
        initial_excludes: Sequence[str] = DEFAULT_INITIAL_EXCLUDES,
    ) -> None:
        self._bind(root, initial_excludes)
        if not SQLITE_AVAILABLE:
            raise FossilIgnoreError(SQLITE_REMEDY, operation="sqlite3")
        self._setting = ignore_glob

    def _snapshot(self) -> Evaluate:
        path = self.workspace_root / ".fossil-settings" / "ignore-glob"
        value = self._setting
        if value is None:
            try:
                value = path.read_text(encoding="utf-8")
            except FileNotFoundError:
                value = ""
            except (OSError, UnicodeError) as exc:
                raise self._error(
                    "Cannot read Fossil ignore-glob", source=str(path), operation="read"
                ) from exc
        patterns = parse_glob_list(value)

        def evaluate(target: Path) -> IgnoreDecision:
            if self._excluded(target):
                return self._baseline_decision(target)
            matches = matching_patterns(
                path_prefixes(target.relative_to(self.workspace_root).as_posix()), patterns
            )
            return IgnoreDecision(
                path=target,
                scheme=self.scheme,
                ignored=bool(matches),
                source=("ignore-glob" if self._setting is not None else str(path))
                if matches
                else None,
                pattern=matches[0] if matches else None,
                property_name="ignore-glob" if matches else None,
                discovery_complete=self._setting is not None,
            )

        return evaluate
