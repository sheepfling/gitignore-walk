# Sapling and Jujutsu compatibility checks

Compare [Git-ignore cases](cases.json) across storage modes in disposable
workspaces. The combined capture requires Git, Sapling (`sl`) and Jujutsu (`jj`).

Run from the repository root.

```sh
python -m pytest -q tests/schemes/compat tests/schemes/sapling tests/schemes/jujutsu
python -m scripts.ci native --backends compat
```

Compare the same storage mode and client release in [expected profiles](expected.json).
Check workspace boundaries, configuration sources and symlink handling separately.
See the [compatibility guide](../../../docs/policies.md#sapling-and-jujutsu)
for version-specific options and differences.

To select client builds, append `--sl /path/to/sl --jj /path/to/jj` to the capture
command. For a single-client probe, see `python -m tests.oracles.compat.run --help`.

See the [fixture workflow](../../../docs/validation.md#native-fixtures-and-generated-output)
for capture locations and review steps.
