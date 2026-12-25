# Configure a walker from TOML or YAML

Your application reads the file. Pass the decoded table to `load_policy_config`
or use `PolicyConfig` as a field in a Pydantic v2 model. Both paths validate
the same settings without running a VCS client. Select once per workspace and
reuse the policy for queries and walks.

## Start with a policy table

Save this as `project.toml` to use portable Git rules with case-insensitive matching.

```toml
[ignore]
mode = "git-portable"
case-sensitive = false
initial-excludes = [".git", "build"]
```

The equivalent YAML section works with the same Python API after decoding.

```yaml
ignore:
  mode: git-portable
  case-sensitive: false
  initial-excludes: [".git", "build"]
```

This example uses Python 3.11 or later. On Python 3.10, use your application's
TOML reader, such as `tomli`.

```python
import tomllib
from pathlib import Path

from ignore_walk import IgnoreWalker
from ignore_walk.selection import dump_policy_config, load_policy_config

project = tomllib.loads(Path("project.toml").read_text(encoding="utf-8"))
config = load_policy_config(project["ignore"])
selection = config.select(".")
for path in IgnoreWalker(selection.policy).iter_files():
    print(path)
print(dump_policy_config(config))
```

Use a [backend mode](policies.md) such as `mercurial`, `subversion`, or
`git-native`. The table requires an explicit `mode`. A misspelling, a setting
from another mode, or a quoted boolean raises `pydantic.ValidationError`.
Use either hyphenated or snake_case keys. The dump includes defaults, uses
hyphens and plain strings for paths, and omits null values. It does not
preserve file formatting. An explicit `initial-excludes` replaces the defaults.

## Detect a workspace at scan time

```toml
[ignore]
mode = "auto"
membership = "prefer-membership"
```

Pass the decoded table to `load_policy_config` and call `config.select(folder)`.
The same configuration can select different schemes for different folders.
The default `prefer-membership` selects the [membership policy](policies.md#tracked-files-and-ignore-rules)
for the detected scheme. Use `rules-only` for client-free evaluation or
`require-membership` to reject unknown file status.

To select a specific evaluator instead, replace `membership` with `execution`
(`portable`, `native` or `prefer-native`). Supplying both is a configuration error.
The result reports the concrete mode, backend and any fallback.
Choose an explicit scheme for backend-specific settings, including exported
Subversion properties. See [automatic selection](doctor.md#automatic-selection).

## Choose an execution mode

Combine a [scheme name](policies.md#who-evaluates-the-rules) with `-portable`,
`-native` or `-prefer-native`. For example, the same application can select
`breezy-portable` offline or `breezy-native` in a working tree with `brz`.
Inspect `selection.backend` and `selection.fallback_reason` after selection.

For a Subversion export, provide directory properties relative to the scan root.
A local property covers immediate children. An inherited property covers the
directory and nested directories. Explicit empty tables mean no such properties.

```toml
[ignore]
mode = "subversion-portable"
global-ignores = ["*.o", "*.pyc"]

[ignore.ignore-properties]
"." = ["build"]
"docs" = ["draft.*"]

[ignore.inherited-properties]
"." = ["*.tmp"]
```

With `subversion-prefer-native` these settings apply only to the portable fallback.
The same rule applies to Fossil's `ignore-glob`. Strict native modes use client
settings. Keep executable paths and the environment in the trusted runtime.

### Retain tracked Git files

```toml
[ignore]
mode = "git-native"
membership-aware = true
```

Use `git-prefer-native` to allow rule-only fallback when Git is missing.
The fallback has no index information. See the
[membership modes for all backends](policies.md#tracked-files-and-ignore-rules).

## Embed in an application model

A documentation tool can own its include patterns and reuse the library's
schema for ignore settings. No second list of backend names is needed.

```python
from pydantic import BaseModel, ConfigDict

from ignore_walk.selection import PolicyConfig


class ProjectSettings(BaseModel):
    """Settings for a documentation scan."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    ignore: PolicyConfig


settings = ProjectSettings.model_validate({"ignore": {"mode": "mercurial"}})
schema = ProjectSettings.model_json_schema()
```

Use `error.errors(include_input=False)` for structured validation diagnostics
without the supplied values. Use the [workspace doctor](doctor.md) to check
client availability and report selection failures separately.

## Trusted runtime settings

Keep executable paths, the subprocess environment and connected Perforce
permission in application code. The settings table rejects these keys.

```python
from ignore_walk.diagnostics import check_policy
from ignore_walk.runtime import PolicyRuntime
from ignore_walk.subversion import SubversionPolicyConfig

runtime = PolicyRuntime(svn_executable="/opt/bin/svn")
result = check_policy(".", SubversionPolicyConfig(), runtime=runtime)
if not result.available:
    for issue in result.diagnostics:
        print(issue.message)
```

Pass the same runtime to `config.select(root, runtime=runtime)` for direct
selection. An explicit environment replaces the whole process environment.
The runtime snapshots that mapping and omits it from its representation.
Keep the runtime out of serialized settings and logs.

Connected Perforce discovery and membership require
`PolicyRuntime(allow_network=True)`. Client-view filtering also requires
`discover-client-workspace = true`. Native clients can still read their own
configuration, and some modes read user-specified files. Only select trusted
configurations or restrict the modes and paths your application permits.
