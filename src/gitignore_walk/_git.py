"""Opt-in Git-native policy, without a second implementation of Git config."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Container, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import islice
from math import isfinite
from os import fsencode, fspath
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from sys import getfilesystemencoding
from typing import Final

from ._configuration import DEFAULT_INITIAL_EXCLUDES, git_environment
from ._ignore_file import match_gitignore_file
from ._paths import PathInput, as_path
from ._policy import (
    GitIgnoreDecision,
    IgnorePolicy,
    decision_from_match,
    validate_batch_size,
    validate_targets,
)
from .errors import GitIgnoreError


def _decode_git_output(data: bytes) -> str:
    # Windows' os.fsdecode uses surrogatepass; Git may return arbitrary ignore-file
    # bytes. Preserve those bytes in provenance without failing unrelated decisions.
    return data.decode(getfilesystemencoding(), errors="surrogateescape")


@dataclass(frozen=True, slots=True, kw_only=True)
class _PendingQuery:
    index: int
    path: Path
    encoded_name: bytes


class GitStandardPolicy(IgnorePolicy):
    """Use Git's configured excludes and matching implementation explicitly.

    Requires Git and the root of a non-bare worktree. Global/system/local/worktree
    configuration, includes, XDG defaults, .git/info/exclude and repository ignore
    files are resolved by Git itself. Uses ``--no-index``: rules are evaluated even
    for tracked files. This is an ignore-policy query, not a prediction of what
    Git will commit.

    ``environment`` is a complete subprocess environment, not an overlay. Omit it
    to copy the current environment at construction. Repository-selection variables
    are removed; Git configuration and HOME/XDG variables remain effective.
    Nonempty Git diagnostics raise an error. Captured output is withheld because Git
    may echo sensitive configuration values. The hard
    ``initial_excludes`` baseline defaults to ``(".git",)`` and is evaluated before invoking Git.

    Attributes:
        git_executable: Executable name or path used to invoke Git.
        timeout: Maximum duration in seconds for each Git subprocess.
    """

    def __init__(
        self,
        root: PathInput,
        *,
        initial_excludes: Iterable[str] = DEFAULT_INITIAL_EXCLUDES,
        git_executable: PathInput = "git",
        environment: Mapping[str, str] | None = None,
        timeout: float = 30.0,
    ) -> None:
        """Create a Git-backed policy with explicit subprocess and timeout settings."""
        super().__init__(root, initial_excludes=initial_excludes)
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        self.git_executable: str = fspath(git_executable)
        self.timeout: float = timeout
        self._environment: Final[Mapping[str, str]] = git_environment(environment)
        result = self._run(("rev-parse", "--show-toplevel"), accepted=(0,))
        worktree = Path(_decode_git_output(result.stdout.removesuffix(b"\n"))).resolve()
        if worktree != self.root:
            raise ValueError(
                f"GitStandardPolicy root must be the Git worktree root {worktree}. "
                f"Use walker.iter_files(top={str(self.root)!r}) for this subtree."
            )

    def resolve_target(self, target: PathInput) -> Path:
        """Keep Git's pathname identity; never traverse an intermediate symlink."""
        target_path = as_path(target).expanduser()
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

    def explain(self, target: PathInput) -> GitIgnoreDecision:
        """Explain one path, invoking Git unless a baseline rule excludes it."""
        return self.explain_many((target,))[0]

    def explain_many(
        self,
        targets: Iterable[PathInput],
    ) -> list[GitIgnoreDecision]:
        """Explain an ordered batch in at most one Git process using NUL-safe input/output.

        This does not freeze the filesystem. A later batch sees changed ignore files.
        Caller baseline exclusions remain authoritative.
        """
        validate_targets(targets)
        decisions: dict[int, GitIgnoreDecision] = {}
        pending: list[_PendingQuery] = []
        for index, target in enumerate(targets):
            path = self.resolve_target(target)
            name = path.relative_to(self.root).as_posix()
            baseline = match_gitignore_file(
                self._initial_excludes, name, is_directory=not path.is_symlink() and path.is_dir()
            )
            if baseline is not None and baseline.ignored:
                decisions[index] = decision_from_match(path=path, match=baseline)
                continue
            # Git parses leading colons as pathspec magic even with --literal-pathspecs.
            encoded = fsencode("./" + name if name.startswith(":") else name)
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
                path=self.root,
            )
        for batch_index, query in enumerate(pending):
            path = query.path
            source, line, pattern, echoed = fields[batch_index * 4 : batch_index * 4 + 4]
            if echoed != query.encoded_name:
                raise GitIgnoreError(
                    "Git returned an unexpected check-ignore path",
                    operation=arguments[0],
                    path=path,
                )
            if source:
                try:
                    line_number = int(line)
                except ValueError as error:
                    raise GitIgnoreError(
                        "Git returned an invalid ignore line number",
                        operation=arguments[0],
                        path=path,
                    ) from error
                if line_number < 1 or not pattern:
                    raise GitIgnoreError(
                        "Git returned invalid ignore provenance",
                        operation=arguments[0],
                        path=path,
                    )
                decision = GitIgnoreDecision(
                    path=path,
                    ignored=not pattern.startswith(b"!"),
                    source=_decode_git_output(source),
                    pattern=_decode_git_output(pattern),
                    line=line_number,
                )
            elif line or pattern:
                raise GitIgnoreError(
                    "Git returned incomplete ignore provenance", operation=arguments[0], path=path
                )
            else:
                decision = GitIgnoreDecision(path=path, ignored=False)
            decisions[query.index] = decision
        return [decisions[index] for index in range(len(decisions))]

    def iter_explain(
        self, targets: Iterable[PathInput], *, batch_size: int = 256
    ) -> Iterator[GitIgnoreDecision]:
        """Query bounded batches lazily; each batch observes Git's current rules."""
        validate_targets(targets)
        validate_batch_size(batch_size)
        iterator = iter(targets)
        while batch := list(islice(iterator, batch_size)):
            yield from self.explain_many(batch)

    def _run(
        self,
        arguments: Sequence[str],
        *,
        accepted: Container[int],
        data: bytes | None = None,
    ) -> CompletedProcess[bytes]:
        try:
            result = subprocess.run(
                [self.git_executable, "-C", fspath(self.root), *arguments],
                input=data,
                capture_output=True,
                env=self._environment,
                timeout=self.timeout,
                check=False,
            )
        except (OSError, TimeoutExpired) as error:
            if isinstance(error, TimeoutExpired):
                # Keep the original cause without propagating captured configuration data.
                error.output = error.stderr = None
            raise GitIgnoreError(
                f"unable to execute Git ignore policy: {error}",
                operation=arguments[0],
                path=self.root,
            ) from error
        if result.returncode not in accepted or result.stderr:
            # Git can echo configuration values, including credentials, in diagnostics.
            detail = f"exit status {result.returncode}"
            if result.stderr:
                detail += ", Git wrote to stderr (output withheld)"
            raise GitIgnoreError(
                f"Git ignore policy failed during {arguments[0]}: {detail}",
                operation=arguments[0],
                path=self.root,
            )
        return result
