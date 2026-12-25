"""Portable evaluation of Breezy ignore rules with native default-rule discovery."""

from __future__ import annotations

# Private walk-session hooks are shared by the built-in policies.
# pyright: reportPrivateUsage=false
import fnmatch
import math
import os
import re
import stat
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import ClassVar, Final, Literal

from ..._environment import EnvVar
from ..._paths import PathInput, executable_path
from ..._policy import (
    DEFAULT_BATCH_SIZE,
    IgnoreDecision,
    IgnoreDiagnostic,
    IgnorePolicy,
    IgnoreTrace,
    IgnoreTraceMatch,
    _IgnoreWalkSession,
    nonempty_targets,
    validate_batch_size,
)
from ..._util import is_nested_workspace_directory, is_windows
from ..._validation import normalize_excludes
from ...capabilities import BackendCapabilities, ClientRequirement
from ...discovery import _enclosing
from ...runtime import DEFAULT_RUNTIME
from .errors import BreezyIgnoreError

BREEZY_CLIENT: Final = ClientRequirement(
    command=os.fspath(DEFAULT_RUNTIME.brz_executable),
    option="brz_executable",
    product="Breezy",
    purpose="Load built-in ignore rules and regex compatibility information",
    features=("membership_aware",),
)

_WORKSPACE_MARKER: Final = ".bzr"
_NAMED_CAPTURE: Final = re.compile(r"\(\?P<([A-Za-z_][A-Za-z0-9_]*)>")
_GLOBAL_INLINE_FLAGS: Final = re.compile(r"(?<!\\)(?:\\\\)*\(\?[aiLmsux]+\)")
_SEPARATOR_RUN: Final = re.compile(r"[\\/]+")
_PYTHON_INTERPRETER_VERSION: Final = re.compile(
    r"^\s*Python interpreter: .*\s(\d+)\.(\d+)\.\d+\s*$", re.MULTILINE
)


@dataclass(frozen=True, slots=True)
class _BreezyRule:
    """One compiled Breezy rule with source provenance and priority class."""

    source: str
    pattern: str
    line: int
    priority: str
    regex: bool
    root_only: bool
    expression: re.Pattern[str]
    exception_scope: re.Pattern[str] | None = None
    diagnostic: IgnoreDiagnostic | None = None

    def matches(self, relative_path: str) -> bool:
        """Return whether the rule matches one workspace-relative path."""
        if self.root_only and "/" in relative_path:
            return False
        if self.regex or "/" in self.pattern:
            candidate = relative_path
        else:
            candidate = relative_path.rsplit("/", 1)[-1]
        return self.expression.match(candidate) is not None

    def opens_exception_scope(self, relative_path: str, *, is_directory: bool) -> bool:
        """Return whether an exception reopens this path's containing directory."""
        if self.priority != "exception" or self.exception_scope is None:
            return False
        prefixes = _path_prefixes(relative_path)
        if not is_directory:
            prefixes = prefixes[1:]
        return any(self.exception_scope.fullmatch(prefix) is not None for prefix in prefixes)


@dataclass(frozen=True, slots=True)
class _BreezySnapshot:
    """Compiled default, global, and checkout-local rules for one query batch."""

    rules: tuple[_BreezyRule, ...]


class _BreezyWalkSession:
    """Use one stable rule snapshot and exception-aware pruning for one walk."""

    def __init__(self, policy: BreezyIgnorePolicy) -> None:
        self._policy = policy
        self._snapshot = policy._load_snapshot()
        self._membership = policy._load_membership() if policy.membership_aware else None

    def resolve_target(self, target: PathInput) -> Path:
        return self._policy.resolve_target(target)

    def walk_top(self, target: PathInput) -> Path:
        return self.resolve_target(target)

    def explain_many(self, targets: Iterable[PathInput]) -> list[IgnoreDecision]:
        return [
            self._policy._explain_with_snapshot(target, self._snapshot, self._membership)
            for target in targets
        ]

    def should_descend_directory(self, target: Path) -> bool:
        return self._policy.should_descend_directory(target)

    def should_select_file(self, target: Path) -> bool:
        return self._policy.should_select_file(target)

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        if self._membership is not None:
            return False
        return self._policy._can_prune(target, decision, self._snapshot)


class BreezyIgnorePolicy(IgnorePolicy):
    """Evaluate Breezy's `.bzrignore`, user ignore file, and client default rules.

    The policy discovers a Breezy tree, obtains the installed client's built-in rules using the
    read-only ``brz ignore --default-rules`` command, and evaluates all rules locally. It supports
    basename and root-relative globs, ``/**/``, ``RE:`` expressions over complete
    workspace-relative paths, exception priority, and ``!!`` strong exclusions. A declared exception
    can keep an ignored ancestor traversable even when its target does not exist. Rule decisions
    remain independent from optional versioned-file membership.

    Attributes:
        root: Caller traversal root, bounded to this policy's targets.
        workspace_root: Discovered Breezy working-tree root.
        scheme: Stable ``"breezy"`` identifier.
        membership_aware: Whether known file membership is queried with ``brz ls``.
    """

    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        scheme="breezy",
        configuration="automatic",
        case_matching="pattern",
        provenance="line",
        workspace_required=True,
        client=BREEZY_CLIENT,
    )

    def __init__(
        self,
        root: PathInput,
        *,
        brz_executable: PathInput = BREEZY_CLIENT.command,
        environment: Mapping[str, str] | None = None,
        global_ignore_file: PathInput | None = None,
        timeout: float = 30.0,
        membership_aware: bool = False,
        initial_excludes: Sequence[str] = (_WORKSPACE_MARKER,),
    ) -> None:
        """Bind a caller root to a Breezy tree and load the client's built-in rules.

        Args:
            root: Directory within the Breezy working tree to evaluate and walk.
            brz_executable: Breezy client executable used for native queries.
            environment: Optional subprocess environment and Breezy configuration context.
            global_ignore_file: Explicit user ignore file, overriding standard discovery.
            timeout: Maximum duration for each native query.
            membership_aware: Query native versioned-file membership when explaining paths.
            initial_excludes: Hard walker exclusions, defaulting to Breezy metadata.
        """
        try:
            self.root: Path = Path(root).expanduser().resolve()
        except (OSError, RuntimeError) as error:
            raise ValueError(f"unable to resolve Breezy policy root: {error}") from error
        if not self.root.is_dir():
            raise ValueError(f"Breezy policy root must be a directory: {self.root}")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        self.brz_executable: str = executable_path(brz_executable, BREEZY_CLIENT.option)
        self.timeout = timeout
        self.membership_aware = membership_aware
        self._environment = dict(os.environ if environment is None else environment)
        self._global_ignore_file = (
            Path(global_ignore_file).expanduser() if global_ignore_file is not None else None
        )
        self._initial_excludes = normalize_excludes(initial_excludes)
        self.workspace_root: Path = _find_workspace_root(
            self.root, required=self.capabilities.workspace_required
        )
        self._client_python_version: tuple[int, int] | None = None
        self._client_python_version_loaded = False
        self._default_patterns = self._load_default_patterns()
        self._load_snapshot()

    def resolve_target(self, target: PathInput) -> Path:
        """Resolve a target and reject paths outside the caller's traversal root."""
        path = Path(target).expanduser()
        if not path.is_absolute():
            path = self.root / path
        try:
            path = path.resolve()
        except (OSError, RuntimeError) as error:
            raise ValueError(f"unable to resolve Breezy target: {error}") from error
        if not path.is_relative_to(self.root):
            raise ValueError(f"target must be inside policy root: {path}")
        return path

    def should_descend_directory(self, target: Path) -> bool:
        """Stop at nested Breezy trees while allowing traversal into this tree's root."""
        return not is_nested_workspace_directory(target, self.workspace_root, (_WORKSPACE_MARKER,))

    def explain(self, target: PathInput) -> IgnoreDecision:
        """Explain whether Breezy ignore rules affect one target."""
        membership = self._load_membership() if self.membership_aware else None
        return self._explain_with_snapshot(target, self._load_snapshot(), membership)

    def iter_explain(
        self, targets: Iterable[PathInput], *, batch_size: int = DEFAULT_BATCH_SIZE
    ) -> Iterator[IgnoreDecision]:
        """Lazily explain targets against one stable rule snapshot."""
        validate_batch_size(batch_size)
        iterator = nonempty_targets(targets)
        if iterator is None:
            return
        snapshot = self._load_snapshot()
        membership = self._load_membership() if self.membership_aware else None
        for target in iterator:
            yield self._explain_with_snapshot(target, snapshot, membership)

    def trace(self, target: PathInput) -> IgnoreTrace:
        """Return all matching rules, ordered by Breezy's ignore/exception priority."""
        path = self.resolve_target(target)
        snapshot = self._load_snapshot()
        membership = self._load_membership() if self.membership_aware else None
        relative = path.relative_to(self.workspace_root).as_posix()
        membership_relative = (
            self._lexical_membership_path(target) if membership is not None else None
        )
        matches = self._matching_rules(relative, snapshot, is_directory=path.is_dir())
        decision = self._decision(
            path, relative, snapshot, matches, membership, membership_relative
        )
        effective = decision.source, decision.pattern, decision.line
        trace = tuple(
            IgnoreTraceMatch(
                source=rule.source,
                pattern=rule.pattern,
                line=rule.line,
                ignored=rule.priority != "exception",
                effective=(rule.source, rule.pattern, rule.line) == effective,
                scheme=self.scheme,
                scope=".",
                reason=("matched-exception" if rule.priority == "exception" else "matched-rule"),
            )
            for rule in matches
        )
        return IgnoreTrace(decision=decision, matches=trace, complete=True)

    def can_prune_ignored_directory(self, target: Path, decision: IgnoreDecision) -> bool:
        """Keep ignored directories traversable for membership or Breezy exceptions."""
        if self.membership_aware:
            return False
        return self._can_prune(target, decision, self._load_snapshot())

    def _open_walk(self) -> _IgnoreWalkSession:
        """Create a walk session with one stable set of rules."""
        return _BreezyWalkSession(self)

    def _isolated_environment(self, home: Path) -> dict[str, str]:
        return {
            EnvVar.HOME: str(home),
            EnvVar.USERPROFILE: str(home),
            EnvVar.XDG_CONFIG_HOME: str(home / ".config"),
            EnvVar.BRZ_HOME: str(home / "brz-home"),
            EnvVar.BRZ_PLUGIN_PATH: "",
            EnvVar.PATH: os.pathsep.join(os.get_exec_path(self._environment)),
            EnvVar.LC_ALL: "C",
            EnvVar.LANG: "C",
            EnvVar.TZ: "UTC",
        }

    def _load_default_patterns(self) -> tuple[str, ...]:
        """Read version-specific default rules without touching the caller's Breezy config."""
        with tempfile.TemporaryDirectory(prefix="ignore-walk-brz-defaults-") as temporary:
            environment = self._isolated_environment(Path(temporary))
            result = self._run_brz(
                ("ignore", "--no-plugins", "--default-rules"), environment, cwd=self.workspace_root
            )
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise BreezyIgnoreError(
                f"Unable to read Breezy default ignore rules: {detail}",
                operation="default-rules",
            )
        return tuple(result.stdout.decode("utf-8", errors="strict").splitlines())

    def _load_client_python_version(self) -> tuple[int, int]:
        """Read the Python runtime used by Breezy for version-sensitive regex syntax."""
        with tempfile.TemporaryDirectory(prefix="ignore-walk-brz-version-") as temporary:
            environment = self._isolated_environment(Path(temporary))
            try:
                result = self._run_brz(("--version",), environment, cwd=self.workspace_root)
            except BreezyIgnoreError as error:
                raise BreezyIgnoreError(
                    "Unable to determine Breezy's Python runtime for a version-specific regex.",
                    operation="client-version",
                ) from error
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise BreezyIgnoreError(
                f"Unable to determine Breezy's Python runtime: {detail}",
                operation="client-version",
            )
        version_text = result.stdout.decode("utf-8", errors="replace")
        if version := _parse_client_python_version(version_text):
            return version
        raise BreezyIgnoreError(
            "Breezy did not report its Python runtime for a version-specific regex.",
            operation="client-version",
        )

    def _load_snapshot(self) -> _BreezySnapshot:
        """Load current global and checkout rules around the cached native defaults."""
        rules: list[_BreezyRule] = []
        global_path = self._global_ignore_path()
        local_path = self.workspace_root / ".bzrignore"
        global_patterns = _read_rule_file_patterns(global_path) if global_path.is_file() else []
        local_patterns = _read_rule_file_patterns(local_path) if local_path.is_file() else []
        native_python_version = None
        version_sensitive_patterns = [pattern for _, pattern in (*global_patterns, *local_patterns)]
        version_sensitive_patterns.extend(self._default_patterns)
        if any(_uses_python_314_z_anchor(pattern) for pattern in version_sensitive_patterns):
            if not self._client_python_version_loaded:
                self._client_python_version = self._load_client_python_version()
                self._client_python_version_loaded = True
            native_python_version = self._client_python_version
        if global_patterns:
            rules.extend(
                _compile_rule_records(
                    global_path,
                    global_patterns,
                    native_python_version=native_python_version,
                )
            )
        for line_number, pattern in enumerate(self._default_patterns, start=1):
            if rule := _compile_rule(
                pattern,
                source="Breezy built-in defaults",
                line=line_number,
                native_python_version=native_python_version,
            ):
                rules.append(rule)
        if local_patterns:
            rules.extend(
                _compile_rule_records(
                    local_path,
                    local_patterns,
                    native_python_version=native_python_version,
                )
            )
        return _BreezySnapshot(tuple(rules))

    def _load_membership(self) -> frozenset[str]:
        """Return Breezy's present, versioned file paths relative to the working-tree root."""
        result = self._run_brz(
            ("ls", "--no-plugins", "--from-root", "--recursive", "--versioned", "--null"),
            self._environment,
            cwd=self.workspace_root,
        )
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise BreezyIgnoreError(
                f"Unable to discover Breezy versioned-file membership: {detail}",
                operation="membership",
            )
        paths: set[str] = set()
        for record in result.stdout.split(b"\0"):
            if not record:
                continue
            relative = os.fsdecode(record)
            if is_windows():
                relative = relative.replace("\\", "/")
            posix_path = PurePosixPath(relative)
            windows_path = PureWindowsPath(relative)
            if (
                posix_path.is_absolute()
                or windows_path.is_absolute()
                or windows_path.drive
                or ".." in posix_path.parts
                or relative in ("", ".")
            ):
                raise BreezyIgnoreError(
                    "Breezy returned a versioned path outside its working tree.",
                    operation="membership",
                )
            paths.add(posix_path.as_posix())
        return frozenset(paths)

    def _lexical_membership_path(self, target: PathInput) -> str | None:
        """Return the workspace-relative query path without resolving symbolic links."""
        lexical_path = Path(target).expanduser()
        if not lexical_path.is_absolute():
            lexical_path = self.root / lexical_path
        lexical_path = Path(os.path.abspath(lexical_path))
        try:
            return lexical_path.relative_to(self.workspace_root).as_posix()
        except ValueError:
            # A symlink alias outside the workspace can resolve into it, but it has no native
            # Breezy listing path and therefore cannot be classified from the listing.
            return None

    def _global_ignore_path(self) -> Path:
        """Resolve the standard XDG user ignore file unless the caller chose an explicit path."""
        if self._global_ignore_file is not None:
            path = self._global_ignore_file
            return path if path.is_absolute() else self.workspace_root / path
        brz_home = self._environment.get(EnvVar.BRZ_HOME)
        if brz_home:
            return Path(brz_home) / "breezy" / "ignore"
        if is_windows():
            app_data = self._environment.get(EnvVar.APPDATA)
            if app_data:
                return Path(app_data) / "Breezy" / "ignore"
        xdg = self._environment.get(EnvVar.XDG_CONFIG_HOME)
        if xdg:
            return Path(xdg) / "breezy" / "ignore"
        home = self._environment.get(EnvVar.HOME) or self._environment.get(EnvVar.USERPROFILE)
        return (Path(home) if home else Path.home()) / ".config" / "breezy" / "ignore"

    def _run_brz(
        self,
        arguments: Sequence[str],
        environment: Mapping[str, str],
        *,
        cwd: Path,
    ) -> subprocess.CompletedProcess[bytes]:
        try:
            return subprocess.run(
                [self.brz_executable, *arguments],
                cwd=cwd,
                env=dict(environment),
                capture_output=True,
                timeout=self.timeout,
                check=False,
            )
        except OSError as error:
            raise BreezyIgnoreError(
                f"Unable to run Breezy command: {error}",
                client=BREEZY_CLIENT,
                operation=arguments[0],
            ) from error
        except subprocess.TimeoutExpired as error:
            raise BreezyIgnoreError(
                f"Breezy command timed out after {self.timeout:g} seconds.",
                client=BREEZY_CLIENT,
                operation=arguments[0],
            ) from error

    def _explain_with_snapshot(
        self,
        target: PathInput,
        snapshot: _BreezySnapshot,
        membership: frozenset[str] | None = None,
    ) -> IgnoreDecision:
        path = self.resolve_target(target)
        relative = path.relative_to(self.workspace_root).as_posix()
        matches = self._matching_rules(relative, snapshot, is_directory=path.is_dir())
        membership_relative = (
            self._lexical_membership_path(target) if membership is not None else None
        )
        return self._decision(path, relative, snapshot, matches, membership, membership_relative)

    def _matching_rules(
        self,
        relative: str,
        snapshot: _BreezySnapshot,
        *,
        is_directory: bool,
    ) -> tuple[_BreezyRule, ...]:
        # Breezy compares each rule with the complete workspace-relative path when the
        # pattern contains a slash or is a regex, and otherwise with the final path component.
        # Native captures show that a nested file exception also reopens its containing nested
        # directory for sibling matching; a top-level directory exception remains exact.
        return tuple(
            rule
            for rule in snapshot.rules
            if rule.matches(relative)
            or rule.opens_exception_scope(relative, is_directory=is_directory)
        )

    def _decision(
        self,
        path: Path,
        relative: str,
        snapshot: _BreezySnapshot,
        matches: tuple[_BreezyRule, ...],
        membership: frozenset[str] | None,
        membership_relative: str | None,
    ) -> IgnoreDecision:
        membership_value: Literal["versioned", "unversioned"] | None = None
        if membership is not None and membership_relative is not None:
            if membership_relative in membership:
                membership_value = "versioned"
            else:
                lexical_path = self.workspace_root / PurePosixPath(membership_relative)
                try:
                    lexical_mode = lexical_path.lstat().st_mode
                except OSError:
                    pass
                else:
                    if stat.S_ISDIR(lexical_mode):
                        pass
                    elif stat.S_ISLNK(lexical_mode) and not lexical_path.exists():
                        # Breezy omits missing tracked symlinks from its versioned listing.
                        pass
                    else:
                        membership_value = "unversioned"
        relative_to_root = path.relative_to(self.root).as_posix()
        baseline = next(
            (
                pattern
                for pattern in self._initial_excludes
                if _path_matches_prefix(relative_to_root, pattern)
            ),
            None,
        )
        diagnostics = tuple(
            rule.diagnostic for rule in snapshot.rules if rule.diagnostic is not None
        )
        if baseline is not None:
            return IgnoreDecision(
                path=path,
                ignored=True,
                scheme=self.scheme,
                source="Breezy walker baseline",
                pattern=baseline,
                scope=".",
                reason="baseline-exclusion",
                discovery_complete=True,
                diagnostics=diagnostics,
                membership=membership_value,
            )
        winning = _winning_rule(matches)
        self._check_membership(path, membership_value)
        if winning is None:
            return IgnoreDecision(
                path=path,
                ignored=False,
                scheme=self.scheme,
                reason="no-matching-rule",
                discovery_complete=True,
                diagnostics=diagnostics,
                membership=membership_value,
            )
        ignored = winning.priority != "exception"
        return IgnoreDecision(
            path=path,
            ignored=ignored,
            scheme=self.scheme,
            source=winning.source,
            pattern=winning.pattern,
            line=winning.line,
            scope=".",
            reason="matched-exception" if winning.priority == "exception" else "matched-rule",
            discovery_complete=True,
            diagnostics=diagnostics,
            membership=membership_value,
        )

    def _can_prune(self, target: Path, decision: IgnoreDecision, snapshot: _BreezySnapshot) -> bool:
        if not decision.ignored:
            return False
        relative = target.relative_to(self.workspace_root).as_posix()
        return not any(
            rule.priority == "exception" and _exception_may_open(relative, rule)
            for rule in snapshot.rules
        )


def _find_workspace_root(root: Path, *, required: bool = True) -> Path:
    """Find the nearest Breezy tree marker at or above ``root``."""
    workspace = next(_enclosing(root, "breezy"), None)
    if workspace is None:
        if not required:
            return root
        raise ValueError(f"no Breezy working tree found at or above policy root: {root}")
    return workspace.root


def _read_rule_file_patterns(path: Path) -> list[tuple[int, str]]:
    """Read non-comment ignore records with their source line numbers."""
    try:
        contents = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise BreezyIgnoreError(
            f"Unable to read Breezy ignore source: {error}",
            operation="read",
            source=str(path),
        ) from error
    return [
        (line_number, pattern)
        for line_number, pattern in enumerate(contents.splitlines(), start=1)
        if pattern and not pattern.startswith("#")
    ]


def _compile_rule_records(
    path: Path,
    patterns: Sequence[tuple[int, str]],
    *,
    native_python_version: tuple[int, int] | None = None,
) -> list[_BreezyRule]:
    """Compile source records while retaining their line numbers and provenance."""
    rules: list[_BreezyRule] = []
    for line_number, pattern in patterns:
        if rule := _compile_rule(
            pattern,
            source=str(path),
            line=line_number,
            native_python_version=native_python_version,
        ):
            rules.append(rule)
    return rules


def _uses_python_314_z_anchor(pattern: str) -> bool:
    """Return whether a Breezy RE rule uses Python 3.14's ``\\z`` anchor."""
    body = pattern
    if body.startswith("!!"):
        body = body[2:]
    elif body.startswith("!"):
        body = body[1:]
    return body.startswith("RE:") and _has_unescaped_z_anchor(body[3:])


def _compile_rule(
    pattern: str,
    *,
    source: str,
    line: int,
    native_python_version: tuple[int, int] | None = None,
) -> _BreezyRule | None:
    """Apply Breezy normalization, compile one rule, and classify its priority."""
    original_pattern = pattern
    # Match Breezy 3.3.24's normalize_pattern order: !!RE is not exempted before
    # the leading priority marker is stripped, so backslashes become separators.
    if not pattern.startswith(("RE:", "!RE:")):
        pattern = _SEPARATOR_RUN.sub("/", pattern)
    if len(pattern) > 1:
        pattern = pattern.rstrip("/")
    priority = "ignore"
    body = pattern
    if body.startswith("!!"):
        priority, body = "strong", body[2:]
    elif body.startswith("!"):
        priority, body = "exception", body[1:]
    if not body:
        return None
    regex = body.startswith("RE:")
    expression_text = body[3:] if regex else body.rstrip("/")
    root_only = not regex and expression_text.startswith("./")
    if root_only:
        expression_text = expression_text[2:]
        root_only = "/" not in expression_text
    exception_scope: re.Pattern[str] | None = None
    if priority == "exception" and "/" in expression_text:
        scope_text = (
            _regex_parent_expression(expression_text)
            if regex
            else expression_text.rsplit("/", 1)[0]
        )
        if scope_text and "/" in scope_text:
            try:
                exception_scope = (
                    _compile_python_regex(
                        f"({scope_text})$",
                        native_python_version=native_python_version,
                    )
                    if regex
                    else re.compile(_glob_to_regex(scope_text))
                )
            except re.error:
                # A valid file rule can have an incomplete regex before its final slash. Leave
                # such syntax to ordinary matching rather than inventing a directory scope.
                exception_scope = None
    diagnostic = None
    try:
        if regex:
            if _NAMED_CAPTURE.search(expression_text):
                expression_text = _NAMED_CAPTURE.sub("(?:", expression_text)
                diagnostic = IgnoreDiagnostic(
                    code="named-regex-capture-normalized",
                    message="Breezy normalizes named capture groups to non-capturing groups.",
                    source=source,
                )
            # Python 3.10 only warned about global flags inside Breezy's capture
            # wrapper, while newer interpreters reject them. Keep parser behavior
            # stable across supported Python versions.
            if _GLOBAL_INLINE_FLAGS.search(expression_text):
                raise re.error("global flags are not at the start of the expression")
            # Breezy wraps regular expressions in a capturing group before
            # compiling them. Keep that wrapper: numeric backreferences are
            # numbered relative to it, including its open group.
            expression = _compile_python_regex(
                f"({expression_text})$",
                native_python_version=native_python_version,
            )
        else:
            expression = re.compile(_glob_to_regex(expression_text))
    except re.error as error:
        raise BreezyIgnoreError(
            f"Invalid Breezy pattern at {source}:{line}: {error}",
            operation="parse",
            source=source,
            line=line,
        ) from error
    return _BreezyRule(
        source=source,
        pattern=original_pattern,
        line=line,
        priority=priority,
        regex=regex,
        root_only=root_only,
        expression=expression,
        exception_scope=exception_scope,
        diagnostic=diagnostic,
    )


def _compile_python_regex(
    expression: str,
    *,
    native_python_version: tuple[int, int] | None,
    local_python_version: tuple[int, int] | None = None,
) -> re.Pattern[str]:
    """Compile regex syntax with the escape support of Breezy's Python runtime."""
    native_version = native_python_version or sys.version_info[:2]
    local_version = local_python_version or sys.version_info[:2]
    if native_version >= (3, 14) and local_version < (3, 14):
        expression = _replace_unescaped_z_anchor(expression)
    elif (
        native_version < (3, 14)
        and local_version >= (3, 14)
        and _has_unescaped_z_anchor(expression)
    ):
        raise re.error("bad escape \\z")
    return re.compile(expression)


def _parse_client_python_version(version_output: str) -> tuple[int, int] | None:
    """Extract Breezy's embedded Python version from ``brz --version`` output."""
    match = _PYTHON_INTERPRETER_VERSION.search(version_output)
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def _has_unescaped_z_anchor(expression: str) -> bool:
    """Return whether ``expression`` contains Python 3.14's unescaped ``\\z`` anchor."""
    index = 0
    while index < len(expression):
        if expression[index] != chr(92):
            index += 1
            continue
        start = index
        while index < len(expression) and expression[index] == chr(92):
            index += 1
        if index < len(expression) and expression[index] == "z" and (index - start) % 2:
            return True
    return False


def _replace_unescaped_z_anchor(expression: str) -> str:
    """Replace only active ``\\z`` anchors, preserving escaped literal backslashes."""
    output: list[str] = []
    index = 0
    while index < len(expression):
        if expression[index] != chr(92):
            output.append(expression[index])
            index += 1
            continue
        start = index
        while index < len(expression) and expression[index] == chr(92):
            index += 1
        slash_count = index - start
        output.append(chr(92) * slash_count)
        if index < len(expression) and expression[index] == "z" and slash_count % 2:
            output[-1] = chr(92) * (slash_count - 1) + r"\Z"
            index += 1
    return "".join(output)


def _regex_parent_expression(expression: str) -> str | None:
    """Return the regex prefix before its last path separator outside a character class."""
    escaped = False
    in_character_class = False
    last_separator = -1
    for index, character in enumerate(expression):
        if escaped:
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == "[":
            in_character_class = True
        elif character == "]":
            in_character_class = False
        elif character == "/" and not in_character_class:
            last_separator = index
    if last_separator < 0:
        return None
    return expression[:last_separator]


def _glob_to_regex(pattern: str) -> str:
    """Compile Breezy path globs; ordinary wildcards cannot cross path separators."""
    segments = pattern.split("/")
    expression = ["^"]
    for index, segment in enumerate(segments):
        if segment == "**" and index < len(segments) - 1:
            expression.append("(?:[^/]+/)*")
            continue
        if segment == "**":
            expression.append(".*")
        else:
            translated = fnmatch.translate(segment)
            expression.append(translated[len("(?s:") : -len(")\\Z")])
        if index < len(segments) - 1 and segment != "**":
            expression.append("/")
    expression.append("$")
    return "".join(expression)


def _winning_rule(matches: tuple[_BreezyRule, ...]) -> _BreezyRule | None:
    """Apply Breezy's priority classes: strong ignore, exception, then regular ignore."""
    strong = next((rule for rule in matches if rule.priority == "strong"), None)
    if strong is not None:
        return strong
    exception = next((rule for rule in matches if rule.priority == "exception"), None)
    if exception is not None:
        return exception
    return next((rule for rule in matches if rule.priority == "ignore"), None)


def _exception_may_open(directory: str, rule: _BreezyRule) -> bool:
    """Conservatively decide if an exception could re-open ``directory`` for descendants."""
    if rule.priority != "exception":
        return False
    if rule.regex:
        return True
    pattern = rule.pattern[1:]
    if pattern.startswith("./"):
        pattern = pattern[2:]
        if "/" not in pattern:
            return False
    if "/" not in pattern:
        return True
    wildcard_positions = [pattern.find(character) for character in "*?[" if character in pattern]
    first_wildcard = min(wildcard_positions) if wildcard_positions else len(pattern)
    literal_prefix = pattern[:first_wildcard].rstrip("/")
    if not literal_prefix:
        return True
    return (
        literal_prefix == directory
        or literal_prefix.startswith(directory + "/")
        or directory.startswith(literal_prefix + "/")
    )


def _path_prefixes(path: str) -> tuple[str, ...]:
    """Return a workspace-relative path and each ancestor directory, most specific first."""
    parts = path.split("/")
    return tuple("/".join(parts[:index]) for index in range(len(parts), 0, -1))


def _path_matches_prefix(path: str, pattern: str) -> bool:
    """Match a baseline exclusion against the target or one of its ancestors."""
    expression = re.compile(_glob_to_regex(pattern))
    return any(expression.fullmatch(item) is not None for item in _path_prefixes(path))


class BreezyPortablePolicy(BreezyIgnorePolicy):
    """Match Breezy rule files with Breezy 3.3 defaults and the host regex engine."""

    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        scheme="breezy",
        configuration="none",
        case_matching="pattern",
        provenance="line",
        workspace_required=False,
        membership="none",
    )

    def __init__(
        self,
        root: PathInput,
        *,
        environment: Mapping[str, str] | None = None,
        global_ignore_file: PathInput | None = None,
        initial_excludes: Sequence[str] = (_WORKSPACE_MARKER,),
    ) -> None:
        super().__init__(
            root,
            environment=environment,
            global_ignore_file=global_ignore_file,
            initial_excludes=initial_excludes,
        )

    def _load_default_patterns(self) -> tuple[str, ...]:
        return (
            "*.a",
            "*.o",
            "*.py[co]",
            "*.so",
            "*.sw[nop]",
            "*~",
            ".#*",
            "[#]*#",
            "__pycache__",
            "bzr-orphans",
        )

    def _load_client_python_version(self) -> tuple[int, int]:
        return sys.version_info.major, sys.version_info.minor
