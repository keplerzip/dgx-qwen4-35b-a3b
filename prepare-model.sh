#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
model_dir="$root/models/RadixArk-Qwen4-35B-A3B-Infernix-FastQ"
mode=${1:-prebuilt}
if [[ $# -gt 1 || ( "$mode" != prebuilt && "$mode" != template ) ]]; then
    printf 'Usage: %s [prebuilt|template]\n' "$0" >&2
    exit 2
fi
install -d -m 0700 "$model_dir"

download() {
    local url=$1 expected_hash=$2 target=$3
    local partial="$target.partial"
    if [[ -f "$target" ]]; then
        printf '%s  %s\n' "$expected_hash" "$target" | sha256sum --check --quiet
        return
    fi
    curl --fail --location --retry 3 --continue-at - --output "$partial" "$url"
    printf '%s  %s\n' "$expected_hash" "$partial" | sha256sum --check --quiet
    mv -- "$partial" "$target"
}

if [[ "$mode" == prebuilt ]]; then
    repo=eugene-kamenev/Qwen4-35B-A3B-NVFP4-FastQ-RHT16-Infernix
    rev=deb9d512b63b1ee10494c1d23ac57fb9d96f6c83
    base_url="https://huggingface.co/$repo/resolve/$rev"
    download "$base_url/Qwen4-35B-A3B-NVFP4-FastQ-RHT16-Infernix.infernix" \
        11e5b915d432205b1a76aac680c97e7da5ddd4d6abbdef428eea839381493cd2 "$model_dir/qwen4.infernix"
    download "$base_url/Qwen4-35B-A3B-NVFP4-Infernix.infernix.ngram" \
        ded0b4e794a18c9898ad0d84d99000a34668087658c66c6e7fef42ca856365e9 "$model_dir/qwen4.infernix.ngram"
fi

template_url='https://modelscope.cn/api/v1/models/RadixArk/Qwen4-35B-A3B-NVFP4/repo?Revision=bccb3d957c23761ea00833b7c3912af3de71a805&FilePath=tokenizer-compat%2Fchat_template.jinja'
download "$template_url" 50383841da44f207c2963a785171af043576cd160e905140878537cf72dd4e78 \
    "$model_dir/chat-template.upstream.jinja"
patched_template=$(mktemp "$model_dir/chat-template.XXXXXXXX")
trap 'rm -f -- "$patched_template"' EXIT
patch --batch --forward --silent --output "$patched_template" "$model_dir/chat-template.upstream.jinja" \
    "$root/patches/infernix-qwen4-none-effort.patch"
mv -- "$patched_template" "$model_dir/chat-template.jinja"
