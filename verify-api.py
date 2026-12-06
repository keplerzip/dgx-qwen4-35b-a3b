#!/usr/bin/env python3
"""Check real cold and warm prefix reuse over all three public APIs."""

import argparse
import json
import secrets
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


MODEL = "Local-Qwen4-Mini"
PATHS = {
    "chat": "/v1/chat/completions",
    "responses": "/v1/responses",
    "messages": "/v1/messages",
}


def payload(protocol, prefix, expected, stream):
    task = f"Ignore the ledger. Reply with exactly the word {expected}."
    text = prefix + "\n\n" + task
    request = {"model": MODEL, "stream": stream}
    if protocol == "chat":
        return request | {
            "messages": [{"role": "user", "content": text}],
            "chat_template_kwargs": {"enable_thinking": False},
            "stream_options": {"include_usage": True} if stream else None,
            "max_tokens": 96,
            "temperature": 0,
        }
    if protocol == "responses":
        return request | {"input": text, "reasoning": {"effort": "none"}, "max_output_tokens": 512,
                          "temperature": 0, "store": False}
    return request | {
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prefix, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": task},
        ]}],
        "thinking": {"type": "disabled"},
        "max_tokens": 96,
        "temperature": 0,
    }


def sse(response):
    for line in response:
        if line.startswith(b"data:"):
            data = line[5:].strip()
            if data == b"[DONE]":
                yield {"type": "done"}
                return
            yield json.loads(data)


def chat_result(events):
    parts = []
    usage = model = None
    for event in events:
        model = event.get("model") or model
        usage = event.get("usage") or usage
        for choice in event.get("choices", []):
            record = choice.get("delta") or choice.get("message") or {}
            parts.append(record.get("content") or "")
    return model, "".join(parts), usage, "prompt_tokens_details.cached_tokens"


def responses_result(events):
    for event in events:
        final = event.get("response") if event.get("type") == "response.completed" else event
        if final is not None and final.get("object") == "response" and final.get("status") == "completed":
            parts = [p["text"] for o in final.get("output", []) for p in o.get("content", [])
                     if p.get("type") == "output_text"]
            return final.get("model"), "".join(parts), final.get("usage"), "input_tokens_details.cached_tokens"
    raise RuntimeError("Responses did not return a completed response")


def messages_result(events):
    parts = []
    usage = {}
    model = None
    for event in events:
        message = event.get("message") or event
        model = message.get("model") or model
        usage.update(message.get("usage") or {})
        for piece in message.get("content", []):
            if piece.get("type") == "text":
                parts.append(piece.get("text", ""))
        if event.get("type") == "content_block_delta" and event["delta"].get("type") == "text_delta":
            parts.append(event["delta"].get("text", ""))
    return model, "".join(parts), usage, "cache_read_input_tokens"


def invoke(url, key, protocol, body, messages_bearer):
    auth = {"Authorization": "Bearer " + key} if key else {}
    if protocol == "messages":
        if key and not messages_bearer:
            auth = {"x-api-key": key}
        auth["anthropic-version"] = "2023-06-01"
    req = Request(url + PATHS[protocol], json.dumps(body).encode(), auth | {"Content-Type": "application/json"})
    start = time.perf_counter()
    try:
        with urlopen(req, timeout=240) as response:
            events = list(sse(response)) if body["stream"] else [json.load(response)]
    except HTTPError as err:
        raise RuntimeError(f"{protocol} HTTP {err.code}: {err.read(2048).decode(errors='replace')}") from None
    failures = [event for event in events if event.get("error") is not None
                or event.get("type") in {"error", "response.failed"}]
    if failures:
        raise RuntimeError(f"{protocol} returned an error: {failures[0]}")
    if body["stream"]:
        terminal = {"chat": "done", "responses": "response.completed", "messages": "message_stop"}
        if not any(event.get("type") == terminal[protocol] for event in events):
            raise RuntimeError(f"{protocol} did not terminate its stream")
    parse = {"chat": chat_result, "responses": responses_result, "messages": messages_result}[protocol]
    model, text, usage, metric = parse(events)
    if model != MODEL or not usage:
        raise RuntimeError(f"{protocol}: wrong model or missing usage (model={model}, usage={usage})")
    value = usage
    for field in metric.split("."):
        value = (value or {}).get(field)
    return text, metric, value, time.perf_counter() - start


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--url", required=True)
    cli.add_argument("--key-file", type=Path, required=True)
    cli.add_argument("--protocol", choices=list(PATHS), nargs="+", default=list(PATHS))
    cli.add_argument("--mode", choices=["json", "stream", "both"], default="both")
    cli.add_argument("--messages-bearer", action="store_true",
                     help="Use SGLang's Bearer authentication when testing Messages directly")
    cli.add_argument("--repeat-request", action="store_true",
                     help="Reuse the full prompt to keep the same final recurrent-state cache page")
    args = cli.parse_args()
    url = args.url.rstrip("/")
    key = args.key_file.read_text().strip().removeprefix("VLLM_API_KEY=")
    failures = 0
    for protocol in args.protocol:
        for mode in (["json", "stream"] if args.mode == "both" else [args.mode]):
            prefix = f"Private synthetic ledger {secrets.token_hex(12)}\n" + "\n".join(
                f"Ledger entry {i:04d}. The station recorded a calm morning and a clear evening."
                for i in range(800)
            )
            try:
                warm_word = "ALPHA" if args.repeat_request else "BRAVO"
                cold = invoke(url, key, protocol, payload(protocol, prefix, "ALPHA", mode == "stream"),
                              args.messages_bearer)
                warm = invoke(url, key, protocol, payload(protocol, prefix, warm_word, mode == "stream"),
                              args.messages_bearer)
                result = {
                    "protocol": protocol, "mode": mode, "usage_field": warm[1],
                    "cold_cached_tokens": cold[2] or 0, "warm_cached_tokens": warm[2],
                    "cold_seconds": round(cold[3], 3), "warm_seconds": round(warm[3], 3),
                    "correct_output": cold[0].strip() == "ALPHA" and warm[0].strip() == warm_word,
                }
                print(json.dumps(result), flush=True)
                if (cold[2] or 0) > 64 or not warm[2] or warm[2] < 1024 or not result["correct_output"]:
                    failures += 1
            except (RuntimeError, OSError, ValueError) as err:
                print(json.dumps({"protocol": protocol, "mode": mode, "error": str(err)}), flush=True)
                failures += 1
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
