# Mercurial ignore checks

Compare [rule cases](cases.json) and [walk cases](walk_cases.json) with
`hg debugignore` and `hg status`. Install Mercurial for a fresh capture.

Run from the repository root.

```sh
python -m pytest -q tests/schemes/mercurial
python -m scripts.ci native --backends hg
```

Check [expected profiles](expected.json) for platform skips and source diagnostics.
The policy bounds include cycles. Native Mercurial can recurse or fail when
reporting a nested subinclude. Keep matching and provenance checks separate.

The ownership probe requires an isolated runner. Only there, append `--include-trust`
to the capture command. To investigate sparse membership independently, run
`python -m tests.oracles.hg.sparse_refresh --help`.

See the [fixture workflow](../../../docs/validation.md#native-fixtures-and-generated-output)
for capture locations and review steps.
