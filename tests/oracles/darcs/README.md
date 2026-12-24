# Darcs boring-file checks

Compare [rule cases](cases.json) with `darcs whatsnew --look-for-adds`.
The probe uses an isolated home and checks managed files with `darcs show files`.

Run from the repository root.

```sh
python -m pytest -q tests/schemes/darcs
python -m scripts.ci native --backends darcs
```

When reviewing [expected profiles](expected.json), distinguish managed files
from untracked files excluded by a boring rule. A nested repository can still
contain add candidates. The walker skips its `_darcs` metadata.

For the nested walk alone, see
`python -m tests.oracles.darcs.nested_repository_walk --help`.

See the [fixture workflow](../../../docs/validation.md#native-fixtures-and-generated-output)
for capture locations and review steps.
