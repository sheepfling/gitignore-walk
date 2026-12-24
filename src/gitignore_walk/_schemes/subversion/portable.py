"""Client-free matching of explicitly supplied Subversion properties."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import ClassVar

from ..._execution import Evaluate, ScopedPolicy
from ..._paths import PathInput
from ..._policy import IgnoreDecision
from ..._validation import reject_single_value
from ...capabilities import BackendCapabilities
from ._glob import matches_svn_glob
from .errors import SubversionIgnoreError
from .policy import (
    DEFAULT_GLOBAL_IGNORES,
    DEFAULT_INITIAL_EXCLUDES,
    GLOBAL_IGNORE_PROPERTY,
    IGNORE_PROPERTY,
    SvnRule,
)


class SubversionPortablePolicy(ScopedPolicy):
    """Match exported directory properties and runtime globs without consulting wc.db.

    Property keys are directories relative to the selected root. Use "." for the root.
    """

    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        scheme="subversion",
        configuration="none",
        case_matching="sensitive",
        provenance="property",
        workspace_required=False,
        membership="none",
    )
    _workspace_schemes = ("subversion",)
    _error = SubversionIgnoreError

    def __init__(
        self,
        root: PathInput,
        *,
        ignore_properties: Mapping[str, Sequence[str]] | None = None,
        inherited_properties: Mapping[str, Sequence[str]] | None = None,
        global_ignores: Sequence[str] = DEFAULT_GLOBAL_IGNORES,
        initial_excludes: Sequence[str] = DEFAULT_INITIAL_EXCLUDES,
    ) -> None:
        self._bind(root, initial_excludes)
        rules: list[SvnRule] = []
        for prop, groups in (
            (IGNORE_PROPERTY, ignore_properties or {}),
            (GLOBAL_IGNORE_PROPERTY, inherited_properties or {}),
            ("global-ignores", {".": global_ignores}),
        ):
            for scope, patterns in groups.items():
                if Path(scope).is_absolute() or ".." in Path(scope).parts:
                    raise ValueError("Property scope must be relative to the policy root")
                reject_single_value(patterns, prop)
                rules.extend(
                    SvnRule(
                        source=prop, scope=Path(scope).as_posix(), property_name=prop, pattern=p
                    )
                    for p in patterns
                )
        self._rules = tuple(rules)
        self._complete = ignore_properties is not None and inherited_properties is not None

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        """Without a versioned inventory, ignore the contents of a matched directory."""
        return decision.ignored

    def _snapshot(self) -> Evaluate:
        return self._evaluate

    def _evaluate(self, path: Path) -> IgnoreDecision:
        if self._excluded(path):
            return self._baseline_decision(path)
        for rule in self._rules:
            directory = self.root / rule.scope
            applies = (
                path.parent == directory
                if rule.property_name == IGNORE_PROPERTY
                else path.parent.is_relative_to(directory)
            )
            if applies and matches_svn_glob(path.name, rule.pattern):
                return IgnoreDecision(
                    path=path,
                    scheme=self.scheme,
                    ignored=True,
                    pattern=rule.pattern,
                    source=rule.source,
                    property_name=rule.property_name,
                    scope=rule.scope,
                    discovery_complete=self._complete,
                )
        return IgnoreDecision(
            path=path, scheme=self.scheme, ignored=False, discovery_complete=self._complete
        )
