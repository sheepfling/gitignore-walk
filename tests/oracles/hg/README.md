# Mercurial native oracle

`cases.json` contains candidate behaviors derived from the implementation research handoff. The
candidate values are hypotheses until they are compared with a captured Mercurial result. Open
questions have no guessed expected boolean.

Run the probes from the repository root:

```sh
python tests/oracles/hg/run.py
```

To use the shared local/CI command and choose a capture path:

```sh
python -m scripts.ci oracle-hg \
  --output /tmp/hg-oracle.json \
  --walk-output /tmp/hg-walk-oracle.json \
  --sparse-refresh-output /tmp/hg-sparse-refresh.json
```

GitHub Actions runs the same Mercurial oracle runners in platform-specific jobs and uploads
workflow artifacts. The main path runner records single-path `debugignore` observations; the walk
runner records `status --ignored` plus `status --unknown` file walks. The committed captures cover
macOS arm64 Mercurial 7.2.4, Debian 13 Linux aarch64 and x86_64 Mercurial 7.0.1, and Windows
Server 2025 x86_64 Mercurial 7.1.2. A Debian 13 aarch64 container on LinuxKit also captures
Mercurial 7.2.4 under CPython 3.13.18, extending the latest-release profile to Linux. Its 73 path
cases have 71 matching closed observations and two open native-client errors; all six native walk
fixtures match. A hosted Ubuntu x86_64 capture records Mercurial 6.7.2 from
the native Linux CI job. A supplementary Ubuntu 24.04 x86_64 container capture of the same 6.7.2
client extends its config-precedence coverage; the container uses LinuxKit's x86_64 kernel.
The hosted runner's full 73-case capture is retained as
`results/hg-6.7.2-ubuntu-24.04-x86_64.json` and replayed by the Mercurial test suite: 71 closed
observations match the policy, and the include-cycle and nested-subinclude client errors remain open.
The current Mercurial 7.2.4 Windows profile is installed from a checksum-pinned
CPython 3.12 wheel; the Windows job also runs the focused membership-transition test against that
executable to compare its status behavior with the system-installed Mercurial. The original 48
path cases include case-sensitive glob
matching, Unicode normalization-form sensitivity, missing-source behavior, an external include
symlink, an undecodable byte in a glob pattern, and trailing-space behavior: glob rules trim trailing
spaces, while regexp
rules keep them. Regex cases also capture unanchored search, explicit start anchoring, and scoped
inline flags. Two additional source-boundary cases capture an include through a directory symlink
outside the workspace and a dangling symlink include. Mercurial follows the first; the second warns
and skips the source. The policy follows the valid external source and reports incomplete discovery
for the dangling source. These two cases are captured on macOS arm64 and Debian 13 Linux x86_64.
The hosted Linux 6.7.2 profile has 64 matching boolean comparisons and a matching structured
invalid-syntax result; the nested-subinclude and include-cycle behaviors remain open native errors.
Its six captured walk fixtures all match.
Fourteen regex-extension probes cover lookaround, word boundaries, backreferences, newline matching,
and inline flags. All fourteen captures on macOS arm64, Debian 13 Linux aarch64 and x86_64, hosted
Ubuntu x86_64, and Windows Server 2025 x86_64 agree with the evaluator.
Three additional probes cover the `a`, `L`, and `x` inline regex flags. Captures on Mercurial
7.2.4/macOS arm64, 6.7.2/hosted Ubuntu x86_64, and 7.1.2/Windows x86_64 match the evaluator: ASCII
and locale byte classes reject a UTF-8 non-ASCII letter under `LC_ALL=C`, while verbose mode accepts
whitespace and a trailing regex comment. Mercurial 7.1.2 on Windows matches the same `é` path with
`(?L)`; the policy reflects this platform result using Windows' active code page. All three cases
are included in live-client differential tests and both versioned Debian 13 Mercurial 7.0.1 profiles.
An unreadable
included file is skipped by native Mercurial with a warning; the
policy reports `discovery_complete=False` with a source-unavailable diagnostic. Config discovery
fixtures cover named entries, home-relative paths, repository configuration, and an included
`.hg/hgrc` file. Eight additional byte-semantics cases are captured on Mercurial 7.2.4/macOS arm64
and Mercurial 7.0.1/Debian 13 Linux aarch64 and x86_64. They show regex character classes and case
folding are byte-oriented, UTF-8 literals still match, and glob `?` consumes one byte of a multi-byte
UTF-8 path. The test suite also compares these patterns directly with the installed native client on
each client-enabled CI profile. The Windows capture now contains all 67 path cases, including the
additional byte-semantics and nested-subinclude failure probes.
An additional source-precedence probe gives `.hgignore` and a configured `ui.ignore` file the same
matching rule. On Mercurial 7.2.4/macOS arm64, 7.0.1/Debian 13 Linux x86_64, 7.1.2/Windows
x86_64, and Ubuntu 24.04 x86_64 Mercurial 6.7.2, native `debugignore` attributes the decision to the
workspace `.hgignore`; the policy trace retains both sources and marks `.hgignore` effective. The
Debian 13 aarch64 Mercurial 7.2.4 capture now confirms the same source order. The captures are in the
matching profile results, and the regression test checks each captured profile.
An additional live-client regression leaves `HGRCPATH` unset and loads `ui.ignore` from both the
default per-user config and repository `.hg/hgrc`. With the same path matched by both configured
files and `.hgignore`, native `debugignore` attributes the decision to `.hgignore`; the opt-in
policy retains all three matches in precedence order. This is captured on Mercurial 7.2.4/macOS
arm64 and Mercurial 7.2.4/Windows x86_64, and also runs live against installed clients on native CI
platforms. The Mercurial 7.0.1 Debian 13 x86_64 and aarch64 captures also confirm the same default
source precedence with `HGRCPATH` unset. The new Mercurial 7.2.4 Debian 13 aarch64 capture confirms
that precedence on Linux for the latest release. Broader client-version and operating-system
profiles remain open.
Configured-path environment expansion is captured with Mercurial 7.2.4 on macOS arm64 and Windows
x86_64, and Mercurial 7.0.1 on Debian 13 Linux aarch64 and x86_64. The POSIX captures cover
`$VAR`/`${VAR}` paths; the Windows capture covers `%VAR%` expansion. Live native tests also exercise
the platform's supported variable syntax.
The full Mercurial test module passes in Debian 13 Linux aarch64 and x86_64 containers.

The reviewed historical Windows capture is committed in `results/hg-7.1.2-windows-x86_64.json`: 60 closed
boolean comparisons and the structured invalid-syntax result match, with no differing closed
result; four path probes skip for platform constraints. The include-cycle observation remains the
documented safe divergence. The nested-subinclude case is also captured here: Mercurial raises
`AssertionError` when a `subinclude:` is reached through an included source, as it does on macOS
7.2.4 and hosted Linux 6.7.2. The portable policy still evaluates the nested source correctly. The
Unicode digit-class query
has no parseable
`debugignore` output on Windows, so the capture uses NUL-delimited native status membership to
confirm the unignored result. Four path probes remain explicitly skipped for POSIX-only byte names,
reserved/backslash filenames, and POSIX unreadable-file permissions. The Windows client emits
`skipping unreadable pattern file ...: Invalid argument` for file and directory symlink sources;
the library now marks those sources unavailable and leaves their paths unignored. The walk capture
is in `results/hg-walk-7.1.2-windows-x86_64.json`; all six fixtures match, including the repeated
source under two symlink scopes, whose paths remain unknown because Windows Mercurial does not read
the symlinked sources. The remaining skips leave POSIX-specific behavior unverified on Windows.
Mercurial 7.2.4 on Windows captures 73 policy cases: 67 closed observations match, six remain open,
and four are skipped because their fixtures require POSIX behavior. Its full ignored/unknown walk
profile matches all six fixtures. Results are in `results/hg-7.2.4-windows-x86_64.json` and
`results/hg-walk-7.2.4-windows-x86_64.json`; the regression suite replays both captures.

The `oracle-hg` command also probes repository-config trust on POSIX. It creates a temporary
repository whose `.hg/hgrc` enables one ignore file, observes the file as owned by the
executing user, then changes its owner to root and repeats the native and library probes. This checks
that opt-in `ui.ignore` discovery uses Mercurial's effective trusted configuration. On Linux hosted
CI, the workflow uploads this as `hg-trust-oracle.json`; Windows records the trust probe as skipped
because Mercurial's ownership trust rule is POSIX-specific. A local non-root runner needs
passwordless `sudo` solely to make the repository config root-owned. Without that capability the
probe writes an explicit skipped capture and does not count as passing trust evidence. See the
[Mercurial configuration documentation](https://mercurial-scm.org/help/topics/config) for its
repository config trust rules. Native CI also captures the same trusted/untrusted states with
Mercurial 7.0.1 in Debian 13 x86_64 and ARM64, extending the trust check across both pinned Debian
architecture profiles. The native Ubuntu 24.04 CI job also checks the states with system Mercurial
6.7.2 on x86_64. The hosted macOS runner cannot change the fixture's owner to root, even through
non-interactive `sudo`, so it cannot provide this ownership-based trust evidence. The oracle records
an explicit skip when a local runner lacks the required ownership capability; that skip is not
treated as a passing trust capture.

The `oracle-hg` command also runs the isolated `sparse_refresh.py` probe. It removes an exclusion
from `.hg/sparse`, runs `hg debugsparse --refresh`, and records the command result, file presence,
native status, and membership-aware policy result. Run it directly with
`PYTHONPATH=src python tests/oracles/hg/sparse_refresh.py --hg hg --output /tmp/hg-sparse-refresh.json`.
The local native gate validates either the known `ProgrammingError` profile or a successful refresh
that restores versioned membership, and requires the policy to agree with native status. Native CI
captures Mercurial 7.0.1 on Debian 13 x86_64 and ARM64, plus the pinned Mercurial 7.2.4 client on
Windows. The Windows 7.2.4 `ProgrammingError` profile is versioned as
`results/hg-sparse-refresh-7.2.4-windows-x86_64.json`; it records the resulting `?` status and the
matching `unversioned` policy membership. This probe only uses a fresh temporary repository.

The six walk fixtures cover
ignored-parent descendants, included rule sources,
subinclude scope (including one physical source reached through symlink aliases under two scopes),
and the distinction between a tracked path matching a rule and unknown paths listed by native
status. The job collects native observations for review; candidate differences and client
query errors remain visible in the capture and are not treated as implementation passes.

The runner creates a fresh temporary home, Mercurial config, and repository for each case. It sets
`HGRCPATH`, `HGPLAIN`, and `LC_ALL`, captures effective `ui.ignore` config output for opt-in
discovery cases, and writes the raw command output to the ignored
`capture.local.json`. Client failures and unmatched output remain visible per case; a missing client
is recorded as `skipped`, never as a pass. Do not run this oracle against a real working copy.

Committed files in `results/` retain normalized output, the client/platform profile, candidate
comparison, and hashes of the normalized stdout/stderr. Normalization only replaces the random
temporary repository and home paths. Raw local output is retained by the runner for auditing that
normalization.

`walk_cases.json` defines native ignored-file enumerations captured on macOS with Mercurial 7.2.4,
hosted Ubuntu x86_64 with Mercurial 6.7.2, and Debian 13 Linux on aarch64 and x86_64 with
Mercurial 7.0.1. The corpus includes a nested
repository: parent-repository status does not enumerate files inside the child `.hg` workspace, so
the shared walker must stop at that boundary. The policy also treats the workspace root's `.hg`
metadata directory as non-traversable. The library comparison in `tests/test_mercurial.py` compares
all three profiles' untracked file paths. A separate Linux integration case creates a filename with
an undecodable byte and compares the walk with NUL-delimited native status; it skips filesystems,
such as the tested macOS filesystem, that reject the name. Ignore matching remains independent
from tracked membership: the default policy does not query dirstate, while the opt-in
`membership_aware` mode queries native status. Live integration tests compare that status-derived
membership with tracked and untracked walker selections.
Membership-aware walks keep ignored directories traversable: a directory may contain a tracked
file that Mercurial reports as clean alongside an ignored unversioned file. The live test checks
included, ignored, and all-file selections against those native statuses in both walk orders.
The live status-transition test also renames a tracked ignored file to a visible name: while the
rename is pending, both the removed source and added destination are versioned; after commit, the
old path still matches the ignore rule but has unknown membership, and the destination remains
versioned. Included, ignored, and all-file walks are checked in both traversal orders.
The same transition fixture runs against Mercurial 7.0.1 on Debian 13 x86_64 and ARM64 in hosted
Linux CI, in addition to the installed clients on native CI platforms and the pinned Windows
Mercurial 7.2.4 client. A Debian 13 ARM64 run with Mercurial 7.2.4 and CPython 3.13.5 passed both
traversal orders locally; the native Linux workflow now adds this pinned client profile.

This oracle asks `hg debugignore` whether a single path matches ignore rules. It does not establish
tracked-file behavior, add/status behavior, traversal output, or compatibility with other Mercurial
versions. Forty-six boolean expectations and the structured invalid-syntax expectation agree on
each original captured profile. The eight added byte-semantics expectations also match in both
expanded captures. The include-cycle case has
no native candidate boolean because the client recurses until failure; the library detects the cycle
and returns an incomplete-discovery diagnostic as a safe divergence. In particular,
`hg.subinclude-rebases` reports the path as ignored and then exits with a source-formatting error.
The same scoped `rootglob` behavior is independently confirmed by `hg.walk.subinclude-scope` in
native `status --ignored` captures on all three profiles. The library therefore has direct
walk-level conformance evidence for this rule even though the single-path debug command crashes.
These command failures are client observations, not desired library behavior.
