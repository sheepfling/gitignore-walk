# gitignore-walk

Walk a directory tree, skip ignored files, and see which Git ignore rule matched a path.
The default walker works in any directory with Python 3.10+ and needs no Git executable
or third-party runtime dependencies.

## Quick start

Install the published package in your Python environment.

```sh
python -m pip install gitignore-walk
```

To install from source, run `python -m pip install .` at the repository root. The package
name uses a hyphen and the Python import uses an underscore. If you have version 0.0.1,
see the [upgrade notes](#upgrading-from-001).

### List files in a project

Run this from the directory you want to scan.

```python
from gitignore_walk import GitIgnoreWalker

walker = GitIgnoreWalker(".")
for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

`iter_files()` yields absolute `Path` objects. The example prints relative names for easier
reading. Ignored files and `.git` are skipped. A `.gitignore` file itself can appear in the
results. To scan just an existing `src` directory, use `walker.iter_files(top="src")`.

### Check one path

```python
from gitignore_walk import is_gitignored

print(is_gitignored(".", "build/output.log"))
```

`True` means the path is ignored. The file doesn't have to exist. For repeated checks,
reuse a `GitIgnorePolicy` or the walker's `policy` attribute.

### Try rules without creating files

This example has the same result in any directory. It checks only the rules you supply.

```python
from gitignore_walk import matches_gitignore, parse_gitignore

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

### Portable matching

The walker uses `GitIgnorePolicy` by default. It evaluates rules from these sources.

- Root and nested `.gitignore` files.
- Repository `info/exclude`, when discoverable.
- The conventional user-global Git ignore file.
- Explicit caller-provided `initial_excludes`.

It discovers an enclosing repository by walking upward, including worktree `.git` files, but does
not require a repository.

The matcher evaluates the patterns itself without launching Git. It intentionally does not
interpret Git configuration such as custom `core.excludesFile` paths or conditional includes.

### Git-native matching

Run this from the **worktree root** to use Git's configured ignore behavior.
To scan only a subtree, keep the policy at the root and pass `top="src"` to `iter_files()`.

```python
from gitignore_walk import GitIgnoreWalker, GitStandardPolicy

policy = GitStandardPolicy(".")
walker = GitIgnoreWalker(policy.root, policy=policy)
for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

This policy uses `git check-ignore --no-index` and requires an installed Git executable and a
non-bare working tree.

It honors Git configuration, including `core.excludesFile`, linked worktrees, and configuration includes.

Because matching uses `--no-index`, tracked files can still match ignore rules. **Ignore-rule
evaluation is not the same as Git status.**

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

The root rule ignores `.log` files. The nested rule brings `src/keep.log` back.

From the project root in a Git worktree, run the following example.

```python
from gitignore_walk import GitStandardPolicy

policy = GitStandardPolicy(".")

paths = ["build/output.log", "src/debug.log", "src/keep.log"]
for decision in policy.explain_many(paths):
    name = decision.path.relative_to(policy.root).as_posix()
    print(name, decision.ignored, decision.pattern)
```

```text
build/output.log True *.log
src/debug.log True *.log
src/keep.log False !keep.log
```

Both policies retain the leading `!` for a matching negation. An unignored path with no
matching rule has `pattern=None`. The portable policy includes a descriptive source label and
absolute ignore file path. Git reports repository-relative sources in this example.

The detailed explanation also identifies the matching rule's origin:

| Path               | Ignored | Source           | Line |
| ------------------ | ------- | ---------------- | ---- |
| `build/output.log` | Yes     | `.gitignore`     | 1    |
| `src/debug.log`    | Yes     | `.gitignore`     | 1    |
| `src/keep.log`     | No      | `src/.gitignore` | 1    |

`GitIgnoreDecision` exposes the evaluated `path`, `ignored` state, `source`, matching `pattern`, and
one-based `line` number.

Use `policy.trace(path)` to see which rules were overridden. It returns the decision and one
matching rule per applicable source in precedence order, with `effective=True` on the rule
that determined the result. The portable policy traces its configured layers and parent-directory
blocking rules. `GitStandardPolicy` reports Git's winning rule, but sets `complete=False` because
Git's check-ignore interface does not expose every shadowed matching rule.

Try the portable policy in the same tree to see both rules for `src/keep.log`.

```python
from gitignore_walk import GitIgnorePolicy

trace = GitIgnorePolicy(".").trace("src/keep.log")
for match in trace.matches:
    print(match.pattern, "winner" if match.effective else "overridden")
```

```text
*.log overridden
!keep.log winner
```

## Choose a matching policy

| Capability                     | Portable Python   | Git-native |
| ------------------------------ | ----------------- | ---------- |
| Requires Git                   | No                | Yes        |
| Works outside Git repositories | Yes               | No         |
| Nested `.gitignore`            | Yes               | Yes        |
| Repository `info/exclude`      | When discoverable | Yes        |
| Conventional global ignores    | Yes               | Yes        |
| Custom `core.excludesFile`     | No                | Yes        |
| Git configuration includes     | No                | Yes        |
| Batch matching                 | Yes               | Yes        |
| Match explanations             | Yes               | Yes        |
| Filtered traversal             | Yes               | Yes        |

**Choose portable** when your application needs a self-contained matcher, may run outside
repositories, or needs predictable Python-only evaluation.

**Choose Git-native** when the user's Git configuration is part of the required behavior.

The policies have intentional compatibility differences. `GitStandardPolicy` never silently falls
back to portable matching.

## Traverse and filter directory trees

`GitIgnoreWalker` supports `os.walk`-style traversal:

```python
from gitignore_walk import GitIgnoreWalker

walker = GitIgnoreWalker(".")

for row in walker.walk():
    print(row.directory.relative_to(walker.root), row.file_names)
```

The `selection` parameter accepts the values defined by `gitignore_walk.WalkSelection`.

| Value        | Behavior                           |
| ------------ | ---------------------------------- |
| `"included"` | Select unignored entries (default) |
| `"ignored"`  | Select ignored entries             |
| `"all"`      | Traverse without ignore filtering  |

For top-down unfiltered or unignored walks, modify `dir_names` to prevent descent:

```python
from gitignore_walk import GitIgnoreWalker

walker = GitIgnoreWalker(".")
for directory, dir_names, file_names in walker.walk():
    dir_names[:] = [name for name in dir_names if name != "generated"]
    for name in file_names:
        print(directory / name)
```

`walk()` yields `GitIgnoreWalkEntry` named tuples, supporting both named attributes and familiar
three-value unpacking. The row retains the supplied lists so changes to `dir_names` reach
the active top-down walk. Each portable walk caches ignore files as it first reads them.
A new walk reads the rules again. This snapshot covers ignore rules only, and directory
contents can still change during traversal.

To see only ignored files under `src` in the example tree, use the file iterator.

```python
from gitignore_walk import GitIgnoreWalker

walker = GitIgnoreWalker(".")
for path in walker.iter_files(top="src", selection="ignored"):
    print(path.relative_to(walker.root).as_posix())
```

```text
src/debug.log
```

**Repository metadata** is ignored by default, including nested `.git` files and directories.
This keeps it out of `"included"` walks. Both `"ignored"` and `"all"` can return files inside
`.git`. Account for these files before acting on results, especially in cleanup tools.

`initial_excludes` replaces this baseline: use `initial_excludes=()` to remove it, or include
`.git` alongside any other hard exclusions you supply. Use `selection="all"` to bypass ignore
filtering. Other hidden files follow the active policy.

Ignored-only traversal still visits necessary unignored parents to locate ignored descendants. Its
filtered directory list does not control pruning.

## Matching and lower-level APIs

Use a single path for individual queries. Pass an iterable of paths to batch and lazy methods,
even for one item such as `["debug.log"]`. A bare string raises `TypeError` in these methods,
in `initial_excludes`, and in `parse_gitignore()`. Use `initial_excludes=(".git", "*.tmp")`
for two hard exclusions and `text.splitlines()` to parse a string of ignore rules.

Check both log files under `src` with one call.

```python
from gitignore_walk import GitIgnorePolicy

policy = GitIgnorePolicy(".")
paths = ["src/debug.log", "src/keep.log"]
print(policy.is_ignored_many(paths))
```

```text
[True, False]
```

Results follow input order. Use `policy.explain("src/keep.log")` for the winning rule, or
`policy.iter_ignored(paths)` to consume results lazily.

Other available interfaces include:

| API                                                   | Purpose                                              |
| ----------------------------------------------------- | ---------------------------------------------------- |
| `is_gitignored(root, target)`                         | Portable one-shot query                              |
| `parse_gitignore(lines, source=...)`                  | Parse ignore rules into an immutable `GitIgnoreSpec` |
| `matches_gitignore(spec, relative, is_directory=...)` | Evaluate a parsed specification                      |
| `GitIgnoreWalker.walk()`                              | Directory traversal with optional filtering          |
| `GitIgnoreWalker.iter_files()`                        | File-only traversal                                  |
| `IgnorePolicy.explain_many()`                         | Return a mutable list of detailed decisions          |
| `IgnorePolicy.is_ignored_many()`                      | Return a mutable list of ignore decisions            |
| `IgnorePolicy.iter_explain()`                         | Lazily yield detailed decisions                      |
| `IgnorePolicy.iter_ignored()`                         | Lazily yield ignore decisions                        |

Both policies implement `IgnorePolicy`. Lazy methods consume targets as they run: the portable
policy caches each ignore file when first read, and the Git-native policy queries up to `batch_size`
targets per Git process (256 by default). Both policies require an integer `batch_size` from
1 through `sys.maxsize`. Booleans and non-integers raise `TypeError`, and out-of-range integers
raise `ValueError` when iteration starts. Git can observe changes between batches. Errors are raised
when iteration reaches the affected target or batch; neither mode freezes the filesystem.

## Environment and configuration

Use `EnvVar` from `gitignore_walk.environment` for environment variable names.

- `GitIgnorePolicy` resolves the global ignore location at construction. A nonempty
  `XDG_CONFIG_HOME` selects `git/ignore` beneath that directory. Relative values are anchored
  to the current directory at construction. Otherwise the policy looks in `~/.config/git/ignore`.
  New operations can still observe edits to that file.
- `GitStandardPolicy` snapshots the process environment at construction. Supplying
  `environment=` replaces the entire child environment. The policy removes `GIT_DIR`,
  `GIT_WORK_TREE`, `GIT_COMMON_DIR`, `GIT_INDEX_FILE` and `GIT_PREFIX` so the selected repository
  comes from the policy root. Git still reads its configuration files when invoked.

Use a trusted Git executable. It receives the remaining environment values, which may include
credentials. Pass a limited environment if the child should receive fewer values. Git failures
report the operation and exit status without echoing stderr. Timeout exceptions retain the
command and timeout with captured output removed.

## Public imports and extension points

Use the names in `gitignore_walk.__all__` for the package API. For example, import
`GitIgnorePattern` from `gitignore_walk` to annotate elements of `GitIgnoreSpec.patterns`.
The exception classes are also available from `gitignore_walk.errors`. Import `EnvVar`
from `gitignore_walk.environment` for environment variable names. Each module's `__all__`
defines its supported imports. Changes that break those imports or their type contracts
are breaking changes.

To supply a custom policy to `GitIgnoreWalker`, subclass `IgnorePolicy` and implement
`resolve_target()`, `explain()` and `iter_explain()`. The walker uses the policy's
`explain_many()` method, which collects decisions from `iter_explain()` by default.
The library manages traversal snapshots internally.

## Constructing rules and diagnostics

Prefer `parse_gitignore()` when starting from text. `GitIgnoreSpec` consumes its input once
and stores a tuple of rules in strictly increasing source-line order. Directly constructed
`GitIgnorePattern` objects must agree with the rule text, including the compiled expression
and matching flags. Omit `first_literal` to let the parser derive the index key.

Source lines must be positive integers. A decision with a line must identify its source.
Custom policies can report a source alone and return an incomplete trace. A nonempty trace
must have exactly one effective match whose source, line, pattern and ignored flag agree
with the decision. Inconsistent records now raise `ValueError`.

Treat exception diagnostics as read-only. Assigning to `GitIgnoreError.source` now raises
`AttributeError`. Pickling a `GitIgnoreParseError` preserves its rule diagnostics and any
exception notes.

## Path inputs and outputs

Import `PathInput` from `gitignore_walk` to annotate a path accepted by the library.
It means `str | os.PathLike[str]`, including `pathlib.Path` and custom text path-like objects.
Batch inputs can mix these types. Patterns and source labels are strings.

Policy roots, resolved targets, decision paths, walk directories and file paths are
`pathlib.Path` objects. The names inside a walk row remain strings. Direct construction of
`GitIgnoreDecision` and `GitIgnoreWalkEntry` converts paths without resolving relative inputs.
`GitIgnoreError.path` is now a `Path` when available. Use `os.fspath(error.path)` after
checking for `None` if you need text. The Git executable accepts `PathInput` and retains its
text spelling so a command name such as `git` still uses the executable search path.

Custom implementations of `GitIgnoreMatcher.match` should annotate `relative` as `PathInput`
and use `os.fspath(relative)` if they require text. Policies still pass normalized relative
strings to the matcher. Use `policy.explain(target)` for individual queries. The former
`decision()` hook required a private snapshot and is now internal.

## Important behavior

A few details are worth knowing before integrating the library:

**Roots and paths.** Relative queries use the policy root. Missing targets are allowed. Targets
outside that root are rejected, and unknown nonexistent targets are treated as files.

**Directory rules.** Each directory must be reachable before its children can be included.
For example, `src/` followed by `!src/debug.log` still excludes the file because `src/` is
excluded. Use `src/*` followed by `!src/debug.log` to keep just that file. Conversely, `!src/`
reopens the directory without cancelling a rule like `*.log` on its contents. The same parent
rule applies within `initial_excludes`.

**Baseline exclusions.** Both policies accept an iterable of rules for `initial_excludes`,
including a generator. The built-in matcher consumes it once at construction. A positive
baseline match cannot be overridden by later Git-ignore negation rules.

**Symlinks.** Discovered symlinks are omitted from traversal. Following symlinks is unsupported.
Explicit point-query behavior differs between policies in certain cases.

**Filesystem consistency.** Operations may cache discovered rules or execute Git in batches. They do
not provide an atomic snapshot of a changing directory tree.

**Walk errors.** A missing start directory raises `FileNotFoundError` and a file passed as
`top` raises `NotADirectoryError` when iteration starts. Pass `onerror=errors.append` with
`errors = []` to collect these errors and skip the invalid start. As with `os.walk`, directory
scan failures are skipped by default. Supply an `onerror` callback that raises the error if
your application requires a complete scan.

**Policy errors.** Catch `GitIgnoreError` for ignore-file and Git failures. Its `operation`
identifies the failed step, such as `read`, `inspect`, `rev-parse` or `check-ignore`.
The optional `path` identifies the affected entry, ignore file or working directory.
The optional `source` is a human-readable rule source. Treat diagnostics as read-only.
The original exception is available as `__cause__` when a lower-level exception was translated.

Catch `GitIgnoreParseError` before its base class `GitIgnoreError` for malformed patterns.
It provides a required `source`, one-based `line`, offending `pattern` and a `reason`.
The Git-native policy never falls back to portable evaluation.

**Platform differences.** Pathname interpretation and filesystem behavior can differ between POSIX
and Windows, particularly for filenames Windows cannot ordinarily represent.

These boundaries are covered by differential and platform-specific tests. See [validation](docs/validation.md)
for local test commands and the latest verification results.

The library is not a filesystem security boundary.

## Upgrading from 0.0.1

- Portable traces now preserve the leading `!` on negations. In the trace above, 0.0.1
  prints `keep.log winner` for the same included file.
- Pass a list such as `["debug.log"]` for a batch of one. A single string now raises
  `TypeError` instead of being processed character by character.
- A missing walk start or a file used as a directory now raises an error on iteration.
  Pass `onerror=errors.append` to collect filesystem errors and continue where possible.
- Check `decision.ignored` for the outcome. An included file can have a winning `!` rule.
- Use `policy.explain(path)` in place of the removed `decision()` hook. If your code reads
  `GitIgnoreError.path`, expect a `Path` or `None`. Treat diagnostic fields as read-only.

## Development

Create and activate a Python 3.12 virtual environment from the repository root:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
```

In Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
```

Then install development dependencies into the environment:

```sh
python -m pip install -e '.[dev]'
```

Run the same checks used by CI:

```sh
python -m scripts.ci all
```

Run this from the repository root before pushing. It uses the active Python interpreter and runs
the pytest suite, Ruff lint and format checks, strict Pyright, public API type completeness,
Markdown checks with rumdl and mdrepo (Python 3.11+ for mdrepo), and package validation.
Package validation builds the wheel and source archive, checks both with Twine, and tests
importing the installed wheel. CI also runs tests on other Python versions and operating systems.

GitHub Actions delegates each matrix entry to this same runner: other platform and Python entries
run `test`, while Ubuntu Python 3.12 runs `all`. That job is the hosted counterpart to the complete
local pre-push run.

When editing Markdown, apply safe formatting fixes before the final check:

```sh
rumdl check --fix .
python -m mdrepo fix .  # Python 3.11+
python -m scripts.ci all
```

Or test across supported Python interpreters installed locally:

```sh
python -m scripts.ci matrix
```

| Command   | Purpose                                                      |
| --------- | ------------------------------------------------------------ |
| `test`    | Unit and differential verification on the active interpreter |
| `quality` | Ruff, strict Pyright, and Markdown checks                    |
| `package` | Wheel/sdist build, Twine validation, isolated wheel import   |
| `all`     | All checks for the active interpreter                        |
| `matrix`  | Test across locally installed supported interpreters         |
| `local`   | Windows interpreter matrix and Linux Docker matrix           |

GitHub Actions covers Python 3.10, 3.12, 3.14, and 3.15 on Ubuntu, plus Python 3.12 on Windows
and macOS.

Tests isolate Git configuration and HOME/XDG settings. Differential fixtures compare portable
matching with Git's own evaluator.

See [validation](docs/validation.md) for local CI details and verified results.

## References

Matching behavior is informed by Git's official documentation:

- [gitignore](https://git-scm.com/docs/gitignore)
- [git check-ignore](https://git-scm.com/docs/git-check-ignore)
- [git config](https://git-scm.com/docs/git-config)
