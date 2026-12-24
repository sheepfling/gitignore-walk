# Breezy ignore checks

Compare [rule cases](cases.json) with `brz ignored` and short status in
disposable trees. Install Breezy for the native defaults and capture commands.

Run from the repository root.

```sh
python -m pytest -q tests/schemes/breezy
python -m scripts.ci native --backends brz
```

Check the [expected profiles](expected.json) for the winning source as well as
the decision. Global, built-in and branch rules can match the same path.
Parent walks stop at nested trees.

For focused probes, see `python -m tests.oracles.breezy.source_precedence --help`
and `python -m tests.oracles.breezy.nested_tree_boundary --help`.

See the [fixture workflow](../../../docs/validation.md#native-fixtures-and-generated-output)
for capture locations and review steps.
