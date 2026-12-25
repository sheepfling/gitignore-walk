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

## Find tracked files that match ignore rules

Suppose Git tracks `build/keep.log` and you add `build/` to `.gitignore`.
An ordinary walk keeps that file. Use `--tracked-ignored` to find it, even
inside the ignored directory.

```sh
igw --tracked-ignored
igw check --tracked-ignored build/keep.log
igw explain build/keep.log --require-membership --json
```

| File status                 | Default | `--ignored` | `--tracked` | `--untracked` | `--tracked-ignored` |
| --------------------------- | ------- | ----------- | ----------- | ------------- | ------------------- |
| Tracked, no rule match      | Yes     | No          | Yes         | No            | No                  |
| Tracked, ignored by rule    | Yes     | No          | Yes         | No            | Yes                 |
| Untracked, no rule match    | Yes     | No          | No          | Yes           | No                  |
| Untracked, ignored by rule  | No      | Yes         | No          | Yes           | No                  |

The table assumes known file status. The three tracking flags work with
`walk`, `filter` and `check`. They require automatic membership discovery
and cannot be combined with explicit evaluators or `--directories`.
Tracked means managed by the workspace, including staged additions in Git.
Walks visit files on disk. Use `filter` to query a list supplied by another
tool. A missing client or unknown status produces exit code 2. The CLI
does not enable network access for Perforce. See the
[Python API and backend limits](policies.md#tracked-files-and-ignore-rules).

## Compose pipelines

Use `filter` to read paths from stdin. Without `filter`, `igw` starts a walk.
These examples use one path per line.

```sh
printf '%s\n' README.md build/keep.log | igw filter --tracked-ignored
find src -type f | igw --backend git-portable filter --exclude 'test_*'
```

For arbitrary filenames, keep the same delimiter across the whole pipeline.
`-0` writes NUL-separated paths. `--read0` reads them. These are independent.

```sh
# Generate included Python paths and count lines.
igw src --include '*.py' -0 | xargs -0 wc -l

# Audit Git's index without walking untracked directories.
git ls-files -z | igw filter --read0 --tracked-ignored --jsonl

# Send ignored paths from a filesystem search to another tool.
find src -type f -print0 | igw filter --read0 --ignored -0 | xargs -0 wc -c

# Feed a walk into a second command, preserving whitespace and newlines.
igw src --all -0 | igw filter --read0 --untracked --jsonl
```

Run both ends from the same directory. For paths relative to another
directory, use `--root` on the filter. For example, a producer that emits
`code.py` from inside `src` pairs with `igw filter --root src`. The filter
preserves spelling, order and duplicates. It skips empty records.

Plain paths and JSON Lines stream as complete records arrive. Each JSON
Lines path is a quoted JSON string. `--json` buffers a single array until
EOF. Diagnostics go to stderr. A pipeline can emit results before a later
error. In Bash or Zsh, use `set -o pipefail` to detect failures upstream.
An empty walk or filter succeeds. Use `check` for a yes/no exit status.

## Check an ignore rule

```sh
igw check build/output.log
igw explain build/output.log --json
igw trace build/output.log
```

By default, `check` prints paths that match an effective ignore rule.
With a tracking flag, it prints paths matching that selection. It exits with 0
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
