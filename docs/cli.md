# Command guide

Install the development checkout with `python -m pip install .`.
Use `igw`, `ignore-walk` or `python -m ignore_walk`. Run `igw walk --help`
for listing options. The CLI adds no dependencies.

## List paths

```sh
igw
igw src --include '*.py' --include '*.pyi'
igw . --ignored
igw . --all
igw . --directories
```

The default command is `walk`. It prints included files under the current
directory or the root you supply. Output retains the root prefix so you can
pass paths directly to other tools. Use `walk ./check` for a directory named
like a command. Each `--include` matches a basename case-sensitively. Any
matching glob suffices.

Use `--ignored` for excluded entries and `--all` for both sets. The walker
skips symlinks and special files. `--directories` lists child directories
from the walk, including parents kept for potentially tracked descendants.

## Filter existing paths

```sh
printf '%s\n' README.md build/output.log | igw filter
git ls-files -z | igw filter --read0 --include '*.py' -0 | xargs -0 wc -l
find src -type f -print0 | igw filter --read0 --ignored --jsonl
```

`filter` evaluates supplied paths in batches without walking the tree. It
preserves spelling, order and duplicates. Paths are relative to the current
directory or `--root`. Use `--read0` for NUL-separated input and `-0` for
NUL-separated output when names can contain newlines. The default is one
path per line. Empty records are skipped.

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
igw src --backend git-native
igw . --dialect mercurial
igw . --backend subversion-portable
```

Automatic selection uses the [Python discovery API](../README.md#detect-the-workspace).
It may run a client. A fallback warning goes to stderr. If there is no
unambiguous workspace, choose a backend explicitly. `--dialect` and
`--backend` are equivalent. A bare scheme such as `git` selects its portable
rules. Append `-native` to require the client or `-prefer-native` to allow
portable matching when the executable is missing.

`inspect` lists enclosing markers offline. `backends` checks default client
availability without testing a checkout. `doctor` runs one policy query
and exits with 1 if it fails. Usage and execution errors exit with 2.

All commands accept `--json` for a single array or `--jsonl` for streaming
one JSON value per line. Path commands emit strings. Explanations and
diagnostics emit objects.
