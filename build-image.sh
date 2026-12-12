#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
revision=89497340add53dce3b7a9300bfdbf5a8f3453efb
image=${QWEN4_INFERNIX_IMAGE:-local/infernix-gb10:8949734-serving}
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/source"
if [[ -n ${QWEN4_INFERNIX_SOURCE_TAR:-} ]]; then
    cp -- "$QWEN4_INFERNIX_SOURCE_TAR" "$work/source.tar.gz"
else
    curl --fail --location --retry 3 \
    "https://codeload.github.com/eugene-kamenev/Infernix-dgx-spark-gb10/tar.gz/$revision" \
    --output "$work/source.tar.gz"
fi
printf '%s  %s\n' 5ba025f9733463e5e183942715363ac2dfdf329014aa7bd2264cf153e9dbf0af "$work/source.tar.gz" | sha256sum --check --status
tar -xzf "$work/source.tar.gz" -C "$work/source" --strip-components=1

for item in "$root/patches/"infernix-{idle-prefix-save,idle-save-report,openai-image-prefix,qwen4-prompt-vision-budget}.patch; do
    patch -d "$work/source" -p1 --batch --fuzz=0 < "$item"
done

base_args=()
if [[ -n ${QWEN4_BASE_IMAGE:-} ]]; then
    base_args=(--build-arg "BASE_IMAGE=$QWEN4_BASE_IMAGE")
fi
docker build --platform linux/arm64 --file "$root/Dockerfile.gb10" --tag "$image" \
    "${base_args[@]}" --build-arg "INFERNIX_REVISION=$revision" --build-arg "BUILD_JOBS=${QWEN4_INFERNIX_BUILD_JOBS:-2}" "$@" "$work/source"
