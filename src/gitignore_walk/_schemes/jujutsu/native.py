"""Client-backed Jujutsu evaluation."""

import os
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import ClassVar

from ..._execution import Evaluate, NativePolicy, native_capabilities
from ..._paths import PathInput
from ...capabilities import BackendCapabilities
from ...runtime import PolicyRuntime
from .errors import JujutsuIgnoreError
from .policy import JUJUTSU_CLIENT


class JujutsuNativePolicy(NativePolicy):
    """Evaluate ignore files with an isolated Jujutsu snapshot."""

    capabilities: ClassVar[BackendCapabilities] = native_capabilities(
        "jujutsu",
        JUJUTSU_CLIENT,
        "Evaluate ignore files with an isolated Jujutsu snapshot",
        candidates=True,
    )
    _workspace_schemes = ("jujutsu",)
    _error = JujutsuIgnoreError

    def _program(self, runtime: PolicyRuntime) -> PathInput:
        return runtime.jujutsu_executable

    def _excluded(self, path: Path) -> bool:
        return path.is_relative_to(self.workspace_root / ".git") or super()._excluded(path)

    def _snapshot(self) -> Evaluate:
        # A normal jj query snapshots the user's working copy. Only let it
        # snapshot disposable placeholders and ignore sources, never user data.
        with TemporaryDirectory(prefix="jj-ignore-") as temp:
            tree = Path(temp).resolve()
            self._run("git", "init", "--colocate", cwd=tree)
            if not (tree / ".jj").is_dir():
                raise self._error("Missing temporary Jujutsu workspace", operation="init")
            paths: set[Path] = set()

            def fail(error: OSError) -> None:
                raise error

            # Retain ancestor rules for a subdirectory scan without reading siblings.
            for parent in self.root.parents if self.root != self.workspace_root else ():
                ancestor = parent / ".gitignore"
                if ancestor.is_file() and not ancestor.is_symlink():
                    target = tree / ancestor.relative_to(self.workspace_root)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    copyfile(ancestor, target)
                if parent == self.workspace_root:
                    break
            for folder, dirs, files in os.walk(self.root, onerror=fail):
                directory = Path(folder)
                dirs[:] = [
                    d
                    for d in dirs
                    if d.casefold() not in (".git", ".jj")
                    and directory / d != tree
                    and not (directory / d).is_symlink()
                    and not (directory / d / ".jj").exists()
                ]
                relative = directory.relative_to(self.workspace_root)
                (tree / relative).mkdir(parents=True, exist_ok=True)
                for name in files:
                    source = directory / name
                    if (
                        name.casefold() in (".jj", ".git")
                        or source.is_symlink()
                        or not source.is_file()
                    ):
                        continue
                    target = tree / relative / name
                    if name == ".gitignore":
                        copyfile(source, target)
                    else:
                        target.touch()
                    paths.add(relative / name)
            exclude = self.workspace_root / ".git/info/exclude"
            if (
                exclude.is_file()
                and not exclude.is_symlink()
                and exclude.resolve().is_relative_to(self.workspace_root)
            ):
                destination = tree / ".git/info/exclude"
                destination.parent.mkdir(parents=True, exist_ok=True)
                copyfile(exclude, destination)
            output = self._run("file", "list", "-T", r'path ++ "\0"', cwd=tree)
            if output and not output.endswith(b"\0"):
                raise self._error("Incomplete Jujutsu file list", operation="file")
            visible = {Path(os.fsdecode(item)) for item in output.split(b"\0") if item}
        return self._inventory(self.workspace_root / name for name in paths - visible)
