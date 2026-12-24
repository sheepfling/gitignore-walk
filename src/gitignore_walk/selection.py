"""Optional exhaustive selection across all built-in schemes.

Import individual scheme modules and call config.select(root) for isolated use.
"""

from __future__ import annotations

from typing import TypeAlias, overload

from ._paths import PathInput
from .breezy import BreezyPolicyConfig, BreezyPolicySelection
from .darcs import DarcsPolicyConfig, DarcsPolicySelection
from .fossil import FossilPolicyConfig, FossilPolicySelection
from .git import (
    GitNativePolicyConfig,
    GitNativePolicySelection,
    GitPortablePolicyConfig,
    GitPortablePolicySelection,
    GitPreferNativePolicyConfig,
)
from .jujutsu import JujutsuPolicyConfig, JujutsuPolicySelection
from .mercurial import MercurialPolicyConfig, MercurialPolicySelection
from .perforce import PerforcePolicyConfig, PerforcePolicySelection
from .sapling import SaplingPolicyConfig, SaplingPolicySelection
from .subversion import SubversionPolicyConfig, SubversionPolicySelection

__all__ = ["PolicyConfig", "PolicySelection", "select_policy"]

#: Discriminated configuration union accepted by :func:`select_policy`.
PolicyConfig: TypeAlias = (
    GitPortablePolicyConfig
    | GitNativePolicyConfig
    | GitPreferNativePolicyConfig
    | MercurialPolicyConfig
    | PerforcePolicyConfig
    | SubversionPolicyConfig
    | FossilPolicyConfig
    | BreezyPolicyConfig
    | DarcsPolicyConfig
    | SaplingPolicyConfig
    | JujutsuPolicyConfig
)


PolicySelection: TypeAlias = (
    GitPortablePolicySelection
    | GitNativePolicySelection
    | MercurialPolicySelection
    | PerforcePolicySelection
    | SubversionPolicySelection
    | FossilPolicySelection
    | BreezyPolicySelection
    | DarcsPolicySelection
    | SaplingPolicySelection
    | JujutsuPolicySelection
)


@overload
def select_policy(
    root: PathInput, config: GitPortablePolicyConfig
) -> GitPortablePolicySelection: ...


@overload
def select_policy(root: PathInput, config: GitNativePolicyConfig) -> GitNativePolicySelection: ...


@overload
def select_policy(
    root: PathInput, config: GitPreferNativePolicyConfig
) -> GitNativePolicySelection | GitPortablePolicySelection: ...


@overload
def select_policy(root: PathInput, config: MercurialPolicyConfig) -> MercurialPolicySelection: ...


@overload
def select_policy(root: PathInput, config: PerforcePolicyConfig) -> PerforcePolicySelection: ...


@overload
def select_policy(root: PathInput, config: SubversionPolicyConfig) -> SubversionPolicySelection: ...


@overload
def select_policy(root: PathInput, config: FossilPolicyConfig) -> FossilPolicySelection: ...


@overload
def select_policy(root: PathInput, config: BreezyPolicyConfig) -> BreezyPolicySelection: ...


@overload
def select_policy(root: PathInput, config: DarcsPolicyConfig) -> DarcsPolicySelection: ...


@overload
def select_policy(root: PathInput, config: SaplingPolicyConfig) -> SaplingPolicySelection: ...


@overload
def select_policy(root: PathInput, config: JujutsuPolicyConfig) -> JujutsuPolicySelection: ...


@overload
def select_policy(root: PathInput, config: PolicyConfig) -> PolicySelection: ...


def select_policy(root: PathInput, config: object) -> PolicySelection:
    """Resolve one policy eagerly from a tagged config; never switch during a walk.

    Inspect the returned ``backend`` and ``fallback_reason`` to see whether prefer-Git selected
    the portable fallback. ``GitPreferNativePolicyConfig`` falls back only when Git's executable is
    confirmed absent.
    Permissions, timeouts, invalid repositories, malformed configuration, missing
    interpreters/loaders, and later subprocess failures remain errors. The returned
    selection keeps the requested ``mode`` distinct from the resolved ``backend``.
    """
    if not isinstance(config, PolicyConfig):
        raise TypeError(f"unsupported policy configuration: {type(config).__name__}")
    return config.select(root)
