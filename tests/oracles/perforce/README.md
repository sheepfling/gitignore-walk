# Perforce native oracle

The oracle exercises `P4IGNORE` through both `p4 add -n` and `p4 ignores -i -v`, using a disposable
local `p4d`, workspace, client, depot, home directory, and ticket file for each case. The first
command checks add eligibility; the second reports the matched ignore rule, including built-in
defaults. It creates and authenticates a temporary super user and never reads the developer's P4
configuration or server state. The capture stores both command outputs and exact client and server
versions.

Run from the repository root:

```sh
python -m scripts.ci oracle-p4 --output /tmp/p4-oracle.json
```

The 42 boolean candidates, six platform-dependent cases, three add-command path-boundary cases,
and one client-view mapping probe are captured with P4 and P4 Server 2026.1 on macOS arm64, in a Debian
13 x86_64 Docker container, and in an Ubuntu 24.04 x86_64 container. `p4 add -n` rejects a
newline-bearing filename and names
containing `#` before candidate evaluation; a separate `p4 ignores -i -v` query still reports the
escaped-leading-`#` rule match. These are native path-boundary observations, not boolean
add-eligibility comparisons.
The captures include eight checks for built-in `.p4config`, custom `P4CONFIG`, and `.p4root`
exclusions, including activation, exception precedence, descendant behavior, and filesystem case
sensitivity. They also include three
P4CONFIG probes for config-based `P4IGNORE`, config-over-environment precedence, and a nested config
selecting a different ignore source. All three profiles cover
basename wildcards matching nested files, `*` versus `**` separator behavior, directory-only
patterns, same-file negation, configured-list and default-file precedence, nested-source precedence,
explicit `P4IGNORE` list replacement, root-anchored patterns, and the fact that `.p4ignore` is not
itself implicitly ignored. New `**` boundary cases confirm that it crosses separators and may match
an empty substring, while separators beside it remain significant. All 42 boolean candidates and
the platform expectations applicable to these three profiles match. The Windows backslash
expectations are source-derived and await review of a captured Windows artifact. A recursive
`p4 add -n ...` capture also matches the
policy walk's included and ignored file sets in both top-down and bottom-up modes, including an
exception beneath an ignored directory. These results
are native evidence for these client/server profiles, not broad Perforce conformance. Lexical
probes confirm that leading and trailing ASCII spaces are trimmed, interior spaces are preserved,
and a trailing tab is significant. A leading-space comment remains a comment after trimming. The
observed precedence is: closest
directory source wins; at the same directory, the first configured file wins; within that file, the
last matching line wins. An exception can make a child addable beneath an ignored directory. The
config-backed mode is opt-in and obtains effective settings from `p4 set`; broader path edge cases
remain open. An additional `p4 -ztag info` probe confirms that client-root discovery from a nested
directory reports the configured workspace root. A separate config-scope case finds a relative
P4IGNORE file above the client root. The Linux profile uses binaries fetched from the official
Perforce 2026.1 release path and pinned by SHA-256 in CI.

The P4IGNORE reference specifies local filepath syntax, accepts Unix-style paths on Windows,
and permits a backslash as a leading root anchor or trailing directory-only marker. On
Windows, the portable evaluator normalizes rule backslashes after handling the documented
escaped-leading-# form; on POSIX, backslashes remain literal. Five added Windows cases cover
those boundaries and a backslash between path components. Their expected outcomes await
review and versioning of the native Windows capture, so they do not establish Windows corpus
parity.

The client-view probe captures tagged `p4 where` results for a mapped file, an explicitly excluded
file, and a local path outside the view. An unmapped parent directory can still contain a mapped
descendant, so client-view-aware walks filter files and keep directories traversable. The opt-in
`client_view_aware` selection requires client-root discovery; its checks remain independent of
P4IGNORE decisions and versioned membership.

When `p4` and `p4d` are installed, `tests/schemes/perforce/test_perforce_membership.py`
creates an isolated local server and compares policy annotations with live tagged
`p4 have`, `p4 opened`, and `p4 where` queries.
It covers clean, modified, missing, and opened-for-delete submitted files, a pending add,
an ignored untracked file, and unknown directories and missing paths. The fixture authenticates a
temporary super user and isolates workspace, home, ticket, and trust paths from developer config.
This live membership check passes with Perforce 2026.1 on macOS arm64 and in Ubuntu 24.04 x86_64
using the same checksum-pinned client/server binaries as native CI. It also checks a case-only query
alias: macOS resolves it to the submitted path, while case-sensitive Linux leaves its missing path
unknown. The standard Windows test job now downloads and checksum-verifies the official Perforce
2026.1 `p4.exe` and `p4d.exe` binaries before running the same live test. The first hosted Windows
Python 3.12 run passed on commit `69b899b` ([Actions run 43159386650](https://github.com/sheepfling/gitignore-walk/actions/runs/43159386650));
its test phase reported 2,815 passed and 249 skipped. Because the binaries were present on `PATH`,
the live membership integration ran. This establishes one Windows membership profile, not Windows
P4IGNORE corpus parity. The `native-windows` workflow now captures the Windows P4IGNORE corpus into
the `native-windows-oracles` artifact using the same checksum-pinned binaries. That first artifact
still needs review and a versioned capture before Windows corpus parity can be claimed.

| Capture file                              | Environment                   | Python  | Cases matching                             |
| ----------------------------------------- | ----------------------------- | ------- | ------------------------------------------ |
| `p4-2026.1-macos-arm64.json`              | macOS 26.6.2 arm64            | 3.12.16 | 42/42 + 6 platform cases + 3 errors + view |
| `p4-2026.1-linux-x86_64.json`             | Debian 13 x86_64 in Docker    | 3.13.18 | 42/42 + 6 platform cases + 3 errors + view |
| `p4-2026.1-linux-ubuntu24.04-x86_64.json` | Ubuntu 24.04 x86_64 in Docker | 3.12.3  | 42/42 + 6 platform cases + 3 errors + view |

Perforce documents the syntax and file-list behavior in the [P4IGNORE reference](https://help.perforce.com/helix-core/server-apps/cmdref/current/Content/CmdRef/P4IGNORE.html?Highlight=workspace+root).
