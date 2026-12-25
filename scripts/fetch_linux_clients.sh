#!/usr/bin/env bash
# Only the native release workflow needs the historical client versions.
set -euo pipefail

fetch() {
    local url=$1 target=$2 checksum=$3
    curl --retry 3 --fail --location --silent --show-error "$url" --output "$target"
    printf '%s  %s\n' "$checksum" "$target" | shasum -a 256 -c
}

if [[ $1 == p4 ]]; then
    fetch https://ftp.perforce.com/perforce/r26.1/bin.linux26x86_64/p4 "$RUNNER_TEMP/p4" \
        9f4518e948795912ba647ee0ed23d2bfd014b7bdb4a6ced6f3078fdc8bf6ad76
    chmod 755 "$RUNNER_TEMP/p4"
    exit 0
fi

dir="$RUNNER_TEMP/compat-clients"
mkdir -p "$dir"
sapling() {
    local release=$1
    fetch "https://github.com/meta/sapling/releases/download/${release/+/%2B}/sapling-$release-linux-$arch.tar.xz" \
        "$dir/sapling$2-linux-$arch.tar.xz" "$3"
}
jujutsu() {
    fetch "https://github.com/jj-vcs/jj/releases/download/v$1/jj-v$1-$cpu-unknown-linux-musl.tar.gz" \
        "$dir/jj$2-linux-$arch.tar.gz" "$3"
}

case "$1" in
    compat|native-x64)
        arch=x64 cpu=x86_64
        sapling 0.2.20261103-145137+6282ac56 "" 682f965b3abeae0a5ca0e1d64f35558679bad2fc79d5f6df34c7e82a52f9788c
        jujutsu 0.47.1 "" d4b657f622ee50929c8916466dfa3d6a6c17a0a32b50e7b2c793707ec9ebcad7
        if [[ $1 == compat ]]; then exit 0; fi
        sapling 0.2.20261028-123539+7415fb2f -0.2.20261028 9504b9514ed16dce3b5443811f7625742a363e66a44b316bcaad70a9d013b274
        sapling 0.2.20261102-153821+a53273dc -0.2.20261102 7c6f88ada401fed0cab1e6c06a7e7924d353f91977a85bf5bcf09b535488f5a0
        jujutsu 0.45.1 -0.45.1 f35438350b5d61963aac5dd74ede510b31d6b9690769d1a6268cf058cc825f72
        jujutsu 0.46.0 -0.46.0 fce0271158e665ceb82dc66c5eb95b1728649094e9133074f3b5baece345fc08
        ;;
    native-arm64)
        arch=arm64 cpu=aarch64
        sapling 0.2.20261103-145137+6282ac56 "" a8bb6388703c30630219933e482955faa33744cfb06bcd201910785cbe3c5749
        sapling 0.2.20261028-123539+7415fb2f -0.2.20261028 6257b24ca41a3b430f46bdcedecd42d3f2e6f2e1807645f9b2b5a0c204e03dd5
        sapling 0.2.20261102-153821+a53273dc -0.2.20261102 ac36e1e68668a241f91d414e945e1efc7a1e42b9607930534180dd601c514a4d
        jujutsu 0.47.1 "" 0f300e1576de8dabe0a9dedf0b87ae44f8accea5cf54d9a342a51061c1fb1bcd
        ;;
    *) exit 2 ;;
esac
