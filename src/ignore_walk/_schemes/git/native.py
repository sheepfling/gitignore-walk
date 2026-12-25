"""Git-backed configuration, membership and native rule evaluation."""

from __future__ import annotations

# Internal implementation modules share private policy hooks, not public APIs.
# pyright: reportPrivateUsage=false
import math
import os
import subprocess
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import islice
from pathlib import Path
from typing import ClassVar, Final

from ..._environment import EnvVar
from ..._paths import PathInput, executable_path
from ..._policy import DEFAULT_BATCH_SIZE, IgnoreDecision, iter_targets, validate_batch_size
from ..._util import is_windows
from ...capabilities import BackendCapabilities
from ._configuration import GIT_CLIENT, resolve_core_excludes_file
from .errors import GitIgnoreError
from .portable import (
    DEFAULT_INITIAL_EXCLUDES,
    GitIndex,
    GitPortablePolicy,
    _decision_from_match,
    _GitIgnorePolicyBase,
    _GitIgnoreWalkSession,
    _IgnoreSnapshot,
    _match_loaded_ignore,
)

# Repository selection must come from root, not an unrelated invoking Git process.
_REPOSITORY_ENVIRONMENT: Final = (
    EnvVar.GIT_DIR,
    EnvVar.GIT_WORK_TREE,
    EnvVar.GIT_COMMON_DIR,
    EnvVar.GIT_INDEX_FILE,
    EnvVar.GIT_PREFIX,
)


def _decode_git_output(data: bytes) -> str:
    # Windows' os.fsdecode uses surrogatepass; Git may return arbitrary ignore-file
    # bytes. Preserve those bytes in provenance without failing unrelated decisions.
    return data.decode(sys.getfilesystemencoding(), errors="surrogateescape")


def _scope_from_git_source(source: str, root: Path) -> str:
    """Return the effective Git-ignore scope relative to the worktree root."""
    source_path = Path(source)
    if source_path.name != ".gitignore":
        return "."
    source_path = source_path if source_path.is_absolute() else root / source_path
    try:
        scope = source_path.parent.relative_to(root).as_posix()
    except ValueError:
        # Git's global ignore file can itself be named .gitignore; its rules apply from the root.
        return "."
    return scope or "."


@dataclass(frozen=True, slots=True, kw_only=True)
class _PendingQuery:
    index: int
    path: Path
    encoded_name: bytes


class GitNativePolicy(_GitIgnorePolicyBase):
    """Use Git's configured excludes and matching implementation explicitly.

    Requires a non-bare worktree root unless ``allow_subdirectory`` is enabled.
    Git configuration, includes, XDG defaults, .git/info/exclude and repository
    ignore files are resolved by Git itself. Uses ``--no-index``: rules are evaluated even
    for tracked files. This is an ignore-policy query, not a prediction of what
    Git will commit.

    ``environment`` is a complete subprocess environment, not an overlay. Omit it
    to copy the current environment at construction. Repository-selection variables
    are removed; Git configuration and HOME/XDG variables remain effective.
    Nonempty Git diagnostics raise instead of silently returning partial results. The hard
    ``initial_excludes`` baseline defaults to ``(".git",)`` and is evaluated before invoking Git.

    Attributes:
        git_executable: Executable name or path used to invoke Git.
        membership_aware: Retain tracked files when walking, even under ignored parents.
        timeout: Maximum duration in seconds for each Git subprocess.
    """

    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        scheme="git",
        experimental=False,
        configuration="automatic",
        case_matching="native",
        provenance="line",
        workspace_required=True,
        client=GIT_CLIENT,
        membership="optional",
        matching="native",
    )

    def __init__(
        self,
        root: PathInput,
        *,
        initial_excludes: Iterable[str] = DEFAULT_INITIAL_EXCLUDES,
        git_executable: PathInput = GIT_CLIENT.command,
        environment: Mapping[str, str] | None = None,
        allow_subdirectory: bool = False,
        membership_aware: bool = False,
        timeout: float = 30.0,
    ) -> None:
        """Create a Git-backed policy with explicit subprocess and timeout settings."""
        super().__init__(root, initial_excludes=initial_excludes)
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        self.git_executable: str = executable_path(git_executable, GIT_CLIENT.option)
        self.timeout = timeout
        self.membership_aware: bool = membership_aware
        values = os.environ if environment is None else environment
        self._environment = {
            name: value
            for name, value in values.items()
            if (name.upper() if is_windows() else name) not in _REPOSITORY_ENVIRONMENT
        }
        result = self._run(("rev-parse", "--show-toplevel"), accepted=(0,))
        worktree = Path(_decode_git_output(result.stdout.removesuffix(b"\n"))).resolve()
        self.workspace_root: Path = worktree
        if worktree != self.root and not (
            allow_subdirectory and self.root.is_relative_to(worktree)
        ):
            raise ValueError("GitNativePolicy root must be the Git worktree root")

    def read_index(self) -> GitIndex:
        """Read a fresh, scan-relative snapshot, including staged and conflicted files."""
        data = self._run(("ls-files", "--cached", "-z", "--", "."), accepted=(0,)).stdout
        if data and not data.endswith(b"\0"):
            raise GitIgnoreError(
                "Incomplete Git index response", operation="ls-files", path=self.root
            )
        paths: set[Path] = set()
        for name in data.split(b"\0")[:-1]:
            relative = Path(_decode_git_output(name))
            if not name or relative.anchor or ".." in relative.parts or not relative.parts:
                raise GitIgnoreError("Invalid Git index path", operation="ls-files", path=self.root)
            paths.add(self.root / relative)
        return GitIndex(root=self.root, paths=frozenset(paths))

    def _open_walk(self) -> _GitIgnoreWalkSession:
        return _GitIgnoreWalkSession(self, self.read_index() if self.membership_aware else None)

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        """Defer index-aware pruning to the walk's snapshot."""
        return decision.ignored and (
            not self.membership_aware or decision.reason == "baseline-exclusion"
        )

    def resolve_target(self, target: PathInput) -> Path:
        """Keep Git's pathname identity; never traverse an intermediate symlink."""

        target_path = Path(target).expanduser()
        if not target_path.is_absolute():
            target_path = self.root / target_path
        target_path = Path(os.path.abspath(target_path))
        if not target_path.is_relative_to(self.root):
            raise ValueError(f"target must be inside repository root: {target_path}")
        parent = target_path.parent
        while parent != self.root and parent.is_relative_to(self.root):
            if parent.is_symlink():
                raise ValueError(f"target crosses a symlink: {parent}")
            parent = parent.parent
        return target_path

    def _walk_top(self, target: PathInput) -> Path:
        path = self.resolve_target(target)
        if path.is_symlink():
            raise ValueError("GitNativePolicy walks cannot start at a symlink")
        return path

    def explain(self, target: PathInput) -> IgnoreDecision:
        """Explain one path using current Git rules and optional index membership."""

        return self.explain_many((target,))[0]

    def explain_many(
        self,
        targets: Iterable[PathInput],
    ) -> list[IgnoreDecision]:
        """Match rules and optionally annotate the batch from one fresh index snapshot."""
        decisions = self._match_many(targets)
        if not self.membership_aware or not decisions:
            return decisions
        index = self.read_index()
        return [index._annotate(decision) for decision in decisions]

    def _match_many(self, targets: Iterable[PathInput]) -> list[IgnoreDecision]:
        decisions: dict[int, IgnoreDecision] = {}
        pending: list[_PendingQuery] = []
        for index, target in enumerate(iter_targets(targets)):
            path = self.resolve_target(target)
            name = path.relative_to(self.root).as_posix()
            baseline = _match_loaded_ignore(
                self._initial_excludes,
                name,
                scope=".",
                is_directory=not path.is_symlink() and path.is_dir(),
            )
            if baseline is not None and baseline.ignored:
                decisions[index] = _decision_from_match(path=path, match=baseline)
                continue
            # Git parses leading colons as pathspec magic even with --literal-pathspecs.
            encoded = os.fsencode("./" + name if name.startswith(":") else name)
            if b"\0" in encoded:
                raise ValueError("Git-ignore paths cannot contain NUL")
            pending.append(_PendingQuery(index=index, path=path, encoded_name=encoded))
        if not pending:
            return list(decisions.values())
        arguments = ["check-ignore", "--verbose", "--non-matching", "-z", "--stdin", "--no-index"]
        data = b"\0".join(query.encoded_name for query in pending) + b"\0"
        result = self._run(arguments, data=data, accepted=(0, 1))
        fields = result.stdout.split(b"\0")
        if fields[-1] != b"" or len(fields) != 4 * len(pending) + 1:
            raise GitIgnoreError(
                "Git returned an incomplete check-ignore response",
                operation=arguments[0],
                path=str(self.root),
            )
        for batch_index, query in enumerate(pending):
            path = query.path
            source, line, pattern, echoed = fields[batch_index * 4 : batch_index * 4 + 4]
            if echoed != query.encoded_name:
                raise GitIgnoreError(
                    "Git returned an unexpected check-ignore path",
                    operation=arguments[0],
                    path=str(path),
                )
            if source:
                try:
                    line_number = int(line)
                except ValueError as error:
                    raise GitIgnoreError(
                        "Git returned an invalid ignore line number",
                        operation=arguments[0],
                        path=str(path),
                    ) from error
                if line_number < 1 or not pattern:
                    raise GitIgnoreError(
                        "Git returned invalid ignore provenance",
                        operation=arguments[0],
                        path=str(path),
                    )
                decision = IgnoreDecision(
                    path=path,
                    ignored=not pattern.startswith(b"!"),
                    scheme=self.scheme,
                    source=_decode_git_output(source),
                    pattern=_decode_git_output(pattern),
                    line=line_number,
                    scope=_scope_from_git_source(_decode_git_output(source), self.workspace_root),
                    reason="matched-rule",
                    discovery_complete=True,
                )
            elif line or pattern:
                raise GitIgnoreError("Git returned incomplete ignore provenance")
            else:
                decision = IgnoreDecision(
                    path=path,
                    ignored=False,
                    scheme=self.scheme,
                    reason="no-matching-rule",
                    discovery_complete=True,
                )
            decisions[query.index] = decision
        return [decisions[index] for index in range(len(decisions))]

    def iter_explain(
        self, targets: Iterable[PathInput], *, batch_size: int = DEFAULT_BATCH_SIZE
    ) -> Iterator[IgnoreDecision]:
        """Read the index once if enabled and query current rules in bounded batches."""
        validate_batch_size(batch_size)
        iterator = iter_targets(targets)
        index = None
        while batch := list(islice(iterator, batch_size)):
            if self.membership_aware and index is None:
                index = self.read_index()
            for decision in self._match_many(batch):
                yield decision if index is None else index._annotate(decision)

    def is_ignored_many(
        self,
        targets: Iterable[PathInput],
    ) -> list[bool]:
        """Return rule decisions in input order using one Git process."""
        return [decision.ignored for decision in self._match_many(targets)]

    def _decisions(
        self, targets: Sequence[Path], snapshot: _IgnoreSnapshot
    ) -> list[IgnoreDecision]:
        return self._match_many(targets)

    def _run(
        self,
        arguments: Sequence[str],
        *,
        accepted: tuple[int, ...],
        data: bytes | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        try:
            result = subprocess.run(
                [self.git_executable, "-C", os.fspath(self.root), *arguments],
                input=data,
                capture_output=True,
                env=self._environment,
                timeout=self.timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            if isinstance(error, subprocess.TimeoutExpired):
                # Keep the original cause without propagating captured configuration data.
                error.output = error.stderr = None
            raise GitIgnoreError(
                f"unable to execute Git ignore policy: {error}",
                client=GIT_CLIENT,
                operation=arguments[0],
                path=str(self.root),
            ) from error
        if result.returncode not in accepted or result.stderr:
            # Git can echo configuration values, including credentials, in diagnostics.
            detail = f"exit status {result.returncode}"
            if result.stderr:
                detail += ", Git wrote to stderr (output withheld)"
            raise GitIgnoreError(
                f"Git ignore policy failed during {arguments[0]}: {detail}",
                client=GIT_CLIENT,
                operation=arguments[0],
                path=str(self.root),
            )
        return result


class GitHybridPolicy(GitPortablePolicy):
    """Bind Git settings once and read a fresh index for each operation."""

    capabilities: ClassVar[BackendCapabilities] = replace(
        GitNativePolicy.capabilities,
        matching="local",
        case_matching="workspace",
        membership="intrinsic",
        client=replace(GIT_CLIENT, purpose="Read Git settings and index membership"),
    )

    def __init__(self, client: GitNativePolicy) -> None:
        self._client = client
        case = client._run(
            ("config", "--includes", "--bool", "--get", "core.ignoreCase"), accepted=(0, 1)
        )
        if case.returncode == 0 and case.stdout.strip() not in (b"true", b"false"):
            raise GitIgnoreError("Invalid Git case setting", operation="config")
        super().__init__(
            client.root,
            environment=client._environment,
            case_sensitive=case.stdout.strip() != b"true",
        )
        self._global_excludes = resolve_core_excludes_file(
            client.workspace_root,
            environment=client._environment,
            git_executable=client.git_executable,
            timeout=client.timeout,
            default_path=self._global_excludes,
        )

    def _read_index(self) -> GitIndex:
        return self._client.read_index()

    def resolve_target(self, target: PathInput) -> Path:
        return self._client.resolve_target(target)

    def _walk_top(self, target: PathInput) -> Path:
        return self._client._walk_top(target)

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        return self._client.can_prune_ignored_directory(target, decision)
