"""Shared execution contracts for explicit portable and client policies."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import islice
from math import isfinite
from pathlib import Path
from subprocess import DEVNULL, TimeoutExpired
from typing import Annotated, ClassVar, Literal, TypeAlias

from pydantic import Field

from ._config import Patterns, PolicyModel, Timeout
from ._environment import EnvVar
from ._paths import PathInput, executable_missing, executable_path
from ._policy import (
    DEFAULT_BATCH_SIZE,
    IgnoreDecision,
    IgnorePolicy,
    _DefaultIgnoreWalkSession,  # pyright: ignore[reportPrivateUsage]  # Internal walker extension point.
    _IgnoreWalkSession,  # pyright: ignore[reportPrivateUsage]  # Internal walker extension point.
    iter_targets,
    validate_batch_size,
)
from ._util import is_nested_workspace_directory, lexical_target_path
from ._validation import normalize_excludes
from .capabilities import BackendCapabilities, ClientRequirement
from .discovery import _MARKERS, WorkspaceScheme, _enclosing  # pyright: ignore[reportPrivateUsage]  # Reuse internal marker discovery.
from .errors import IgnoreError
from .runtime import DEFAULT_RUNTIME, PolicyRuntime


@dataclass(frozen=True, slots=True, kw_only=True)
class BackendSelection:
    """Resolved evaluator and reason for any fallback to portable matching."""

    mode: str
    policy: IgnorePolicy
    fallback_reason: Literal["client-missing", "network-disabled", "executable-missing"] | None = (
        None
    )

    @property
    def backend(self) -> str:
        """Report the actual evaluator, including after a missing-client fallback."""
        caps = self.policy.capabilities
        kind = "native" if caps.matching == "native" else "portable"
        if caps.matching == "local" and caps.membership == "intrinsic":
            kind = "hybrid"
        return f"{self.policy.scheme}-{kind}"


class ExecutionModel(PolicyModel):
    """Common settings for explicit backend selection."""

    timeout: Timeout = 30.0
    initial_excludes: Annotated[
        Patterns | None,
        Field(description="Hard exclusions replacing the scheme metadata defaults."),
    ] = None


def client_program(runtime: PolicyRuntime, client: ClientRequirement) -> str:
    # ClientRequirement.option names the trusted PolicyRuntime field used for
    # launch. Windows CreateProcess errors can omit the attempted filename.
    return executable_path(getattr(runtime, client.option), client.option)


def select_execution(
    mode: str,
    runtime: PolicyRuntime,
    portable: Callable[[], IgnorePolicy],
    native: Callable[[], IgnorePolicy],
) -> BackendSelection:
    if mode.endswith("-portable"):
        return BackendSelection(mode=mode, policy=portable())
    try:
        policy = native()
    except IgnoreError as error:
        if not (
            mode.endswith("-prefer-native")
            and error.client is not None
            and isinstance(error.__cause__, FileNotFoundError)
            and executable_missing(
                client_program(runtime, error.client),
                os.environ if runtime.environment is None else runtime.environment,
                error.__cause__,
            )
        ):
            raise
        return BackendSelection(mode=mode, policy=portable(), fallback_reason="executable-missing")
    return BackendSelection(mode=mode, policy=policy)


def native_capabilities(
    scheme: str,
    client: ClientRequirement,
    purpose: str,
    *,
    workspace: bool = True,
    candidates: bool = False,
) -> BackendCapabilities:
    return BackendCapabilities(
        scheme=scheme,
        matching="native",
        configuration="automatic",
        case_matching="native",
        provenance="candidate" if candidates else "boolean",
        workspace_required=workspace,
        membership="none",
        client=replace(client, required=True, features=(), network_features=(), purpose=purpose),
    )


Evaluate: TypeAlias = Callable[[Path], IgnoreDecision]


class _SnapshotSession(_DefaultIgnoreWalkSession):
    def __init__(self, policy: ScopedPolicy, evaluate: Evaluate) -> None:
        super().__init__(policy)
        self.evaluate = evaluate

    def explain_many(self, targets: Iterable[PathInput]) -> list[IgnoreDecision]:
        return [self.evaluate(self.resolve_target(t)) for t in iter_targets(targets)]


class ScopedPolicy(IgnorePolicy):
    """Evaluate a bounded batch with the same rule or inventory snapshot."""

    _workspace_schemes: ClassVar[tuple[WorkspaceScheme, ...]]
    _error: ClassVar[type[IgnoreError]]

    def _bind(self, root: PathInput, initial_excludes: Sequence[str] | None) -> None:
        self.root: Path = Path(root).expanduser().resolve()
        if not self.root.is_dir():
            raise ValueError(f"Policy root must be a directory: {self.root}")
        self._check_requirements()
        workspace = next(_enclosing(self.root, *self._workspace_schemes), None)
        if workspace is None and self.capabilities.workspace_required:
            raise ValueError(f"No {self.scheme} workspace found above {self.root}")
        self.workspace_root: Path = workspace.root if workspace else self.root
        self._markers = tuple(
            name for scheme in self._workspace_schemes for name in _MARKERS[scheme]
        )
        defaults = (workspace.marker.name,) if workspace else self._markers
        self._baseline = normalize_excludes(
            defaults if initial_excludes is None else initial_excludes
        )

    def _check_requirements(self) -> None:
        """Client-backed policies probe availability before requiring a workspace."""

    def resolve_target(self, target: PathInput) -> Path:
        """Reject lexical escapes and symlinked parents outside the caller's root."""
        path = lexical_target_path(self.root, target)
        if not path.is_relative_to(self.root) or (
            path != self.root and not path.parent.resolve().is_relative_to(self.root)
        ):
            raise ValueError(f"Target must be inside policy root: {path}")
        return path

    def should_descend_directory(self, target: Path) -> bool:
        """Keep nested workspaces and excluded metadata out of the scan."""
        return not is_nested_workspace_directory(target, self.workspace_root, self._markers)

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        """Prune only a hard baseline exclusion."""
        return decision.reason == "baseline-exclusion"

    def _baseline_decision(self, path: Path) -> IgnoreDecision:
        return IgnoreDecision(
            path=path,
            scheme=self.scheme,
            ignored=True,
            reason="baseline-exclusion",
            discovery_complete=True,
        )

    def _excluded(self, path: Path) -> bool:
        return any(path.is_relative_to(self.root / item) for item in self._baseline if item)

    def _snapshot(self) -> Evaluate:
        raise NotImplementedError

    def explain(self, target: PathInput) -> IgnoreDecision:
        """Query a single target with current workspace rules."""
        path = self.resolve_target(target)
        return self._snapshot()(path)

    def iter_explain(
        self, targets: Iterable[PathInput], *, batch_size: int = DEFAULT_BATCH_SIZE
    ) -> Iterator[IgnoreDecision]:
        """Preserve input order and reuse one snapshot for each batch."""
        validate_batch_size(batch_size)
        iterator = iter_targets(targets)
        while batch := list(islice(iterator, batch_size)):
            evaluate = self._snapshot()
            for target in batch:
                yield evaluate(self.resolve_target(target))

    def _open_walk(self) -> _IgnoreWalkSession:
        return _SnapshotSession(self, self._snapshot())


class NativePolicy(ScopedPolicy):
    """Invoke a trusted client without interpreting its stderr as a decision."""

    _version_args: ClassVar[tuple[str, ...]] = ("--version",)

    def __init__(
        self,
        root: PathInput,
        *,
        runtime: PolicyRuntime = DEFAULT_RUNTIME,
        timeout: float = 30.0,
        initial_excludes: Sequence[str] | None = None,
    ) -> None:
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        client = self.capabilities.client
        assert client is not None
        self._client = client
        self._executable = client_program(runtime, client)
        if os.path.dirname(self._executable):
            self._executable = os.path.abspath(self._executable)
        self._timeout = timeout
        self._environment = dict(os.environ if runtime.environment is None else runtime.environment)
        self._environment[EnvVar.LC_ALL] = "C"
        self._bind(root, initial_excludes)

    def _check_requirements(self) -> None:
        if not self._run(*self._version_args, cwd=self.root).strip():
            raise self._error(
                "Client did not report a version", operation="version", client=self._client
            )

    def _run(self, *args: str, cwd: Path | None = None) -> bytes:
        try:
            result = subprocess.run(
                [self._executable, *args],
                cwd=cwd or self.workspace_root,
                env=self._environment,
                timeout=self._timeout,
                stdin=DEVNULL,
                capture_output=True,
                check=False,
            )
        except (OSError, TimeoutExpired) as exc:
            raise self._error(
                f"Cannot run {self._client.command}", operation=args[0], client=self._client
            ) from exc
        if result.returncode:
            raise self._error(
                f"{self._client.command} exited with status {result.returncode}",
                operation=args[0],
                client=self._client,
            )
        return result.stdout

    def _decisions(self, matches: Callable[[Path], bool]) -> Evaluate:
        def evaluate(path: Path) -> IgnoreDecision:
            baseline = self._excluded(path)
            if baseline:
                return self._baseline_decision(path)
            ignored = path != self.workspace_root and matches(path)
            known = (
                self.capabilities.provenance != "candidate"
                or ignored
                or path.is_file()
                or path == self.workspace_root
            )
            return IgnoreDecision(
                path=path,
                ignored=ignored,
                scheme=self.scheme,
                discovery_complete=known,
                reason="native-ignored"
                if ignored
                else "native-visible"
                if known
                else "not-reported",
            )

        return evaluate

    def _inventory(self, paths: Iterable[Path]) -> Evaluate:
        ignored = set(paths)
        return self._decisions(
            lambda path: path in ignored or any(parent in ignored for parent in path.parents)
        )


class QueryPolicy(NativePolicy):
    """Batch path-based client queries without walking the workspace to classify one file."""

    def _open_walk(self) -> _IgnoreWalkSession:
        return _DefaultIgnoreWalkSession(self)

    def explain(self, target: PathInput) -> IgnoreDecision:
        """Query a single path with the same semantics as a batch."""
        return next(self.iter_explain([target]))

    def iter_explain(
        self, targets: Iterable[PathInput], *, batch_size: int = DEFAULT_BATCH_SIZE
    ) -> Iterator[IgnoreDecision]:
        """Query each distinct path once per batch and restore caller order."""
        validate_batch_size(batch_size)
        iterator = iter_targets(targets)
        while batch := list(islice(iterator, batch_size)):
            paths = [self.resolve_target(t) for t in batch]
            names = dict.fromkeys(
                p for p in paths if p != self.workspace_root and not self._excluded(p)
            )
            if any("\n" in str(p) or "\r" in str(p) for p in names):
                raise self._error(
                    "Client output cannot distinguish line breaks in paths", operation="query"
                )
            ignored: set[Path] = self._query(list(names)) if names else set()
            yield from map(self._decisions(ignored.__contains__), paths)

    def _query(self, paths: list[Path]) -> set[Path]:
        raise NotImplementedError


class DebugIgnorePolicy(QueryPolicy):
    """Read named debugignore results. Mercurial can reorder the input paths."""

    def _query(self, paths: list[Path]) -> set[Path]:
        names = {p.relative_to(self.workspace_root).as_posix(): p for p in paths}
        self._environment[EnvVar.HGPLAIN] = "1"
        output = self._run("debugignore", "--", *names)
        decisions: dict[str, bool] = {}
        for line in os.fsdecode(output).split("\n"):
            self._parse_result(line.rstrip("\r"), decisions)
        if not names.keys() <= decisions.keys():
            raise self._error("Incomplete debugignore response", operation="debugignore")
        return {path for name, path in names.items() if decisions[name]}

    def _parse_result(self, line: str, decisions: dict[str, bool]) -> None:
        raise NotImplementedError
