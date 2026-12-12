#!/usr/bin/env python3
"""Measure Qwen4 decode over the same streamed chat workloads on both checkpoints."""

import argparse
import concurrent.futures
import json
import statistics
import threading
import time
from functools import partial
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


MODEL = "Local-Qwen4-Mini"
PROMPTS = {
    "code": "Implement a complete thread-safe bounded LRU cache with TTL in Python. "
    "Provide type hints and unittest cases for eviction, expiry, and concurrency. "
    "Do not use third-party packages. Include working code and explain edge cases.",
    "chinese": "请用中文写一篇约一千字的分析，讨论小团队如何设计可靠的离线知识库。"
    "说明数据更新、检索失败、权限、评估与维护成本，给出具体例子，写成完整文章。",
    "prose": "Write a detailed original scene in which a ship engineer and an archivist "
    "disagree about repairing an abandoned lighthouse. Develop the disagreement through "
    "dialogue and concrete observations. Write at least 700 words in continuous prose.",
    "math": "Let a and b be positive integers such that ab + 1 divides a^2 + b^2. "
    "Prove that (a^2 + b^2)/(ab + 1) is a perfect square. Write a complete solution "
    "with all cases justified, then illustrate the proof with two concrete examples.",
}
EFFORTS = ("none", "low", "medium", "high", "xhigh")


def request_json(base_url, key, path, payload):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    request = Request(
        base_url + path,
        data=json.dumps(payload).encode(),
        headers=headers,
    )
    try:
        return urlopen(request, timeout=300)
    except HTTPError as err:
        detail = err.read(2048).decode("utf-8", errors="replace")
        raise RuntimeError(f"{path} returned HTTP {err.code}: {detail}") from None


def chat_kwargs(thinking, effort):
    if effort is None:
        return {"enable_thinking": thinking}
    return {"reasoning_effort": effort}


def stream(base_url, key, prompt, max_tokens, thinking, barrier, *, effort=None, batch_start=None,
           answer_check=None):
    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True, "continuous_usage_stats": True},
        "chat_template_kwargs": chat_kwargs(thinking, effort),
    }
    if effort is not None:
        payload["reasoning_effort"] = effort
    barrier.wait()
    start = time.perf_counter()
    first = last = usage = finish_reason = first_tokens = None
    first_body = last_body = None
    body = []
    engine_timings = None
    reasoning_events = body_events = 0
    finished = False
    with request_json(base_url, key, "/v1/chat/completions", payload) as response:
        for line in response:
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                finished = True
                break
            event = json.loads(data)
            if "error" in event:
                raise RuntimeError(event["error"])
            event_usage = event.get("usage")
            usage = event_usage or usage
            engine_timings = event.get("timings") or engine_timings
            for choice in event.get("choices", []):
                delta = choice.get("delta", {})
                content = delta.get("content")
                reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                if content or reasoning:
                    last = time.perf_counter()
                    if first is None:
                        first = last
                        if event_usage:
                            first_tokens = event_usage.get("completion_tokens")
                    if reasoning:
                        reasoning_events += 1
                    if content:
                        if answer_check is not None:
                            body.append(content)
                        body_events += 1
                        last_body = last
                        if first_body is None:
                            first_body = last
                finish_reason = choice.get("finish_reason") or finish_reason
    if not finished or not finish_reason or not usage or first is None or last <= first:
        raise RuntimeError(f"Incomplete chat stream (finish={finish_reason}, usage={usage})")
    tokens = usage["completion_tokens"]
    decode_tokens = tokens - first_tokens if first_tokens is not None else tokens
    return {
        "output_tokens": tokens,
        "prompt_tokens": usage.get("prompt_tokens"),
        "ttft_s": first - start,
        "first_body_s": first_body - start if first_body is not None else None,
        "body_stream_s": last_body - first_body if first_body is not None else None,
        "body_events": body_events,
        "reasoning_events": reasoning_events,
        "first_chunk_tokens": first_tokens,
        "first_event_s_from_batch_start": first - (batch_start if batch_start is not None else start),
        "last_event_s_from_batch_start": last - (batch_start if batch_start is not None else start),
        "decode_tps_sse_estimate": decode_tokens / (last - first),
        "engine_timings": engine_timings,
        "cached_input_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
        "elapsed_s": time.perf_counter() - start,
        "finish_reason": finish_reason,
        **(answer_check("".join(body)) if answer_check is not None else {}),
    }


def tokenize(base_url, key, prompt, thinking, effort):
    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "chat_template_kwargs": chat_kwargs(thinking, effort),
    }
    with request_json(base_url, key, "/tokenize", payload) as response:
        return json.load(response)["tokens"]


def stream_native(base_url, key, prompt_ids, max_tokens, barrier, *, batch_start=None):
    payload = {
        "input_ids": prompt_ids,
        "stream": True,
        "sampling_params": {"temperature": 0, "max_new_tokens": max_tokens},
    }
    barrier.wait()
    start = time.perf_counter()
    chunks = []
    last_tokens = 0
    finished = False
    last_meta = {}
    with request_json(base_url, key, "/generate", payload) as response:
        for line in response:
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                finished = True
                break
            event = json.loads(data)
            if event.get("error"):
                raise RuntimeError("SGLang native stream reported a generation error")
            last_meta = event["meta_info"]
            tokens = last_meta["completion_tokens"]
            if tokens > last_tokens:
                chunks.append((time.perf_counter(), tokens))
                last_tokens = tokens
    finish_reason = last_meta.get("finish_reason")
    if not finished or not finish_reason or len(chunks) < 2:
        raise RuntimeError("Incomplete SGLang native stream")
    first, first_tokens = chunks[0]
    last, output_tokens = chunks[-1]
    decode_tokens = output_tokens - first_tokens
    intervals = [(right[0] - left[0]) * 1000 for left, right in zip(chunks, chunks[1:])]
    return {
        "output_tokens": output_tokens,
        "prompt_tokens": len(prompt_ids),
        "ttft_s": first - start,
        "first_chunk_tokens": first_tokens,
        "first_event_s_from_batch_start": first - (batch_start if batch_start is not None else start),
        "last_event_s_from_batch_start": last - (batch_start if batch_start is not None else start),
        "decode_tps_sse_estimate": decode_tokens / (last - first),
        "cached_input_tokens": last_meta.get("cached_tokens"),
        "elapsed_s": time.perf_counter() - start,
        "finish_reason": finish_reason.get("type") if isinstance(finish_reason, dict) else finish_reason,
        "engine_steps": len(intervals),
        "step_p50_ms": statistics.median(intervals),
        "tokens_per_step": decode_tokens / len(intervals),
        "speculation": {k: v for k, v in last_meta.items() if k.startswith("spec_")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:18100")
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--concurrency", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--max-tokens", type=int, default=384)
    reasoning = parser.add_mutually_exclusive_group()
    reasoning.add_argument("--thinking", action="store_true")
    reasoning.add_argument("--effort", choices=EFFORTS)
    parser.add_argument("--native", action="store_true", help="Use SGLang /generate and collect decode step counters")
    parser.add_argument("--prefix-lines", type=int, default=0)
    parser.add_argument("--workloads", choices=PROMPTS, nargs="+", default=["code", "chinese", "prose"])
    args = parser.parse_args()
    if args.repeats < 1 or args.max_tokens < 2 or args.prefix_lines < 0:
        parser.error("expected positive repetitions, at least two output tokens and a nonnegative prefix length")
    key = args.key_file.read_text().strip().removeprefix("VLLM_API_KEY=")
    url = args.url.rstrip("/")
    prefix = "".join(
        f"Reference {i:06d}: archived entries remain available for future lookup.\n"
        for i in range(args.prefix_lines)
    )
    stream_request = stream_native if args.native else partial(stream, thinking=args.thinking, effort=args.effort)

    with concurrent.futures.ThreadPoolExecutor(args.concurrency) as pool:
        for name in args.workloads:
            prompt = prefix + PROMPTS[name]
            input_data = tokenize(url, key, prompt, args.thinking, args.effort) if args.native else prompt
            for attempt in range(args.repeats + 1):
                barrier = threading.Barrier(args.concurrency)
                start = time.perf_counter()
                jobs = [
                    pool.submit(stream_request, url, key, input_data, args.max_tokens,
                                barrier=barrier, batch_start=start)
                    for _ in range(args.concurrency)
                ]
                results = [job.result() for job in jobs]
                elapsed = time.perf_counter() - start
                decode_start = min(result["first_event_s_from_batch_start"] for result in results)
                decode_end = max(result["last_event_s_from_batch_start"] for result in results)
                decode_tokens = sum(result["output_tokens"] - (result["first_chunk_tokens"] or 0) for result in results)
                record = {
                    "label": args.label,
                    "workload": name,
                    "thinking": args.thinking if args.effort is None else args.effort != "none",
                    "reasoning_effort": args.effort,
                    "api": "native" if args.native else "chat",
                    "concurrency": args.concurrency,
                    "repeat": attempt,
                    "warmup": attempt == 0,
                    "samples": results,
                    "median_decode_tps_sse_estimate": statistics.median(
                        result["decode_tps_sse_estimate"] for result in results
                    ),
                    "aggregate_decode_tps_sse_estimate": decode_tokens / (decode_end - decode_start),
                    "aggregate_output_tps": sum(r["output_tokens"] for r in results) / elapsed,
                }
                print(json.dumps(record, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
