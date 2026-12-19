#!/usr/bin/env bash
# Pack a matched model, PLE table and separate DFlash2 companion from pinned ModelScope files.
set -euo pipefail
umask 077
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
image=${QWEN4_INFERNIX_IMAGE:-local/infernix-gb10:9891ac7-serving}
model_dir=${QWEN4_INFERNIX_MODEL_DIR:-$root/models/RadixArk-Qwen4-35B-A3B-Infernix-FastQ-IncoAI}
target_dir=${QWEN4_TARGET_DIR:-$root/models/nvfp4-a2dcfef}
case "${QWEN4_DFLASH2_SOURCE:-incoai}" in
    radixark)
        draft_repo=RadixArk/Qwen4-35B-A3B-Dflash2
        draft_rev=16015839bf4aeba5744c1e8124d600c957d67210
        draft_files="$root/dflash2.sha256"
        ;;
    incoai)
        draft_repo=incoai/Qwen4-35B-A3B-DFlash2
        draft_rev=25f7ea3b722fbbba1b85ec6815f8dbf865a8f90e
        draft_files="$root/dflash2-incoai.sha256"
        ;;
    *) echo "Unknown DFlash2 source" >&2; exit 2 ;;
esac
draft_dir=${QWEN4_DRAFT_DIR:-$root/models/dflash2-${draft_rev:0:7}}

download() {
    local dest=$1 repo=$2 rev=$3 manifest=$4 hash file url
    while read -r hash file; do
        if [[ ! -f "$dest/$file" ]]; then
            mkdir -p -- "$(dirname -- "$dest/$file")"
            url="https://www.modelscope.cn/api/v1/models/$repo/repo?Revision=$rev&FilePath=${file//\//%2F}"
            curl --fail --location --retry 4 --continue-at - --output "$dest/$file.partial" "$url"
            printf '%s  %s\n' "$hash" "$dest/$file.partial" | sha256sum --check --quiet
            mv -- "$dest/$file.partial" "$dest/$file"
        else
            printf '%s  %s\n' "$hash" "$dest/$file" | sha256sum --check --quiet
        fi
    done < "$manifest"
}

[[ ! -e "$model_dir" ]] || { echo "Choose a new QWEN4_INFERNIX_MODEL_DIR to avoid overwriting files." >&2; exit 1; }
docker image inspect "$image" >/dev/null
download "$target_dir" RadixArk/Qwen4-35B-A3B-NVFP4 a2dcfef2996dde9b62aabec8a3b47b51151c967b "$root/nvfp4.sha256"
download "$draft_dir" "$draft_repo" "$draft_rev" "$draft_files"
mkdir -p -- "$(dirname -- "$model_dir")"
stage=$(mktemp -d "$model_dir.XXXXXXXX")
printf 'Staging artifacts in %s\n' "$stage"
tr -d '\r' < "$target_dir/tokenizer-compat/chat_template.jinja" > "$stage/chat-template.upstream.jinja"
patch --batch --fuzz=0 --output "$stage/chat-template.jinja" "$stage/chat-template.upstream.jinja" \
    "$root/patches/infernix-qwen4-none-effort.patch"
printf '%s  %s\n' e93b4174be8dbc03790690fdb26dcb69dc2a489b2f47b8f1e9e91e326ea554f6 "$stage/chat-template.jinja" | sha256sum --check --quiet

convert() {
    docker run --rm --pull=never --ipc=host --platform linux/arm64 --network none \
        --user "$(id -u):$(id -g)" --env HOME=/tmp --env PYTHONDONTWRITEBYTECODE=1 \
        --mount "type=bind,source=$target_dir,target=/model,readonly" \
        --mount "type=bind,source=$draft_dir,target=/draft,readonly" \
        --mount "type=bind,source=$stage,target=/out" \
        --workdir /src/infernix --entrypoint /opt/sglang/bin/python3 "$image" \
        -m tools.convert --model /model --device cpu --rows-per-chunk 512 "$@"
}
convert --source dflash2=/draft --components dflash2 --recipe qwen3_8_flash_next_dflash2 \
    --out /out/qwen4-dflash2.infernix
if [[ -n ${QWEN4_REUSE_FASTQ_DIR:-} ]]; then
    # Only reuse the matching FastQ-RHT16 pair. Do not edit either linked file in place.
    cmp -- "$QWEN4_REUSE_FASTQ_DIR/chat-template.jinja" "$stage/chat-template.jinja"
    for file in qwen4.infernix qwen4.infernix.ngram; do
        [[ -f "$QWEN4_REUSE_FASTQ_DIR/$file" && ! -L "$QWEN4_REUSE_FASTQ_DIR/$file" ]]
        ln -- "$QWEN4_REUSE_FASTQ_DIR/$file" "$stage/$file"
    done
else
    convert --recipe qwen4_35b_a3b_fastq_rht16 --components text,vision,mtp \
        --proposal --proposal-rows 131072 --screen-heads --workers "${QWEN4_CONVERT_WORKERS:-3}" \
        --max-buffered-bytes 8589934592 --name Local-Qwen4-Mini --out /out/qwen4.infernix
fi
for f in qwen4.infernix qwen4.infernix.ngram qwen4-dflash2.infernix; do
    [[ -s "$stage/$f" ]] || exit 1
done
mv -T -- "$stage" "$model_dir"
