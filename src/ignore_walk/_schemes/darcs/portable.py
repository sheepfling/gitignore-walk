"""Local Darcs boring-file expressions."""

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Final

from ..._environment import EnvVar
from ..._execution import Evaluate, ScopedPolicy
from ..._paths import PathInput
from ..._policy import IgnoreDecision, IgnoreDiagnostic
from ...capabilities import BackendCapabilities
from .errors import DarcsBoringError

DEFAULT_INITIAL_EXCLUDES: Final = ("_darcs",)


@dataclass(frozen=True, slots=True, kw_only=True)
class _Rule:
    source: Path
    line: int
    pattern: str
    regex: re.Pattern[str]


class DarcsPortablePolicy(ScopedPolicy):
    """Match repository and user boring files without consulting tracked membership.

    Supports Python-compatible extended regexes and ASCII digit and alphabetic classes.
    """

    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        scheme="darcs",
        configuration="none",
        case_matching="sensitive",
        provenance="line",
        workspace_required=False,
        membership="none",
    )
    _workspace_schemes = ("darcs",)
    _error = DarcsBoringError

    def __init__(
        self,
        root: PathInput,
        *,
        environment: Mapping[str, str] | None = None,
        initial_excludes: Sequence[str] = DEFAULT_INITIAL_EXCLUDES,
    ) -> None:
        self._bind(root, initial_excludes)
        env = os.environ if environment is None else environment
        home = env.get(EnvVar.HOME) or env.get(EnvVar.USERPROFILE)
        self._sources = [self.workspace_root / "_darcs/prefs/boring"]
        if os.name == "nt" and (appdata := env.get(EnvVar.APPDATA)):
            self._sources.append(Path(appdata) / "darcs/boring")
        elif home:
            self._sources.append(Path(home) / ".darcs/boring")

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        """A local boring directory excludes its contents without membership overrides."""
        return decision.ignored

    def _snapshot(self) -> Evaluate:
        rules: list[_Rule] = []
        diagnostics: list[IgnoreDiagnostic] = []
        sources = self._sources.copy()
        prefs = self.workspace_root / "_darcs/prefs/prefs"
        try:
            preferences = prefs.read_text(encoding="utf-8")
        except FileNotFoundError:
            preferences = ""
        except (OSError, UnicodeError) as exc:
            raise self._error(
                "Cannot read Darcs preferences", operation="read", source=str(prefs)
            ) from exc
        for setting in preferences.splitlines():
            key, _, value = setting.partition(" ")
            if key == "boringfile" and value:
                configured = self.workspace_root / value
                if not configured.resolve().is_relative_to(self.workspace_root):
                    raise self._error(
                        "Boring file outside repository", operation="read", source=str(prefs)
                    )
                if not configured.is_file():
                    diagnostics.append(
                        IgnoreDiagnostic(
                            code="missing-boring-file",
                            source=str(configured),
                            message="Configured boring file is unavailable.",
                        )
                    )
                else:
                    sources.append(configured)
                break
        for source in sources:
            try:
                contents = source.read_text(encoding="utf-8")
            except FileNotFoundError:
                continue
            except (OSError, UnicodeError) as exc:
                raise self._error(
                    "Cannot read Darcs boring file", operation="read", source=str(source)
                ) from exc
            for line, pattern in enumerate(contents.splitlines(), 1):
                if not pattern or pattern.startswith("#"):
                    continue
                try:
                    expression = pattern.replace("[:digit:]", "0-9").replace("[:alpha:]", "a-zA-Z")
                    if "[:" in expression:
                        raise re.error("unsupported character class")
                    rules.append(
                        _Rule(
                            source=source, line=line, pattern=pattern, regex=re.compile(expression)
                        )
                    )
                except re.error:
                    diagnostics.append(
                        IgnoreDiagnostic(
                            code="unsupported-boring-pattern",
                            source=str(source),
                            message=f"Skipped boring expression at line {line}",
                        )
                    )
        issues = tuple(diagnostics)

        def evaluate(path: Path) -> IgnoreDecision:
            if self._excluded(path):
                return self._baseline_decision(path)
            name = path.relative_to(self.workspace_root).as_posix()
            if path.is_dir():
                name += "/"
            rule = next((rule for rule in rules if rule.regex.search(name)), None)
            return IgnoreDecision(
                path=path,
                ignored=rule is not None,
                scheme=self.scheme,
                source=str(rule.source) if rule else None,
                pattern=rule.pattern if rule else None,
                line=rule.line if rule else None,
                diagnostics=issues,
                discovery_complete=not issues,
            )

        return evaluate
