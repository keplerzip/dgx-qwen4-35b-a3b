#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
revision=90a49a5a0d329b6206ccd728e6a4f7e2a318bff6
image=${QWEN4_INFERNIX_IMAGE:-local/infernix-gb10:90a49a5}
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/source"
curl --fail --location --retry 3 \
    "https://codeload.github.com/eugene-kamenev/Infernix-dgx-spark-gb10/tar.gz/$revision" \
    --output "$work/source.tar.gz"
tar -xzf "$work/source.tar.gz" -C "$work/source" --strip-components=1

base_args=()
if [[ -n ${QWEN4_BASE_IMAGE:-} ]]; then
    base_args=(--build-arg "BASE_IMAGE=$QWEN4_BASE_IMAGE")
fi
docker build --platform linux/arm64 --file "$root/Dockerfile.gb10" --tag "$image" \
    "${base_args[@]}" "$@" "$work/source"
