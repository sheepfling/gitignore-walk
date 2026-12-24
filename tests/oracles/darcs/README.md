# Darcs native oracle

The oracle creates a disposable Darcs repository and isolated home directory for every case. It
uses `darcs whatsnew --look-for-adds --summary` to capture untracked add candidates and
`darcs show files --null` to distinguish managed paths from boring paths without relying on newline
as a path delimiter. It does not add files to the project repository or read the developer's Darcs
preferences.

Run from the repository root:

```sh
python -m scripts.ci oracle-darcs --output /tmp/darcs-oracle.json
```

The current corpus has twenty probes across macOS arm64 Darcs 2.18.5, Debian Sid x86_64 and
aarch64 Darcs 2.18.5, and Debian 13 x86_64 and arm64 with Darcs 2.18.4 on both Linux profiles.
Twenty probes cover ERE alternation, a POSIX character class, global boring rules, a configured
boringfile, managed-file behavior, lexical rules, and overlap between local, global, and configured
boring sources. All five profiles agree on the eighteen closed candidates.
Native probes confirm a `#` comment only at
the start of a rule, leading/trailing spaces
and tabs remain part of the regex, and `#` inside a rule is data. A leading-space regex matches a
filename with the same leading space; the capture parser preserves that filename. UTF-8 literal
regexes match NFC names, distinguish NFD spellings, and keep `[[:alpha:]]` ASCII-only under both
`LC_ALL=C` and
`LC_ALL=C.UTF-8`. Linux CI captures both architectures under Debian 13, using QEMU for the ARM64
client on its x86_64 runner. The final
probe captures how an invalid regular expression is reported. The captured invalid pattern emits a
warning and is ignored, leaving its matching filename as an add candidate.

The [Darcs configuration guide](https://darcs.net/Using/Configuration) says `boringfile` overrides
`_darcs/prefs/boring`. In both current captures, a file matching the local rules remains boring while
a file matching the configured boringfile is also boring. The observation was repeated after
recording the preference on Darcs 2.18.5. The client behavior therefore differs from its own docs;
the policy delegates this behavior to native Darcs and does not need a Python-side precedence rule.
New overlapping-source probes also show that the global `~/.darcs/boring` remains active alongside
non-matching local rules and a configured `boringfile`, on all five tested profiles.
The captured invalid pattern emits a warning and is ignored. Other regex error messages, locales,
and native pattern/path encodings remain untested.

The two Debian Sid profiles install the exact `darcs=2.18.5-2` package inside architecture-specific,
digest-pinned Debian Sid images and match all eighteen closed candidates. The ARM64 capture runs
under QEMU in hosted Linux CI; both architecture captures are retained in `expected.json`.

Darcs boring rules control add-candidate discovery, not a membership-free filesystem ignore
decision: already managed files are exempt. `DarcsBoringPolicy` preserves that distinction by
combining native add-candidate and managed-path inventories; it does not evaluate ERE patterns in
Python. Candidate summaries use line delimiters, so ambiguous summaries fall back to a targeted
`darcs add --dry-run --reserved-ok` query. Native walker tests cover included-only, ignored-only,
and all-file selections in both traversal orders, plus trailing-space and newline names on POSIX;
broader configuration, platform behavior, and other Darcs versions remain open.

The nested-repository walker capture is a separate probe. Run it with the installed Darcs client:

```sh
python tests/oracles/darcs/nested_repository_walk.py \
  --output /tmp/darcs-nested-repository-walk.json
```

Outer `darcs whatsnew` reports the nested directory and its inner file as add candidates. The
walker selects the inner file and outer file in both traversal orders, while excluding nested
`_darcs` metadata. These full walker observations are captured on macOS arm64 and in the two
digest-pinned Debian Sid 2.18.5 containers; the Debian captures describe container userspace and
host-kernel execution, not native Linux hosts.

| Nested walker capture file                                      | Environment                       | Darcs version |
| --------------------------------------------------------------- | --------------------------------- | ------------- |
| `darcs-nested-repository-walk-2.18.5-macos-arm64.json`          | macOS 26.6.2 arm64                | 2.18.5        |
| `darcs-nested-repository-walk-2.18.5-debian-sid-x86_64.json`    | Debian Sid amd64 container        | 2.18.5        |
| `darcs-nested-repository-walk-2.18.5-debian-sid-aarch64.json`   | Debian Sid arm64 container        | 2.18.5        |

| Capture file                           | Environment                 | Darcs version | Closed candidates |
| -------------------------------------- | --------------------------- | ------------- | ----------------- |
| `darcs-2.18.5-macos-arm64.json`        | macOS 26.6.2 arm64          | 2.18.5        | 18/18             |
| `darcs-2.18.5-debian-sid-x86_64.json`  | Debian Sid x86_64 in Docker | 2.18.5        | 18/18             |
| `darcs-2.18.5-debian-sid-aarch64.json` | Debian Sid arm64 in Docker  | 2.18.5        | 18/18             |
| `darcs-debian13-x86_64.json`           | Debian 13 x86_64 in Docker  | 2.18.4        | 18/18             |
| `darcs-debian13-arm64.json`            | Debian 13 arm64 in Docker   | 2.18.4        | 18/18             |
| `darcs-2.16.3-windows-x64.json`        | Windows Server 2025 x64     | 2.16.3        | 17/18             |

The Windows native job captures the official Darcs 2.16.3 executable as a historical platform
probe with the client's `DARCS_TESTING_PREFS_DIR` hook pointed at a disposable global-preferences
directory. The committed capture matches 17 of 18 closed candidates. The sole difference is
`darcs.boringfile-replaces-local`: 2.16.3 replaces local boring rules with the configured
`boringfile`, while the tested 2.18.4 and 2.18.5 clients keep those local rules active. That older
client is not a current-release conformance profile: the [official download page](https://darcs.net/Binaries)
lists 2.16.3 as its Windows binary while the [project home page](https://darcs.net/) identifies
2.18.5 as the current stable release; the [team page](https://darcs.net/DarcsTeam) lists the Windows
packager role as unfilled. The Windows workflow asserts this version-specific difference and the
other 17 matches.
The exact 2.16.3 source uses `DARCS_TESTING_PREFS_DIR` to select the global preferences directory
([`Darcs.Repository.Prefs`](https://hackage-content.haskell.org/package/darcs-2.16.3.tar.gz)).
Other POSIX regular-expression implementations also remain untested.
