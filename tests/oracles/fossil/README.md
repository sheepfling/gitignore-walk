# Fossil ignore checks

Compare [ignore-glob cases](cases.json) with `fossil extras` in disposable
checkouts. The independent membership capture requires a Fossil build
with JSON support. The walker and its pytest cases use standard `fossil ls` commands.

Run from the repository root.

```sh
python -m pytest -q tests/schemes/fossil
python -m scripts.ci native --backends fossil
```

Use the native captures to compare ignore decisions and
membership transitions separately. A parent walk stops at a nested checkout.
For that boundary alone, see `python -m tests.oracles.fossil.nested_checkout --help`.

See the [fixture workflow](../../../docs/validation.md#native-fixtures-and-generated-output)
for capture locations and review steps.
