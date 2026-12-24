# Git ignore checks

Use the [checkpoint cases](checkpoint_cases.json) for parent exclusions,
exceptions and tracked files. The [research inventory](research_cases.json)
covers additional syntax and configuration cases.

Run from the repository root.

```sh
python -m pytest -q tests/schemes/git tests/test_policies.py
```

Install Git for native comparisons. The native policy uses `--no-index`,
so a tracked file can match an ignore rule. Preserve observation-only cases
and platform skips. The [ripgrep probes](../ripgrep/README.md) cover scanner
behavior separately.

See the [fixture workflow](../../../docs/validation.md#native-fixtures-and-generated-output)
for capture locations and review steps.
