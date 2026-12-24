"""Breezy ignore policies and configuration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Literal

from ._paths import PathInput
from ._schemes.breezy import BreezyIgnoreError, BreezyIgnorePolicy
from ._schemes.breezy.policy import BREEZY_CLIENT
from .capabilities import BackendCapabilities

__all__ = ["BreezyIgnoreError", "BreezyIgnorePolicy", "BreezyPolicyConfig", "BreezyPolicySelection"]


@dataclass(frozen=True, slots=True)
class BreezyPolicyConfig:
    """Request Breezy's native default and working-tree ignore rules.

    Attributes:
        brz_executable: Breezy client used to query built-in default rules.
        environment: Optional complete environment passed to Breezy and used to locate global
            ignore configuration. Include PATH when ``brz_executable`` is not absolute.
        global_ignore_file: Optional explicit user ignore file overriding standard discovery.
        timeout: Maximum duration for each native Breezy query.
        membership_aware: Query Breezy's versioned-file listing for known file membership.
        initial_excludes: Walker baseline exclusions, defaulting to Breezy's ``.bzr`` metadata.
    """

    capabilities: ClassVar[BackendCapabilities] = BreezyIgnorePolicy.capabilities
    mode: Literal["breezy"] = field(default="breezy", init=False)
    brz_executable: PathInput = BREEZY_CLIENT.command
    environment: Mapping[str, str] | None = field(default=None, repr=False)
    global_ignore_file: PathInput | None = None
    timeout: float = 30.0
    membership_aware: bool = False
    initial_excludes: Sequence[str] = (".bzr",)

    def select(self, root: PathInput) -> BreezyPolicySelection:
        """Resolve the policy once for this working tree."""
        return BreezyPolicySelection(
            policy=BreezyIgnorePolicy(
                root,
                brz_executable=self.brz_executable,
                environment=self.environment,
                global_ignore_file=self.global_ignore_file,
                timeout=self.timeout,
                membership_aware=self.membership_aware,
                initial_excludes=self.initial_excludes,
            )
        )


@dataclass(frozen=True, slots=True)
class BreezyPolicySelection:
    """Selection of the Breezy native-default and local-rule policy."""

    mode: Literal["breezy"] = field(default="breezy", init=False)
    backend: Literal["breezy-native-defaults"] = field(default="breezy-native-defaults", init=False)
    policy: BreezyIgnorePolicy
    fallback_reason: None = field(default=None, init=False)
