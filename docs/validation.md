# Local and CI verification

Repository-specific coding-agent instructions are in [AGENTS.md](../AGENTS.md); Claude Code
loads the same instructions through [CLAUDE.md](../CLAUDE.md).

Create and activate a Python 3.12 virtual environment from the repository root:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
```

In Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
```

Install development tools into the activated environment:

```sh
python -m pip install -e '.[dev]'
```

Before pushing, run the complete local check from the repository root:

```sh
python -m scripts.ci all
```

This runs, in order, `pytest tests -q`, `ruff check .`, `ruff format --check .`, `pyright`,
`pyright --verifytypes gitignore_walk`, `rumdl check .`, then `python -m mdrepo check .` on
Python 3.11 or newer.
Package validation builds a wheel and source archive, checks both with
Twine, installs the wheel into a temporary directory, and imports it there.
Each step uses the active Python interpreter, and the command
stops at the first failure. The test suite includes portable matcher tests and Git differential
tests when Git is available.

Each phase prints a named `PASSED` or `FAILED` result and the command it ran. The run stops at the
first failure. To narrow a failure, rerun its phase alone with `python -m scripts.ci test`,
`python -m scripts.ci quality`, or `python -m scripts.ci package`.

When editing Markdown, apply safe fixes before the read-only check:

```sh
rumdl check --fix .
python -m mdrepo fix .  # Python 3.11+
python -m scripts.ci all
```

The strict Pyright check covers the package and consumer examples under `tests/typing/`.
The separate `--verifytypes` check inspects the public interface of the typed package.
Tests also check public export lists and exercise a custom policy using only supported imports.

## Python compatibility and API checks

Python 3.10 is the supported minimum because downstream consumers such as `mdrepo`
support that version. Packaging, Ruff and strict Pyright target 3.10. Python 3.12 remains
the development interpreter for the full check. Use `TypeAlias` and `TypeVar` for
compatibility with Python 3.10, including a bounded type variable for the walk row
constructor so subclasses retain their type without a runtime dependency.

Import unambiguous symbols directly at module scope. Keep the namespace when it clarifies
an operation, as in `subprocess.run` and `re.compile`. Each public module's `__all__`
defines its exports independently of import style. Ruff sorts imports and checks for local
imports with `PLC0415`. Pyright reports import cycles as errors. Shared matcher
contracts depend only on path types and validation. Both backends import the same `IgnorePolicy`, decision
and trace types from `_policy.py`. The package initializer exports those definitions directly.
Keep the shared contract independent of either backend. Only the portable evaluator needs
a per-walk rule snapshot.

Private records use keyword construction. Public records retain their positional arguments
for compatibility. Bottom-up traversal reuses `GitIgnoreWalkEntry` on its stack. The tuple
base provides unpacking while the public constructor normalizes the directory path.

Ruff checks annotations, export ordering and Google-style docstrings. Tests check documentation
on public re-exports whose definitions live in private modules. Review changes to supported
imports, parameter types, return guarantees and diagnostics for compatibility, even when the
type completeness score stays at 100%.

The path record constructors accept general path inputs while storing concrete paths.
Generated constructors cannot express both types. Walk entries also preserve tuple unpacking
and mutable directory lists. Custom matchers own their compiled type. The policy accepts any
such type and keeps each compiled value with its originating matcher.

The policy stores the selected backend and its baseline rules with an erased specification
type because callers can supply unrelated compiled types. Within a snapshot the matcher
and its cache share a type parameter. The walker uses one private policy method to reuse
that snapshot across directories. A regression test changes rules during a walk and checks
that the next walk picks up the change.

`tests/test_public_api.py` checks supported imports, representative call signatures and
the package types reachable from annotations. `tests/test_pattern_index.py` compares indexed
matching with a scan of every rule and ancestor using the compiled expressions directly.
The Git comparisons separately exercise parsing and matching against Git.

## Configuration and state

Declare environment names once in `EnvVar`. Resolve library settings in `_configuration.py`
when constructing a policy. The shared immutable `DEFAULT_INITIAL_EXCLUDES` is available to
both backends and the walker inside the package. It is outside the supported package exports.

Keep rule snapshots local to each operation. The parser caches one immutable compilation
result because parsing and constructor validation request the same rule consecutively.
The cache contains no environment mappings or policy objects.

The CI entry point selects a writable temporary directory once per invocation and restores
the caller's temporary-directory variables on success and failure. Keep subprocess-specific
overrides such as `PYTHONPATH` in the child environment.

## Commands

| Command                                | Checks                                                                                                           |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `python -m scripts.ci test`            | Test the active interpreter                                                                                      |
| `python -m scripts.ci all`             | Pre-push checks on the active interpreter: pytest, Ruff, strict Pyright, Markdown checks, and package validation |
| `python -m scripts.ci matrix`          | Test locally installed Python 3.10–3.15 interpreters                                                             |
| `python -m scripts.ci local`           | Windows Python matrix and Linux Docker matrix                                                                    |
| `python -m scripts.test_python_matrix` | Windows Python matrix only; accepts `--windows-versions MAJOR.MINOR ...`                                         |
| `python -m scripts.ci quality`         | Ruff lint/format, strict Pyright, public API type completeness, rumdl, and mdrepo (Python 3.11+)                 |
| `python -m scripts.ci package`         | Build wheel/sdist, run Twine, import the installed wheel                                                         |

GitHub Actions uses this same coordinator: matrix entries call `test`, and the Ubuntu Python 3.12
entry calls `all`. Thus the hosted full check and the local pre-push check use the same ordered
steps; the other matrix entries add platform and interpreter test coverage.

Narrow a matrix with `--versions`, `--windows-versions`, or `--linux-versions`. Use
`--skip-windows` or `--skip-linux` to run one platform. The Windows environments install only
pytest; Linux containers install Git so the Git differential tests run. Linux Python 3.12 also runs
quality and package checks. macOS testing runs in GitHub Actions and requires a macOS host.

## Previously recorded local run

The 2026-11-07 run below predates the rumdl and mdrepo checks added to the shared quality phase:

- Windows CPython 3.10–3.15: 74 passed and 10 platform-specific skips per interpreter.
- Linux Docker CPython 3.10, 3.12, and 3.15: 84 passed per interpreter.
- Linux Python 3.12: Ruff lint/format, strict Pyright (0 errors), source and wheel builds, Twine,
  and installed-wheel import all passed.

The portable matcher was compared directly with Git across the tested glob, character-class,
escape, negation, nested-ignore, global-ignore, and info/exclude cases. This is broad differential
coverage, not a proof of parity for every possible Git-ignore input. Portable mode intentionally
does not read Git configuration or custom `core.excludesFile` paths; use `GitStandardPolicy` when
Git's configured behavior is required.
