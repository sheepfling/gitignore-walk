# Adding or promoting an ignore backend

Git is the primary backend. The other eight schemes are experimental. Check the
[backend guide](../policies.md) for supported behavior and the
[native fixtures](../../tests/oracles/) for the tested client profiles.

## Keep four responsibilities separate

1. **Source discovery** finds the applicable files, properties, configuration, repository boundary,
   and defaults for a target.
2. **Dialect evaluation** parses and applies that scheme's matching, precedence, anchoring, and
   exception rules.
3. **Execution backend** evaluates the dialect, whether through a native client or a portable
   implementation. Unsupported behavior must be explicit; fallback must not silently change the
   scheme.
4. **Traversal** decides which entries to return and whether an ignored directory can be pruned
   without hiding an included descendant.

Place source discovery, matching, native adapters and the policy under
`src/gitignore_walk/_schemes/<scheme>/`. Expose the policy, configuration model,
selection record and errors from the public scheme module. Derive scheme errors
from `IgnoreError`. Use a unique `mode` for each configuration and update both unions
in `selection.py` and their typing tests. Keep trusted settings in `PolicyRuntime`.

Keep scheme imports out of the walker. A policy supplies its root and controls
workspace boundaries. A rule match alone cannot tell the walker whether a file is
versioned or whether it can safely prune a directory. Preserve rule provenance where
available and report incomplete discovery through diagnostics.

## Conformance evidence required

Test rule evaluation and directory traversal separately: one cannot establish the other. For each
supported client/version/platform profile, compare results with the native client and record the
profile and skipped tests. Do not call a skipped native test a pass or claim native equivalence from
documentation alone.

Build focused fixtures for at least:

- parent-directory exclusion versus excluding only its contents, with a child exception;
- rule order, negation/exception precedence, nested rule scope, and path anchoring;
- source discovery precedence, global/config sources, and boundaries at nested repositories or
  working copies;
- tracked/versioned paths separately from ignore-rule matching;
- symlinks, path encoding, case behavior, and platform-specific path handling;
- incomplete or unavailable sources and the resulting diagnostics;
- safe pruning, including ignored parents whose descendants can be included;
- native and portable backends, with unsupported syntax or behavior made explicit.

Keep backend tests in `tests/schemes/<scheme>/`, shared behavior tests in `tests/`,
and native inputs and reviewed expectations in `tests/oracles/`. Follow the
[fixture workflow](../validation.md#native-fixtures-and-generated-output).

## Before promoting an experimental backend

- Name the supported client versions and platforms. Publish skips, limitations and
  known differences in the backend guide alongside the evidence for each profile.
- Verify discovery, matching, membership and traversal independently. Check both walk
  orders and prove that pruning preserves included descendants.
- Exercise missing clients and malformed configuration through the
  [workspace doctor](../doctor.md). Verify selection and configuration round trips.
- Run [local and hosted checks](../validation.md) on the release commit, including
  the native workflow. Review skipped cases before expanding the support claim.
