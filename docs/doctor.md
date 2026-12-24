# Building a workspace doctor

Use these Python calls inside an application such as `mdrepo`. The library supplies data.
Your application owns the configuration, policy choice, and text or JSON presentation.

## Check local prerequisites

Install the wheel once with Python 3.10 or newer. From a source checkout run
`python -m pip install .`. All adapters ship together. For native features install
the [corresponding system client](../README.md#choose-a-matching-policy) separately
and put it on `PATH` or pass a [trusted runtime](configuration.md#trusted-runtime-settings) to `check_policy`.

Run this from the directory you want to inspect. No VCS command runs.

```python
from gitignore_walk.diagnostics import inspect_workspace

report = inspect_workspace(".")
for workspace in report.workspaces:
    print(workspace.scheme, workspace.root, workspace.marker)

for backend in report.backends:
    caps = backend.capabilities
    print(backend.config.mode, backend.available, caps.matching, caps.case_matching)
    for client in backend.clients:
        requirement = client.requirement
        print(requirement.command, client.executable or "not found")
        if client.executable is None and not requirement.required:
            print("Optional for", ", ".join(requirement.features))
    for issue in backend.diagnostics:
        print(issue.code, issue.message)
```

The report lists portable and native modes separately, alongside the original
short modes. A prefer-native strategy chooses between those evaluators at selection
time. Use `check_policy` with a representative file to test that choice.

Here `available` means the default policy has its local prerequisites. An optional
client can be absent while local matching works. A present executable can still
fail in the chosen workspace. For example, Mercurial needs `hg` for membership
queries, and native Git requires a checkout rooted at the selected directory.

For a missing required executable, the issue tells the user which software to install
and which keyword accepts a custom location. For example, a missing `svn` produces
the following guidance.

```text
Read working-copy ignore properties and status.
Install the Subversion command-line client to provide 'svn' on PATH
or set svn_executable to its absolute path in PolicyRuntime.
```

To inspect only metadata without importing the adapters, use
`gitignore_walk.discovery.discover_workspaces(".")`. It looks upward and returns
the nearest markers first. A colocated Jujutsu and Git workspace has two candidates.

## Automatic selection

`discover_workspace()` in the same module chooses the nearest workspace.
Colocated `.jj` or `.sl` takes precedence over `.git`. A lone `.git` selects Git,
so select Sapling explicitly for Git storage without a Sapling marker.
When there is no metadata, the nearest `.p4ignore` or `p4ignore.txt` serves
as a Perforce hint. This cannot establish a client view or find custom names.

`gitignore_walk.selection.discover_policy()` applies these rules and selects a
concrete backend. Missing or ambiguous evidence raises `WorkspaceDiscoveryError`.
Inspect its `root` and `candidates`, or use `check_policy` with `AutoPolicyConfig()`
for diagnostic codes `workspace-not-found` and `ambiguous-workspace`.
Choose an explicit mode to resolve either case. Discovery never runs clients.

## Choose features without probing a repository

Use the configuration class directly when you already know the backend.
This example asks how to enable Jujutsu membership and Git configuration.

```python
from gitignore_walk.jujutsu import JujutsuPolicyConfig

for client in JujutsuPolicyConfig.capabilities.clients:
    print(client.command, client.option, ", ".join(client.features))
```

```text
jj jujutsu_executable membership_aware
git git_executable read_git_config
```

Both clients are optional for local matching. Explicit global excludes override
Git configuration discovery. Sapling only reads Git configuration in Git storage.
For connected Perforce operations, inspect `client.network_features` before enabling
any settings. This describes intentional server queries, not a network sandbox.

Use `caps.matching` to distinguish local evaluation from native delegation and
`caps.configuration` for native settings discovery. Check `caps.workspace_required`
and `caps.experimental` before offering a mode. The `membership` and `provenance`
fields describe what the backend can report. A particular path may have no known
membership or matching source. For a fallback, use `selection.policy.capabilities`
to describe the active backend.

## Explain a document and scan Markdown

Run this example at a project root. Change `target` to the document in question.
The application uses a Mercurial workspace policy and keeps its own include rules
in Git pattern syntax. To use portable Git instead, import `GitPortablePolicyConfig`
from `gitignore_walk.git` and change the configuration alone.

```python
from gitignore_walk import IgnoreError, IgnoreWalker
from gitignore_walk.diagnostics import check_policy
from gitignore_walk.git import matches_gitignore, parse_gitignore
from gitignore_walk.mercurial import MercurialPolicyConfig

config = MercurialPolicyConfig()
result = check_policy(".", config, target="docs/guide.md")
print("Requested", config.mode)
for issue in result.diagnostics:
    print(issue.code, issue.source, issue.message)
if result.available is False:
    raise SystemExit(1)

selection = result.selection
decision = result.decision
print("Active", selection.backend)
if selection.fallback_reason:
    print("Fallback", selection.fallback_reason)
print("Rule", decision.source, decision.line, decision.pattern)
print("Ignored", decision.ignored, "Membership", decision.membership)
print("Discovery complete", decision.discovery_complete)

include = parse_gitignore(["*.md"], source="application include rules")
walker = IgnoreWalker(selection.policy)
try:
    for path in walker.iter_files():
        relative = path.relative_to(walker.root).as_posix()
        if matches_gitignore(include, relative, is_directory=False):
            print(relative)
except (IgnoreError, OSError) as error:
    raise SystemExit(f"Unable to finish the scan under {walker.root}") from error
```

`check_policy` selects one configuration and calls `explain` on the target
(default `"."`). This can run clients, including server queries for connected
Perforce options. Use it only for the configuration the caller requested.
A failed check exposes `operation` when known. For launch failures, `result.client`
identifies the requirement, including its `product`, `purpose`, `option` and `remedy`.
Use diagnostic codes for program logic. A successful query can still report
incomplete discovery or fallback.

For an accurate document count, use the walk and then apply application filters.
A direct rule match is only part of the explanation. Membership, ignored ancestors,
workspace boundaries and application rules can all affect the final list.
A later walk uses a fresh snapshot and can encounter errors elsewhere in the tree.
