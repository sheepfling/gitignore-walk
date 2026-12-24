# Agent instructions

## Start here

- Work from the repository root. The library supports Python 3.10 and newer.
- Read [README.md](README.md) for the public behavior and [validation.md](docs/validation.md) for
  the local CI workflow.
- Before changing files, inspect `git status --short --branch` and the relevant staged and unstaged
  diffs. Preserve existing user changes; do not reset, revert, or stage unrelated work.

## Repository map

- `src/gitignore_walk/` contains the scheme-neutral policy contracts, resolver selection, and
  walker. Built-in dialect implementations live under `src/gitignore_walk/_schemes/<scheme>/`;
  Git's portable and native implementations are in `_schemes/git/`, and Mercurial's portable
  implementation is in `_schemes/mercurial/`.
- `tests/test_policies.py` covers shared and Git behavior. Backend suites live under
  `tests/schemes/<scheme>/`, including `compat/` for shared Sapling and Jujutsu cases.
  Native client probes and offline expectations live under `tests/oracles/`.
- `scripts/ci.py` coordinates local checks and is also the entry point called by hosted CI.
- `docs/validation.md` documents the pre-push command and verification scope.

## Development workflow

Create and activate a Python 3.12 virtual environment from the repository root:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
```

In Windows PowerShell, use:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Then install the development tools into that environment:

```sh
python -m pip install -e '.[dev]'
```

For quick iteration, run the core local check:

```sh
python -m scripts.ci all
```

It runs pytest, Ruff lint and formatting, strict Pyright, rumdl, mdrepo on Python 3.11+, and
package validation. The runner labels each phase and stops at the first failure. To isolate a
failure, rerun `python -m scripts.ci test`, `python -m scripts.ci quality`, or
`python -m scripts.ci package`.

When editing Markdown, run the fixers before the read-only checks:

```sh
rumdl check --fix .
python -m mdrepo fix .  # Python 3.11+
python -m scripts.ci all
```

Before pushing substantial changes, install the native clients listed in [validation.md](docs/validation.md)
and run `python -m scripts.ci pre-push`, then the available local interpreter matrix. The strict
pre-push gate requires Git and every selected native client, checks fresh native captures, and
retains summaries under `.local/ci/`. Report failures, narrowed backend selections, unavailable
platforms, and explicit skips. Do not describe `all` alone as full native-backend coverage.

GitHub Actions calls the same runner: matrix entries run `test`, and Ubuntu Python 3.12 runs
`all`. This is the repository's hosted full-check job; do not infer hosted CI status from local
results. Use `native.yml` for scheduled, manual and release-tag comparisons. Keep heavyweight
client downloads and emulation out of the PR matrix. Check required status contexts before
changing job names. Do not change protection settings without authorization.

## Implementation notes

- Keep text files UTF-8 with LF endings; `.editorconfig` and `.gitattributes` enforce this.
- Keep the portable Python policy and Git-native policy behavior distinct; do not add silent
  fallback between them.
- Keep the shared policy, decision, trace, and walker contracts scheme-neutral; do not add
  Git-prefixed compatibility aliases for these shared types.
- Every policy decision identifies its ignore scheme and can carry source, rule position or property,
  scope, reason, and incomplete-discovery diagnostics. Keep version-control membership separate from
  `ignored`; walker pruning is a separate policy capability and must be safe for descendants.
- Treat future VCS ignore formats as separate policies and tagged config variants. Keep
  `GitIgnoreMatcher` scoped to matcher implementations for Git syntax; extend the config and
  selection unions, scheme-local `select` method, exports, typing contract and behavior tests as a
  unit. A fallback must not silently change ignore schemes. `IgnorePolicy` is the built-in walker
  seam, not a third-party scheme plugin API.
- Keep Mercurial source behavior distinct: `.hgignore` and configured extra files use additive
  rules, with scheme-specific `include` and `subinclude` scopes. Do not treat native oracle output as
  proof of library behavior or mark a nonzero native query as a normal pass.
- Keep type annotations compatible with Python 3.10 and pass strict Pyright.
- Add or update focused tests in `tests/test_policies.py` when changing observable behavior.
- Keep user-facing guidance in README/docs. Use this file for durable repository conventions and
  agent entry points.

Claude Code imports these instructions through [CLAUDE.md](CLAUDE.md). Codex and Grok read this
`AGENTS.md` directly.
