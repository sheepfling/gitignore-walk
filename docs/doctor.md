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
from ignore_walk.diagnostics import inspect_workspace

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
`ignore_walk.discovery.discover_workspaces(".")`. It looks upward and returns
the nearest markers first. A colocated Jujutsu and Git workspace has two candidates.

## Automatic selection

`discover_workspace()` in the same module chooses the nearest workspace.
Colocated `.jj` or `.sl` takes precedence over `.git`. A lone `.git` selects Git,
so select Sapling explicitly for Git storage without a Sapling marker.
When there is no metadata, the nearest `.p4ignore` or `p4ignore.txt` serves
as a Perforce hint. This cannot establish a client view or find custom names.

`ignore_walk.selection.discover_policy()` applies these rules and selects a
concrete backend. Missing or ambiguous evidence raises `WorkspaceDiscoveryError`.
Inspect its `root` and `candidates`, or use `check_policy` with `AutoPolicyConfig()`
for diagnostic codes `workspace-not-found` and `ambiguous-workspace`.
Choose an explicit mode to resolve either case. Marker discovery alone never runs clients.

Automatic policy selection can run installed clients. It defaults to
`membership="prefer-membership"`. Use [the backend table](policies.md#tracked-files-and-ignore-rules)
to see which client supplies tracking status. In Git worktrees, the automatic
backend `git-hybrid` reports local matching and intrinsic membership. Explicit
`git-native` uses Git for matching and offers optional membership.
A missing client or disabled
Perforce network access selects portable rules. Inspect `selection.fallback_reason`
or the corresponding doctor diagnostic, `client-missing` or `network-disabled`.
Only the host can authorize Perforce queries with `PolicyRuntime(allow_network=True)`.
Invalid checkouts, broken programs and command failures propagate.

```python
from ignore_walk.diagnostics import check_policy
from ignore_walk.selection import AutoPolicyConfig

result = check_policy(".", AutoPolicyConfig(), target="README.md")
for diagnostic in result.diagnostics:
    print(diagnostic.code, diagnostic.message)
if result.available:
    print(result.decision.membership, result.decision.ignored_for_walk)
```

A client can omit a file from its status output, for example below an
unversioned Subversion directory. Preferred mode follows the rules for that
file and doctor reports `membership-unknown` when checking it. With
`membership="require-membership"`, selection rejects unavailable membership
and an unknown in-scope regular file raises `IgnoreError` during a query or
walk. A walk can yield earlier files before it fails. Checking a directory
does not certify its descendants.

Use `membership="rules-only"` for portable rules without any client. An
explicit `execution` selects the evaluator directly and cannot be combined
with `membership`. A native rule query alone need not inspect tracking status.

## Choose features without probing a repository

Use the configuration class directly when you already know the backend.
This example asks how to enable Jujutsu membership and Git configuration.

```python
from ignore_walk.jujutsu import JujutsuPolicyConfig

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
from `ignore_walk.git` and change the configuration alone.

```python
from ignore_walk import IgnoreError, IgnoreWalker
from ignore_walk.diagnostics import check_policy
from ignore_walk.git import matches_gitignore, parse_gitignore
from ignore_walk.mercurial import MercurialPolicyConfig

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
