"""Read-only Sapling ignore policy using its captured Git-compatible rule sources."""

from __future__ import annotations

# This adapter intentionally reuses the Git dialect evaluator while selecting Sapling's
# workspace and source layout from native evidence.
# pyright: reportPrivateUsage=false
import os
import subprocess
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from itertools import tee
from math import isfinite
from pathlib import Path, PurePath
from typing import ClassVar, Final, Literal

from ..._paths import PathInput, executable_path
from ..._policy import (
    DEFAULT_BATCH_SIZE,
    IgnoreDecision,
    IgnoreTrace,
    _IgnoreWalkSession,
    nonempty_targets,
    validate_batch_size,
)
from ..._util import is_case_sensitive, is_windows, lexical_target_path
from ...capabilities import BackendCapabilities, ClientRequirement
from ...discovery import _enclosing
from ...runtime import DEFAULT_RUNTIME
from ..git._configuration import GIT_CONFIG_CLIENT, resolve_core_excludes_file
from ..git.portable import (
    GitPortablePolicy,
    _default_global_excludes_path,
    _find_repository_metadata,
    _GitIgnoreMembershipWalkSession,
)
from .errors import SaplingIgnoreError

SAPLING_CLIENT: Final = ClientRequirement(
    command=os.fspath(DEFAULT_RUNTIME.sapling_executable),
    option="sapling_executable",
    product="the Sapling SCM client",
    purpose="Query Sapling file membership",
    required=False,
    features=("membership_aware",),
)


class SaplingIgnorePolicy(GitPortablePolicy):
    """Evaluate captured Sapling `.gitignore` behavior without running `sl`.

    Sapling's `.sl` storage mode reads workspace `.gitignore` files but does not apply Git's XDG
    ignore file or `.git/info/exclude`. Sapling's `.git` mode uses all three sources with Git
    precedence. For nested `.gitignore` files, `.sl` mode follows symlinks while `.git` mode skips
    them, matching the captured Sapling behavior. Walking stops at nested workspaces that use the
    same storage marker as the selected workspace. The policy discovers the nearest `.sl` or `.git`
    workspace marker and keeps the caller's ``root`` as the query and traversal bound.

    This policy covers only the captured ignore dialect/source behavior. It does not query
    Sapling membership or discover ``core.excludesFile`` from Git configuration; callers can pass
    that resolved path explicitly with ``global_excludes_file``.

    Attributes:
        root: Caller-selected target and traversal boundary.
        workspace_root: Nearest enclosing `.sl` or `.git` workspace.
        scheme: Stable ``"sapling"`` identifier.
    """

    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        scheme="sapling",
        configuration="optional",
        case_matching="workspace",
        provenance="line",
        workspace_required=True,
        client=SAPLING_CLIENT,
        configuration_client=GIT_CONFIG_CLIENT,
    )

    def __init__(
        self,
        root: PathInput,
        *,
        environment: Mapping[str, str] | None = None,
        global_excludes_file: PathInput | None = None,
        read_git_config: bool = False,
        git_executable: PathInput = GIT_CONFIG_CLIENT.command,
        git_config_timeout: float = 30.0,
        initial_excludes: Sequence[str] | None = None,
        membership_aware: bool = False,
        sapling_executable: PathInput = SAPLING_CLIENT.command,
        timeout: float = 30.0,
    ) -> None:
        """Bind a caller root to a discovered Sapling `.sl` or `.git` workspace.

        ``global_excludes_file`` overrides the conventional XDG ignore path in `.git` storage
        mode. Pass the path configured by Git's ``core.excludesFile`` when Sapling's environment
        selects a custom file. Set ``read_git_config`` to ask ``git config`` to resolve that
        setting (including global config includes); this requires ``git_executable`` to be
        available. `.sl` storage mode does not read a Git global ignore source.

        Set ``membership_aware`` to query Sapling's NUL-delimited ``status --all`` output. The
        native status distinguishes versioned files (including ignored tracked files) from
        unversioned and ignored files; paths not reported by status remain unknown.
        """
        caller_root = Path(root).expanduser().resolve()
        if not caller_root.is_dir():
            raise ValueError(f"Sapling policy root must be a directory: {caller_root}")
        workspace = next(_enclosing(caller_root, "sapling", "git"), None)
        if workspace is None:
            raise ValueError(f"no Sapling .sl or .git workspace found above {caller_root}")
        workspace_root = workspace.root
        excludes = (workspace.marker.name,) if initial_excludes is None else initial_excludes
        super().__init__(
            caller_root,
            environment=environment,
            initial_excludes=excludes,
            case_sensitive=is_case_sensitive(workspace_root),
        )
        self._allow_symlinked_gitignore = workspace.scheme == "sapling"
        self._workspace_marker = workspace.marker.name
        self.workspace_root: Path = workspace_root
        self._repository_root = workspace_root
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError("Sapling client timeout must be finite and positive")
        self.membership_aware = membership_aware
        self.sapling_executable: str = executable_path(sapling_executable, SAPLING_CLIENT.option)
        self.environment = environment
        self.timeout = timeout
        metadata = _find_repository_metadata(workspace_root)
        self._repository_excludes = (
            metadata.common_dir / "info" / "exclude"
            if workspace.scheme == "git"
            and metadata is not None
            and metadata.root == workspace_root
            else None
        )
        if workspace.scheme == "git":
            default_path = _default_global_excludes_path(environment)
            if global_excludes_file is not None:
                self._global_excludes = Path(global_excludes_file).expanduser()
            elif read_git_config:
                self._global_excludes = resolve_core_excludes_file(
                    workspace_root,
                    environment=environment,
                    git_executable=executable_path(git_executable, GIT_CONFIG_CLIENT.option),
                    timeout=git_config_timeout,
                    default_path=default_path,
                )
            else:
                self._global_excludes = default_path
        else:
            self._global_excludes = None

    def explain(self, target: PathInput) -> IgnoreDecision:
        """Explain ignore rules and optionally annotate native Sapling membership."""
        decision = super().explain(target)
        membership = self._load_membership() if self.membership_aware else None
        return self._with_membership(decision, membership, target)

    def trace(self, target: PathInput) -> IgnoreTrace:
        """Return the inherited rule trace and optional native membership annotation."""
        trace = super().trace(target)
        membership = self._load_membership() if self.membership_aware else None
        return replace(trace, decision=self._with_membership(trace.decision, membership, target))

    def iter_explain(
        self,
        targets: Iterable[PathInput],
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> Iterator[IgnoreDecision]:
        """Explain targets in order using one native membership snapshot per iteration."""
        validate_batch_size(batch_size)
        iterator = nonempty_targets(targets)
        if iterator is None:
            return
        membership = self._load_membership() if self.membership_aware else None
        requested_targets, policy_targets = tee(iterator)
        for decision, requested in zip(
            super().iter_explain(policy_targets, batch_size=batch_size),
            requested_targets,
            strict=True,
        ):
            yield self._with_membership(decision, membership, requested)

    def _open_walk(self) -> _IgnoreWalkSession:
        """Create a walk session with stable source and optional status snapshots."""
        membership = self._load_membership() if self.membership_aware else None
        return _GitIgnoreMembershipWalkSession(self, membership, self._with_membership)

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        """Keep ignored directories traversable when native membership may select descendants."""
        if self.membership_aware:
            return False
        return super().can_prune_ignored_directory(target, decision)

    def _with_membership(
        self,
        decision: IgnoreDecision,
        membership: Mapping[Path, Literal["versioned", "unversioned"]] | None,
        requested: PathInput,
    ) -> IgnoreDecision:
        """Return a decision annotated with known native membership, if available."""
        if membership is None:
            return decision
        path = lexical_target_path(self.root, requested)
        value = membership.get(path)
        self._check_membership(path, value)
        return replace(decision, membership=value)

    def _load_membership(self) -> dict[Path, Literal["versioned", "unversioned"]]:
        """Capture Sapling status classes for one decision batch or walk."""
        environment = dict(os.environ if self.environment is None else self.environment)
        try:
            result = subprocess.run(
                [self.sapling_executable, "status", "--all", "--print0", "--root-relative"],
                cwd=self.workspace_root,
                env=environment,
                capture_output=True,
                timeout=self.timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise SaplingIgnoreError(
                f"Unable to discover Sapling working-copy membership: {error}",
                client=SAPLING_CLIENT,
                operation="membership",
            ) from error
        if result.returncode != 0:
            detail = result.stderr.decode(errors="replace").strip() or "unknown Sapling error"
            raise SaplingIgnoreError(
                f"Sapling working-copy membership query failed: {detail}",
                operation="membership",
            )

        membership: dict[Path, Literal["versioned", "unversioned"]] = {}
        for record in result.stdout.split(b"\0"):
            if not record:
                continue
            if len(record) < 3 or record[1:2] != b" ":
                raise SaplingIgnoreError(
                    "Sapling returned an invalid NUL-delimited status record.",
                    operation="membership",
                )
            code = record[:1]
            relative = os.fsdecode(record[2:])
            if is_windows():
                relative = relative.replace("\\", "/")
            relative_path = PurePath(relative)
            if relative_path.is_absolute() or relative_path.drive or ".." in relative_path.parts:
                raise SaplingIgnoreError(
                    "Sapling returned a status path outside its workspace.",
                    operation="membership",
                )
            path = self.workspace_root / relative_path
            if code in (b"C", b"M", b"A", b"R", b"!"):
                membership[path] = "versioned"
            elif code in (b"?", b"I"):
                membership[path] = "unversioned"
            else:
                raise SaplingIgnoreError(
                    f"Sapling returned unsupported status code {code!r}.",
                    operation="membership",
                )
        return membership

    def should_descend_directory(self, target: Path) -> bool:
        """Keep walks out of Sapling metadata and nested same-storage workspaces."""
        if target.name == ".git" or (self._workspace_marker == ".sl" and target.name == ".sl"):
            return False
        return not (target / self._workspace_marker).exists()
