"""Trusted execution settings supplied by the host application."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Final

from ._paths import PathInput

__all__ = ["PolicyRuntime"]


@dataclass(frozen=True, slots=True, kw_only=True)
class PolicyRuntime:
    """Select client programs and optionally replace the complete process environment.

    Environment values are snapshotted at construction and omitted from repr.
    Set allow_network to authorize connected Perforce features. This switch
    does not sandbox native programs or their own configuration.
    """

    environment: Mapping[str, str] | None = field(default=None, repr=False)
    allow_network: bool = False
    brz_executable: PathInput = "brz"
    darcs_executable: PathInput = "darcs"
    fossil_executable: PathInput = "fossil"
    git_executable: PathInput = "git"
    jujutsu_executable: PathInput = "jj"
    hg_executable: PathInput = "hg"
    p4_executable: PathInput = "p4"
    sapling_executable: PathInput = "sl"
    svn_executable: PathInput = "svn"

    def __post_init__(self) -> None:
        if self.environment is not None:
            object.__setattr__(self, "environment", MappingProxyType(dict(self.environment)))


DEFAULT_RUNTIME: Final = PolicyRuntime()
