"""Find enclosing workspace markers without loading policies or running clients."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Final, Literal, TypeAlias

from ._paths import PathInput

__all__ = ["Workspace", "WorkspaceScheme", "discover_workspaces"]

WorkspaceScheme: TypeAlias = Literal[
    "breezy", "darcs", "fossil", "git", "jujutsu", "mercurial", "sapling", "subversion"
]

_MARKERS: Final[Mapping[WorkspaceScheme, tuple[str, ...]]] = MappingProxyType(
    {
        "breezy": (".bzr",),
        "darcs": ("_darcs",),
        "fossil": (".fslckout", "_FOSSIL_"),
        "git": (".git",),
        "jujutsu": (".jj",),
        "mercurial": (".hg",),
        "sapling": (".sl",),
        "subversion": (".svn",),
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class Workspace:
    """A local metadata marker suggesting a workspace, without verifying its contents."""

    scheme: WorkspaceScheme
    marker: Path

    @property
    def root(self) -> Path:
        """Return the directory containing the marker."""
        return self.marker.parent


def _enclosing(root: Path, *schemes: WorkspaceScheme) -> Iterator[Workspace]:
    for directory in (root, *root.parents):
        for scheme in schemes:
            for name in _MARKERS[scheme]:
                marker = directory / name
                if scheme in ("jujutsu", "subversion", "darcs"):
                    found = marker.is_dir()
                else:
                    found = marker.exists()
                if found:
                    yield Workspace(scheme=scheme, marker=marker)
                    break


def discover_workspaces(root: PathInput) -> list[Workspace]:
    """List markers from this directory to the filesystem root, nearest first.

    Colocated markers are returned in scheme order with no selection preference.
    A Git marker alone cannot identify Sapling. Perforce has no mandatory local
    marker. Ignore files alone do not establish a workspace.

    Raises:
        ValueError: The supplied root is not a directory.
    """
    directory = Path(root).expanduser().resolve()
    if not directory.is_dir():
        raise ValueError(f"workspace discovery requires a directory: {directory}")
    return list(_enclosing(directory, *_MARKERS))
