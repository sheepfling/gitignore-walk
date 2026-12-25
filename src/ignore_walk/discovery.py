"""Find enclosing workspace markers without loading policies or running clients."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Final, Literal, TypeAlias

from ._paths import PathInput

__all__ = [
    "WORKSPACE_MARKER_NAMES",
    "Workspace",
    "WorkspaceDiscoveryError",
    "WorkspaceScheme",
    "discover_workspace",
    "discover_workspaces",
]

WorkspaceScheme: TypeAlias = Literal[
    "breezy", "darcs", "fossil", "git", "jujutsu", "mercurial", "perforce", "sapling", "subversion"
]

PERFORCE_IGNORE_FILES: Final = (".p4ignore", "p4ignore.txt")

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


WORKSPACE_MARKER_NAMES: Final[frozenset[str]] = frozenset(
    name for names in _MARKERS.values() for name in names
)


@dataclass(frozen=True, slots=True, kw_only=True)
class Workspace:
    """A local marker suggesting a workspace, without verifying its contents."""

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


def discover_workspaces(root: PathInput = ".") -> list[Workspace]:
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


class WorkspaceDiscoveryError(ValueError):
    """No unique scheme was found for root. Candidates lists tied markers, if any."""

    def __init__(self, root: Path, candidates: tuple[Workspace, ...]) -> None:
        """Record the requested directory and conflicting workspaces."""
        self.root: Final[Path] = root
        self.candidates: Final[tuple[Workspace, ...]] = candidates
        names = ", ".join(w.scheme for w in candidates)
        reason = f"Ambiguous workspace ({names})" if candidates else "No workspace found"
        super().__init__(f"{reason} for {root}. Choose an explicit policy mode.")


def discover_workspace(root: PathInput = ".") -> Workspace:
    """Select the nearest workspace without invoking a client.

    Jujutsu and Sapling take precedence over colocated Git metadata. In the
    absence of metadata, a conventional Perforce ignore file is a local hint.

    Raises:
        WorkspaceDiscoveryError: No scheme or multiple unrelated schemes were found.
        ValueError: The supplied root is not a directory.
    """
    directory = Path(root).expanduser().resolve()
    markers = discover_workspaces(directory)
    if not markers:
        for parent in (directory, *directory.parents):
            for name in PERFORCE_IGNORE_FILES:
                marker = parent / name
                if marker.is_file():
                    return Workspace(scheme="perforce", marker=marker)
        raise WorkspaceDiscoveryError(directory, ())
    nearest = [w for w in markers if w.root == markers[0].root]
    if any(w.scheme in {"jujutsu", "sapling"} for w in nearest):
        nearest = [w for w in nearest if w.scheme != "git"]
    if len(nearest) != 1:
        raise WorkspaceDiscoveryError(directory, tuple(nearest))
    return nearest[0]
