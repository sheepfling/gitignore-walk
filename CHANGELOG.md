# Changelog

Notable user-facing changes are recorded here.

## 0.0.3 (unreleased)

This is the first release under the `ignore-walk` name. It combines the
Python API for nine version control systems with the [command-line interface](docs/cli.md).
The package installs `igw` and `ignore-walk`. You can also run `python -m ignore_walk`.

Use `ignore_walk.selection.discover_policy()` or `mode = "auto"` to detect
a workspace from the scan directory. Automatic selection now prefers tracked-file
membership and can invoke installed clients. For a client-free scan,
set `membership="rules-only"` or `execution="portable"`. Set
`membership="require-membership"` to reject missing or unknown status.

Automatic Git selection now uses `git-hybrid`, which reads Git settings and
refreshes index membership once per walk while evaluating rules locally.
For [tracked files that match ignore rules](docs/policies.md#tracked-files-and-ignore-rules),
use `GitNativePolicy(".", membership_aware=True)` or supply an index snapshot
to `GitPortablePolicy`.

Automatic Darcs selection uses `darcs-hybrid` to check local boring rules for
managed paths. Explicit native Darcs queries retain the client's add-candidate
behavior and report managed membership.

### Moving from 0.0.2 to 0.0.3

Replace the `gitignore-walk` dependency with `ignore-walk==0.0.3` and change the
import prefix from `gitignore_walk` to `ignore_walk`. These are separate PyPI
projects. Upgrading the old package will not switch your application to the new one.

**Breaking API change.** Version 0.0.3 replaces the Git-specific walker with a shared
walker that takes an explicit policy. Pin `gitignore-walk==0.0.2` until you migrate
applications that import the old names. Both versions support Python 3.10 and newer.

| Import in 0.0.2       | Import in 0.0.3     |
| --------------------- | ------------------- |
| `GitIgnorePolicy`     | `GitPortablePolicy` |
| `GitStandardPolicy`   | `GitNativePolicy`   |
| `GitIgnoreWalker`     | `IgnoreWalker`      |
| `GitIgnoreWalkEntry`  | `IgnoreWalkEntry`   |
| `GitIgnoreDecision`   | `IgnoreDecision`    |
| `GitIgnoreTrace`      | `IgnoreTrace`       |
| `GitIgnoreTraceMatch` | `IgnoreTraceMatch`  |

Replace `is_gitignored(root, target)` with `GitPortablePolicy(root).is_ignored(target)`.
All backends use the same [query methods](docs/usage.md#matching-and-lower-level-apis).

Import shared types such as `IgnoreWalker` from `ignore_walk`. Import Git policies,
matchers, parser functions and Git errors from `ignore_walk.git`. Other schemes follow
the same convention, for example `from ignore_walk.mercurial import MercurialIgnorePolicy`.

Construct the policy once and pass it to `IgnoreWalker(policy)`. The walker takes no root,
matcher or exclusion arguments. Use `IgnoreWalker(GitPortablePolicy("."))` for portable Git.
Policy errors share the `IgnoreError` base. Traversal raises filesystem errors directly
unless handled by `onerror`.
Prefer `policy.explain(path)` when you need a decision. If you construct decisions directly,
supply the keyword arguments `scheme` and `discovery_complete`. A policy can report an
ignored file regardless of whether the VCS tracks it. See the [quick start](README.md#quick-start)
for runnable Git and Mercurial examples.

### Added

- List files, [filter paths from stdin](docs/cli.md#compose-pipelines), explain
  rules and inspect workspaces with `igw`. Pipelines support NUL-delimited paths,
  JSON and JSON Lines.
- Query `tracked`, `untracked` and `tracked-ignored` files from Python or the CLI.
  Use `decision.tracked_ignored` to inspect one path.
- [Portable, native and prefer-native modes](docs/policies.md#who-evaluates-the-rules)
  for all nine schemes. The eight experimental backends retain their short modes.
  Client inventories, portable rule sets and native matching have different limits.
- [Workspace discovery and diagnostics](docs/doctor.md) for offline client inventories,
  explicit policy checks and reusable selections.
- Portable Git supports explicit ASCII case-insensitive matching with `case_sensitive=False`.
  Perforce and Sapling follow workspace case behavior.
- Ignored walks include files beneath safely pruned directories. Subversion uses native status
  to distinguish ignored directories from versioned directories with matching names.
- Scheme-neutral policy and traversal contracts with typed, explicit selection for Git, Mercurial,
  Subversion, Perforce, Fossil, Breezy, Darcs, Sapling, and Jujutsu.
- Initial portable Mercurial `.hgignore` evaluation for regexp, glob, rootglob, `include`, and
  `subinclude`, with optional read-only discovery of configured `ui.ignore` files through `hg`.
- Initial scheme-specific policies for Subversion properties, Perforce `P4IGNORE`, Fossil ignore
  globs, Breezy ignore rules, and Darcs boring-file candidates.
- Opt-in Perforce client-root discovery through tagged `p4 -ztag info`, with the caller's traversal
  root retained as the target boundary and relative `P4IGNORE` scopes above the client root
  preserved.
- Initial read-only Sapling and Jujutsu policies for captured Git-compatible ignore sources,
  with separate workspace discovery and typed selection. Captured cases also cover directory
  negation barriers, child re-inclusion, root anchoring, and recursive `**` patterns.
- Reviewed expectations for matching, discovery and walking. Raw captures stay in CI artifacts.

### Selection and compatibility

- Pydantic v2 (2.10 or newer) validates [policy settings](docs/configuration.md) at
  the application boundary. Pass executable paths, a complete environment and permission
  for connected Perforce queries separately through `PolicyRuntime`.
- Use `config.select(root)` for a single scheme. Use the `PolicyConfig` and `PolicySelection`
  unions in `ignore_walk.selection` when handling multiple schemes.
  Each `-prefer-native` mode falls back only if its executable is missing.
- The short `mercurial` mode matches locally. Reading the configured `ui.ignore` list is
  opt-in and requires the `hg` executable. Ignore decisions describe rule matches, not tracked or
  versioned membership.
- Breezy evaluates equal-priority ignore rules in the captured source order: global ignore file,
  built-in defaults, then branch `.bzrignore`. The source order and trace winner are checked against
  Breezy 3.3.24 on macOS arm64 and Linux aarch64.
- Mercurial regex and glob matching now follow native byte semantics. UTF-8 path matching preserves
  literal characters; regex character classes and case folding, plus glob `?`, operate on bytes. The
  added native cases match Mercurial 7.2.4/macOS arm64 and 7.0.1/Debian 13 Linux aarch64 and
  x86_64.
- Mercurial native captures cover 7.2.4 on macOS arm64, 7.0.1 on Linux aarch64 and x86_64, and
  7.1.2 on Windows Server 2025 x86_64. The Windows profile has five explicit path skips and one
  symlink-dependent walk skip. Include cycles remain a bounded safe divergence; a native
  `debugignore` subinclude query also exits with a trace-formatting error after reporting a match.
  See the [Mercurial oracle notes](tests/oracles/hg/README.md) for the case-level captures.
- All additional VCS policies are initial implementations. Their tested profiles, native skips,
  unsupported behavior, and known divergences are documented in the [backend guide](docs/policies.md)
  and the corresponding [native oracle notes](tests/oracles/).

### Validation

- The core local check is `python -m scripts.ci all`; the full host/backend gate is
  `python -m scripts.ci pre-push`. See [validation instructions](docs/validation.md).
- Hosted CI uses the same coordinator and adds Python/platform test jobs plus native-client oracle
  captures where those clients are available.

## 0.0.2

- Portable traces preserve the leading `!` on negated patterns.
- Batch methods reject a single string with `TypeError`. Pass a list for a batch of one.
- Walking a missing start path or a file raises a filesystem error on iteration.
  Supply `onerror` to collect errors and continue where possible.
- Use `policy.explain(path)` in place of the removed `decision()` hook.
  `GitIgnoreError.path` preserves the caller's spelling as a string or `None`.

## 0.0.1

- Initial Python 3.10+ release with a bundled Git-ignore matcher and an optional
  Git-native policy for configured repositories.
- Added directory walking, batch queries and traces identifying matching rules.
