"""Discriminated unions for applications that accept every built-in scheme.

Import individual scheme modules and call config.select(root) for isolated use.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Final, TypeAlias

from pydantic import ConfigDict, Field, TypeAdapter

from ._execution import BackendSelection
from .breezy import BreezyExecutionConfig, BreezyPolicyConfig, BreezyPolicySelection
from .darcs import DarcsExecutionConfig, DarcsPolicyConfig, DarcsPolicySelection
from .fossil import FossilExecutionConfig, FossilPolicyConfig, FossilPolicySelection
from .git import (
    GitNativePolicyConfig,
    GitNativePolicySelection,
    GitPortablePolicyConfig,
    GitPortablePolicySelection,
    GitPreferNativePolicyConfig,
)
from .jujutsu import JujutsuExecutionConfig, JujutsuPolicyConfig, JujutsuPolicySelection
from .mercurial import MercurialExecutionConfig, MercurialPolicyConfig, MercurialPolicySelection
from .perforce import PerforceExecutionConfig, PerforcePolicyConfig, PerforcePolicySelection
from .sapling import SaplingExecutionConfig, SaplingPolicyConfig, SaplingPolicySelection
from .subversion import SubversionExecutionConfig, SubversionPolicyConfig, SubversionPolicySelection

__all__ = [
    "BackendSelection",
    "PolicyConfig",
    "PolicySelection",
    "dump_policy_config",
    "load_policy_config",
]

ConfigVariants: TypeAlias = (
    GitPortablePolicyConfig
    | GitNativePolicyConfig
    | GitPreferNativePolicyConfig
    | MercurialPolicyConfig
    | MercurialExecutionConfig
    | PerforcePolicyConfig
    | PerforceExecutionConfig
    | SubversionPolicyConfig
    | SubversionExecutionConfig
    | FossilPolicyConfig
    | FossilExecutionConfig
    | BreezyPolicyConfig
    | BreezyExecutionConfig
    | DarcsPolicyConfig
    | DarcsExecutionConfig
    | SaplingPolicyConfig
    | SaplingExecutionConfig
    | JujutsuPolicyConfig
    | JujutsuExecutionConfig
)


PolicyConfig: TypeAlias = Annotated[ConfigVariants, Field(discriminator="mode")]

PolicySelection: TypeAlias = (
    BackendSelection
    | GitPortablePolicySelection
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
