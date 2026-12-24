# gitignore-walk

`gitignore-walk` is a Python library for walking directory trees, checking whether
a path is ignored and explaining which rules matched. The same walker works with
Git, Mercurial, Subversion, Perforce, Fossil, Breezy, Darcs, Sapling and Jujutsu.

## Installation

The package requires Python 3.10 or newer. Installing it with pip also installs
Pydantic (`>=2.10,<3`), the only direct Python dependency.

All backends ship in one wheel. There are no backend-specific pip extras.
Install any required command-line clients separately.

To try this checkout, run `python -m pip install .` from the repository root.
After 0.0.3 is published, install it from PyPI with
`python -m pip install gitignore-walk==0.0.3`.

Version 0.0.3 changes the public API. See [Migrating from 0.0.2](CHANGELOG.md#moving-from-002-to-003).

## Choose a matching policy

Git is the primary supported backend. The other eight are experimental.
For `.gitignore` files in any directory, use `GitPortablePolicy`. To apply the
user's Git configuration in a checkout, use `GitNativePolicy`.

All nine schemes offer `-portable`, `-native` and `-prefer-native` modes.
Use `load_policy_config({"mode": "mercurial-native"})` to select one by name.
Portable modes run without a VCS executable. Some need exported settings to
match a configured workspace. [Compare the modes](docs/policies.md#who-evaluates-the-rules)
before choosing one for a scan.

The table lists requirements for these policies. A workspace is a checkout or working tree.
Membership checks tell you whether a file is under version control. Each policy
links to its import and an example.

| Policy                                                    | Required client | Workspace required | Optional features                                |
| --------------------------------------------------------- | --------------- | ------------------ | ------------------------------------------------ |
| [`GitPortablePolicy`](docs/policies.md#git)               | None            | No                 | —                                                |
| [`GitNativePolicy`](docs/policies.md#git-native-matching) | `git`           | Yes                | —                                                |
| [`MercurialIgnorePolicy`](docs/policies.md#mercurial)     | None            | No                 | `hg` for configuration and membership            |
| [`SubversionIgnorePolicy`](docs/policies.md#subversion)   | `svn`           | Yes                | Membership                                       |
| [`PerforceIgnorePolicy`](docs/policies.md#perforce)       | None            | No                 | `p4` for configuration and workspace queries     |
| [`FossilIgnorePolicy`](docs/policies.md#fossil)           | `fossil`        | Yes                | Membership requires Fossil JSON support          |
| [`BreezyIgnorePolicy`](docs/policies.md#breezy)           | `brz`           | Yes                | Membership                                       |
| [`DarcsBoringPolicy`](docs/policies.md#darcs)             | `darcs`         | Yes                | —                                                |
| [`SaplingIgnorePolicy`](docs/policies.md#sapling-example) | None            | Yes                | `sl` for membership, `git` for Git configuration |
| [`JujutsuIgnorePolicy`](docs/policies.md#jujutsu-example) | None            | Yes                | `jj` for membership, `git` for Git configuration |

- Fossil also requires Python's `sqlite3` module.
- Perforce reads local P4IGNORE rules without a client. Connected workspace,
  client-view and membership queries require server access. When selecting from
  configuration, pass [`PolicyRuntime(allow_network=True)`](docs/configuration.md#trusted-runtime-settings).
- Sapling and Jujutsu support Git ignore syntax. Sapling reads Git configuration
  only in Git storage mode.

## Quick start

### Detect the workspace

Run this inside a checkout. Discovery looks upward from the current directory.
The walker stays inside the directory you started in.

```python
from gitignore_walk import IgnoreWalker
from gitignore_walk.selection import discover_policy

selection = discover_policy()
print(selection.backend)
for path in IgnoreWalker(selection.policy).iter_files():
    print(path.relative_to(selection.policy.root))
```

Use `discover_policy("docs", execution="native")` to require the detected
client, or `execution="prefer-native"` to allow portable matching if the
executable is missing. The default is portable. [Discovery rules](docs/doctor.md#automatic-selection)
explain ambiguous markers and Perforce hints. For a plain directory, choose a
policy directly.

### List files in a project

Run this from the directory you want to scan.

```python
from gitignore_walk import IgnoreWalker
from gitignore_walk.git import GitPortablePolicy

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
from gitignore_walk.git import GitPortablePolicy

print(GitPortablePolicy(".").is_ignored("build/output.log"))
```

`True` means the path is ignored. The file doesn't have to exist. For repeated checks,
reuse a `GitPortablePolicy` or the walker's `policy` attribute.

### Explain a match

```python
from gitignore_walk.git import GitPortablePolicy

decision = GitPortablePolicy(".").explain("build/output.log")
print(decision.ignored, decision.pattern, decision.source, decision.line)
```

An ignore rule can match a tracked file. When a policy reports known versioned membership,
the walker includes that file even if the rule matches. See the [worked example](docs/usage.md#understand-why-a-path-is-ignored)
for nested rules and negation.

### Switch backends

You can also choose a policy explicitly. For example, to read `.hgignore` without running
`hg`, change the policy passed to the walker.

```python
from gitignore_walk import IgnoreWalker
from gitignore_walk.mercurial import MercurialIgnorePolicy

policy = MercurialIgnorePolicy(".")
for path in IgnoreWalker(policy).iter_files():
    print(path.relative_to(policy.root))
```

To let an application choose the evaluator, pass a mode from configuration.
In a Mercurial workspace, this example asks `hg` to match rules when installed.

```python
from gitignore_walk import IgnoreWalker
from gitignore_walk.selection import load_policy_config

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
from gitignore_walk.git import matches_gitignore, parse_gitignore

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

from gitignore_walk.selection import load_policy_config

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
from gitignore_walk.diagnostics import inspect_workspace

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
