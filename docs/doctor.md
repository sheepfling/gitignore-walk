# Building a workspace doctor

Use these Python calls inside an application such as mdrepo. The library supplies data.
Your application owns the configuration, policy choice, and text or JSON presentation.

## Check local prerequisites

Install the wheel once with Python 3.10 or newer. From a source checkout run
`python -m pip install .`. All adapters ship together. For native features install
the [corresponding system client](../README.md#choose-a-matching-policy) separately
and put it on `PATH` or set its executable option on the policy configuration.

Run this from the directory you want to inspect. No VCS command runs.

```python
from gitignore_walk.diagnostics import inspect_workspace

report = inspect_workspace(".")
for workspace in report.workspaces:
    print(workspace.scheme, workspace.root, workspace.marker)

for backend in report.backends:
    print(backend.config.mode, backend.available, backend.membership)
    if backend.client:
        print(backend.client, backend.executable or "not found")
    for issue in backend.diagnostics:
        print(issue.code, issue.message)
```

Here `available` means the default policy has its local prerequisites. An optional
client can be absent while local matching works. A present executable can still
fail in the chosen workspace. For example, Mercurial needs `hg` for membership
queries, and native Git requires a checkout rooted at the selected directory.

To inspect only metadata without importing the adapters, use
`gitignore_walk.discovery.discover_workspaces(".")`. It looks upward and returns
the nearest markers first. A colocated Jujutsu and Git workspace has two candidates.
Ask the application which policy to use. A `.git` marker alone cannot distinguish
Sapling's Git storage. Perforce needs explicit selection. A directory without any
markers can still use portable Git, Mercurial or local Perforce rules.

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
A failed check exposes `operation` when known. Use diagnostic codes for program
logic. A successful query can still report incomplete discovery or fallback.

For an accurate document count, use the walk and then apply application filters.
A direct rule match is only part of the explanation. Membership, ignored ancestors,
workspace boundaries and application rules can all affect the final list.
A later walk uses a fresh snapshot and can encounter errors elsewhere in the tree.
