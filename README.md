# ignore-walk

`ignore-walk` is a Python library and command-line tool for exploring
repositories. It lists files, filters paths from other tools and explains
which version control ignore rules apply. Automatic discovery keeps tracked
files when the client reports their status, even inside ignored directories.
Untracked files follow the rules.

The same walker supports Git, Mercurial, Subversion, Perforce, Fossil,
Breezy, Darcs, Sapling and Jujutsu.

## Installation

The package requires Python 3.10 or newer. Installing it with pip also installs
Pydantic (`>=2.10,<3`), the only direct Python dependency.

All backends ship in one wheel. There are no backend-specific pip extras.
Install any required command-line clients separately.

To try this checkout, run `python -m pip install .` from the repository root.
After 0.0.3 is published, install it from PyPI with
`python -m pip install ignore-walk==0.0.3`.

Moving from `gitignore-walk`? Change the dependency to `ignore-walk` and import
from `ignore_walk`. Version 0.0.3 also changes the policy and walker APIs.
See [Migrating from 0.0.2](CHANGELOG.md#moving-from-002-to-003).

## Command line

The 0.0.4 development checkout installs `igw` and `ignore-walk`. You can also use
`python -m ignore_walk`. Run these commands from inside a checkout.

```sh
igw .
igw src --include '*.py' --exclude 'test_*'
igw . --ignored
igw --tracked-ignored
git ls-files -z | igw filter --read0 --tracked-ignored --jsonl
igw --dialect git --native src
igw explain build/output.log
find src -type f -print0 | igw filter --read0 -0 | xargs -0 wc -l
```

The CLI detects the workspace and skips VCS metadata by default.
Use `--require-membership` to require tracking information or
`--include-metadata` to allow metadata. To apply a specific dialect in
a plain directory, try `igw . --backend git-portable`.
See [pipeline examples](docs/cli.md#compose-pipelines) and the
[file selection table](docs/cli.md#find-tracked-files-that-match-ignore-rules).

## Choose a matching policy

All nine backends offer portable and native matching. Git is the primary
supported backend. The other eight are experimental.

For most repository scans, start with [`discover_policy()`](#detect-the-workspace).
It keeps files the client identifies as tracked, even when an ignore rule
matches. Use `membership="require-membership"` if missing tracking information
should stop the scan.

Choose an explicit matching mode when you need more control.

- **Portable** reads local rules without running a VCS client. It was fastest
  in the [walk benchmarks](docs/validation.md#compare-complete-walks) and suits
  scans where ignore rules alone decide which files to keep. Supply settings
  such as Subversion directory properties separately.
- **Native** uses the installed client's own matching or file listing behavior.
  Whether it includes tracked files that match ignore rules depends on the
  backend. All native modes except Perforce require a workspace.
- **Prefer native** uses portable matching only if the executable is missing.

Append the execution mode to the backend name. For example, choose
`mercurial-portable`, `mercurial-native` or `mercurial-prefer-native` in
[configuration](docs/configuration.md#choose-an-execution-mode).

In Python, import the policy you need from the backend module. Git names
both classes after their execution modes. Other backends reuse a class
that already implements a mode. For example, `MercurialIgnorePolicy` from
`ignore_walk.mercurial` reads local rules by default.

| Backend                                     | Portable policy            | Native policy            | Native client |
| ------------------------------------------- | -------------------------- | ------------------------ | ------------- |
| [Git](docs/policies.md#git)                 | `GitPortablePolicy`        | `GitNativePolicy`        | `git`         |
| [Mercurial](docs/policies.md#mercurial)     | `MercurialIgnorePolicy`    | `MercurialNativePolicy`  | `hg`          |
| [Subversion](docs/policies.md#subversion)   | `SubversionPortablePolicy` | `SubversionNativePolicy` | `svn`         |
| [Perforce](docs/policies.md#perforce)       | `PerforceIgnorePolicy`     | `PerforceNativePolicy`   | `p4`          |
| [Fossil](docs/policies.md#fossil)           | `FossilPortablePolicy`     | `FossilNativePolicy`     | `fossil`      |
| [Breezy](docs/policies.md#breezy)           | `BreezyPortablePolicy`     | `BreezyNativePolicy`     | `brz`         |
| [Darcs](docs/policies.md#darcs)             | `DarcsPortablePolicy`      | `DarcsBoringPolicy`      | `darcs`       |
| [Sapling](docs/policies.md#sapling-example) | `SaplingIgnorePolicy`      | `SaplingNativePolicy`    | `sl`          |
| [Jujutsu](docs/policies.md#jujutsu-example) | `JujutsuIgnorePolicy`      | `JujutsuNativePolicy`    | `jj`          |

Sapling and Jujutsu require a workspace in both modes. Fossil uses Python's
`sqlite3` module. For optional client configuration and tracked-file checks,
see [backend-specific policies](docs/policies.md#choosing-between-rules-and-inventory).
Connected Perforce queries require [network access](docs/configuration.md#trusted-runtime-settings).

## Quick start

### Detect the workspace

Run this inside a checkout. Discovery looks upward from the current directory.
The walker stays inside the directory you started in.

```python
from ignore_walk import IgnoreWalker
from ignore_walk.selection import discover_policy

selection = discover_policy()
if selection.fallback_reason:
    print("Using portable rules only", selection.fallback_reason)
for path in IgnoreWalker(selection.policy).iter_files():
    print(path.relative_to(selection.policy.root))
```

By default, `discover_policy()` can run a VCS client. In Git worktrees it
reads Git settings and the index, then matches rules locally. This avoids
running `git check-ignore` in every directory. If the client is
missing or Perforce network access is disabled, the walker uses portable
rules and reports the reason. Other client errors propagate.

- Use `discover_policy(membership="rules-only")` for a client-free scan.
- Use `discover_policy(membership="require-membership")` to fail if a
  regular file's tracking status is unknown.

To choose a particular rule evaluator instead, pass `execution="portable"`,
`"native"` or `"prefer-native"`. See [automatic selection](docs/doctor.md#automatic-selection)
for workspace detection and diagnostics. For a plain directory, choose a policy directly.

### List files in a project

Run this from the directory you want to scan.

```python
from ignore_walk import IgnoreWalker
from ignore_walk.git import GitPortablePolicy

policy = GitPortablePolicy(".")
walker = IgnoreWalker(policy)
for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

`iter_files()` yields absolute `Path` objects. The example prints relative names for easier
reading. Ignored files and `.git` are skipped. A `.gitignore` file itself can appear in the
results. To scan just an existing `src` directory, use `walker.iter_files(top="src")`.

### Check one path

```python
from ignore_walk.git import GitPortablePolicy

print(GitPortablePolicy(".").is_ignored("build/output.log"))
```

`True` means the path is ignored. The file doesn't have to exist. For repeated checks,
reuse a `GitPortablePolicy` or the walker's `policy` attribute.

### Explain a match

```python
from ignore_walk.git import GitPortablePolicy

decision = GitPortablePolicy(".").explain("build/output.log")
print(decision.ignored, decision.pattern, decision.source, decision.line)
```

### Keep tracked files that match ignore rules

Automatic Git selection already keeps tracked files. Explicit Git policies
default to checking rules without the index. If you add
`build/` to `.gitignore` after committing `build/guide.md`, a rule-only walk
skips that file. To keep it and still skip untracked files in `build/`, run
this at the worktree root.

```python
from ignore_walk import IgnoreWalker
from ignore_walk.git import GitNativePolicy

policy = GitNativePolicy(".", membership_aware=True)
for path in IgnoreWalker(policy).iter_files():
    print(path.relative_to(policy.root))
```

For that tracked guide, `policy.explain("build/guide.md")` reports
`ignored=True`, `membership="versioned"` and `ignored_for_walk=False`.
See [tracked files across backends](docs/policies.md#tracked-files-and-ignore-rules)
and the [worked example](docs/usage.md#understand-why-a-path-is-ignored).

### Switch backends

You can also choose a policy explicitly. For example, to read `.hgignore` without running
`hg`, change the policy passed to the walker.

```python
from ignore_walk import IgnoreWalker
from ignore_walk.mercurial import MercurialIgnorePolicy

policy = MercurialIgnorePolicy(".")
for path in IgnoreWalker(policy).iter_files():
    print(path.relative_to(policy.root))
```

To let an application choose the evaluator, pass a mode from configuration.
In a Mercurial workspace, this example asks `hg` to match rules when installed.

```python
from ignore_walk import IgnoreWalker
from ignore_walk.selection import load_policy_config

config = load_policy_config({"mode": "mercurial-prefer-native"})
selection = config.select(".")
print(selection.backend, selection.fallback_reason)
for path in IgnoreWalker(selection.policy).iter_files():
    print(path.relative_to(selection.policy.root))
```

Only a missing executable triggers fallback. A broken client or invalid workspace
raises an error. For a directory without a repository, use `mercurial-portable`.

### Try rules without creating files

This example has the same result in any directory. It checks only the rules you supply.

```python
from ignore_walk.git import matches_gitignore, parse_gitignore

rules = parse_gitignore(["*.log", "!keep.log"], source="example")
for name in ["debug.log", "keep.log", "main.py"]:
    print(name, matches_gitignore(rules, name, is_directory=False))
```

```text
debug.log True
keep.log False
main.py False
```

Use `is_directory=True` when the candidate is a directory. For rules stored in a single
string, pass `text.splitlines()` to `parse_gitignore`.

## Configuration

Applications can read a policy from TOML or YAML. For example, save this as
`project.toml` to use case-insensitive portable Git matching.

```toml
[ignore]
mode = "git-portable"
case-sensitive = false
```

Pass the decoded table to `load_policy_config`. This example uses Python 3.11's
`tomllib`. On Python 3.10, use your application's TOML reader.

```python
import tomllib
from pathlib import Path

from ignore_walk.selection import load_policy_config

project = tomllib.loads(Path("project.toml").read_text(encoding="utf-8"))
config = load_policy_config(project["ignore"])
policy = config.select(".").policy
print(policy.is_ignored("build/output.log"))
```

See [configuration](docs/configuration.md) for YAML, Pydantic integration and
executable overrides.

## Check local dependencies

`inspect_workspace` looks for workspace markers and clients on `PATH` without
running VCS commands.

```python
from ignore_walk.diagnostics import inspect_workspace

for backend in inspect_workspace(".").backends:
    print(backend.config.mode, backend.available)
    for issue in backend.diagnostics:
        print(issue.message)
```

`available` reports whether the default policy's local dependencies are present.
To check a specific workspace and its settings, use
[`check_policy`](docs/doctor.md).

## More examples and verification

- [Traverse directories, prune walks and trace matching rules](docs/usage.md)
- [Backend options, limitations and native-client comparisons](docs/policies.md)
- [Local checks and release verification](docs/validation.md)
- [Backend implementation and release checklist](docs/contributing/ignore-scheme-readiness.md)
