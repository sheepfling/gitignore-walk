"""Mercurial ignore policies and configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from ._config import (
    IgnoreFiles,
    InitialExcludes,
    MembershipAware,
    PolicyModel,
    Timeout,
)
from ._paths import PathInput
from ._schemes.mercurial import MercurialIgnoreError, MercurialIgnorePolicy
from .capabilities import BackendCapabilities
from .runtime import DEFAULT_RUNTIME, PolicyRuntime

__all__ = [
    "MercurialIgnoreError",
    "MercurialIgnorePolicy",
    "MercurialPolicyConfig",
    "MercurialPolicySelection",
]


class MercurialPolicyConfig(PolicyModel):
    """Request portable evaluation of Mercurial ignore rules."""

    capabilities: ClassVar[BackendCapabilities] = MercurialIgnorePolicy.capabilities
    mode: Annotated[
        Literal["mercurial"],
        Field(description="Select this ignore policy by its stable mode name."),
    ] = "mercurial"
    ignore_files: Annotated[
        IgnoreFiles, Field(description="Additional ignore files in evaluation order.")
    ] = ()
    read_client_config: Annotated[
        bool, Field(description="Read effective ignore settings from the native client.")
    ] = False
    timeout: Timeout = 30.0
    initial_excludes: InitialExcludes = (".hg",)
    membership_aware: MembershipAware = False

    def select(
        self, root: PathInput, *, runtime: PolicyRuntime = DEFAULT_RUNTIME
    ) -> MercurialPolicySelection:
        """Resolve the policy once for this working tree."""
        return MercurialPolicySelection(
            policy=MercurialIgnorePolicy(
                root,
                ignore_files=self.ignore_files,
                read_client_config=self.read_client_config,
                hg_executable=runtime.hg_executable,
                environment=runtime.environment,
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
