"""Discriminated unions for applications that accept every built-in scheme.

Import individual scheme modules and call config.select(root) for isolated use.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Final, TypeAlias

from pydantic import ConfigDict, Field, TypeAdapter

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

__all__ = ["PolicyConfig", "PolicySelection", "dump_policy_config", "load_policy_config"]

ConfigVariants: TypeAlias = (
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


PolicyConfig: TypeAlias = Annotated[ConfigVariants, Field(discriminator="mode")]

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


_ADAPTER: Final[TypeAdapter[PolicyConfig]] = TypeAdapter(
    PolicyConfig, config=ConfigDict(hide_input_in_errors=True)
)


def load_policy_config(data: Mapping[str, object]) -> PolicyConfig:
    """Validate a decoded configuration table with an explicit mode.

    Raises:
        pydantic.ValidationError: The mode or its settings are invalid.
    """
    return _ADAPTER.validate_python(data if isinstance(data, dict) else dict(data))


def dump_policy_config(config: PolicyConfig) -> dict[str, object]:
    """Return JSON-compatible settings with hyphenated keys and omitted nulls."""
    return config.model_dump(mode="json", by_alias=True, exclude_none=True)
