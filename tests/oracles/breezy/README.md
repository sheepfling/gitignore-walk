# Breezy native oracle

The profile names below are keys in [expected.json](expected.json).
Native CI stores full captures as run artifacts.

`cases.json` carries cases from the implementation research handoff and follow-up probes. The runner
creates a disposable standalone tree for each case, isolates user configuration, disables plugins,
and records both `brz ignored` rule results and short status output. POSIX captures use a temporary
`XDG_CONFIG_HOME`; Windows captures use a temporary `BRZ_HOME`. Nested file probes add a tracked
anchor in the parent directory so the native command actually visits the target below it. On
Windows, the anchor is seeded with Breezy's working-tree API because `brz add` misresolves nested
paths; rule and status observations still come from the native CLI.

Run from the repository root:

```sh
python -m scripts.ci oracle-brz --output /tmp/brz-oracle.json
```

Capture the nested-working-tree boundary separately:

```sh
python tests/oracles/breezy/nested_tree_boundary.py \
  --output /tmp/brz-nested-tree-boundary.json
```

This probe records native short status and the policy walk in both traversal orders.

Four captured Breezy 3.3.24 profiles are committed: macOS 26 arm64 with the Homebrew client, Linux
aarch64, Linux x86_64, and Windows Server 2025 x86_64 under Python 3.12. The original 33 boolean
candidate cases and explicit regex/error cases are captured across all four profiles. The three
source-precedence cases are captured across all four profiles. The Linux x86_64 and Windows
captures contain 39 cases, with 18 profile-scoped exclusions. An additional
Debian 13 x86_64 profile uses distribution Breezy 3.3.11 with Python 3.13; all 50 boolean candidates
match there, and all three source-precedence probes match their expected winning patterns. Three
newer or platform-scoped probes are explicitly excluded. The Unicode `\\w` and `\\d` probes remain
scoped to Breezy 3.3.24/macOS: an exploratory 3.3.11/Linux run under `LC_ALL=C` omitted the queried
Unicode paths from both `brz ignored` and status when those regex rules were present, so the behavior
needs investigation before it can be treated as a comparable result. Linux native CI recaptures this
profile in a digest-pinned Debian 13 image and checks the client/Python identity and candidate results.
Three additional
source-precedence cases are captured on all four Breezy 3.3.24 profiles and the Debian 13 Breezy
3.3.11 profile: with overlapping regular
ignores, Breezy reports the global pattern before the built-in pattern, and the built-in pattern
before the branch `.bzrignore` pattern. The policy now preserves this observed global, built-in,
branch order for equal-priority rules. The live `oracle-brz` runner checks these expected winning
patterns and exits nonzero if a known boolean or winning-pattern candidate mismatches.
`capture_profiles` in `cases.json` scopes native-only probes to client profiles that have been
observed. Other profiles list excluded probe IDs in `excluded_cases` instead of treating them as
candidate mismatches or comparing their path-dependent outputs as conformance. The four added regex
cases establish whole-path matching rather than substring search, `!!RE` priority over an `!RE`
exception, and the 3.3.24 backslash normalization quirk on all four profiles. Boolean cases cover
exception priority, `!!` strong-exclude priority, trailing slash normalization, basename matching,
slash-rooted matching, whitespace preservation, no nested `.bzrignore` auto-discovery, global versus
branch exception priority, and built-in Python cache ignores without a user ignore file. A child
exception under an ignored directory makes both the exception path and a sibling path appear as
unknown in status, even when the exception target does not exist. Slash-containing strong patterns
match the full path: `!!cache/private` does not match a deeper file, while
`!!cache/private/**` does. `BRZ_HOME/breezy/ignore` is recognized as a global-ignore source. The
default-rule listing is captured separately in each result. Named capture groups are rewritten to
non-capturing groups with a warning; a native query confirms the normalized pattern still matches.
The macOS arm64 capture also records Breezy's embedded Python 3.15.2 runtime and confirms that
`RE:^foo\z` matches `foo`. `\z` became a Python `re` end anchor in Python 3.14, so this case is
restricted to client runtimes 3.14 and newer. The policy reads the runtime from `brz --version` only
when a rule uses this anchor, maps it to the equivalent `\Z` when the local interpreter is older,
and rejects it when the native client runtime predates 3.14. Other version-sensitive regex syntax is
not yet normalized or classified.
Anchored path regexes, negative lookahead, and scoped inline flags match and reject captured paths as
expected. Malformed RE patterns
fail `ignored` and `status` with exit code 3. The published global inline flag example
`RE:(?i)foo` also fails with exit code 3 in all four pinned profiles; preserve this observed native
behavior until a supported client version demonstrates otherwise. In both traversal orders, the
policy walker matches
captured status unknown/ignored paths when an exception opens an ignored parent and exposes its
siblings. A regex exception also opens an ignored parent in top-down and bottom-up walks: its target
appears as unknown while sibling files remain ignored. Without that exception, native status keeps
the ignored subtree hidden. The local policy is checked against all 53 boolean candidate cases on
macOS arm64 and 36 on Linux aarch64; the other two Breezy 3.3.24 committed profiles retain 33
checked cases. The Debian Breezy 3.3.11 profile checks 50 boolean candidates. Variable directory
scopes from `*`, `**`, and regex exceptions are captured on Breezy 3.3.24/macOS and 3.3.11/Debian;
the policy walker matches the native paths in both traversal orders. The versioned
`brz-nested-tree-boundary-3.3.24-macos-arm64.json` capture records that a parent walk stops
at a nested Breezy tree: `brz status --short` reports the child as one `nested+` directory and does
not enumerate its files, while the policy returns only the parent's `outer.txt` in both traversal
orders. A supplemental local capture at
`brz-nested-tree-boundary-3.3.24-ubuntu24.04-linuxkit-x86_64-py312.json` records the same
result with Breezy 3.3.24 and CPython 3.12.3 in an Ubuntu 24.04.5 container under Docker 29.8.0.
Its `capture_environment` records the pinned Ubuntu image digest and LinuxKit x86_64 platform;
container results do not stand in for a native Ubuntu host. Native Linux CI is configured to record
the same result on Ubuntu 24.04 x86_64, and that hosted profile still needs its first run. The live
native-backed test also checks the boundary against the installed client. Additional
regex probes cover Unicode `\\w` and `\\d`, fixed-width lookbehind, and Breezy's native parse error
for a numeric backreference to its open regex wrapper. These four probes are currently captured on
macOS arm64 only. Native fixtures cover both sides of root-anchored exception pruning on Breezy
3.3.24/macOS arm64 and 3.3.11/Debian 13 x86_64. `!./cache/keep.tmp` keeps the ignored parent
traversable and exposes the target; an unrelated `!./other/keep.tmp` leaves `cache` prunable. A
deeper `!cache/deep/keep.tmp` exception makes Breezy visit both ignored ancestors and reports the
target and siblings as unknown. Top-down
and bottom-up policy walks match the captured native paths. In the negative control, native status
reports the whole ignored `cache` directory while the file walker reports its ignored leaf, so the
assertion compares subtree meaning and separately checks that no cache file is selected as included.
With `cache/**`, native Breezy also treats the nested exception's containing directory and its
descendants as unignored, while a sibling directly under `cache` stays ignored. The portable policy
matches the captured glob and regex forms of this nested exception scope.
Broader pruning safety, source-location, and configuration-precedence coverage remain open. Breezy's
documented pattern
rule says that a
slash or regular expression is compared with the workspace-relative path, while a pattern without
a slash is compared with the final path component; the policy follows that contract.
The new probes establish whole-path regex matching rather than substring search, `!!RE` priority over
an `!RE` exception, and the pinned 3.3.24 normalization quirk that changes backslashes in `!!RE`
patterns to path separators. The portable policy mirrors these observed decisions.

The Windows capture sets a temporary `BRZ_HOME` to isolate each case. Breezy resolves its default
Windows application-data directory through the Windows shell-folder API, so changing only the
`APPDATA` process variable does not redirect the native client. The Windows-only policy test checks
the `%APPDATA%/Breezy/ignore` path selected by Breezy 3.3.24's native resolver; older published
documentation describes a `Breezy/3.0/ignore` path. A captured Windows Server 2025 probe confirms
the native resolver path, shell-folder agreement, and marker match in both `brz ignored` and the
policy. See the Windows CI artifact `brz-3.3.24-windows-default-config.json`. The Windows CI job runs
`windows_default_config.py`, which resolves the real roaming folder through Shell32, temporarily
writes a marker rule at the path returned by `breezy.bedding.user_ignore_config_path()`, checks native
`brz ignored` against the policy, and restores the previous file bytes. Its artifact reports whether
the process `APPDATA` agrees with the shell folder and preserves normalized command output. The probe
requires the explicit
`--allow-user-config-mutation` flag and is only for the disposable Windows CI account; the default
`oracle-brz` command remains isolated from the user's config. A live membership-aware walker test
tracks a file under an ignore-matched `cache/` directory. `brz ls --versioned` reports that child as
versioned, and top-down and bottom-up walks both retain it while omitting an ignored unversioned
sibling. Broader cross-profile tracked-file traversal, path encodings, and complete exception
semantics remain open. Status unknown/ignored membership is recorded separately from rule matching.

The probes are informed by Breezy's [ignore command reference](https://www.breezy-vcs.org/doc/en/user-reference/ignore-help.html),
[pattern reference](https://www.breezy-vcs.org/doc/en/user-reference/patterns-help.html), and
[working tree registration guide](https://www.breezy-vcs.org/doc/en/user-guide/controlling_registration.html).
