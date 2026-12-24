# Walking and matching

Start with a policy and walker from the [quick start](../README.md#quick-start).
For backend-specific settings and native dependencies see [ignore policies](policies.md).

## Understand why a path is ignored

Consider a repository with two ignore files:

```text
project/
├── .gitignore
├── build/
│   └── output.log
└── src/
    ├── .gitignore
    ├── debug.log
    └── keep.log
```

The root `.gitignore` contains:

```gitignore
*.log
```

And `src/.gitignore` contains:

```gitignore
!keep.log
```

The root rule ignores `.log` files. The nested rule makes `src/keep.log` eligible for inclusion again.

Run this from the root of the Git checkout shown above.

```python
from gitignore_walk.git import GitNativePolicy

policy = GitNativePolicy(".")

for path in (
    "build/output.log",
    "src/debug.log",
    "src/keep.log",
):
    decision = policy.explain(path)
    print(path, decision.ignored, decision.pattern)
```

Expected results:

```text
build/output.log True *.log
src/debug.log True *.log
src/keep.log False !keep.log
```

The detailed explanation also identifies the matching rule's origin:

| Path               | Ignored | Source           | Line |
| ------------------ | ------- | ---------------- | ---- |
| `build/output.log` | Yes     | `.gitignore`     | 1    |
| `src/debug.log`    | Yes     | `.gitignore`     | 1    |
| `src/keep.log`     | No      | `src/.gitignore` | 1    |

`IgnoreDecision` identifies the `scheme`, final `ignored` result, source and matched rule. It can
also carry a source `line` or `property_name`, effective `scope`, policy-defined `reason`, optional
`membership` (`"versioned"`, `"unversioned"`, or `None` when unknown), and non-fatal discovery
`diagnostics`. `discovery_complete` tells callers whether all applicable sources were found. Git
policies identify their scheme as `"git"`; Mercurial uses `"mercurial"`. Mercurial
source discovery failures remain visible as diagnostics and incomplete discovery.
`ignored` describes the scheme's ignore-rule result, not version-control membership or add/commit
eligibility. Git-native queries use `--no-index`, so tracked paths are still evaluated against rules.

For overlay diagnostics, use `policy.trace(path)`. It returns the effective decision and the
matching rule from each applicable source in precedence order, with `effective=True` on the rule
that determined the result. The portable policy traces its configured layers and parent-directory
blocking rules. `GitNativePolicy` reports Git's winning rule, but sets `complete=False` because
Git's check-ignore interface does not expose every shadowed matching rule. This trace completeness
flag is separate from `decision.discovery_complete`, which describes source discovery.

This distinction matters when explaining *why* a file was selected, not just whether it matched an
ignore rule.

## Traverse and filter directory trees

`IgnoreWalker` supports `os.walk`-style traversal:

```python
from gitignore_walk import IgnoreWalker
from gitignore_walk.git import GitPortablePolicy

walker = IgnoreWalker(GitPortablePolicy("."))

for directory, dir_names, file_names in walker.walk():
    print(directory, file_names)
```

Catch `IgnoreError` for policy failures across schemes. Its `operation`, `source`, `path`
and `line` fields describe the failure when available. Filesystem errors during traversal
raise `OSError`. An `onerror` callback can handle the error and skip the affected directory.
Pass `onerror=errors.append` to collect errors in a list and continue.

`decision.ignored` reports the rule match. `decision.ignored_for_walk` accounts for known
versioned files, which remain included even when they match an ignore rule.

The `selection` parameter accepts these `WalkSelection` values:

| Value        | Behavior                           |
| ------------ | ---------------------------------- |
| `"included"` | Select unignored entries (default) |
| `"ignored"`  | Select ignored entries             |
| `"all"`      | Traverse without ignore filtering  |

On a stable tree with the same starting directory, no manual pruning and no scan errors,
every regular file in `all` belongs to exactly one of `included` and `ignored`. A file under
a safely pruned directory belongs to `ignored` even when its own name matches no rule.
For example, a Breezy rule for `cache` can hide `cache/notes.txt`. A Breezy exception that
reopens the directory allows the walker to evaluate its children individually.
Use `policy.explain(path)` to inspect the direct decision and `iter_files()` for file selection.

For top-down unfiltered or unignored walks, modify `dir_names` to prevent descent:

```python
for directory, dir_names, file_names in walker.walk():
    dir_names[:] = [name for name in dir_names if name != "generated"]
```

`walk()` yields `IgnoreWalkEntry` named tuples, supporting both named attributes and familiar
three-value unpacking.

`iter_files()` provides a simpler interface when only file paths are needed.

Git policies exclude `.git` files and directories by default. The Mercurial policy excludes `.hg`
metadata by default. `initial_excludes` replaces the active policy's baseline: use
`initial_excludes=()` to remove it, or include the matching metadata directory with any other hard
exclusions. Use `selection="all"` to bypass ignore filtering. Other hidden files follow the active
policy.

Ignored-only traversal still visits necessary unignored parents to locate ignored descendants. Its
filtered directory list does not control pruning.

## Matching and lower-level APIs

Use `policy.explain("src/main.py")` for one path. For batches, pass an iterable such as
`["src/main.py"]`. Results preserve order and duplicates. Empty batches finish without
running client commands after policy construction. A bare string is a single path, so
batch methods reject it with a `TypeError`.

All policies support individual and batch queries:

```python
policy.is_ignored("build/output.log")

policy.is_ignored_many(
    [
        "src/main.py",
        "build/output.log",
        "docs/guide.md",
    ]
)

policy.explain("build/output.log")
```

Other available interfaces include:

| API                                                   | Purpose                                                                           |
| ----------------------------------------------------- | --------------------------------------------------------------------------------- |
| `SubversionIgnorePolicy`                              | Native discovery and evaluation of Subversion ignore properties                   |
| `SubversionPolicyConfig`                              | Explicit Subversion selection and runtime config options                          |
| `SubversionIgnoreError`                               | Report native Subversion discovery or execution failures                          |
| `BreezyIgnorePolicy`                                  | Local Breezy rule evaluation with native built-in-rule discovery                  |
| `BreezyPolicyConfig`                                  | Explicit Breezy selection and client/configuration options                        |
| `BreezyIgnoreError`                                   | Report Breezy rule-source, parse, and client failures                             |
| `DarcsBoringPolicy`                                   | Native, membership-aware Darcs boring-candidate evaluation                        |
| `DarcsPolicyConfig`                                   | Darcs client, environment, timeout, and walker-baseline selection                 |
| `DarcsPolicySelection`                                | Typed result identifying the Darcs native candidate backend                       |
| `DarcsBoringError`                                    | Report Darcs native candidate or managed-path discovery failures                  |
| `PerforceIgnorePolicy`                                | Evaluate the supported P4IGNORE subset within a caller-selected traversal root    |
| `PerforcePolicyConfig`                                | Explicit selection, source-list, client-root, client-view, and membership options |
| `PerforcePolicySelection`                             | Typed result identifying the selected Perforce policy and backend                 |
| `PerforceIgnoreError`                                 | Report Perforce source, pattern, configuration, and workspace errors              |
| `MercurialIgnorePolicy`                               | Portable Mercurial `.hgignore` evaluation                                         |
| `MercurialPolicyConfig`                               | Mercurial selection with extra paths or opt-in native config discovery            |
| `MercurialIgnoreError`                                | Report Mercurial source, pattern, and config-discovery errors                     |
| `SaplingPolicyConfig(membership_aware=True)`          | Opt into native Sapling versioned/unversioned membership queries                  |
| `SaplingIgnoreError`                                  | Report Sapling native membership query failures                                   |
| `JujutsuPolicyConfig(membership_aware=True)`          | Opt into read-only Jujutsu saved-tree membership queries                          |
| `JujutsuIgnoreError`                                  | Report Jujutsu native membership query failures                                   |
| `is_gitignored(root, target)`                         | Portable one-shot query                                                           |
| `parse_gitignore(lines, source=...)`                  | Parse ignore rules into an immutable `GitIgnoreSpec`                              |
| `matches_gitignore(spec, relative, is_directory=...)` | Evaluate a parsed specification                                                   |
| `IgnoreWalker.walk()`                                 | Directory traversal with optional filtering                                       |
| `IgnoreWalker.iter_files()`                           | File-only traversal                                                               |
| `IgnorePolicy.explain_many()`                         | Return a mutable list of detailed decisions                                       |
| `IgnorePolicy.is_ignored_many()`                      | Return a mutable list of ignore decisions                                         |
| `IgnorePolicy.iter_explain()`                         | Lazily yield detailed decisions                                                   |
| `IgnorePolicy.iter_ignored()`                         | Lazily yield ignore decisions                                                     |

All built-in policies implement `IgnorePolicy`. Lazy methods consume targets as they run: Git's
portable policy caches each ignore file when first read, the Mercurial policy reads one source
snapshot per lazy iteration, and the Git-native policy queries up to `batch_size` targets per Git
process (256 by default). New query operations observe changed ignore sources; no mode freezes the
filesystem.

`IgnoreWalker` asks its policy whether an ignored directory is safe to prune. The policy contract
defaults to keeping it traversable, since another ignore scheme may allow included descendants.
Policies can also stop descent at scheme-specific workspace boundaries independently of whether a
directory matches an ignore rule.

## Important behavior

A few details are worth knowing before integrating the library:

**Roots and paths.** Relative queries use the policy root. Missing targets are allowed. Targets
outside that root are rejected, and unknown nonexistent targets are treated as files.

**Baseline exclusions.** Each policy treats `initial_excludes` as hard exclusions. A positive
baseline match cannot be overridden by scheme rules.

**Symlinks.** Discovered symlinks are omitted from traversal. Following symlinks is unsupported.
Explicit point-query behavior differs between policies in certain cases.

**Filesystem consistency.** Operations may cache discovered rules or execute Git in batches. They do
not provide an atomic snapshot of a changing directory tree.

**Errors.** Matching, decoding, configuration, and subprocess failures are reported rather than
silently ignored. The Git-native policy does not automatically fall back to portable evaluation.

**Platform differences.** Pathname interpretation and filesystem behavior can differ between POSIX
and Windows, particularly for filenames Windows cannot ordinarily represent.

These boundaries are covered by differential and platform-specific tests. See [validation](validation.md)
for local test commands and the latest verification results.

The library is not a filesystem security boundary.
