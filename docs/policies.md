# Ignore policies

Use a policy directly for a single tree. To reuse settings across roots, construct a
configuration and call `config.select(root)`. Its `policy` works with the same
[walker and query methods](usage.md) for every scheme.

For [application configuration](configuration.md), `ignore_walk.selection` exports the
`PolicyConfig` and `PolicySelection` unions. This optional module imports every backend.
Import individual policy modules to load only the implementation you use.

Git is the primary backend. All other schemes are experimental. Their examples describe
the tested client versions and known limitations.

Run each example from the root of the matching working tree. The examples print paths
relative to that root. Use a policy constructor for a single workspace. When reusing
settings, call `config.select(root)` and pass the result's `policy` to `IgnoreWalker`.

## Common setup questions

- **Where do I install the client?** Install it on `PATH` or provide its executable name
  or path as a string or `Path`, for example `PolicyRuntime(svn_executable="/opt/bin/svn")`.
  Prefer an absolute path for a specific binary. Commands run from the working tree.
- **How do I pass one rule?** Use `initial_excludes=["build"]`. This replaces the
  default baseline, including any metadata exclusions. To retain them, include the
  policy defaults too. Perforce's `p4ignore` is a single semicolon-delimited string.
- **Why did a command fail?** Catch `IgnoreError` around both setup and iteration.
  Inspect `error.operation` and `error.path` for context. A bad root or option can
  raise `ValueError`. See [error handling](usage.md#traverse-and-filter-directory-trees).

## Who evaluates the rules?

Choose a scheme and an execution mode together, for example `perforce-portable`,
`perforce-native` or `perforce-prefer-native`. All nine schemes accept these suffixes.

- **Portable** runs without a VCS executable. It can only use local rule sources
  and settings available to that policy.
- **Native** requires the named client. Some clients evaluate a pattern for any path.
  Others report the files visible in a working tree. An inventory cannot predict
  the status of a hypothetical file.
- **Prefer native** selects the client when available. Only a missing executable
  selects portable evaluation. A timeout, a broken installation or a failed
  workspace query is an error. The selected policy stays fixed for the walk.

| Scheme                        | Portable input                                  | Native operation                                           |
| ----------------------------- | ----------------------------------------------- | ---------------------------------------------------------- |
| [`git`](#git)                 | Git rule files and exclusions                   | `git check-ignore --no-index`                              |
| [`mercurial`](#mercurial)     | `.hgignore` and included rules                  | `hg debugignore`                                           |
| [`subversion`](#subversion)   | Supplied directory properties and runtime globs | `svn status --no-ignore --xml` inventory                   |
| [`perforce`](#perforce)       | Local P4IGNORE files                            | `p4 ignores -i` without a server query                     |
| [`fossil`](#fossil)           | Versioned or supplied ignore-glob using SQLite  | `fossil test-glob @ignore-glob` with the effective setting |
| [`breezy`](#breezy)           | `.bzrignore`, user rules and bundled defaults   | `brz ls --ignored --null` inventory                        |
| [`darcs`](#darcs)             | Repository and user boring files                | `darcs whatsnew` and `darcs show files` inventory          |
| [`sapling`](#sapling-example) | Git-compatible files in a Sapling workspace     | `sl debugignore`                                           |
| [`jujutsu`](#jujutsu-example) | Git-compatible files in a Jujutsu workspace     | `jj file list` in an isolated workspace                    |

Use [decoded settings](configuration.md#choose-an-execution-mode) for a common interface.
For typed construction, import the scheme's execution configuration directly.
For example, in a Mercurial repository:

```python
from ignore_walk.mercurial import MercurialExecutionConfig

config = MercurialExecutionConfig(mode="mercurial-native")
selection = config.select(".")
print(selection.backend, selection.policy.is_ignored("build/output.txt"))
```

### Choosing between rules and inventory

The original short modes (`mercurial`, `subversion`, `perforce`, `fossil`, `breezy`,
`darcs`, `sapling` and `jujutsu`) retain their documented behavior below. Use these
when you need optional membership, client configuration discovery or detailed
local rule provenance. For example, `mercurial` with `membership-aware = true`
uses local rules and asks `hg status` which files are tracked. `mercurial-native`
asks Mercurial to evaluate rules directly. A tracked file can still match a rule.

New native modes require a workspace except for Perforce. Inventory results can
omit files beneath unversioned directories or treat tracked files as visible.
For an explanation, check `decision.discovery_complete` and `policy.trace(path).complete`.
Native clients need not return the winning pattern or a source line. Path-based
text protocols reject line breaks in names when a result would be ambiguous.

### Limits of the experimental modes

- **Subversion** portable mode cannot discover working-copy properties. Supply
  exported rules as shown in the [configuration example](configuration.md#choose-an-execution-mode).
  Omitted property maps leave discovery incomplete. Use the short `subversion`
  mode for property discovery and local rule explanations.
- **Fossil** portable mode reads `.fossil-settings/ignore-glob` or an explicit
  `ignore-glob` string. Without an explicit setting, repository and user overrides
  are unknown. Native mode needs a client providing `test-glob`.
- **Breezy** portable mode uses bundled Breezy 3.3 defaults and the host Python
  regex engine. Native matching follows the client inventory, which can omit
  ignored files below unversioned directories.
  The short `breezy` mode queries the installed defaults and version.
- **Darcs** portable mode combines repository and user boring files with a
  configured `boringfile` inside the repository.
  It handles Python-compatible extended regular expressions and ASCII digit
  and alphabetic classes. It reports skipped expressions in diagnostics. Use
  native Darcs for tracked membership and full client regex semantics.
- **Jujutsu** native mode runs a disposable colocated repository for each walk
  or query batch. It copies ignore sources and creates empty files at the scanned
  paths. It never snapshots the user's working copy. Budget temporary space and
  time proportional to the number of files. This measures new-file visibility,
  without replicating tracked state, linked Git metadata or repository-specific
  configuration. Use `jujutsu` with membership enabled to inspect the saved tree.
- **Sapling** and **Mercurial** native modes require clients with `debugignore`.
  Unrecognized responses raise a scheme error. **Perforce** native mode reads the
  client's P4IGNORE configuration. Use `perforce` for server-backed view filtering.

## Tracked files and ignore rules

Use `decision.ignored` to inspect a rule and `decision.ignored_for_walk` to
check whether the walker filters the file. With known versioned membership,
included walks retain the file and ignored-only walks omit it. A missing
membership value means unknown. It does not mean untracked.

```python
from ignore_walk import IgnoreWalker
from ignore_walk.selection import discover_policy

policy = discover_policy(membership="require-membership").policy
for path in IgnoreWalker(policy).iter_files(selection="tracked-ignored"):
    print(path.relative_to(policy.root))

decision = policy.explain("build/keep.log")
if decision.tracked_ignored:
    print(decision.source, decision.line, decision.pattern)
```

`tracked_ignored` returns `None` when membership is unknown. Use
`decision.matches_tracking("tracked-ignored")` to raise `IgnoreError` instead.
The same three selections work with `walk()`, `iter_files()` and
`matches_tracking()`. Choose `tracked` or `untracked` for all files of one
status regardless of rules. Choose `tracked-ignored` for tracked files
that match ignore rules. Tracking walks skip workspace
markers by default, visit ignored directories and fail on unknown file status.
See [CLI examples](cli.md#find-tracked-files-that-match-ignore-rules).

| Backend    | Configuration mode for membership | Membership source                                            |
| ---------- | --------------------------------- | ------------------------------------------------------------ |
| Git        | `git-native`                      | Git index, including staged additions                        |
| Mercurial  | `mercurial`                       | Working copy status                                          |
| Subversion | `subversion`                      | Working copy status and properties                           |
| Perforce   | `perforce`                        | Client view, have list and opened files, with network access |
| Fossil     | `fossil`                          | Checkout and current check-in listings                       |
| Breezy     | `breezy`                          | Versioned listing                                            |
| Darcs      | `darcs` or `darcs-native`         | Managed paths and add candidates                             |
| Sapling    | `sapling`                         | Working copy status                                          |
| Jujutsu    | `jujutsu`                         | Saved working-copy tree                                      |

Automatic discovery chooses these policies by default when the required
client and permissions are available. See [automatic selection](doctor.md#automatic-selection)
for strict and client-free alternatives.

Automatic Darcs selection reports `darcs-hybrid`. Darcs excludes managed
paths from add-candidate testing, so automatic queries apply the portable
boring-file matcher to managed paths. Check `discovery_complete` and
`diagnostics` for unsupported patterns. Explicit native Darcs queries keep
the client's candidate semantics.

For explicit configuration, set `membership-aware = true` with the modes above except Darcs, which
already includes managed paths in its native result. Other native execution
modes can be rule queries or inventories with different semantics. Explicit
walker exclusions and workspace boundaries still apply.

## Git

Automatic selection in a Git checkout reports `selection.backend == "git-hybrid"`
when membership is available. It reads `core.ignoreCase` and `core.excludesFile`
through Git at selection time, including Git configuration includes. Select again
after changing those settings. Each walk, explanation batch or stream reads one
fresh index snapshot. The portable matcher evaluates rules, so its pattern and
ASCII case-folding limits apply. For Git's own matcher with tracking information,
choose `GitNativePolicy(".", membership_aware=True)`.

`git-hybrid` is the automatic backend name. Use `mode = "auto"` in configuration.
Explicit portable, native and prefer-native settings keep their existing behavior.

```python
from ignore_walk import IgnoreWalker
from ignore_walk.git import GitPortablePolicy

walker = IgnoreWalker(GitPortablePolicy("."))
for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

Use the same policy for decisions and traversal. Configure `initial_excludes` and any
custom Git matcher when creating the policy.

The portable policy evaluates applicable rules from:

- Root and nested `.gitignore` files.
- Repository `info/exclude`, when discoverable.
- The conventional user-global Git ignore file.
- Explicit caller-provided `initial_excludes`.

It discovers an enclosing repository by walking upward, including worktree `.git` files, but does
not require a repository.

The matcher evaluates the patterns itself without launching Git. It intentionally does not
interpret Git configuration such as custom `core.excludesFile` paths or conditional includes.

Portable matching is case-sensitive by default. For example, `*.tmp` leaves `REPORT.TMP`
visible. Use `GitPortablePolicy(".", case_sensitive=False)` to match ASCII letters in either
case, including directory names and baseline exclusions. The same option works on
`GitPortablePolicyConfig`, `parse_gitignore` and `RegexMatcher`. A custom
matcher controls its own case handling. Choose `GitNativePolicy` to honor Git's
`core.ignoreCase` setting automatically.

### Git-native matching

When you need Git's actual configured ignore behavior:

```python
from ignore_walk import IgnoreWalker
from ignore_walk.git import GitNativePolicy

policy = GitNativePolicy(".")

for decision in policy.explain_many(
    [
        "build/output.txt",
        "docs/guide.md",
    ]
):
    print(
        decision.path.relative_to(policy.root),
        decision.ignored,
        decision.source,
        decision.line,
        decision.pattern,
    )

walker = IgnoreWalker(policy)

for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

This policy uses `git check-ignore --no-index` and requires an installed Git executable and a
non-bare working tree. Direct construction requires the worktree root by default.
Use `GitNativePolicy("docs", allow_subdirectory=True)` to scan a subdirectory,
or set `allow-subdirectory = true` in Git native or prefer-native configuration.
Automatic selection enables this option for Git.

It honors Git configuration, including `core.excludesFile`, linked worktrees, and configuration includes.

Because matching uses `--no-index`, tracked files can still match ignore rules. **Ignore-rule
evaluation is not the same as Git status.**

With `GitNativePolicy(".", membership_aware=True)`, each walk, explanation
batch or lazy explanation stream reads one fresh `git ls-files --cached -z`
snapshot. Tracked descendants keep ignored parents traversable. Files removed
from the index stop being tracked on the next operation, even if still on disk.
Missing files and symlinks are never added to a walk from the index.

To keep local rule parsing and reuse an index snapshot, pass
`index=GitNativePolicy(".").read_index()` to `GitPortablePolicy(".")` at the
same root. Only reading the snapshot needs Git. Capture it again after index
changes. Caller-supplied `initial_excludes` remain hard exclusions.

### Prefer Git with an explicit fallback

Use `GitPreferNativePolicyConfig` when the portable evaluator is acceptable if Git is missing.
Use `GitNativePolicyConfig` when Git is required.

```python
import logging

from ignore_walk import IgnoreWalker
from ignore_walk.git import GitPreferNativePolicyConfig

selection = GitPreferNativePolicyConfig().select(".")
if selection.fallback_reason is not None:
    logging.getLogger(__name__).warning(
        "Using %s after fallback: %s", selection.backend, selection.fallback_reason
    )
walker = IgnoreWalker(selection.policy)
```

`GitPortablePolicyConfig` selects portable Git rules. `GitNativePolicyConfig` requires Git.
Use `GitPreferNativePolicyConfig` to allow fallback for Git.
The Git configs accept `initial_excludes`. Native modes also
accept `timeout`. Pass `environment` and `git_executable` through `PolicyRuntime` at selection.

Selection happens immediately, before iteration. The result's `mode` records the requested config;
`backend` records the resolver actually selected. Explicit Git selections use `"git-native"` or
`"git-portable"`.
Checking the Git selection’s `backend` narrows `policy` to its concrete type for static
type checkers. Git sets `fallback_reason` to `"git-executable-missing"` on fallback.
The experimental schemes report `"executable-missing"`. Otherwise the value is `None`. The library
does not log automatically; inspect `backend` or `fallback_reason` and report it at the level your
application needs. The returned policy never switches backends during queries or walks. Permissions,
timeouts, invalid repositories, broken configuration, and later subprocess failures remain errors.
An existing executable whose interpreter/loader is missing is not a missing Git.

`environment` is a complete environment, not an overlay. Both `PolicyRuntime` and `GitPortablePolicy`
use supplied HOME/USERPROFILE and XDG_CONFIG_HOME for conventional global ignores without consulting
ambient variables. An explicit environment without these locations has no conventional global file.
Omitting the portable policy's environment retains its existing ambient discovery behavior.

Fallback handles ancestor/nested `.gitignore`, discoverable `info/exclude`, and conventional global
ignores. It **does not read Git configuration**, including custom `core.excludesFile` or includes,
so its results can differ from native Git. Use strict Git mode when these settings are required.

## Mercurial

The portable policy reads [Mercurial ignore files](https://www.mercurial-scm.org/help/topics/hgignore)
without launching `hg`. It supports regexp, glob, rootglob, `include` and `subinclude`
[patterns](https://www.mercurial-scm.org/help/topics/patterns). Supply extra files explicitly
or use `read_client_config=True` to discover `ui.ignore` files with `hg config`. The workspace
rules take precedence. Configuration lookup failures are reported to the caller.

```python
from ignore_walk import IgnoreWalker
from ignore_walk.mercurial import MercurialPolicyConfig

selection = MercurialPolicyConfig().select(".")
walker = IgnoreWalker(selection.policy)

for decision in selection.policy.explain_many(["build/output.txt", "docs/guide.md"]):
    print(
        decision.path.relative_to(walker.root),
        decision.ignored,
        decision.source,
        decision.line,
        decision.scope,
    )

for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

Mercurial ignore matching is local and portable by default. Set `membership_aware=True` when
constructing `MercurialPolicyConfig` to make read-only `hg status --all --unknown --ignored -0`
queries annotate known file membership as `"versioned"` or `"unversioned"`; rule matching remains
independent of that annotation. Membership-aware walks select versioned paths as included even when
they match `.hgignore`, and they keep ignored-only selection for ignored unversioned paths. This
option requires the `hg` executable and a real working copy.
Paths omitted by native status remain unknown. Each direct query, batch, or walk uses one captured
status snapshot. Mercurial sparse checkouts can omit files that are versioned in repository history;
the policy leaves those paths unknown instead of inferring membership from sparse rules or an ignore
match. Membership-aware walks select only regular files present in the captured native status
snapshot, so a physically present untracked file outside the active sparse profile is not yielded.

The policy discovers the enclosing `.hg` workspace, reads its root `.hgignore`, and loads any
additional files passed with `ignore_files`. Relative extra-file paths are resolved from the
workspace root. With `read_client_config=True`, Mercurial's `hg config --debug ui` command discovers
the effective configured files and their order; this requires the `hg` executable, while rule
matching remains local and portable. Relative configured paths use the workspace root, and `~` paths
use the discovery environment's home directory. Membership is not queried unless
`membership_aware=True`; even then, an ignored match does not imply that a path is absent from
version control. `initial_excludes` is a policy baseline and
defaults to excluding `.hg` metadata.
Walks also stop at nested `.hg` workspaces, matching parent-repository status enumeration.

Mercurial rules are additive: `!` is not a negation operator. Because this implementation does not
support inclusion exceptions, an ignored directory can be pruned safely. Missing include sources
produce diagnostics and set `discovery_complete=False`; include cycles are reported without
recursing indefinitely. Unsupported or malformed patterns raise `MercurialIgnoreError`.

Mercurial's matcher treats regexes and glob wildcards as bytes. The portable evaluator encodes paths
as UTF-8 with `surrogateescape`: regex `\w`/`\d` classes and case-insensitive matching stay
byte-oriented, and glob `?` consumes one byte. For example, a single `?` does not match the
two-byte UTF-8 spelling of `é`, while `??` does; literal UTF-8 patterns still match. Python's
Unicode-only `(?u)` regex flag is rejected, matching Mercurial's byte regex mode.

The implementation is compared with captured Mercurial 7.2.4/macOS arm64, 7.0.1/Linux aarch64 and
x86_64, and 7.1.2/Windows Server 2025 x86_64 profiles for path matching and ignored-file walking.
The Windows capture has five path skips and one symlink-dependent walk skip; those cases are not
claimed as conformance. The four-profile corpus is still limited evidence, not full cross-platform
certification. See the [Mercurial cases](../tests/oracles/hg/cases.json) and
[reproduction steps](../tests/oracles/hg/README.md).

## Subversion

`SubversionPolicyConfig` explicitly selects native Subversion property discovery. It requires the
`svn` executable, evaluates versioned `svn:ignore` and inherited `svn:global-ignores` properties,
and can read `[miscellany] global-ignores` from an explicitly selected `config_dir/config` file.
When the setting is absent, it uses Subversion's built-in default patterns; an explicitly empty
setting disables those defaults. Additional runtime patterns can be supplied through
`global_ignores`. Without `config_dir`, it reads `/etc/subversion/config` followed by
`$HOME/.subversion/config` (using the supplied `environment`); a per-user setting overrides a
system setting. On Windows it reads machine and user Registry settings along with the standard
`PROGRAMDATA` and `APPDATA` config files, following [Subversion's documented source precedence](https://svnbook.red-bean.com/en/1.7/svn-book.html#svn.advanced.confarea.windows-registry).
It reports inaccessible Registry sources as incomplete. By default, it does not query versioned
membership. Set `membership_aware=True` to query verbose native status and add known `"versioned"`
or `"unversioned"` membership to each `IgnoreDecision`; paths absent from the status listing remain
unknown. The `ignored` field continues to report the rule match. In membership-aware walks, known
versioned entries are selected as included even if a rule matches. This option adds a native status
command for each discovered working-copy snapshot. Status values such as normal, modified, added,
deleted, missing, replaced, obstructed, and conflicted are treated as versioned; native unversioned
and ignored entries are treated as unversioned. The live status-transition test covers these states.
A file below an obstructed directory can still be reached by filesystem traversal even though native
status omits it; its membership stays unknown. In sparse working copies, a tracked file omitted at
`depth=empty` stays unknown, while a local unversioned file listed by `svn status` remains walkable.
When both a rule and native status identify an ignored directory, the walker skips its
subtree for included walks and returns its files for ignored walks. For example, a rule for
`cache` can exclude `cache/readme.txt` from traversal even though the file itself matches
no rule. Versioned directories stay traversable. The walker excludes `.svn` metadata by
default and stops at
nested `.svn` working copies. It follows externals
that native `svn status` identifies and loads versioned ignore
properties within each listed external working copy, including nested externals; properties from an
outer working copy do not leak across a nested external boundary. This initial policy is compared
against Subversion 1.15.0/macOS
arm64, 1.14.5/Linux aarch64 and x86_64, and 1.14.5/SlikSvn Windows x86_64 profiles, not broad
client/platform certification. See the
[Subversion oracle notes](../tests/oracles/svn/README.md).

The property behavior follows Subversion's documented distinction: `svn:ignore` applies to
children of its directory, while `svn:global-ignores` applies through the directory's subtree. Both
properties use additive filename globs; they do not use Git's `!` negation syntax. See the
[Subversion ignore-property documentation](https://subversion.apache.org/blog/2013-06-26-repository-dictated-configuration-part-3-global-ignores.html).
The policy also asks `svn proplist --show-inherited-props` for `svn:global-ignores` inherited from
repository ancestors above the working-copy root; the source URL is retained in each decision.

```python
from ignore_walk import IgnoreWalker
from ignore_walk.subversion import SubversionPolicyConfig

selection = SubversionPolicyConfig(
    global_ignores=["*.local-cache"],
).select(".")
walker = IgnoreWalker(selection.policy)

for decision in selection.policy.explain_many(["build/output.tmp", "src/main.py"]):
    print(
        decision.path.relative_to(walker.root),
        decision.ignored,
        decision.source,
        decision.property_name,
    )

for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

`config_dir` is passed to native `svn` commands and overrides standard system/user config sources;
its `config` file supplies `[miscellany] global-ignores` when present. Without it, the policy reads
standard system and per-user INI files in native precedence order and Windows Registry values on
Windows. If no discovered config defines `global-ignores`, Subversion's built-in default pattern list
is used; an explicit empty value disables that list. The `global_ignores` field adds patterns to the
effective configured or built-in set.

## Perforce

List files using local P4IGNORE rules, without contacting the server.

```python
from ignore_walk import IgnoreWalker
from ignore_walk.perforce import PerforceIgnorePolicy

walker = IgnoreWalker(PerforceIgnorePolicy("."))
for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

Perforce and Sapling check workspace case sensitivity once at construction, without writing
probe files. On a case-insensitive workspace, `*.tmp` also matches `REPORT.TMP`. This covers
ASCII case differences. The check assumes one case behavior across the workspace. Native
comparisons covered case-insensitive macOS and case-sensitive Linux. Windows client behavior
for this scenario remains unverified.

`PerforcePolicyConfig` explicitly selects the local P4IGNORE evaluator. The caller supplies the
traversal root; no P4 server is required for local rule matching. It reads `P4IGNORE` from the
supplied environment, or checks `.p4ignore` followed by `p4ignore.txt` when the setting is absent. Set
`read_client_config=True` to have the installed P4 client resolve `P4CONFIG` and report its
effective `P4IGNORE` setting. This option invokes `p4 set` for each queried directory; an explicit
`p4ignore=` value takes precedence and keeps evaluation client-independent.
Set `discover_client_workspace=True` to ask `p4 -ztag info` for the configured client root. This
lets the evaluator find ignore files above a nested traversal root while continuing to reject
targets outside the caller's root. Workspace discovery requires a configured P4 client/server
connection and is independent of `read_client_config`.
Set `client_view_aware=True` with workspace discovery to omit files that `p4 -ztag where` reports as
unmapped or explicitly excluded. This affects walker file selection only; it does not alter
P4IGNORE decisions. Set `membership_aware=True` to query `p4 have` and `p4 opened` and annotate
decisions with known versioned or unversioned membership. Submitted files and files opened for add,
edit, or delete are versioned; present files absent from those lists are unversioned. Directories,
missing unlisted paths, and dangling symlinks remain unknown. On case-insensitive filesystems,
filesystem identity preserves membership when a query uses different casing from Perforce's path
record. This requires a configured connected P4 client and is independent of ignore matching and
client-view filtering. Membership-aware walks select known versioned files as included even when
P4IGNORE matches them; the ignored selection omits those files. Directories remain traversable
because an unmapped directory can still contain files mapped by a wildcard view rule.
The file list uses semicolon separators. The captured precedence is deepest source directory first,
then earliest configured filename at that level, then the last matching line in that file. The
supported subset includes `*`, `**`, leading-slash rules anchored to their ignore file, trailing-slash
directory rules, and `!` exceptions. On Windows, the evaluator normalizes backslashes in rule
text to / after handling the documented `\#` comment escape. Perforce describes rule paths as
local filepath syntax, says Unix-style paths work on Windows, and explicitly documents `\` as a
root anchor or directory-only suffix. Five focused Windows cases cover two root-anchor forms,
two directory-only forms, and one interior separator. Their expected outcomes still await review
of a native Windows capture; they do not establish Windows corpus parity. The walker does not
prune ignored directories, so an exception can re-include a descendant. Broader pattern edge cases
are not implemented. It trims ASCII spaces around each rule, preserves interior spaces and tabs, and
supports the documented `\#` comment escape. All 42 boolean candidates and six platform-dependent
cases match their applicable P4/P4 Server 2026.1 observations on macOS arm64, Debian 13 Linux x86_64,
and Ubuntu 24.04 Linux x86_64. Three path-boundary probes separately record cases where `p4 add`
rejects a filename before ignore eligibility can be evaluated. See the
[Perforce oracle notes](../tests/oracles/perforce/README.md).

## Fossil

Choose Fossil explicitly to evaluate its effective `ignore-glob` setting. The policy discovers the
checkout root from `_FOSSIL_` or `.fslckout`, asks Fossil for the effective setting (including its
versioned/local/global precedence), and evaluates patterns locally with SQLite `GLOB` semantics:

```python
from ignore_walk import IgnoreWalker
from ignore_walk.fossil import FossilPolicyConfig

selection = FossilPolicyConfig().select(".")
walker = IgnoreWalker(selection.policy)

for decision in selection.policy.explain_many(["build/output.tmp", "src/main.py"]):
    print(decision.path.relative_to(walker.root), decision.ignored, decision.pattern)

for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

Fossil patterns match complete workspace-relative paths; `*` may cross `/`. ASCII whitespace and
commas separate patterns; Unicode whitespace remains pattern data. Quoted patterns can contain
those separators, `#` is ordinary pattern
data, and a backslash does not escape those separators. Patterns are additive with no `!` negation.
Ignored directory matches can be pruned. The default baseline excludes Fossil checkout markers from
included walks; `selection="ignored"` and `selection="all"` can still return those marker files.
Native `fossil extras` output agrees with included and ignored selections for the captured untracked
traversal fixture. Parent walks also stop at nested Fossil checkouts, matching native
`fossil extras` on Fossil 2.28/macOS arm64. Decisions report ignore-rule matches independently
from tracked membership.

`FossilPolicyConfig(membership_aware=True)` combines `fossil ls` and `fossil ls -r current`
once per walk or batch. This covers pending additions and both names of a pending rename
without the optional Fossil JSON extension. Use this mode only with single-line file names.
The listings use line breaks as delimiters, so querying a file name containing a line break
raises `FossilIgnoreError`. Membership remains `None` for directories.

This initial implementation matches 41 boolean
candidates on Fossil 2.28/macOS arm64, 2.26/Linux aarch64 and
x86_64, and 2.23/Ubuntu 24.04 x86_64. Captured probes cover range classes, Unicode `?`, case
sensitivity, class-negation markers, unmatched brackets, and Unicode whitespace inside and around
patterns. Other tokenizer boundaries and broader
platform/client coverage remain open. Membership-aware walks keep scheduled additions, edits,
renames, and missing tracked paths separate from ignored unversioned files in both top-down and
bottom-up traversal. The default Fossil config also keeps `.fslckout` and `_FOSSIL_` out of included
results; pass `initial_excludes=()` to replace that baseline when the checkout marker should be
yielded. The membership-transition test covers Fossil 2.28 on macOS arm64 and also runs in
the Ubuntu native-client job. See
the [Fossil glob documentation](https://fossil-scm.org/home/doc/trunk/www/globs.md) and
[oracle notes](../tests/oracles/fossil/README.md).

## Breezy

`BreezyPolicyConfig` explicitly selects Breezy rule evaluation. It requires `brz` to query the
client's version-specific built-in ignore rules, then evaluates those defaults alongside the
standard user ignore file and the working tree's root `.bzrignore`:

```python
from ignore_walk import IgnoreWalker
from ignore_walk.breezy import BreezyPolicyConfig

selection = BreezyPolicyConfig().select(".")
walker = IgnoreWalker(selection.policy)

for decision in selection.policy.explain_many(["build/output.tmp", "src/main.py"]):
    print(decision.path.relative_to(walker.root), decision.ignored, decision.source, decision.line)

for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

The evaluator supports basename and workspace-relative globs, `**`, `RE:` regular expressions,
exceptions (`!`), and strong exclusions (`!!`). Patterns with a slash match the complete
workspace-relative path; patterns without a slash match its final component. An exception below an
ignored directory keeps the directory traversable, even if the exception's target is absent. A
wildcard or regex exception also reopens its matching nested directory for siblings and descendants,
without unignoring a sibling in an ancestor directory. Parent walks stop at nested Breezy trees;
this boundary is captured with Breezy 3.3.24 on macOS arm64. Rule decisions and pruning are
separate: an ignored parent can remain a traversal candidate. `initial_excludes` defaults to `.bzr`
metadata. Named regex
capture groups are normalized to non-capturing groups and
reported as diagnostics; malformed regexes raise `BreezyIgnoreError`. By default the policy does
not inspect versioned membership. Set `membership_aware=True` to query Breezy's NUL-delimited
`brz ls --from-root --recursive --versioned` listing. Present listed files are reported as
versioned; present unlisted files are unversioned. Directories and missing or deleted files remain
membership-unknown because Breezy omits missing files from this listing. Membership stays separate
from ignore matching, so an ignored versioned file is still selected by an included walk. Symlink
membership uses the queried lexical repository path even though rule evaluation resolves the target;
this includes tracked symlinks to directories.
When a `RE:` rule uses Python 3.14's `\z` end anchor, the policy checks the Python runtime reported
by `brz --version`: it maps the equivalent anchor to `\Z` on older local Python versions and
preserves Breezy's parse error when the native client uses an older runtime. The 53 boolean
candidates on Breezy 3.3.24/macOS arm64 and 36 on Linux aarch64
include exact-path versus `/**` strong exclusions, `BRZ_HOME` global-ignore discovery, negative
lookahead, scoped inline regex flags, and variable wildcard/regex exception scopes. Linux x86_64 and
Windows Server 2025 x86_64 captures contain 33 checked cases; Breezy 3.3.11/Debian 13 x86_64 matches
48 boolean candidates, including the variable exception scopes. Native winning-pattern probes
establish regular source order as global ignores,
built-in defaults, then branch `.bzrignore` on macOS arm64 and Linux aarch64. Both profiles also
reject `RE:(?i)foo` with a native invalid-pattern error, despite the published pattern guide showing
that form. Other regex, global-config, and platform behavior remain open; see the
[Breezy oracle notes](../tests/oracles/breezy/README.md), [Breezy pattern
reference](https://www.breezy-vcs.org/doc/en/user-reference/patterns-help.html), and
[Python regular-expression reference](https://docs.python.org/3/library/re.html).

## Darcs

List managed files and candidates for addition. This requires `darcs` on `PATH`.

```python
from ignore_walk import IgnoreWalker
from ignore_walk.darcs import DarcsBoringPolicy

walker = IgnoreWalker(DarcsBoringPolicy("."))
for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

`DarcsPolicyConfig` explicitly selects Darcs' native boring-candidate behavior. It requires a Darcs
repository and the `darcs` executable. The policy asks Darcs for add candidates and managed paths,
so files already under version control remain included even when their names match a boring rule.
It keeps ignored directories traversable and excludes `_darcs` metadata by default. Each query batch
uses one pair of native inventory commands; a walker holds one inventory for the duration of that
walk. Managed paths use Darcs' NUL-delimited output; ambiguous line-oriented candidate output falls
back to a targeted dry-run query for each requested path. The policy delegates the ERE dialect and
user/repository preference discovery to Darcs rather than emulating them in Python. The captured
corpus matches eighteen closed cases on Darcs 2.18.5/macOS arm64 and Debian Sid x86_64 and arm64,
plus Darcs 2.18.4 in Debian 13 x86_64 and arm64 containers. Separate nested-repository captures on
Darcs 2.18.5/macOS arm64 and in the Debian Sid containers confirm that the walker follows native
add candidates in both traversal orders and excludes nested `_darcs` metadata. The documented
`boringfile` precedence disagrees with the tested clients: they keep local boring rules active
alongside a configured `boringfile`. The policy delegates this behavior to Darcs. See the
[Darcs oracle notes](../tests/oracles/darcs/README.md).

## Sapling and Jujutsu

### Sapling example

```python
from ignore_walk import IgnoreWalker
from ignore_walk.sapling import SaplingIgnorePolicy

walker = IgnoreWalker(SaplingIgnorePolicy("."))
for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

### Jujutsu example

```python
from ignore_walk import IgnoreWalker
from ignore_walk.jujutsu import JujutsuIgnorePolicy

walker = IgnoreWalker(JujutsuIgnorePolicy("."))
for path in walker.iter_files():
    print(path.relative_to(walker.root))
```

### Compatibility and membership

`SaplingPolicyConfig` and `JujutsuPolicyConfig` select policies for the captured Git-compatible
ignore behavior. Both reuse the Git ignore matcher while resolving each system's workspace markers
and supported sources separately. Ignore-only queries are client-independent; each scheme can
optionally query native data for version-control membership:

- Sapling follows workspace case sensitivity. Jujutsu retains case-sensitive matching.
- Sapling discovers the nearest `.sl` or `.git` workspace. `.sl` mode reads workspace `.gitignore`
  files only. `.git` mode also reads XDG Git ignores and `.git/info/exclude`.
- `SaplingPolicyConfig(membership_aware=True)` runs read-only `sl status --all --print0`. It
  reports known versioned and unversioned membership separately from ignore matches. Status-omitted
  paths remain unknown; the option requires Sapling to be installed.
- `JujutsuPolicyConfig(membership_aware=True)` runs `jj --ignore-working-copy file list` so it
  reads the saved working-copy tree without snapshotting filesystem changes. Saved-tree files are
  versioned; present files absent from that tree are unversioned; absent unlisted paths and
  directories remain unknown. This option requires Jujutsu to be installed.
- Jujutsu discovers the nearest `.jj` workspace. Both colocated and non-colocated modes read
  workspace `.gitignore` files and XDG Git ignores. A colocated `.git/info/exclude` is read when
  present; an outer Git repository's exclude file is not inherited.
- In a linked Git worktree, Git and Sapling `.git` mode use the shared Git directory's
  `info/exclude`; colocated Jujutsu uses that worktree's own Git directory. Native captures cover
  the three clients on macOS arm64 and Debian 13 Linux arm64/x86_64.
- When all three source levels are present, workspace `.gitignore` overrides `.git/info/exclude`,
  which overrides the XDG ignore file.
- Native captures also confirm that Sapling `.git` mode and both Jujutsu modes honor a custom
  `core.excludesFile`; Sapling `.sl` mode does not. Pass the resolved ignore-file path as
  `global_excludes_file` to the corresponding policy config, or set `read_git_config=True` to ask
  the configured Git executable to resolve system/user settings and their included files. The
  user setting overrides the system setting; when neither exists, discovery uses the XDG default.
  An explicitly empty setting disables the global source. A repository-local setting overrides
  system and user values. Native captures also cover `gitdir`, `onbranch:main`, matching
  `hasconfig:remote.*.url` conditional includes, and repository-local precedence. For
  non-colocated Jujutsu, the policy uses the workspace's internal Git store as condition context
  unless the caller supplies `GIT_DIR`. That caller context affects the Git config lookup; native
  Sapling and Jujutsu probes kept their workspace context and did not apply a `gitdir` include
  selected by the alternate `GIT_DIR`. Git documents config scope and include behavior in
  [git-config](https://git-scm.com/docs/git-config), and ignore precedence in the
  [Git ignore documentation](https://git-scm.com/docs/gitignore).

Native live checks also cover Git's environment-injected `GIT_CONFIG_COUNT` entries. Sapling `.git`
mode and both Jujutsu modes honor an injected `core.excludesFile`, while Sapling `.sl` mode ignores
Git config. With `read_git_config=True`, the policy uses Git's config resolver and follows the same
environment-provided value.

Conditional include support follows the configured Git executable's version. Git 2.56 added
`worktree:` includes and supports their case-insensitive `worktree/i:` form. The captured Sapling
`.git` mode honors both; Jujutsu 0.47.1 does not honor either natively in colocated mode. With
`read_git_config=True` and Git 2.56 or newer, the Jujutsu policy follows Git's resolved
`core.excludesFile`, so those cases can differ from native Jujutsu. See the
[compatibility probes](../tests/oracles/compat/README.md).

The captured pattern matrix also covers directory-level negation barriers, child re-inclusion,
workspace-root anchoring, and recursive `**`; both policy decisions and walker selections match the
captured native results for those cases.

Jujutsu changed how it reads in-tree `.gitignore` symlinks in version 0.46.0. Captures show that
0.45.1 follows a nested symlinked `.gitignore`, while 0.46.0 and 0.47.1 skip it. The policy defaults
to the 0.46.0+ behavior. To match Jujutsu 0.45.1, set
`follow_symlinked_gitignore=True` in `JujutsuPolicyConfig`; the read-only policy does not invoke
`jj` to detect the client's version. The release change is documented in the
[Jujutsu 0.46.0 notes](https://github.com/jj-vcs/jj/releases/tag/v0.46.0); see the
[compatibility checks](../tests/oracles/compat/README.md) to reproduce the comparison.

Enable Git system/user config discovery when you need the configured `core.excludesFile`:

```python
from ignore_walk.jujutsu import JujutsuPolicyConfig

selection = JujutsuPolicyConfig(read_git_config=True).select(".")
print(selection.policy.is_ignored("debug.log"))
```

This runs `git config` during selection; lookup failures raise `GitIgnoreError`. Set
`global_excludes_file` instead when the caller already knows the effective path, avoiding the Git
executable requirement.

The caller's root remains the query and traversal bound, while `workspace_root` reports the
discovered VCS root. The policy baseline excludes `.sl` or `.git` for Sapling, depending on
storage mode, and `.jj` for Jujutsu. By default, these policies do not query versioned membership or
read Git config. Both can query membership with `membership_aware=True`; Jujutsu reads its saved tree
without invoking the snapshotting status command. Git config discovery requires
`read_git_config=True` and Git. The captured behavior covers Sapling 0.2.20261103 and
Jujutsu 0.47.1 on macOS arm64 and Debian 13 Linux arm64/x86_64.
See the [compatibility checks](../tests/oracles/compat/README.md) for the capture command.

## References

Use the upstream documentation for rule syntax and client commands. The linked
checks show which behavior this library compares against installed clients.

- **Git** — [Ignore rules](https://git-scm.com/docs/gitignore),
  [check-ignore](https://git-scm.com/docs/git-check-ignore),
  [configuration](https://git-scm.com/docs/git-config) and [Git checks](../tests/oracles/git/README.md).
- **Mercurial** — [Ignore files](https://www.mercurial-scm.org/help/topics/hgignore),
  [patterns](https://www.mercurial-scm.org/help/topics/patterns) and [Mercurial checks](../tests/oracles/hg/README.md).
- **Subversion** — [Ignore properties](https://subversion.apache.org/blog/2013-06-26-repository-dictated-configuration-part-3-global-ignores.html)
  and [Subversion checks](../tests/oracles/svn/README.md).
- **Perforce** — [P4IGNORE](https://help.perforce.com/helix-core/server-apps/cmdref/current/content/CmdRef/P4IGNORE.html),
  [p4 ignores](https://help.perforce.com/helix-core/server-apps/cmdref/current/Content/CmdRef/p4_ignores.html)
  and [Perforce checks](../tests/oracles/perforce/README.md).
- **Fossil** — [File name globs](https://fossil-scm.org/home/doc/trunk/www/globs.md)
  and [Fossil checks](../tests/oracles/fossil/README.md).
- **Breezy** — [Patterns](https://www.breezy-vcs.org/doc/en/user-reference/patterns-help.html)
  and [Breezy checks](../tests/oracles/breezy/README.md).
- **Darcs** — [Repository and user preferences](https://darcs.net/Using/Configuration)
  and [Darcs boring-file checks](../tests/oracles/darcs/README.md).
- **Sapling** — [Adding files](https://sapling-scm.com/docs/commands/add/),
  [status](https://sapling-scm.com/docs/commands/status/) and [Sapling checks](../tests/oracles/compat/README.md).
- **Jujutsu** — [Working copy](https://docs.jj-vcs.dev/latest/working-copy/),
  [CLI reference](https://docs.jj-vcs.dev/latest/cli-reference/) and [Jujutsu checks](../tests/oracles/compat/README.md).
