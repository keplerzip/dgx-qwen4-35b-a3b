#!/usr/bin/env python3
"""Check a Qwen4 candidate with synthetic Responses traffic and long-context retrieval."""

import argparse
import json
import secrets
import statistics
import time
from pathlib import Path
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("context", "responses", "disk-prefix"))
    parser.add_argument("--url", default="http://127.0.0.1:18100")
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--require-no-placeholder", action="store_true",
                        help="fail if Infernix returns its unsupported summary notice")
    parser.add_argument("--effort", choices=("low", "high", "xhigh"), default="xhigh")
    parser.add_argument("--responses-context", action="store_true",
                        help="use the Responses API tokenizer and generation for the context check")
    parser.add_argument("--min-cached-tokens", type=int, default=0)
    parser.add_argument("--native-cache", action="store_true",
                        help="check the SGLang storage tier by reading cache details from /generate")
    args = parser.parse_args()
    headers = {"Content-Type": "application/json"}
    if args.key_file:
        headers["Authorization"] = "Bearer " + args.key_file.read_text().strip().removeprefix("VLLM_API_KEY=")

    def send(path, body, timeout=75):
        request = Request(args.url.rstrip("/") + path, json.dumps(body).encode(), headers)
        return urlopen(request, timeout=timeout)

    model = "Local-Qwen4-Mini"
    if args.action == "disk-prefix":
        ledger = "\n".join(
            f"Disk prefix probe 20261205, record {i:04d}. The station logged a quiet arrival and an ordinary shift."
            for i in range(850)
        )
        prompt = ledger + "\nReply with exactly ORCHID."
        if args.native_cache:
            template = {"model": model, "messages": [{"role": "user", "content": prompt}],
                        "chat_template_kwargs": {"enable_thinking": False}}
            with send("/tokenize", template) as response:
                ids = json.load(response)["tokens"]
            sampling = {"temperature": 0, "max_new_tokens": 64}
            with send("/generate", {"input_ids": ids, "sampling_params": sampling}, timeout=300) as response:
                result = json.load(response)
            usage = result["meta_info"]
            storage = (usage.get("cached_tokens_details") or {}).get("storage") or 0
            correct = result["text"].strip().upper().rstrip(".!。") == "ORCHID"
            print(json.dumps({"prompt_tokens": usage["prompt_tokens"], "storage_cached_tokens": storage,
                              "cache": usage.get("cached_tokens_details"), "correct": correct}))
            return int(not correct or storage < args.min_cached_tokens)
        request = {"model": model, "input": prompt,
                   "max_output_tokens": 64, "temperature": 0, "store": False, "reasoning": {"effort": "none"}}
        with send("/v1/responses", request, timeout=300) as response:
            result = json.load(response)
        usage = result["usage"]
        cached = (usage.get("input_tokens_details") or {}).get("cached_tokens") or 0
        output = "".join(part["text"] for item in result["output"] for part in item.get("content", [])
                         if part.get("type") == "output_text")
        correct = output.strip().upper().rstrip(".!。") == "ORCHID"
        print(json.dumps({"prompt_tokens": usage["input_tokens"], "cached_tokens": cached, "correct": correct}))
        return int(not correct or cached < args.min_cached_tokens)

    if args.action == "context":
        target = 1048512
        nonce = secrets.token_hex(5)
        filler = "The ledger describes ordinary freight, quiet arrivals, and shelf inspections.\n"

        def messages(lines):
            content = (f"The archive {nonce} has the access word ORCHID.\n\n" + filler * lines +
                       "\nWhat was the access word at the beginning? Reply with the word only.")
            return {"model": model, "messages": [{"role": "user", "content": content}], "reasoning_effort": "none"}

        def responses(lines):
            return {"model": model, "input": messages(lines)["messages"], "reasoning": {"effort": "none"}}

        def count(lines):
            if args.responses_context:
                with send("/v1/responses/input_tokens", responses(lines)) as response:
                    return json.load(response)["input_tokens"]
            with send("/apply-template", messages(lines)) as response:
                rendered = json.load(response)["prompt"]
            with send("/tokenize", {"content": rendered}) as response:
                return len(json.load(response)["tokens"])

        first = count(16)
        per_line = (count(32) - first) // 16
        lines = 16 + (target - first) // per_line
        prompt_tokens = count(lines)
        if not target - 2 * per_line <= prompt_tokens <= target:
            lines += (target - prompt_tokens) // per_line
            prompt_tokens = count(lines)
        assert target - 2 * per_line <= prompt_tokens <= target, prompt_tokens
        print(json.dumps({"scheduled_prompt_tokens": prompt_tokens}), flush=True)
        started = time.perf_counter()
        if args.responses_context:
            body = responses(lines) | {"store": False, "max_output_tokens": 64, "temperature": 0}
            with send("/v1/responses", body, timeout=3600) as response:
                answer = json.load(response)
            returned_prompt_tokens = answer["usage"]["input_tokens"]
            output = "".join(part["text"] for item in answer["output"] for part in item.get("content", [])
                             if part.get("type") == "output_text")
        else:
            body = messages(lines) | {"max_tokens": 64, "temperature": 0}
            with send("/v1/chat/completions", body, timeout=3600) as response:
                answer = json.load(response)
            returned_prompt_tokens = answer["usage"]["prompt_tokens"]
            output = answer["choices"][0]["message"]["content"]
        retrieved = output.strip().upper().rstrip(".!。") == "ORCHID"
        print(json.dumps({"prompt_tokens": returned_prompt_tokens, "retrieved": retrieved,
                          "seconds": round(time.perf_counter() - started, 2)}))
        return int(returned_prompt_tokens != prompt_tokens or not retrieved)

    ledger = "\n".join(f"Record {i:04d} contains a routine systems snapshot." for i in range(420))
    tools = [{"type": "function", "name": name, "description": "A stub for the stream probe.",
              "parameters": {"type": "object", "properties": {"item": {"type": "string"}}}}
             for name in ("read_note", "state_lookup", "get_counter")]
    payload = {"model": model, "stream": True, "store": False, "temperature": 0,
               "reasoning": {"effort": args.effort, "summary": "auto"},
               "include": ["reasoning.encrypted_content"], "max_output_tokens": 8192,
               "tools": tools, "tool_choice": "auto",
               "input": [{"role": "user", "content": ledger}, {"role": "user", "content":
                         "Write a 300-word article explaining how a small team can preserve its technical knowledge. "
                         "The routine system snapshots are filler and need no analysis. Do not call a tool."}]}
    events = {"reasoning": [], "summary": [], "body": []}
    unsupported = "Reasoning summary is not supported. (Infernix: OpenAI Responses API)"
    placeholder = False
    summary_tail = ""
    terminal = None
    started = time.perf_counter()
    with send("/v1/responses", payload, timeout=300) as response:
        print(json.dumps({"effort": args.effort, "status": response.status,
                          "content_type": response.headers.get("Content-Type"),
                          "accel_buffering": response.headers.get("X-Accel-Buffering")}))
        for line in response:
            if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                continue
            placeholder |= unsupported.encode() in line
            event = json.loads(line[5:])
            event_type = event.get("type", "")
            delta = event.get("delta")
            if isinstance(delta, str) and delta:
                elapsed = time.perf_counter() - started
                if event_type == "response.reasoning_text.delta":
                    events["reasoning"].append((elapsed, len(delta)))
                elif event_type == "response.reasoning_summary_text.delta":
                    events["summary"].append((elapsed, len(delta)))
                    summary_tail += delta
                    placeholder |= unsupported in summary_tail
                    summary_tail = summary_tail[-len(unsupported):]
                elif event_type == "response.output_text.delta":
                    events["body"].append((elapsed, len(delta)))
            if event_type in ("response.completed", "response.incomplete", "response.failed", "error"):
                terminal = event_type
    for name, rows in events.items():
        times = [row[0] for row in rows]
        intervals = [(b - a) * 1000 for a, b in zip(times, times[1:])]
        print(json.dumps({"phase": name, "events": len(rows), "first_s": times[0] if rows else None,
                          "span_s": times[-1] - times[0] if rows else None,
                          "max_chars": max((row[1] for row in rows), default=0),
                          "median_interval_ms": statistics.median(intervals) if intervals else None}))
    gap = events["body"][0][0] - events["reasoning"][-1][0] if events["body"] and events["reasoning"] else None
    print(json.dumps({"terminal": terminal, "last_reasoning_to_body_s": gap,
                      "unsupported_summary": placeholder}))
    return int((args.require_no_placeholder and placeholder) or terminal != "response.completed" or
               not (events["reasoning"] or (events["summary"] and not placeholder)) or len(events["body"]) < 2 or
               events["body"][-1][0] - events["body"][0][0] < 0.1)


if __name__ == "__main__":
    raise SystemExit(main())
