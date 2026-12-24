# Perforce ignore checks

Compare [P4IGNORE cases](cases.json) with the native client. Install `p4`
and `p4d` to run the disposable local server and workspace probes.

Run from the repository root.

```sh
python -m pytest -q tests/schemes/perforce
python -m scripts.ci native --backends p4
```

Review [expected profiles](expected.json) separately for ignore matching,
client-view mapping and versioned membership. A file can match an ignore rule
while remaining in the have list. Client-view checks require workspace discovery.

See the [fixture workflow](../../../docs/validation.md#native-fixtures-and-generated-output)
for capture locations and review steps.
