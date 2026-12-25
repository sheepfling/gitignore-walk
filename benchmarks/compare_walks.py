"""Compare complete walks in disposable workspaces with the same file layout."""

import argparse
import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from random import Random
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from typing import Final, get_args

from ignore_walk import IgnoreWalker
from ignore_walk.discovery import WorkspaceScheme
from ignore_walk.git import GitNativePolicy
from ignore_walk.runtime import PolicyRuntime
from ignore_walk.selection import discover_policy, load_policy_config
from tests.oracles.perforce.workspace import perforce_workspace

_SCHEMES: Final = get_args(WorkspaceScheme)


@contextmanager
def _runtime(home: Path, scheme: str) -> Iterator[PolicyRuntime]:
    if scheme == "perforce":
        with perforce_workspace(home) as client:
            yield PolicyRuntime(
                environment={**client.environment, "P4IGNORE": ".p4ignore"}, allow_network=True
            )
        return
    env = dict(
        os.environ,
        HOME=str(home),
        USERPROFILE=str(home),
        XDG_CONFIG_HOME=str(home / "config"),
        HGRCPATH="",
        HGPLAIN="1",
        GIT_CONFIG_NOSYSTEM="1",
    )
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "PWD"):
        env.pop(key, None)

    yield PolicyRuntime(environment=env)


def _populate(
    root: Path, scheme: str, runtime: PolicyRuntime, directories: int, pairs: int, overlap: bool
) -> set[Path]:
    def run(*args: str) -> None:
        subprocess.run(
            args,
            cwd=root,
            env=runtime.environment,
            stdout=subprocess.DEVNULL,
            check=True,
            timeout=30,
        )

    home = root.parent
    root.mkdir(exist_ok=True)
    client = {"mercurial": "hg", "subversion": "svn", "breezy": "brz", "sapling": "sl"}.get(
        scheme, scheme
    )
    if scheme == "subversion":
        run("svnadmin", "create", str(home / "repo"))
        run("svn", "checkout", (home / "repo").as_uri(), ".")
    elif scheme == "fossil":
        run("fossil", "init", str(home / "repo"))
        run("fossil", "open", str(home / "repo"))
    elif scheme == "jujutsu":
        run("jj", "git", "init", "--colocate")
    elif scheme == "git":
        run("git", "init", "-b", "master")
    elif scheme != "perforce":
        run(client, "init")
    folders = [root / "data" / str(i) for i in range(directories)]
    expected: set[Path] = set()
    for folder in folders:
        folder.mkdir(parents=True)
        tracked = folder / ("tracked.tmp" if overlap else "tracked.md")
        tracked.write_text("tracked\n", encoding="utf-8")
        expected.add(tracked)
    if scheme == "perforce":
        run("p4", "add", "data/...")
        run("p4", "submit", "-d", "benchmark")
    elif scheme == "jujutsu":
        run("jj", "status")
    elif scheme == "darcs":
        run("darcs", "add", "--recursive", "data")
    else:
        run(client, "add", "data")
    if scheme == "subversion":
        run("svn", "propset", "svn:global-ignores", "*.tmp", ".")
    else:
        rule = root / {
            "mercurial": ".hgignore",
            "breezy": ".bzrignore",
            "perforce": ".p4ignore",
            "darcs": "_darcs/prefs/boring",
            "fossil": ".fossil-settings/ignore-glob",
        }.get(scheme, ".gitignore")
        rule.parent.mkdir(parents=True, exist_ok=True)
        rule.write_text(
            {"mercurial": "glob:*.tmp", "darcs": r"\.tmp$"}.get(scheme, "*.tmp") + "\n",
            encoding="utf-8",
        )
    for folder in folders:
        for i in range(pairs):
            visible = folder / f"{i}.md"
            visible.touch()
            expected.add(visible)
            (folder / f"{i}.tmp").touch()
    return expected


def _measure(
    scheme: str,
    root: Path,
    runtime: PolicyRuntime,
    expected: set[Path],
    repeats: int,
    overlap: bool,
) -> None:
    portable: dict[str, object] = {"mode": f"{scheme}-portable"}
    if scheme == "subversion":
        portable["inherited-properties"] = {".": ["*.tmp"]}
    configs = {
        "portable": load_policy_config(portable),
        "native": load_policy_config({"mode": f"{scheme}-native"}),
    }
    names = [*configs, "auto"]
    if scheme == "git":
        names.append("native+index")
    timings: dict[str, list[float]] = {key: [] for key in names}
    outputs: dict[str, set[Path]] = {}
    rng = Random(42)
    for trial in range(repeats + 1):
        rng.shuffle(names)
        for name in names:
            start = perf_counter_ns()
            if name == "auto":
                selection = discover_policy(root, runtime=runtime)
                if selection.fallback_reason or selection.policy.scheme != scheme:
                    raise RuntimeError(f"Unexpected automatic selection: {selection.backend}")
                policy = selection.policy
            elif name == "native+index":
                policy = GitNativePolicy(
                    root, environment=runtime.environment, membership_aware=True
                )
            else:
                policy = configs[name].select(root, runtime=runtime).policy
            paths = list(IgnoreWalker(policy).iter_files("data"))
            elapsed = (perf_counter_ns() - start) / 1e6
            found = set(paths)
            if len(found) != len(paths) or outputs.setdefault(name, found) != found:
                raise RuntimeError(f"Unstable or duplicate output for {scheme} {name}")
            if trial:
                timings[name].append(elapsed)
    for name, samples in timings.items():
        found = outputs[name]
        print(
            f"{scheme:12} {name:13} {median(samples):10.2f} {len(found):7}"
            f" {len(expected - found):7} {len(found - expected):7}",
            flush=True,
        )
        if found != expected and (not overlap or name in ("auto", "native+index")):
            raise RuntimeError(f"{scheme} {name} walk disagrees with fixture")


def main() -> None:
    """Run one untimed warm-up and report median selection and traversal time."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schemes", nargs="+", choices=_SCHEMES, default=_SCHEMES)
    parser.add_argument(
        "--overlap", action="store_true", help="Also match each tracked file with an ignore rule"
    )
    parser.add_argument("--directories", type=int, default=4)
    parser.add_argument("--pairs", type=int, default=25)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if min(args.directories, args.pairs, args.repeats) < 1:
        parser.error("counts must be positive")
    print("scheme       strategy       median_ms   files missing   extra")
    for scheme in args.schemes:
        with TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            root = home / "workspace"
            with _runtime(home, scheme) as runtime:
                expected = _populate(
                    root, scheme, runtime, args.directories, args.pairs, args.overlap
                )
                _measure(scheme, root, runtime, expected, args.repeats, args.overlap)


if __name__ == "__main__":
    main()
