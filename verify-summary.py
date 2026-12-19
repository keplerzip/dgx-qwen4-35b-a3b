#!/usr/bin/env python3
"""Check Mini's Responses gateway without logging answers or reasoning."""

import argparse
import json
import re
from pathlib import Path
import time
from urllib.request import Request, urlopen

MODEL = "Local-Qwen4-Mini"
UNSUPPORTED = "Reasoning summary is not supported. (Infernix: OpenAI Responses API)"


def check(url, key, summary, stream):
    reasoning = {"effort": "xhigh"}
    if summary:
        reasoning["summary"] = summary
    body = {"model": MODEL, "store": False, "stream": stream, "reasoning": reasoning,
            "include": ["reasoning.encrypted_content"], "temperature": 0, "max_output_tokens": 2048,
            "input": "小明有4盒铅笔，每盒27支，又买了9支。他现在一共有多少支？最终回答只输出阿拉伯数字。"}
    request = Request(url.rstrip("/") + "/v1/responses", json.dumps(body).encode(),
                      {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    deltas = {"reasoning_text": [], "reasoning_summary_text": [], "output_text": []}
    done = {}
    unsupported = False
    start = time.monotonic()
    with urlopen(request, timeout=90) as response:
        if stream:
            for line in response:
                if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                    continue
                data = json.loads(line[5:])
                unsupported |= UNSUPPORTED in json.dumps(data)
                event = data.get("type", "")
                if event == "response.completed":
                    done = data["response"]
                elif event in {"error", "response.failed", "response.incomplete"}:
                    raise RuntimeError(event)
                elif event.endswith(".delta"):
                    name = event.removeprefix("response.").removesuffix(".delta")
                    if name in deltas:
                        deltas[name].append(data["delta"])
        else:
            done = json.load(response)
        status = response.status
    items = done.get("output", [])
    raw = "".join(p["text"] for i in items for p in i.get("content", []) if p["type"] == "reasoning_text")
    text = "".join(p["text"] for i in items for p in i.get("content", []) if p["type"] == "output_text")
    brief = "".join(p["text"] for i in items for p in i.get("summary", []) if p["type"] == "summary_text")
    unsupported |= UNSUPPORTED in json.dumps(done) or UNSUPPORTED in "".join(deltas["reasoning_summary_text"])
    match = ([raw, brief, text] == ["".join(pieces) for pieces in deltas.values()]) if stream else None
    result = {"requested": summary, "stream": stream, "http": status, "status": done.get("status"),
              "xhigh": (done.get("reasoning") or {}).get("effort") == "xhigh",
              "events": {k: len(v) for k, v in deltas.items()}, "stream_match": match,
              "unsupported_summary": unsupported, "summary_empty": not brief, "reasoning_present": bool(raw),
              "exact_answer": text.strip() == "117", "last_number_matches": re.findall(r"\d+", text)[-1:] == ["117"],
              "model_match": done.get("model") == MODEL, "seconds": round(time.monotonic() - start, 3)}
    result["protocol_ok"] = (status == 200 and result["status"] == "completed" and result["model_match"] and
                             result["xhigh"] and bool(raw) and bool(text.strip()) and match is not False and
                             not unsupported)
    print(json.dumps(result), flush=True)
    return result["protocol_ok"] and result["exact_answer"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    args = parser.parse_args()
    key = args.key_file.read_text().strip().removeprefix("VLLM_API_KEY=")
    checks = [check(args.url, key, summary, stream)
              for summary in (None, "auto", "concise", "detailed") for stream in (True, False)]
    return int(not all(checks))


if __name__ == "__main__":
    raise SystemExit(main())
