#!/usr/bin/env bash
# Shared Linux x86-64 client pins for PR comparisons and historical captures.
set -euo pipefail

fetch_p4() {
    curl --retry 3 --fail --location --silent --show-error \
      https://ftp.perforce.com/perforce/r26.1/bin.linux26x86_64/p4 \
      --output "$RUNNER_TEMP/p4"
    echo '9f4518e948795912ba647ee0ed23d2bfd014b7bdb4a6ced6f3078fdc8bf6ad76  '"$RUNNER_TEMP/p4" | shasum -a 256 -c
    chmod 755 "$RUNNER_TEMP/p4"
}

fetch_compat() {
    mkdir -p "$RUNNER_TEMP/compat-clients"
    curl --retry 3 --fail --location --silent --show-error \
      'https://github.com/meta/sapling/releases/download/0.2.20261103-145137%2B6282ac56/sapling-0.2.20261103-145137+6282ac56-linux-x64.tar.xz' \
      --output "$RUNNER_TEMP/compat-clients/sapling-linux-x64.tar.xz"
    echo '682f965b3abeae0a5ca0e1d64f35558679bad2fc79d5f6df34c7e82a52f9788c  '"$RUNNER_TEMP/compat-clients/sapling-linux-x64.tar.xz" | shasum -a 256 -c
    curl --retry 3 --fail --location --silent --show-error \
      'https://github.com/jj-vcs/jj/releases/download/v0.47.1/jj-v0.47.1-x86_64-unknown-linux-musl.tar.gz' \
      --output "$RUNNER_TEMP/compat-clients/jj-linux-x64.tar.gz"
    echo 'd4b657f622ee50929c8916466dfa3d6a6c17a0a32b50e7b2c793707ec9ebcad7  '"$RUNNER_TEMP/compat-clients/jj-linux-x64.tar.gz" | shasum -a 256 -c
}

case "$1" in
    p4) fetch_p4 ;;
    compat) fetch_compat ;;
    *) exit 2 ;;
esac
