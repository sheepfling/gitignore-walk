"""Downstream type-check fixture for resolver configuration and selection."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from typing_extensions import assert_type

from gitignore_walk import IgnoreDecision, IgnoreWalker
from gitignore_walk.breezy import BreezyIgnorePolicy, BreezyPolicyConfig, BreezyPolicySelection
from gitignore_walk.capabilities import BackendCapabilities, ClientRequirement
from gitignore_walk.darcs import DarcsBoringPolicy, DarcsPolicyConfig, DarcsPolicySelection
from gitignore_walk.diagnostics import PolicyFailure, PolicyReady, check_policy, inspect_workspace
from gitignore_walk.fossil import FossilIgnorePolicy, FossilPolicyConfig, FossilPolicySelection
from gitignore_walk.git import (
    GitNativePolicy,
    GitNativePolicyConfig,
    GitNativePolicySelection,
    GitPortablePolicy,
    GitPortablePolicyConfig,
    GitPortablePolicySelection,
    GitPreferNativePolicyConfig,
)
from gitignore_walk.jujutsu import JujutsuIgnorePolicy, JujutsuPolicyConfig, JujutsuPolicySelection
from gitignore_walk.mercurial import (
    MercurialIgnorePolicy,
    MercurialPolicyConfig,
    MercurialPolicySelection,
)
from gitignore_walk.perforce import (
    PerforceIgnorePolicy,
    PerforcePolicyConfig,
    PerforcePolicySelection,
)
from gitignore_walk.runtime import PolicyRuntime
from gitignore_walk.sapling import SaplingIgnorePolicy, SaplingPolicyConfig, SaplingPolicySelection
from gitignore_walk.selection import (
    AutoPolicyConfig,
    BackendSelection,
    PolicyConfig,
    PolicySelection,
    dump_policy_config,
    load_policy_config,
)
from gitignore_walk.subversion import (
    SubversionIgnorePolicy,
    SubversionPolicyConfig,
    SubversionPolicySelection,
)


def check_policy_selection(root: Path, git_executable: str) -> None:
    """Check config discrimination and result narrowing by actual backend."""
    portable = GitPortablePolicyConfig().select(root)
    assert_type(portable, GitPortablePolicySelection)
    assert_type(portable.policy, GitPortablePolicy)
    assert_type(portable.policy.explain("target"), IgnoreDecision)
    walker = IgnoreWalker(portable.policy)
    assert_type(walker, IgnoreWalker)

    portable_config = GitPortablePolicyConfig()
    portable_result = portable_config.select(root)
    assert_type(portable_result, GitPortablePolicySelection)

    git_result = GitNativePolicyConfig().select(
        root, runtime=PolicyRuntime(git_executable=git_executable)
    )
    assert_type(git_result, GitNativePolicySelection)
    assert_type(git_result.policy, GitNativePolicy)

    mercurial_result = MercurialPolicyConfig().select(
        root, runtime=PolicyRuntime(hg_executable=root / "hg")
    )
    assert_type(mercurial_result, MercurialPolicySelection)
    assert_type(mercurial_result.policy, MercurialIgnorePolicy)
    assert_type(mercurial_result.policy.scheme, str)

    subversion_result = SubversionPolicyConfig().select(
        root, runtime=PolicyRuntime(svn_executable=root / "svn")
    )
    assert_type(subversion_result, SubversionPolicySelection)
    assert_type(subversion_result.policy, SubversionIgnorePolicy)

    fossil_result = FossilPolicyConfig().select(
        root, runtime=PolicyRuntime(fossil_executable=root / "fossil")
    )
    assert_type(fossil_result, FossilPolicySelection)
    assert_type(fossil_result.policy, FossilIgnorePolicy)

    breezy_result = BreezyPolicyConfig().select(
        root, runtime=PolicyRuntime(brz_executable=root / "brz")
    )
    assert_type(breezy_result, BreezyPolicySelection)
    assert_type(breezy_result.policy, BreezyIgnorePolicy)

    perforce_result = PerforcePolicyConfig().select(
        root, runtime=PolicyRuntime(p4_executable=root / "p4")
    )
    assert_type(perforce_result, PerforcePolicySelection)
    assert_type(perforce_result.policy, PerforceIgnorePolicy)

    darcs_result = DarcsPolicyConfig().select(
        root, runtime=PolicyRuntime(darcs_executable=root / "darcs")
    )
    assert_type(darcs_result, DarcsPolicySelection)
    assert_type(darcs_result.policy, DarcsBoringPolicy)

    sapling_result = SaplingPolicyConfig(membership_aware=True).select(
        root,
        runtime=PolicyRuntime(sapling_executable=root / "sl", git_executable=Path(git_executable)),
    )
    assert_type(sapling_result, SaplingPolicySelection)
    assert_type(sapling_result.policy, SaplingIgnorePolicy)

    jujutsu_result = JujutsuPolicyConfig(membership_aware=True).select(
        root,
        runtime=PolicyRuntime(jujutsu_executable=root / "jj", git_executable=Path(git_executable)),
    )
    assert_type(jujutsu_result, JujutsuPolicySelection)
    assert_type(jujutsu_result.policy, JujutsuIgnorePolicy)

    preferred = GitPreferNativePolicyConfig().select(
        root, runtime=PolicyRuntime(git_executable=git_executable)
    )
    if preferred.backend == "git-native":
        assert_type(preferred.policy, GitNativePolicy)
        assert_type(preferred.fallback_reason, None)
        assert_type(preferred.mode, Literal["git-native", "git-prefer-native"])
    else:
        assert_type(preferred.policy, GitPortablePolicy)
        assert_type(
            preferred.fallback_reason,
            Literal["git-executable-missing"] | None,
        )
        assert_type(preferred.mode, Literal["git-portable", "git-prefer-native"])

    config: PolicyConfig = GitPreferNativePolicyConfig()
    check_policy_config(config)
    mercurial_config: PolicyConfig = MercurialPolicyConfig()
    check_policy_config(mercurial_config)
    subversion_config: PolicyConfig = SubversionPolicyConfig()
    check_policy_config(subversion_config)
    fossil_config: PolicyConfig = FossilPolicyConfig()
    check_policy_config(fossil_config)
    breezy_config: PolicyConfig = BreezyPolicyConfig()
    check_policy_config(breezy_config)
    perforce_config: PolicyConfig = PerforcePolicyConfig()
    check_policy_config(perforce_config)
    darcs_config: PolicyConfig = DarcsPolicyConfig()
    check_policy_config(darcs_config)
    sapling_config: PolicyConfig = SaplingPolicyConfig()
    check_policy_config(sapling_config)
    jujutsu_config: PolicyConfig = JujutsuPolicyConfig()
    check_policy_config(jujutsu_config)


def check_policy_config(config: PolicyConfig) -> None:
    """Check that the config tag narrows its fields to the matching variant."""
    data = assert_type(dump_policy_config(config), dict[str, object])
    assert_type(load_policy_config(data), PolicyConfig)
    assert_type(config.select(".", runtime=PolicyRuntime()), PolicySelection)
    if config.mode == "git-portable":
        assert_type(config, GitPortablePolicyConfig)
    elif config.mode == "git-native":
        assert_type(config, GitNativePolicyConfig)
    elif config.mode == "git-prefer-native":
        assert_type(config, GitPreferNativePolicyConfig)
    elif config.mode == "mercurial":
        assert_type(config, MercurialPolicyConfig)
    elif config.mode == "perforce":
        assert_type(config, PerforcePolicyConfig)
    elif config.mode == "subversion":
        assert_type(config, SubversionPolicyConfig)
    elif config.mode == "fossil":
        assert_type(config, FossilPolicyConfig)
    elif config.mode == "breezy":
        assert_type(config, BreezyPolicyConfig)
    elif config.mode == "darcs":
        assert_type(config, DarcsPolicyConfig)
    elif config.mode == "sapling":
        assert_type(config, SaplingPolicyConfig)
    elif config.mode == "auto":
        assert_type(config, AutoPolicyConfig)
        assert_type(config.select(), PolicySelection)
    elif config.mode == "jujutsu":
        assert_type(config, JujutsuPolicyConfig)
    else:
        assert_type(config.select(root="."), BackendSelection)


def check_doctor(root: Path) -> None:
    """Applications can reuse the policy after narrowing a check by availability."""
    for backend in inspect_workspace(root).backends:
        assert_type(backend.capabilities, BackendCapabilities)
        for client in backend.clients:
            assert_type(client.requirement, ClientRequirement)
        result = check_policy(root, backend.config, target="README.md")
        if result.available is True:
            assert_type(result, PolicyReady)
            assert_type(result.decision, IgnoreDecision)
            IgnoreWalker(result.selection.policy)
        else:
            assert_type(result, PolicyFailure)
            assert_type(result.client, ClientRequirement | None)
