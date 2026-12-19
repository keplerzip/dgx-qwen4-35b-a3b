#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
model_dir=${QWEN4_INFERNIX_MODEL_DIR:-$root/models/RadixArk-Qwen4-35B-A3B-Infernix-FastQ-IncoAI}
image=${QWEN4_INFERNIX_IMAGE:?Set QWEN4_INFERNIX_IMAGE to the pinned FastQ image}
steps=${QWEN4_INFERNIX_DRAFT_TOKENS:-${QWEN4_INFERNIX_MTP_STEPS:-2}}
case "$steps" in
    2|3|auto) ;;
    *)
        printf 'Unsupported Infernix draft width %s\n' "$steps" >&2
        exit 2
        ;;
esac

case "${QWEN4_INFERNIX_SPEC:-mtp}" in
    mtp) draft_args=(--spec mtp) ;;
    dflash2)
        [[ -s "$model_dir/qwen4-dflash2.infernix" ]]
        draft_args=(--spec dflash2 --draft-model /models/qwen4-dflash2.infernix)
        ;;
    *)
        printf 'Unsupported Infernix speculative backend %s\n' "$QWEN4_INFERNIX_SPEC" >&2
        exit 2
        ;;
esac

cache_mount=()
cache_args=()
if [[ ${QWEN4_DISK_KV:-0} == 1 ]]; then
    cache_dir=${QWEN4_INFERNIX_CACHE_DIR:-$root/.disk-kv/nvfp4/9891ac7-incoai-4k}
    install -d -m 0700 "$cache_dir"
    cache_mount=(--mount "type=bind,source=$cache_dir,target=/prefix-cache")
    cache_args=(--prefix-cache-file /prefix-cache/qwen4.nvfp4.kv
                --prefix-cache-save-mins "${QWEN4_INFERNIX_CACHE_SAVE_MINS:-360}")
fi

[[ -s "$model_dir/qwen4.infernix" && -s "$model_dir/qwen4.infernix.ngram" ]]
[[ -s "$model_dir/chat-template.jinja" && -s "$root/.secrets/upstream.env" ]]
docker image inspect "$image" >/dev/null

exec docker run --rm --init --pull=never --platform linux/arm64 \
    --name "${QWEN4_CONTAINER:-local-qwen4-35b-a3b}" \
    --gpus all --ipc=host --network host --ulimit memlock=-1 \
    --mount "type=bind,source=$model_dir,target=/models,readonly" \
    --mount "type=bind,source=$root/launch-infernix.py,target=/opt/qwen4-launch-infernix.py,readonly" \
    --tmpfs /run/qwen4:rw,nosuid,nodev,noexec,mode=0700 \
    "${cache_mount[@]}" \
    --env-file "$root/.secrets/upstream.env" \
    --env INFERNIX_EXPERTS_ON_GPU=1 --env INFERNIX_TMP_NGRAM_PARALLEL_GATHER=1 \
    --env INFERNIX_DRAFT_EXPERT_PRUNE=0.10 \
    --env INFERNIX_QWEN4_MAX_PROMPT_VISION_TOKENS \
    --entrypoint /opt/sglang/bin/python3 "$image" /opt/qwen4-launch-infernix.py \
    /models/qwen4.infernix --expert-a4-activations --vision \
    "${draft_args[@]}" --draft-tokens "$steps" --lm-head-draft \
    --ngram-volume /models/qwen4.infernix.ngram --ngram-residency ram \
    --ngram-draft-tokens "${QWEN4_INFERNIX_NGRAM_DRAFTS:-0}" --ngram-min-match 8 --prefill-chunk "${QWEN4_INFERNIX_PREFILL_CHUNK:-16384}" \
    --kv-dtype nvfp4 --kv-capacity "${QWEN4_MAX_TOTAL_TOKENS:-3000000}" \
    --max-context "${QWEN4_CONTEXT_LENGTH:-1048576}" --max-concurrency 4 \
    --host-context-mib "${QWEN4_INFERNIX_HOST_CONTEXT_MIB:-27648}" \
    --preserve-thinking --restore-tool-reasoning --reasoning-loop off \
    --no-thinking-answer-room --tolerant-tool-calls \
    --host 127.0.0.1 --port "${QWEN4_PORT:-18100}" \
    --model-id "${QWEN4_SERVED_MODEL_NAME:-Local-Qwen4-Mini}" \
    --chat-template /models/chat-template.jinja "${cache_args[@]}" "$@"
