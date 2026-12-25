# Command guide

Install the development checkout with `python -m pip install .`.
Use `igw`, `ignore-walk` or `python -m ignore_walk`. Run `igw walk --help`
for listing options. The CLI adds no dependencies.

## List paths

```sh
igw
igw src --include '*.py' --include '*.pyi' --exclude 'test_*'
igw . --ignored
igw . --all
igw . --directories
```

The default command is `walk`. It prints included files under the current
directory or the root you supply. Output retains relative prefixes and expands
a leading `~` so you can pass paths directly to other tools.
Use `igw walk ./check` for a directory named like a command.
Each `--include` matches a basename case-sensitively. Any
matching include glob suffices. A matching `--exclude` always wins.
Globs filter output names without pruning parent directories.

Use `--ignored` for excluded entries and `--all` for both sets. The walker
skips symlinks and special files. `--directories` lists child directories
from the walk, including parents kept for potentially tracked descendants.

Walks and filters skip workspace metadata names such as `.git`, `.hg` and
`.svn`, even with `--all` or `--ignored`. Ignore files such as `.gitignore`
remain eligible. Pass `--include-metadata` to allow metadata where the
backend permits it. To apply the same exclusion in Python, pass
`exclude_names=WORKSPACE_MARKER_NAMES` to `walk()` or `iter_files()` after
importing the constant from `ignore_walk.discovery`. The Python default
remains unchanged.

## Filter existing paths

```sh
printf '%s\n' README.md build/output.log | igw filter
find src -type f | igw --backend git-portable filter --exclude 'test_*'
git ls-files -z | igw filter --read0 --include '*.py' -0 | xargs -0 wc -l
find src -type f -print0 | igw filter --read0 --ignored --jsonl
```

`filter` evaluates supplied paths in batches without walking the tree. It
preserves spelling, order and duplicates. Paths are relative to the current
directory or `--root`. Use `--read0` for NUL-separated input and `-0` for
NUL-separated output when names can contain newlines. The default is one
path per line. Empty records are skipped. Complete records stream as input
arrives, including with `--jsonl`. Use `--json` only for finite input because
the array is buffered until the input closes.

## Check an ignore rule

```sh
igw check build/output.log
igw explain build/output.log --json
igw trace build/output.log
```

`check` prints paths that match an effective ignore rule. It exits with 0
if any match and 1 otherwise. A tracked file can match a rule. Look at
`ignored` and `ignored_for_walk` in `explain` to see whether the walker
would keep it. `filter` also uses the membership-aware decision.
`trace` shows the matches the backend can report and marks effective rules
with an asterisk. Some clients provide only a final decision.

## Select and diagnose a backend

```sh
igw inspect .
igw doctor
igw backends
igw --require-membership src
igw src --portable
igw --dialect git --native src
igw src --backend git-native
igw . --dialect mercurial
igw . --backend subversion-portable
```

Automatic selection uses the [Python discovery API](../README.md#detect-the-workspace).
It may run a client to keep tracked files. A fallback warning goes to
stderr. Use `--require-membership` with automatic selection to fail when
the client cannot report a regular file's tracking status.

To select the rule evaluator instead, use `--portable`, `--native` or
`--prefer-native`. These flags detect the dialect unless you specify one.
For example, `--dialect git --native` and `--backend git-native` are equivalent.
A bare scheme like `--dialect git` uses portable rules. Explicit evaluators
do not guarantee tracked-file retention. Prefer-native falls back only if
the client is missing.

Put backend and output options before or after the command. For a plain
directory or ambiguous workspace, choose an explicit dialect. If a native
query fails, run `igw doctor --backend git-native` with the relevant backend
from inside its checkout. Use `igw backends` to check the executable name.

`inspect` lists enclosing markers offline. `backends` checks default client
availability without testing a checkout. `doctor` runs one policy query
and exits with 1 if it fails. Usage and execution errors exit with 2.

All commands accept `--json` for a single array or `--jsonl` for streaming
one JSON value per line. Path commands emit strings. Explanations and
diagnostics emit objects.
