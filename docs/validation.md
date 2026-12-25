# Local and CI verification

Repository-specific coding-agent instructions are in [AGENTS.md](../AGENTS.md); Claude Code
loads the same instructions through [CLAUDE.md](../CLAUDE.md).

## Backend tests and benchmarks

Run `python -m pytest tests/schemes/mercurial -q` for one scheme. Shared
Sapling and Jujutsu cases live in `tests/schemes/compat/`. See the
[Git checks](../tests/oracles/git/README.md) for Git dialect fixtures.

Run `python benchmarks/compare_git_pattern_candidates.py` after installing the development
dependencies. It times full and indexed scans of the same parsed Git rules. Parsing, workspace
discovery and native client costs are outside the measurement.

### Compare complete walks

Run these benchmarks from the repository root with an editable install and
the [native clients](../README.md#choose-a-matching-policy) for the selected schemes.
The full comparison also uses `svnadmin` and a temporary loopback `p4d` server.
Missing programs or failed commands stop the run. These benchmarks run outside CI.

```sh
python -m benchmarks.compare_walks
python -m benchmarks.compare_walks --overlap
python -m benchmarks.compare_walks --schemes git mercurial --directories 20 --pairs 5
```

The default fixture has four directories. Each contains one tracked file and
25 pairs of visible Markdown and ignored temporary files. Portable Subversion
receives the same inherited rule as the working copy. The control expects all
strategies to return the same 104 paths. With `--overlap`, the tracked files
also match the rule. The missing and extra columns compare each result with the
membership-aware file set. Rule queries can omit those four tracked files.
Automatic selection must return the exact expected set without fallback.

Each timing includes fresh policy selection and full iteration under `data/`.
Automatic selection also discovers the workspace. Setup, configuration parsing
and output comparisons are outside the timer. The script shuffles execution
order, discards one warm-up per strategy and reports median milliseconds over
five runs. Use `--repeats` to change the sample count. Duplicate or unstable
results fail the run. Git's `native+index` row uses native matching with the
same tracking requirement as automatic Git. Vary the file and directory counts
before generalizing timings to an application.

In the [PR #8 measurements](https://github.com/sheepfling/ignore-walk/pull/8)
on macOS ARM64 with Python 3.12, portable matching had the lowest median time
on all nine backends for the 204-file control. With `--overlap`, portable
matching omitted the four tracked files on every backend. Automatic selection
kept all four on every backend. Compare timings only when the returned paths
meet your application's requirements.

## Native fixtures and generated output

Keep each regression input and its expected behavior together in
`tests/oracles/<scheme>/`. Use `case_defaults` for shared fields and specify
platform differences in the affected case. Keep only the client output needed
to exercise a parser offline.

Run the affected scheme tests and compare with a fresh native capture before
changing an expectation. Native runs write to `.local/ci/`. Standalone probes
accept `--output` or use ignored local defaults. Keep full transcripts, version
reports and installation logs in local output or CI artifacts.

## Quick start

Run these commands from the repository root. Install Python 3.12 and Git first. The virtual
environment keeps this project's tools separate from your system Python. These commands call its
Python directly, so activating it is optional.

macOS or Linux:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m scripts.ci all
```

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m scripts.ci all
```

If `.venv` already exists, verify it uses Python 3.12 before reusing it. If you prefer activation, run
`source .venv/bin/activate` on macOS/Linux or `.\.venv\Scripts\Activate.ps1` in PowerShell, then
use `python -m scripts.ci all` instead of the explicit `.venv` Python path.

The development install (`.[dev]`) supplies pytest, Ruff, Pyright, rumdl, mdrepo, and package-build
tools. Git is needed for the tests that compare results against Git's own ignore matcher.

`all` is the core check on the active interpreter. It runs these phases in order:

1. Tests (`pytest tests -q`), including Git comparisons when Git is installed.
2. Ruff lint (`ruff check .`) and formatting (`ruff format --check .`).
3. Strict type checking (`pyright`) and public API completeness
   (`pyright --verifytypes ignore_walk --ignoreexternal`). The completeness score covers
   first-party declarations, excluding Pydantic internals. Strict checking still covers
   application calls to Pydantic and the consumer examples in `tests/typing`.
4. Markdown style (`rumdl check .`) and, when installed, repository policy
   (`python -m mdrepo check .`).
5. Package validation: build a wheel and source archive, check both with Twine, install the wheel in
   a temporary directory, and import it there.

Each test invocation owns a unique temporary directory, so simultaneous local runs cannot erase
one another's fixtures. Successful runs clean that directory up on a best-effort basis; failed runs
retain it for diagnosis at the path printed in the pytest command.

The development extra installs mdrepo on Python 3.11 and newer. The runner uses the active Python,
stops at the first failure, and exits nonzero on failure. Each phase prints `PASSED:` or `FAILED:`
and the command it ran. Use the matching command below to rerun one phase by itself.

When editing Markdown, run the formatters before the read-only checks:

```sh
.venv/bin/rumdl check --fix .
.venv/bin/python -m mdrepo fix .
.venv/bin/python -m scripts.ci all
```

In PowerShell, use `.\.venv\Scripts\rumdl.exe check --fix .`, then
`.\.venv\Scripts\python.exe -m mdrepo fix .` and
`.\.venv\Scripts\python.exe -m scripts.ci all`.

## Commands

`python -m scripts.ci pre-push` is the full host/backend gate; `python -m scripts.ci native`
runs only the native captures. Both accept `--backends` and `--output-dir`, as explained below.

| Command                                             | Checks                                                                                                            |
| --------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| `python -m scripts.ci test`                         | Test the active interpreter                                                                                       |
| `python -m scripts.ci all`                          | Core checks on the active interpreter: pytest, Ruff, strict Pyright, Markdown checks, and package validation      |
| `python -m scripts.ci matrix`                       | Test locally installed Python 3.10–3.15 interpreters                                                              |
| `python -m scripts.ci local`                        | Windows Python matrix and Linux Docker matrix                                                                     |
| `python -m scripts.test_python_matrix`              | Windows Python matrix only; accepts `--windows-versions MAJOR.MINOR ...`                                          |
| `python -m scripts.ci quality`                      | Ruff lint/format, strict Pyright, rumdl, and mdrepo (Python 3.11+)                                                |
| `python -m scripts.ci package`                      | Build wheel/sdist, run Twine, import the installed wheel                                                          |
| `python -m scripts.ci oracle-hg`                    | Capture Mercurial matching, walking, trust, and sparse-refresh behavior in disposable repositories; requires `hg` |
| `python -m scripts.ci oracle-svn`                   | Capture Subversion ignore status in a disposable local repository; requires `svn` and `svnadmin`                  |
| `python -m scripts.ci oracle-svn-config`            | Compare Subversion system/user config precedence in a disposable Debian Docker container; requires Docker         |
| `python -m scripts.ci oracle-fossil`                | Capture Fossil ignore-glob and extras behavior in a disposable checkout; requires `fossil`                        |
| `python -m scripts.ci oracle-brz`                   | Capture Breezy ignore and status behavior in isolated disposable working trees; requires `brz`                    |
| `python -m scripts.ci oracle-darcs`                 | Capture Darcs boring-file behavior; requires `darcs`                                                              |
| `python -m scripts.ci oracle-p4`                    | Capture `P4IGNORE` behavior using a disposable local server and workspace; requires `p4` and `p4d`                |
| `python -m scripts.ci native --backends compat`     | Capture Sapling/Jujutsu compatibility; requires Git, Sapling, and Jujutsu in disposable workspaces                |
| `python -m scripts.ci native --backends svn-config` | Capture system/user Subversion precedence in an isolated Debian container; requires Docker                        |

## Full local pre-push gate

After installing the development extra, put Git and the native clients on `PATH`: `hg`, `svn`,
`svnadmin`, `fossil`, `brz`, `darcs`, `p4`, and `p4d`. `svnserve` is optional; without it, only
protocol-based Subversion fixtures are recorded as explicit skips. Use the platform's trusted
installers; the local runner does not download clients or alter the machine's configuration. Then
run:

```sh
python -m scripts.ci pre-push
```

This runs the core `all` phases and then all six default native backend captures. Missing selected
required clients fail before tests start, rather than producing an apparently successful skipped oracle.
Subversion fixtures that specifically need `svnserve` are reported as case-level skips when it is
unavailable. A nonzero
capture command, missing or invalid output, failed capture, or closed candidate mismatch fails the
native gate. Every selected backend is attempted even if an earlier backend fails. These are native
observations plus the policy regression suite, not certification of every client version or mode.

Each invocation writes fresh captures and `summary.json` below `.local/ci/native-*`, including client
versions, platform, mismatches, and explicit skips. Fresh directories prevent stale output from
hiding a failed run. Platform-specific case skips and the optional Mercurial ownership/trust probe
are reported as `passed_with_skips`, never as fully executed coverage. The trust probe is omitted
by default locally because it changes disposable-file ownership and requires noninteractive
privileges. On an isolated runner, opt in with `--include-trust`; hosted Linux always does so.
Ordinary local pre-push never launches the trust probe or asks for sudo. The Windows Registry/INI
probe likewise stays on an ephemeral hosted Windows runner: local pre-push does not mutate the
user's registry.

For a deliberately narrower check, select backends and a report directory explicitly:

```sh
python -m scripts.ci pre-push --backends hg svn brz
python -m scripts.ci native --backends hg svn brz --output-dir .local/ci
python -m scripts.ci native --backends compat --output-dir .local/ci
python -m scripts.ci native --backends compat --sl /path/to/sl --jj /path/to/jj --output-dir .local/ci
```

The first is a partial backend gate, not full backend coverage. `native` runs captures only; it does
not replace tests, lint, typing, or packaging. `all` remains useful for quick iteration when native
clients are unavailable, but is not the full pre-push gate. Sapling/Jujutsu tests replay versioned
native captures. Sapling/Jujutsu direct captures can also use the shared summary by selecting the
optional `compat` backend. Windows CI passes its checksum-pinned baseline clients to that backend;
additional release profiles keep their version-specific capture steps.

The commands assume the virtual environment is active. Otherwise replace `python` with
`.venv/bin/python` on macOS/Linux or `.\.venv\Scripts\python.exe` in PowerShell.

## Interpreter and platform coverage

Before publishing a substantial change, also run the available local Python matrix:

```sh
python -m scripts.ci matrix --versions 3.10 3.11 3.12 3.13 3.14 3.15
```

Install the project and pytest in each interpreter. Missing interpreters fail the command.
This tests the host platform only. The `local` command can provision a Windows Python
matrix on Windows and a Linux Docker matrix on either host. Use `--skip-windows` or `--skip-linux`
and the corresponding version options to narrow those runs explicitly. Linux containers install
Git, Mercurial, and Subversion for native-backed tests; Python 3.12 also runs quality and package
checks. Those containers do not yet run the full six-backend oracle gate. A macOS result is not
Windows or Linux evidence, and Docker is not a substitute for native Windows or macOS execution.

## GitHub Actions

[CI](../.github/workflows/ci.yml) runs on pull requests, pushes to `main` and manual dispatch.
It runs the Python 3.10, 3.12 and 3.15 matrix on Ubuntu and Python 3.12 on Windows and macOS.
Ubuntu 3.12 runs `all`, including strict typing and an isolated wheel install. Every job
runs the offline suite and exercises installed clients, including portable comparisons with
real Git. Missing optional clients skip their live tests in the ordinary suite.

Ubuntu 3.12 also provisions all nine clients and runs the following comparison.
Run it locally with the clients and `svnadmin` on `PATH`.

```sh
python -m pytest -v tests/test_execution.py --require-vcs
```

A missing client fails this matrix. Each scheme exercises portable matching
without subprocesses, native matching in a disposable workspace, automatic
selection in a subdirectory, and fallback behavior. The shared fixtures check
specific decisions and walks. They do not imply full grammar equivalence.

[Native verification](../.github/workflows/native.yml) runs Mondays at 05:17 UTC, on
`v*` tag pushes and on manual dispatch. It tests native Linux and Windows clients, emulates
Debian ARM64, checks historical compatibility profiles and verifies Jujutsu on macOS.
The Windows job also exercises local Perforce server membership. Each job uploads its
captures for seven days, even on failure.

### Before publication

Run both workflows on the same intended release commit. Once the workflows are on the
default branch, select the candidate branch in Actions or run:

```sh
gh workflow run ci.yml --ref main
gh workflow run native.yml --ref main
```

Check that both successful runs have the candidate commit SHA. Review skips and the
[backend limitations](policies.md#who-evaluates-the-rules) before publishing.
The tag run checks the tagged revision. Neither workflow publishes packages.

### First release under the new name

Publish 0.0.3 as `ignore-walk`. Leave `gitignore-walk` 0.0.1 and 0.0.2
available for existing pins. A dependency upgrade alone cannot move consumers
between projects. See the [migration guide](../CHANGELOG.md#moving-from-002-to-003).

Confirm the CLI and library changes are on `main` before tagging the verified
commit as `v0.0.3`. Build the release from a clean checkout of that tag into
an empty output directory. Check that both distributions report the name
`ignore-walk` and version `0.0.3`. Install the wheel in a clean environment and
run the checks below. After publication, repeat them in a fresh environment
with `ignore-walk==0.0.3` from PyPI before updating downstream pins.

```sh
python -c "from ignore_walk import IgnoreWalker"
igw --version
ignore-walk --version
python -m ignore_walk --version
```

All three commands should print `0.0.3`.
