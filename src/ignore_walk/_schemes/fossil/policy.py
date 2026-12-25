"""Local evaluation of Fossil's effective ``ignore-glob`` setting."""

from __future__ import annotations

# Private walk-session hooks are shared by the built-in policies.
# pyright: reportPrivateUsage=false
import json
import math
import os
import subprocess
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import ClassVar, Final, TypeGuard, cast

from ..._paths import PathInput, executable_path
from ..._policy import (
    DEFAULT_BATCH_SIZE,
    IgnoreDecision,
    IgnorePolicy,
    IgnoreTrace,
    IgnoreTraceMatch,
    _IgnoreWalkSession,
    iter_targets,
    nonempty_targets,
    validate_batch_size,
)
from ..._util import is_nested_workspace_directory
from ..._validation import normalize_excludes
from ...capabilities import BackendCapabilities, ClientRequirement
from ...discovery import _MARKERS, _enclosing
from ...runtime import DEFAULT_RUNTIME
from .errors import FossilIgnoreError

FOSSIL_CLIENT: Final = ClientRequirement(
    command=os.fspath(DEFAULT_RUNTIME.fossil_executable),
    option="fossil_executable",
    product="Fossil",
    purpose="Read the effective ignore-glob setting",
    features=("membership_aware",),
)

# SQLite is optional in CPython builds. Only Fossil needs its GLOB operator.
try:
    import sqlite3
except ModuleNotFoundError as error:
    if error.name not in ("sqlite3", "_sqlite3"):
        raise
    sqlite3 = None

SQLITE_AVAILABLE: Final[bool] = sqlite3 is not None
SQLITE_REMEDY: Final[str] = "Use a Python build with sqlite3 for Fossil."

_WORKSPACE_MARKERS: Final = _MARKERS["fossil"]
DEFAULT_INITIAL_EXCLUDES: Final = _WORKSPACE_MARKERS
_EMPTY_PATHS: Final[frozenset[Path]] = frozenset()


class _FossilWalkSession:
    """Use stable Fossil setting and status snapshots for a directory walk."""

    def __init__(self, policy: FossilIgnorePolicy) -> None:
        self._policy = policy
        self._patterns = policy._load_patterns()
        self._status_paths = (
            policy._load_status_membership() if policy.membership_aware else _EMPTY_PATHS
        )

    def resolve_target(self, target: PathInput) -> Path:
        return self._policy.resolve_target(target)

    def walk_top(self, target: PathInput) -> Path:
        return self.resolve_target(target)

    def explain_many(self, targets: Iterable[PathInput]) -> list[IgnoreDecision]:
        paths = tuple(targets)
        versioned_paths = (
            self._policy._load_membership(paths, self._status_paths)
            if self._policy.membership_aware
            else None
        )
        return [
            self._policy._explain_with_patterns(target, self._patterns, versioned_paths)
            for target in paths
        ]

    def should_descend_directory(self, target: Path) -> bool:
        return self._policy.should_descend_directory(target)

    def should_select_file(self, target: Path) -> bool:
        return self._policy.should_select_file(target)

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        return self._policy.can_prune_ignored_directory(target, decision)


class FossilIgnorePolicy(IgnorePolicy):
    """Evaluate the effective Fossil ``ignore-glob`` setting for workspace paths.

    Fossil supplies the effective setting, including versioned-over-local-over-global precedence;
    this policy evaluates it locally using SQLite's ``GLOB`` operator. Patterns are full paths
    relative to the Fossil checkout root, and ``*`` can match directory separators. The policy
    implements the Fossil list separators and quote-delimited patterns. Fossil has no negation.
    Ignore matches describe exclusion rules, not whether a path is already tracked. The walker
    baseline omits the Fossil checkout marker files by default, and nested Fossil checkouts are
    traversal boundaries matching parent ``fossil extras`` behavior.

    Set ``membership_aware=True`` to query Fossil's structured checkout JSON and report known file
    membership independently from ignore decisions. Directory membership remains unknown because
    Fossil versions files, not directories.

    Attributes:
        root: Caller traversal root, bounded to this policy's targets.
        workspace_root: Discovered Fossil checkout root.
        scheme: Stable ``"fossil"`` identifier.
        membership_aware: Whether file membership is queried independently from ignore matches.
    """

    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        scheme="fossil",
        configuration="automatic",
        case_matching="sensitive",
        provenance="setting",
        workspace_required=True,
        client=FOSSIL_CLIENT,
    )

    def __init__(
        self,
        root: PathInput,
        *,
        fossil_executable: PathInput = FOSSIL_CLIENT.command,
        environment: Mapping[str, str] | None = None,
        timeout: float = 30.0,
        initial_excludes: Sequence[str] | None = None,
        membership_aware: bool = False,
    ) -> None:
        """Bind a caller root to a Fossil checkout and load its effective ignore setting.

        ``initial_excludes`` defaults to the Fossil workspace markers so they are not yielded as
        ordinary included files. Pass an empty sequence to disable this walker baseline.

        ``membership_aware`` enables read-only membership queries through Fossil's JSON interface;
        directories and paths absent from native inventory and the local filesystem stay unknown.
        """
        try:
            self.root: Path = Path(root).expanduser().resolve()
        except (OSError, RuntimeError) as error:
            raise ValueError(f"unable to resolve Fossil policy root: {error}") from error
        if not self.root.is_dir():
            raise ValueError(f"Fossil policy root must be a directory: {self.root}")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        if not SQLITE_AVAILABLE:
            raise FossilIgnoreError(SQLITE_REMEDY, operation="sqlite3")
        self.fossil_executable: str = executable_path(fossil_executable, FOSSIL_CLIENT.option)
        self.timeout = timeout
        self._environment = dict(os.environ if environment is None else environment)
        self.membership_aware = membership_aware
        excludes = DEFAULT_INITIAL_EXCLUDES if initial_excludes is None else initial_excludes
        self._initial_excludes = normalize_excludes(excludes)
        self.workspace_root: Path = _find_workspace_root(self.root)
        self._load_patterns()

    def resolve_target(self, target: PathInput) -> Path:
        """Resolve a target and reject paths outside the caller's traversal root."""
        path = Path(target).expanduser()
        if not path.is_absolute():
            path = self.root / path
        try:
            path = path.resolve()
        except (OSError, RuntimeError) as error:
            raise ValueError(f"unable to resolve Fossil target: {error}") from error
        if not path.is_relative_to(self.root):
            raise ValueError(f"target must be inside policy root: {path}")
        return path

    def should_descend_directory(self, target: Path) -> bool:
        """Stop at nested Fossil checkouts while allowing traversal into this checkout root."""
        return not is_nested_workspace_directory(target, self.workspace_root, _WORKSPACE_MARKERS)

    def explain(self, target: PathInput) -> IgnoreDecision:
        """Explain whether Fossil's effective ignore setting matches one path."""
        versioned_paths = self._load_membership((target,)) if self.membership_aware else None
        return self._explain_with_patterns(target, self._load_patterns(), versioned_paths)

    def explain_many(self, targets: Iterable[PathInput]) -> list[IgnoreDecision]:
        """Explain an ordered set of paths using one effective-setting snapshot."""
        paths = tuple(iter_targets(targets))
        if not paths:
            return []
        patterns = self._load_patterns()
        status_paths = self._load_status_membership() if self.membership_aware else _EMPTY_PATHS
        versioned_paths = (
            self._load_membership(paths, status_paths) if self.membership_aware else None
        )
        return [self._explain_with_patterns(target, patterns, versioned_paths) for target in paths]

    def iter_explain(
        self, targets: Iterable[PathInput], *, batch_size: int = DEFAULT_BATCH_SIZE
    ) -> Iterator[IgnoreDecision]:
        """Lazily explain paths using one stable effective-setting snapshot."""
        validate_batch_size(batch_size)
        iterator = nonempty_targets(targets)
        if iterator is None:
            return
        patterns = self._load_patterns()
        status_paths = self._load_status_membership() if self.membership_aware else _EMPTY_PATHS
        for target in iterator:
            versioned_paths = (
                self._load_membership((target,), status_paths) if self.membership_aware else None
            )
            yield self._explain_with_patterns(target, patterns, versioned_paths)

    def trace(self, target: PathInput) -> IgnoreTrace:
        """Return all Fossil glob matches in setting order."""
        path = self.resolve_target(target)
        patterns = self._load_patterns()
        status_paths = self._load_status_membership() if self.membership_aware else _EMPTY_PATHS
        versioned_paths = (
            self._load_membership((path,), status_paths) if self.membership_aware else None
        )
        matches = self._matching_patterns(path, patterns)
        decision = self._decision(path, matches[0] if matches else None, versioned_paths)
        trace = tuple(
            IgnoreTraceMatch(
                source="effective Fossil ignore-glob setting",
                pattern=pattern,
                line=None,
                ignored=True,
                effective=index == 0,
                scheme=self.scheme,
                property_name="ignore-glob",
                scope=".",
                reason="matched-rule",
            )
            for index, pattern in enumerate(matches)
        )
        return IgnoreTrace(decision=decision, matches=trace, complete=True)

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        """Prune matched directories only when membership is not needed for descendants."""
        del target
        return decision.ignored and not self.membership_aware

    def _open_walk(self) -> _IgnoreWalkSession:
        """Create a walk session with a stable Fossil setting snapshot."""
        return _FossilWalkSession(self)

    def _load_patterns(self) -> tuple[str, ...]:
        """Ask Fossil for its effective setting and split its documented pattern list."""
        try:
            result = subprocess.run(
                [self.fossil_executable, "settings", "ignore-glob", "--value"],
                cwd=self.workspace_root,
                env=self._environment,
                capture_output=True,
                timeout=self.timeout,
                check=False,
            )
        except OSError as error:
            raise FossilIgnoreError(
                f"Unable to run Fossil settings command: {error}",
                client=FOSSIL_CLIENT,
                operation="settings",
                path=str(self.workspace_root),
            ) from error
        except subprocess.TimeoutExpired as error:
            raise FossilIgnoreError(
                f"Fossil settings command timed out after {self.timeout:g} seconds.",
                client=FOSSIL_CLIENT,
                operation="settings",
                path=str(self.workspace_root),
            ) from error
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise FossilIgnoreError(
                f"Fossil settings command failed with exit code {result.returncode}: {detail}",
                operation="settings",
                path=str(self.workspace_root),
            )
        return parse_glob_list(result.stdout.decode("utf-8", errors="replace"))

    def _load_membership(
        self,
        targets: Iterable[PathInput],
        status_paths: frozenset[Path] | None = None,
    ) -> frozenset[Path]:
        """Read requested file membership from Fossil's structured checkout JSON commands."""
        versioned: set[Path] = set(status_paths or ())
        directories: set[str] = set()
        for target in targets:
            path = self.resolve_target(target)
            if path.is_dir():
                continue
            parent = path.parent
            if parent.is_dir():
                directories.add(parent.relative_to(self.workspace_root).as_posix())
        for directory in sorted(directories):
            payload = self._run_json(
                ["dir", "--checkin", "current", "--name", "/" if directory == "." else directory],
                operation="membership-directory",
            )
            entries_value = payload.get("entries")
            if entries_value is None:
                continue
            if not isinstance(entries_value, list):
                raise FossilIgnoreError(
                    "Fossil directory JSON did not contain an entries list.",
                    operation="membership-directory",
                    path=directory or ".",
                )
            entries = cast(list[object], entries_value)
            for entry in entries:
                if not _is_json_object(entry) or not isinstance(name := entry.get("name"), str):
                    raise FossilIgnoreError(
                        "Fossil directory JSON contained an invalid entry.",
                        operation="membership-directory",
                        path=directory or ".",
                    )
                relative = f"{directory}/{name}" if directory else name
                entry_path = self._membership_path(relative, operation="membership-directory")
                if entry.get("isDir") is True:
                    continue
                versioned.add(entry_path)

        if status_paths is None:
            versioned.update(self._load_status_membership())
        return frozenset(versioned)

    def _load_status_membership(self) -> frozenset[Path]:
        """Read staged, missing, and otherwise changed paths from Fossil checkout status."""
        versioned: set[Path] = set()
        status = self._run_json(["status"], operation="membership-status")
        files_value = status.get("files", [])
        if not isinstance(files_value, list):
            raise FossilIgnoreError(
                "Fossil status JSON did not contain a files list.", operation="membership-status"
            )
        files = cast(list[object], files_value)
        for item in files:
            if not _is_json_object(item) or not isinstance(relative := item.get("name"), str):
                raise FossilIgnoreError(
                    "Fossil status JSON contained an invalid file entry.",
                    operation="membership-status",
                )
            versioned.add(self._membership_path(relative, operation="membership-status"))
        return frozenset(versioned)

    def _membership_path(self, relative: str, *, operation: str) -> Path:
        """Resolve a client-reported relative path and reject checkout escapes."""
        relative_path = Path(relative)
        candidate = self.workspace_root / relative_path
        if (
            relative_path.is_absolute()
            or ".." in relative_path.parts
            or not candidate.is_relative_to(self.workspace_root)
        ):
            raise FossilIgnoreError(
                "Fossil returned a membership path outside the checkout.",
                operation=operation,
                path=relative,
            )
        return candidate

    def _run_json(self, arguments: Sequence[str], *, operation: str) -> dict[str, object]:
        """Run a read-only Fossil JSON command and validate its response envelope."""
        try:
            result = subprocess.run(
                [self.fossil_executable, "json", *arguments],
                cwd=self.workspace_root,
                env=self._environment,
                capture_output=True,
                timeout=self.timeout,
                check=False,
            )
        except OSError as error:
            raise FossilIgnoreError(
                f"Unable to run Fossil {operation} query: {error}",
                client=FOSSIL_CLIENT,
                operation=operation,
                path=str(self.workspace_root),
            ) from error
        except subprocess.TimeoutExpired as error:
            raise FossilIgnoreError(
                f"Fossil {operation} query timed out after {self.timeout:g} seconds.",
                client=FOSSIL_CLIENT,
                operation=operation,
                path=str(self.workspace_root),
            ) from error
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise FossilIgnoreError(
                f"Fossil {operation} query failed with exit code {result.returncode}: {detail}",
                operation=operation,
                path=str(self.workspace_root),
            )
        try:
            document: object = json.loads(result.stdout)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise FossilIgnoreError(
                f"Fossil {operation} query returned invalid JSON: {error}",
                operation=operation,
                path=str(self.workspace_root),
            ) from error
        payload = document.get("payload") if _is_json_object(document) else None
        if not _is_json_object(payload):
            raise FossilIgnoreError(
                f"Fossil {operation} JSON did not contain a payload object.",
                operation=operation,
                path=str(self.workspace_root),
            )
        return payload

    def _explain_with_patterns(
        self,
        target: PathInput,
        patterns: tuple[str, ...],
        versioned_paths: frozenset[Path] | None,
    ) -> IgnoreDecision:
        path = self.resolve_target(target)
        matches = self._matching_patterns(path, patterns)
        return self._decision(path, matches[0] if matches else None, versioned_paths)

    def _matching_patterns(self, target: Path, patterns: tuple[str, ...]) -> tuple[str, ...]:
        relative = target.relative_to(self.workspace_root).as_posix()
        baseline = target.relative_to(self.root).as_posix()
        if self._initial_excludes and any(
            _matches_glob(baseline, item) for item in self._initial_excludes
        ):
            return ()
        prefixes = path_prefixes(relative)
        return matching_patterns(prefixes, patterns)

    def _decision(
        self, path: Path, pattern: str | None, versioned_paths: frozenset[Path] | None = None
    ) -> IgnoreDecision:
        relative = path.relative_to(self.root).as_posix()
        baseline = next(
            (item for item in self._initial_excludes if _matches_glob(relative, item)), None
        )
        if baseline is not None:
            return IgnoreDecision(
                path=path,
                ignored=True,
                scheme=self.scheme,
                source="Fossil walker baseline",
                pattern=baseline,
                scope=".",
                reason="baseline-exclusion",
                discovery_complete=True,
            )
        membership = None
        if self.membership_aware and versioned_paths is not None and not path.is_dir():
            if path in versioned_paths:
                membership = "versioned"
            elif path.exists():
                membership = "unversioned"
        self._check_membership(path, membership)
        return IgnoreDecision(
            path=path,
            ignored=pattern is not None,
            scheme=self.scheme,
            source="effective Fossil ignore-glob setting" if pattern else None,
            pattern=pattern,
            property_name="ignore-glob" if pattern else None,
            scope="." if pattern else None,
            reason="matched-rule" if pattern else "no-matching-rule",
            discovery_complete=True,
            membership=membership,
        )


def _is_json_object(value: object) -> TypeGuard[dict[str, object]]:
    """JSON decoding guarantees string keys for every object."""
    return isinstance(value, dict)


def _find_workspace_root(root: Path) -> Path:
    """Find the nearest ancestor containing Fossil's checkout marker."""
    workspace = next(_enclosing(root, "fossil"), None)
    if workspace is None:
        raise ValueError(f"no Fossil checkout found at or above policy root: {root}")
    return workspace.root


def parse_glob_list(value: str) -> tuple[str, ...]:
    """Split Fossil's ASCII whitespace/comma list while preserving quote-delimited patterns."""
    patterns: list[str] = []
    token: list[str] = []
    quote: str | None = None
    index = 0
    while index < len(value):
        character = value[index]
        if quote is not None:
            if character == quote:
                patterns.append("".join(token))
                token.clear()
                quote = None
            else:
                token.append(character)
        elif character in "\"'" and not token:
            quote = character
        elif character == "," or character in "\t\n\v\f\r ":
            if token:
                patterns.append("".join(token))
                token.clear()
        else:
            token.append(character)
        index += 1
    if token:
        patterns.append("".join(token))
    elif quote is not None:
        patterns.append("")
    return tuple(pattern for pattern in patterns if pattern)


def _matches_glob(path: str, pattern: str) -> bool:
    """Apply SQLite's case-sensitive GLOB operator to one path and one pattern."""
    return bool(matching_patterns((path,), (pattern,)))


def matching_patterns(paths: tuple[str, ...], patterns: tuple[str, ...]) -> tuple[str, ...]:
    """Return patterns matching any candidate path, preserving setting order."""
    if not paths or not patterns:
        return ()
    if sqlite3 is None:
        raise FossilIgnoreError(SQLITE_REMEDY, operation="sqlite3")
    with sqlite3.connect(":memory:") as connection:
        return tuple(
            pattern
            for pattern in patterns
            if any(
                (row := connection.execute("SELECT ? GLOB ?", (path, pattern)).fetchone())
                and row[0]
                for path in paths
            )
        )


def path_prefixes(path: str) -> tuple[str, ...]:
    """Return a path and its directory prefixes from most specific to least specific."""
    parts = path.split("/")
    return tuple("/".join(parts[:index]) for index in range(len(parts), 0, -1))
