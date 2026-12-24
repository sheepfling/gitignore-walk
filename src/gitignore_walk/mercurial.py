"""Mercurial ignore policies and configuration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Literal

from ._paths import PathInput
from ._schemes.mercurial import MercurialIgnoreError, MercurialIgnorePolicy
from ._schemes.mercurial.policy import MERCURIAL_CLIENT
from .capabilities import BackendCapabilities

__all__ = [
    "MercurialIgnoreError",
    "MercurialIgnorePolicy",
    "MercurialPolicyConfig",
    "MercurialPolicySelection",
]


@dataclass(frozen=True, slots=True)
class MercurialPolicyConfig:
    """Request portable evaluation of Mercurial ignore rules.

    Attributes:
        ignore_files: Additional ignore files, such as files configured with Mercurial's
            ``ui.ignore`` setting. Relative paths are resolved from the Mercurial workspace root.
        read_client_config: Ask ``hg config`` to discover the effective ``ui.ignore`` files.
        hg_executable: Mercurial executable used for config discovery and membership queries.
        environment: Complete environment for Mercurial queries, or the current environment.
        timeout: Maximum duration in seconds for each Mercurial client query.
        initial_excludes: Walker baseline exclusions, defaulting to Mercurial's ``.hg`` metadata.
        membership_aware: Query native status to report known versioned or unversioned paths.
    """

    capabilities: ClassVar[BackendCapabilities] = MercurialIgnorePolicy.capabilities
    mode: Literal["mercurial"] = field(default="mercurial", init=False)
    ignore_files: Sequence[PathInput] = ()
    read_client_config: bool = False
    hg_executable: PathInput = MERCURIAL_CLIENT.command
    environment: Mapping[str, str] | None = field(default=None, repr=False)
    timeout: float = 30.0
    initial_excludes: Sequence[str] = (".hg",)
    membership_aware: bool = False

    def select(self, root: PathInput) -> MercurialPolicySelection:
        """Resolve the policy once for this working tree."""
        return MercurialPolicySelection(
            policy=MercurialIgnorePolicy(
                root,
                ignore_files=self.ignore_files,
                read_client_config=self.read_client_config,
                hg_executable=self.hg_executable,
                environment=self.environment,
                timeout=self.timeout,
                initial_excludes=self.initial_excludes,
                membership_aware=self.membership_aware,
            )
        )


@dataclass(frozen=True, slots=True)
class MercurialPolicySelection:
    """Selection of the portable Mercurial ignore evaluator.

    Attributes:
        mode: Always ``"mercurial"`` for this scheme selection.
        backend: The Python implementation of Mercurial ignore semantics.
        policy: Policy used for queries and traversal.
        fallback_reason: Always ``None``; there is no cross-scheme fallback.
    """

    mode: Literal["mercurial"] = field(default="mercurial", init=False)
    backend: Literal["mercurial-python"] = field(default="mercurial-python", init=False)
    policy: MercurialIgnorePolicy
    fallback_reason: None = field(default=None, init=False)
