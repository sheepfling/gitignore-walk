# Subversion ignore checks

Use `svn` and `svnadmin` to compare [property and status cases](cases.json)
in disposable working copies. Install `svnserve` for server-dependent cases.

Run from the repository root.

```sh
python -m pytest -q tests/schemes/subversion
python -m scripts.ci native --backends svn
```

Review the [expected profiles](expected.json) for client and platform differences.
Check local `svn:ignore`, inherited `svn:global-ignores` and versioned status
separately. Some filenames cannot be created on Windows.

To test system and user configuration precedence without changing host settings,
run `python -m scripts.ci native --backends svn-config` with Docker.

See the [fixture workflow](../../../docs/validation.md#native-fixtures-and-generated-output)
for capture locations and review steps.
