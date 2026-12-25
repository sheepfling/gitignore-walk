"""Evaluate ignore rules and walk working trees with explicit version control policies."""

from ._paths import PathInput
from ._policy import (
    IgnoreDecision,
    IgnoreDiagnostic,
    IgnorePolicy,
    IgnoreTrace,
    IgnoreTraceMatch,
    IgnoreWalkEntry,
    TrackingSelection,
)
from ._walker import IgnoreWalker, WalkSelection
from .errors import IgnoreError

__all__ = [
    "IgnoreDecision",
    "IgnoreDiagnostic",
    "IgnoreError",
    "IgnorePolicy",
    "IgnoreTrace",
    "IgnoreTraceMatch",
    "IgnoreWalkEntry",
    "IgnoreWalker",
    "PathInput",
    "TrackingSelection",
    "WalkSelection",
]
