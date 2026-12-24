# gitignore-walk

Walk a project tree, filter ignored files, and explain which rule matched a path.
The portable Git policy works without Git or a repository. Use native Git when you need
the user's Git configuration.

Python 3.10+ · Pydantic 2.10+ (v2) · [Migration from 0.0.2](CHANGELOG.md#moving-from-002-to-003)

## Quick start

Use Python 3.10 or newer. To try this checkout, run `python -m pip install .` from its root.
Once 0.0.3 is published, install the release from PyPI.

```sh
python -m pip install gitignore-walk==0.0.3
```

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
from gitignore_walk.git import is_gitignored

print(is_gitignored(".", "build/output.log"))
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

### Choose a different ignore format

To scan a Mercurial tree, run this from its root.
The portable policy reads `.hgignore` without invoking `hg`.

```python
from gitignore_walk import IgnoreWalker
from gitignore_walk.mercurial import MercurialIgnorePolicy

policy = MercurialIgnorePolicy(".")
for path in IgnoreWalker(policy).iter_files():
    print(path.relative_to(policy.root))
```

## Choose a matching policy

Git is the primary supported format. The other eight backends are **experimental**.
Import a policy from its module and pass it to `IgnoreWalker`. The wheel includes every
adapter. Install system clients only for the features you use.

For TOML or YAML settings, [validate a policy table](docs/configuration.md) once
and call `config.select(root)`. The walker uses frozen, slotted records for file decisions.

Use the [workspace doctor](docs/doctor.md) to check installed clients and find
enclosing workspaces without running any VCS commands. Each client's report tells
you which features need it and how to configure its executable path.

Choose the row for your workspace. Each module link leads to a runnable example.
For instance, in a Perforce workspace, replace the Git import in the first example with
`from gitignore_walk.perforce import PerforceIgnorePolicy` and set
`policy = PerforceIgnorePolicy(".")`. The same walker and query methods work across all rows.

| Module under `gitignore_walk`               | Policy                   | Client requirements                                                        |
| ------------------------------------------- | ------------------------ | -------------------------------------------------------------------------- |
| [git](docs/policies.md#git)                 | `GitPortablePolicy`      | None. Reads ignore files without interpreting Git config.                  |
| [git](docs/policies.md#git-native-matching) | `GitNativePolicy`        | Requires Git and a checkout.                                               |
| [mercurial](docs/policies.md#mercurial)     | `MercurialIgnorePolicy`  | Local rules work without `hg`. Config discovery and membership require it. |
| [subversion](docs/policies.md#subversion)   | `SubversionIgnorePolicy` | Requires `svn` for properties.                                             |
| [perforce](docs/policies.md#perforce)       | `PerforceIgnorePolicy`   | Local P4IGNORE rules work without `p4`. Client queries require it.         |
| [fossil](docs/policies.md#fossil)           | `FossilIgnorePolicy`     | Requires `fossil` and Python’s SQLite module.                              |
| [breezy](docs/policies.md#breezy)           | `BreezyIgnorePolicy`     | Requires `brz` for built-in rules.                                         |
| [darcs](docs/policies.md#darcs)             | `DarcsBoringPolicy`      | Requires `darcs` for add candidates.                                       |
| [sapling](docs/policies.md#sapling-example) | `SaplingIgnorePolicy`    | Git-ignore compatibility only. Membership requires `sl`.                   |
| [jujutsu](docs/policies.md#jujutsu-example) | `JujutsuIgnorePolicy`    | Git-ignore compatibility only. Membership requires `jj`.                   |

Selection is explicit. Only `GitPreferNativePolicyConfig` falls back to portable Git,
and only when the executable is missing. [Configure a policy](docs/policies.md) to
select a backend, inspect fallback or enable membership checks.

## More examples and verification

- [Traverse directories, prune walks and trace matching rules](docs/usage.md)
- [Backend options, limitations and native-client comparisons](docs/policies.md)
- [Local checks and release verification](docs/validation.md)
- [Contributor checklist](docs/contributing/ignore-scheme-readiness.md) and
  [VCS research backlog](docs/contributing/vcs-expansion-backlog.md)
