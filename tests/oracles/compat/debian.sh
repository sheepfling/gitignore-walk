#!/usr/bin/env bash
# Run inside Debian 13 with verified archives mounted read-only at /clients.
set -euo pipefail
case "$1" in
    arm64) arch=arm64 ;;
    x64) arch=x86_64 ;;
    *) exit 2 ;;
esac
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git python3 xz-utils
mkdir -p /tmp/sapling /tmp/sapling-old /tmp/sapling-fix /tmp/jj
tar -xJf "/clients/sapling-linux-$1.tar.xz" -C /tmp/sapling
tar -xJf "/clients/sapling-0.2.20261028-linux-$1.tar.xz" -C /tmp/sapling-old
tar -xJf "/clients/sapling-0.2.20261102-linux-$1.tar.xz" -C /tmp/sapling-fix
tar -xzf "/clients/jj-linux-$1.tar.gz" -C /tmp/jj

suffix="debian13-$arch.json"
current="sapling-0.2.20261103-jj-0.47.1-$suffix"
capture() {
    python3 -m tests.oracles.compat.run "$@"
}
capture --sl /tmp/sapling/sl --jj /tmp/jj/jj --output "/output/$current"
capture --sl /tmp/sapling-fix/sl --jj /tmp/jj/jj --output "/output/sapling-0.2.20261102-jj-0.47.1-$suffix"
capture --sl /tmp/sapling-old/sl --jj /tmp/jj/jj --skip-sapling-pattern-mode sl --output "/output/sapling-0.2.20261028-jj-0.47.1-$suffix"
python3 -m tests.oracles.compat.sapling_pattern_profile --sl /tmp/sapling-old/sl --output "/output/sapling-0.2.20261028-sl-patterns-$suffix"
capture --workspace-boundary-only --sl /tmp/sapling/sl --jj /tmp/jj/jj --output "/output/workspace-boundaries-$current"
if [[ $arch == x86_64 ]]; then
    mkdir -p /tmp/jj046
    tar -xzf /clients/jj-0.46.0-linux-x64.tar.gz -C /tmp/jj046
    capture --jj /tmp/jj046/jj --jj-only --workspace-boundary-only --output "/output/workspace-boundaries-jj-0.46.0-$suffix"
    capture --jj /tmp/jj046/jj --jj-only --output "/output/jj-0.46.0-$suffix"
fi
capture --linked-worktree-only --sl /tmp/sapling/sl --jj /tmp/jj/jj --output "/output/linked-worktree-$current"
if [[ $arch == arm64 ]]; then
    profile() {
        python3 -m tests.oracles.compat.sapling_release_profiles --sl "/tmp/$1/sl" \
            --profile-version "$2" --output "/output/sapling-$2-behavior-$suffix"
    }
    profile sapling-old 0.2.20261028
    profile sapling-fix 0.2.20261102
    profile sapling 0.2.20261103
fi
