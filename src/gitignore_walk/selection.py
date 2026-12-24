"""Discriminated unions for applications that accept every built-in scheme.

Import individual scheme modules and call config.select(root) for isolated use.
"""

from __future__ import annotations

from typing import TypeAlias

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

__all__ = ["PolicyConfig", "PolicySelection"]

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
