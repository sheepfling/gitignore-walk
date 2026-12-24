# Ripgrep scanner checks

Compare the [research inventory](research_cases.json) with
[reviewed scanner results](expected.json). This is an offline comparison.

Run from the repository root.

```sh
python -m pytest -q tests/schemes/git/test_ripgrep_research.py
```

Hidden-file selection, scan roots and repository discovery belong to the
scanner. Keep these observations separate from Git ignore-rule expectations.

See the [fixture workflow](../../../docs/validation.md#native-fixtures-and-generated-output)
for capture locations and review steps.
