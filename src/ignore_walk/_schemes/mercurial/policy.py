"""Portable Mercurial ignore policy using the scheme's own parser and scope rules."""

from __future__ import annotations

# The walk-session protocol is a built-in implementation hook, not a public plugin API.
# pyright: reportPrivateUsage=false
import os
import re
import subprocess
from collections.abc import Iterable, Iterator, Mapping, Sequence
from math import isfinite
from pathlib import Path, PurePath
from typing import ClassVar, Final, Literal

from ..._environment import EnvVar
from ..._paths import PathInput, executable_path
from ..._policy import (
    DEFAULT_BATCH_SIZE,
    IgnoreDecision,
    IgnorePolicy,
    IgnoreTrace,
    IgnoreTraceMatch,
    _IgnoreWalkSession,
    nonempty_targets,
    validate_batch_size,
)
from ..._util import is_windows, lexical_target_path
from ..._validation import normalize_excludes, reject_single_value
from ...capabilities import BackendCapabilities, ClientRequirement
from ...discovery import _enclosing
from ...runtime import DEFAULT_RUNTIME
from ._ignore_loader import HgIgnoreSources, load_ignore_sources
from ._patterns import HgRule
from .errors import MercurialIgnoreError

MERCURIAL_CLIENT: Final = ClientRequirement(
    command=os.fspath(DEFAULT_RUNTIME.hg_executable),
    option="hg_executable",
    product="Mercurial",
    purpose="Read client configuration or query tracked files",
    required=False,
    features=("read_client_config", "membership_aware"),
)

_DEFAULT_INITIAL_EXCLUDES: Final = (".hg",)
_UI_IGNORE_SETTING: Final = re.compile(r"^.*:\d+: ui\.ignore(?:\.[^=]+)?=(.*)$")


class _MercurialWalkSession:
    """One walk using a stable snapshot of all discovered Mercurial rules."""

    def __init__(self, policy: MercurialIgnorePolicy) -> None:
        self._policy = policy
        self._sources = policy._load_sources()
        self._membership = policy._load_membership() if policy.membership_aware else None

    def resolve_target(self, target: PathInput) -> Path:
        return self._policy.resolve_target(target)

    def walk_top(self, target: PathInput) -> Path:
        return self.resolve_target(target)

    def explain_many(self, targets: Iterable[PathInput]) -> list[IgnoreDecision]:
        return [
            self._policy._explain_with_sources(target, self._sources, self._membership)
            for target in targets
        ]

    def should_descend_directory(self, target: Path) -> bool:
        return self._policy.should_descend_directory(target)

    def should_select_file(self, target: Path) -> bool:
        """Exclude filesystem entries omitted from the native membership snapshot."""
        if not self._policy.should_select_file(target):
            return False
        return self._membership is None or target in self._membership

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        return self._policy.can_prune_ignored_directory(target, decision)


class MercurialIgnorePolicy(IgnorePolicy):
    """Evaluate Mercurial ignore rules locally, with optional native config/status queries.

    The policy discovers the nearest Mercurial workspace above ``root``, loads its root
    ``.hgignore``, and accepts additional ignore files explicitly through ``ignore_files``.
    It implements regexp, unrooted glob, rootglob, include, and subinclude rules. It does not
    inspect Mercurial configuration files by default; supply any configured ``ui.ignore`` files
    explicitly or set ``read_client_config=True`` to ask the Mercurial executable to discover
    configured files. Client-config discovery requires the executable and reports its failures.
    Matching is additive, as in Mercurial, and does not implement Git-style negation. Set
    ``membership_aware=True`` to annotate status-listed paths with version-control membership and
    restrict walks to files in a read-only native status snapshot.

    Attributes:
        root: Traversal root that bounds policy targets.
        scheme: The stable ``"mercurial"`` ignore dialect identifier.
        workspace_root: Discovered Mercurial repository root, or ``root`` when no repository
            metadata is found above it.
    """

    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        scheme="mercurial",
        configuration="optional",
        case_matching="pattern",
        provenance="line",
        workspace_required=False,
        client=MERCURIAL_CLIENT,
    )

    def __init__(
        self,
        root: PathInput,
        *,
        ignore_files: Sequence[PathInput] = (),
        read_client_config: bool = False,
        hg_executable: PathInput = MERCURIAL_CLIENT.command,
        environment: Mapping[str, str] | None = None,
        timeout: float = 30.0,
        initial_excludes: Sequence[str] = _DEFAULT_INITIAL_EXCLUDES,
        membership_aware: bool = False,
    ) -> None:
        """Create a Mercurial policy with explicit or client-discovered extra sources.

        Args:
            root: Caller-selected traversal root.
            ignore_files: Extra rule files in addition to workspace `.hgignore`.
            read_client_config: Discover configured ``ui.ignore`` files with ``hg config``.
            hg_executable: Mercurial executable used for optional config and membership queries.
            environment: Complete process environment for client queries, or the current one.
            timeout: Maximum duration in seconds for each Mercurial client query.
            initial_excludes: Baseline paths excluded by the walker.
            membership_aware: Query Mercurial status to distinguish versioned and unversioned
                paths in decisions and limit walk results to status-listed files.
        """
        try:
            self.root: Path = Path(root).expanduser().resolve()
        except (OSError, RuntimeError) as error:
            raise ValueError(f"unable to resolve Mercurial policy root: {error}") from error
        if not self.root.is_dir():
            raise ValueError(f"Mercurial policy root must be a directory: {self.root}")
        self.workspace_root: Path = _find_workspace_root(self.root)
        self._initial_excludes = normalize_excludes(initial_excludes)
        reject_single_value(ignore_files, "ignore_files")
        self._configured_sources = tuple(Path(path).expanduser() for path in ignore_files)
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError("Mercurial client timeout must be finite and positive")
        self.membership_aware = membership_aware
        self.hg_executable: str = executable_path(hg_executable, MERCURIAL_CLIENT.option)
        self.environment = environment
        self.timeout = timeout
        if read_client_config:
            self._configured_sources += _discover_ui_ignore_files(
                self.workspace_root,
                hg_executable=self.hg_executable,
                environment=environment,
                timeout=timeout,
            )
        self._load_sources()

    def resolve_target(self, target: PathInput) -> Path:
        """Resolve ordinary targets but retain lexical paths for Mercurial symlink matching."""
        resolution_path = Path(target).expanduser()
        if not resolution_path.is_absolute():
            resolution_path = self.root / resolution_path
        lexical_path = lexical_target_path(self.root, resolution_path)
        if not lexical_path.is_relative_to(self.root):
            raise ValueError(f"target must be inside policy root: {lexical_path}")
        current = lexical_path
        while current != self.root:
            if current.is_symlink():
                return lexical_path
            current = current.parent
        try:
            path = resolution_path.resolve()
        except (OSError, RuntimeError) as error:
            raise ValueError(f"unable to resolve Mercurial target: {error}") from error
        return path if path.is_relative_to(self.root) else lexical_path

    def explain(self, target: PathInput) -> IgnoreDecision:
        """Explain whether a target matches a Mercurial ignore source."""
        membership = self._load_membership() if self.membership_aware else None
        return self._explain_with_sources(target, self._load_sources(), membership)

    def trace(self, target: PathInput) -> IgnoreTrace:
        """Return all matching rules in source order, with the first match effective."""
        path = self.resolve_target(target)
        sources = self._load_sources()
        matches = self._matching_rules(path, sources)
        membership = self._load_membership() if self.membership_aware else None
        decision = self._decision(
            path,
            matches[0] if matches else None,
            sources,
            membership,
            membership_path=lexical_target_path(self.root, target),
        )
        if decision.reason == "baseline-exclusion":
            trace = (
                IgnoreTraceMatch(
                    source=decision.source or "Mercurial walker baseline",
                    pattern=decision.pattern or "",
                    line=None,
                    ignored=True,
                    effective=True,
                    scheme=self.scheme,
                    scope=".",
                    reason="baseline-exclusion",
                ),
            )
            return IgnoreTrace(decision, trace, complete=sources.complete)
        trace = tuple(
            IgnoreTraceMatch(
                source=rule.source,
                pattern=rule.pattern,
                line=rule.line,
                ignored=True,
                effective=index == 0,
                scheme=self.scheme,
                scope=_relative_scope(self.workspace_root, rule.matcher_root),
                reason="matched-rule",
            )
            for index, rule in enumerate(matches)
        )
        return IgnoreTrace(decision, trace, complete=sources.complete)

    def iter_explain(
        self,
        targets: Iterable[PathInput],
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> Iterator[IgnoreDecision]:
        """Lazily explain targets in input order."""
        validate_batch_size(batch_size)
        iterator = nonempty_targets(targets)
        if iterator is None:
            return
        sources = self._load_sources()
        membership = self._load_membership() if self.membership_aware else None
        for target in iterator:
            yield self._explain_with_sources(target, sources, membership)

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        """Prune ignored subtrees unless native membership may select a tracked descendant."""
        del target
        return decision.ignored and not self.membership_aware

    def should_descend_directory(self, target: Path) -> bool:
        """Stop at Mercurial metadata and nested workspace boundaries."""
        metadata_root = self.workspace_root / ".hg"
        if target == metadata_root or target.is_relative_to(metadata_root):
            return False
        return target == self.workspace_root or not (target / ".hg").exists()

    def _load_sources(self) -> HgIgnoreSources:
        """Refresh source contents for one query or a lazy query batch."""
        return load_ignore_sources(self.workspace_root, self._configured_sources)

    def _explain_with_sources(
        self,
        target: PathInput,
        sources: HgIgnoreSources,
        membership: Mapping[Path, Literal["versioned", "unversioned"]] | None = None,
    ) -> IgnoreDecision:
        """Explain one target against an already loaded source snapshot."""
        path = self.resolve_target(target)
        matches = self._matching_rules(path, sources)
        return self._decision(
            path,
            matches[0] if matches else None,
            sources,
            membership,
            membership_path=lexical_target_path(self.root, target),
        )

    def _open_walk(self) -> _IgnoreWalkSession:
        """Create a stable source snapshot for one directory walk."""
        return _MercurialWalkSession(self)

    def _matching_rules(self, target: Path, sources: HgIgnoreSources) -> tuple[HgRule, ...]:
        baseline_path = target.relative_to(self.root).as_posix()
        if any(_matches_prefix(baseline_path, pattern) for pattern in self._initial_excludes):
            return ()
        matches: list[HgRule] = []
        for rule in sources.rules:
            try:
                scoped = target.relative_to(rule.matcher_root).as_posix()
            except ValueError:
                continue
            if any(rule.matches(candidate) for candidate in _path_prefixes(scoped)):
                matches.append(rule)
        return tuple(matches)

    def _decision(
        self,
        path: Path,
        rule: HgRule | None,
        sources: HgIgnoreSources,
        membership: Mapping[Path, Literal["versioned", "unversioned"]] | None = None,
        *,
        membership_path: Path | None = None,
    ) -> IgnoreDecision:
        relative = path.relative_to(self.root).as_posix()
        baseline = next(
            (pattern for pattern in self._initial_excludes if _matches_prefix(relative, pattern)),
            None,
        )
        membership_value = (
            membership.get(membership_path or path) if membership is not None else None
        )
        if baseline is not None:
            source = "Mercurial walker baseline"
            return IgnoreDecision(
                path=path,
                ignored=True,
                scheme=self.scheme,
                source=source,
                pattern=baseline,
                scope=".",
                reason="baseline-exclusion",
                discovery_complete=sources.complete,
                diagnostics=sources.diagnostics,
                membership=membership_value,
            )
        self._check_membership(path, membership_value)
        return IgnoreDecision(
            path=path,
            ignored=rule is not None,
            scheme=self.scheme,
            source=rule.source if rule is not None else None,
            pattern=rule.pattern if rule is not None else None,
            line=rule.line if rule is not None else None,
            scope=_relative_scope(self.workspace_root, rule.matcher_root) if rule else None,
            reason="matched-rule" if rule is not None else "no-matching-rule",
            discovery_complete=sources.complete,
            diagnostics=sources.diagnostics,
            membership=membership_value,
        )

    def _load_membership(self) -> dict[Path, Literal["versioned", "unversioned"]]:
        """Capture Mercurial's current status classes for one decision batch or walk."""
        environment = dict(os.environ if self.environment is None else self.environment)
        environment[EnvVar.HGPLAIN] = "1"
        environment[EnvVar.LC_ALL] = "C"
        try:
            result = subprocess.run(
                [self.hg_executable, "status", "--all", "--unknown", "--ignored", "-0"],
                cwd=self.workspace_root,
                env=environment,
                capture_output=True,
                timeout=self.timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise MercurialIgnoreError(
                f"Unable to discover Mercurial working-copy membership: {error}",
                client=MERCURIAL_CLIENT,
                operation="membership",
            ) from error
        if result.returncode != 0:
            detail = result.stderr.decode(errors="replace").strip() or "unknown Mercurial error"
            raise MercurialIgnoreError(
                f"Mercurial working-copy membership query failed: {detail}",
                operation="membership",
            )
        membership: dict[Path, Literal["versioned", "unversioned"]] = {}
        for record in result.stdout.split(b"\0"):
            if not record:
                continue
            if len(record) < 3 or record[1:2] != b" ":
                raise MercurialIgnoreError(
                    "Mercurial returned an invalid NUL-delimited status record.",
                    operation="membership",
                )
            code = record[:1]
            relative = os.fsdecode(record[2:])
            if is_windows():
                relative = relative.replace("\\", "/")
            relative_path = PurePath(relative)
            if relative_path.is_absolute() or relative_path.drive or ".." in relative_path.parts:
                raise MercurialIgnoreError(
                    "Mercurial returned a status path outside its workspace.",
                    operation="membership",
                )
            path = self.workspace_root / relative_path
            if code in (b"C", b"M", b"A", b"R", b"!"):
                membership[path] = "versioned"
            elif code in (b"?", b"I"):
                membership[path] = "unversioned"
        return membership


def _find_workspace_root(root: Path) -> Path:
    workspace = next(_enclosing(root, "mercurial"), None)
    return workspace.root if workspace is not None else root


def _path_prefixes(relative: str) -> Iterator[str]:
    if relative in ("", "."):
        return
    parts = relative.split("/")
    for index in range(1, len(parts) + 1):
        yield "/".join(parts[:index])


def _matches_prefix(relative: str, pattern: str) -> bool:
    path_parts = relative.split("/")
    pattern_parts = pattern.strip("/").split("/")
    if pattern_parts == [""]:
        return False
    return any(
        path_parts[index : index + len(pattern_parts)] == pattern_parts
        for index in range(len(path_parts) - len(pattern_parts) + 1)
    )


def _relative_scope(workspace_root: Path, matcher_root: Path) -> str:
    try:
        relative = matcher_root.relative_to(workspace_root).as_posix()
    except ValueError:
        return str(matcher_root)
    return relative or "."


def _discover_ui_ignore_files(
    workspace_root: Path,
    *,
    hg_executable: str,
    environment: Mapping[str, str] | None,
    timeout: float,
) -> tuple[Path, ...]:
    """Ask Mercurial for effective ``ui.ignore`` paths in native config order."""
    env = dict(os.environ if environment is None else environment)
    env[EnvVar.HGPLAIN] = "1"
    env[EnvVar.LC_ALL] = "C"
    try:
        result = subprocess.run(
            [hg_executable, "config", "--debug", "ui"],
            cwd=workspace_root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise MercurialIgnoreError(
            f"Unable to discover Mercurial ui.ignore configuration: {error}",
            client=MERCURIAL_CLIENT,
            operation="config",
        ) from error
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "unknown Mercurial error"
        raise MercurialIgnoreError(
            f"Mercurial ui.ignore configuration discovery failed: {detail}",
            operation="config",
        )
    sources: list[Path] = []
    for line in result.stdout.splitlines():
        match = _UI_IGNORE_SETTING.match(line)
        if match is None:
            continue
        value = match.group(1).strip()
        if value:
            path = _expand_configured_path(value, env)
            sources.append(path if path.is_absolute() else workspace_root / path)
    return tuple(sources)


def _expand_configured_path(
    value: str, environment: Mapping[str, str], *, windows: bool | None = None
) -> Path:
    """Expand environment variables and home-relative paths in Mercurial config values."""
    if windows is None:
        windows = is_windows()
    value = _expand_environment_variables(value, environment, windows=windows)
    if value == "~" or value.startswith(("~/", "~\\")):
        home = (
            environment.get(EnvVar.USERPROFILE) or environment.get(EnvVar.HOME)
            if windows
            else environment.get(EnvVar.HOME) or environment.get(EnvVar.USERPROFILE)
        )
        if home:
            return Path(home) / value[2:] if value != "~" else Path(home)
    return Path(value).expanduser()


def _expand_environment_variables(
    value: str, environment: Mapping[str, str], *, windows: bool
) -> str:
    """Expand the variable forms used by the active platform's ``os.path.expandvars``."""
    if windows:
        return _expand_windows_environment_variables(value, environment)

    variable = re.compile(r"\$(\w+|\{[^}]*\})", re.ASCII)

    def replace_posix(match: re.Match[str]) -> str:
        name = match.group(1)
        if name.startswith("{") and name.endswith("}"):
            name = name[1:-1]
        return environment.get(name, match.group(0))

    return variable.sub(replace_posix, value)


def _expand_windows_environment_variables(value: str, environment: Mapping[str, str]) -> str:
    """Expand Windows variables, preserving quoted text and escaped percent/dollar signs."""
    result: list[str] = []
    index = 0
    while index < len(value):
        character = value[index]
        if character == "'":
            quote_end = value.find("'", index + 1)
            if quote_end < 0:
                result.append(value[index:])
                break
            result.append(value[index : quote_end + 1])
            index = quote_end + 1
            continue
        if character == "%":
            if value[index + 1 : index + 2] == "%":
                result.append("%")
                index += 2
                continue
            variable_end = value.find("%", index + 1)
            if variable_end < 0:
                result.append(value[index:])
                break
            name = value[index + 1 : variable_end]
            original = value[index : variable_end + 1]
            result.append(_windows_environment_value(name, original, environment))
            index = variable_end + 1
            continue
        if character == "$":
            if value[index + 1 : index + 2] == "$":
                result.append("$")
                index += 2
                continue
            if value[index + 1 : index + 2] == "{":
                variable_end = value.find("}", index + 2)
                if variable_end < 0:
                    result.append(value[index:])
                    break
                name = value[index + 2 : variable_end]
                original = value[index : variable_end + 1]
                result.append(_windows_environment_value(name, original, environment))
                index = variable_end + 1
                continue
            variable_end = index + 1
            while variable_end < len(value) and value[variable_end] in (
                "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
            ):
                variable_end += 1
            name = value[index + 1 : variable_end]
            if name:
                result.append(
                    _windows_environment_value(name, value[index:variable_end], environment)
                )
                index = variable_end
                continue
        result.append(character)
        index += 1
    return "".join(result)


def _windows_environment_value(name: str, original: str, environment: Mapping[str, str]) -> str:
    """Look up a Windows environment variable without relying on the process environment."""
    replacement = environment.get(name)
    if replacement is not None:
        return replacement
    return next(
        (value for key, value in environment.items() if key.casefold() == name.casefold()),
        original,
    )
