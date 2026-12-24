"""Validation shared by the individual policy configuration models."""

from collections.abc import Sequence
from os import PathLike, fspath
from typing import Annotated, ClassVar, TypeAlias

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from ._paths import PathInput


def _alias(name: str) -> str:
    return name.replace("_", "-")


def _text_path(value: PathInput | PathLike[bytes]) -> str:
    path = fspath(value)
    if isinstance(path, bytes):
        raise ValueError("A configuration path must resolve to text")
    return path


class PolicyModel(BaseModel):
    """Apply the same input and serialization conventions across schemes."""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        alias_generator=_alias,
        populate_by_name=True,
        extra="forbid",
        frozen=True,
        validate_default=True,
        strict=True,
        allow_inf_nan=False,
        hide_input_in_errors=True,
    )


Timeout: TypeAlias = Annotated[
    float, Field(gt=0, description="Maximum seconds per native client invocation.")
]
Patterns: TypeAlias = Annotated[Sequence[str], AfterValidator(tuple)]
ConfigPath: TypeAlias = Annotated[PathInput, AfterValidator(_text_path)]
IgnoreFiles: TypeAlias = Annotated[Sequence[ConfigPath], AfterValidator(tuple)]
MembershipAware: TypeAlias = Annotated[
    bool, Field(description="Query the native client for versioned file membership.")
]
InitialExcludes: TypeAlias = Annotated[
    Patterns, Field(description="Baseline exclusions applied before workspace ignore rules.")
]
