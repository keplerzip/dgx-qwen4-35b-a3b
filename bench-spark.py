#!/usr/bin/env python3
"""Compare a fixed decode window and complete answers using synthetic streaming requests."""

import argparse
import ast
import hashlib
import json
import re
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import benchmark


WINDOW = ("math", "code", "chinese", "prose")
COMPLETE = {
    "notice": "请给居民写一份自然、简短的停水通知。6月18日9时到11时，松林小区东区因水管检修停水，西区不受影响。请保留所有事实，用阿拉伯数字写日期和时间，补充一条合理建议。只给出100到160字的中文通知。",
    "explain": "请用一个日常生活中的比喻，用180到240字给中学生讲清楚为什么缓存能让系统更快、为什么会出现旧数据、如何避免。请包含“缓存”和“过期”这两个词。只输出完整的中文短文。",
    "plan": "一家社区图书馆准备用三周整理积压书籍。用简体中文写一段150至200字的可执行计划，每周一个小标题，依次为第一周、第二周、第三周，最后写出验收条件。不要重复题目。",
    "python": "请写一个 Python 函数 stable_unique(xs)，对可哈希对象的列表去重，保留首次出现的顺序，平均线性时间。只给出 Python 代码，包括三条独立的 assert 测试，覆盖空列表、重复和顺序。",
    "arithmetic": "仓库原有240件商品，周一发出总数的25%，周二收到35件退货，周三将当时库存的20%调走。还剩多少件？用中文写出三步计算过程和最终数量，使用阿拉伯数字。",
    "english": "Write a warm 100-word note to an amateur astronomer thanking them for hosting a school visit. Mention Saturn, the telescope, and the cloudy sky. Output just the note.",
}
LEDGER = "".join(f"Entry {i:05d} was checked and stored at Station North. No action needed.\n" for i in range(1024))
LONG = {"ledger": "核对号为 PT-3621。\n" + LEDGER + "请给出开头的核对号，并用中文简要概括这批记录的内容，写约80字。"}
PROMPTS = {**benchmark.PROMPTS, **COMPLETE, **LONG}


def check(name, text):
    compact = re.sub(r"\s+", "", text).lower()
    markers = {
        "notice": ("松林", "东区", "西区", "18", "9", "11"),
        "explain": ("缓存", "过期"),
        "plan": ("第一周", "第二周", "第三周", "验收"),
        "arithmetic": ("172",),
        "english": ("saturn", "telescope", "cloud"),
        "ledger": ("pt-3621",),
    }
    ok = None
    if name in markers:
        ok = all(word in compact for word in markers[name])
    if name == "python":
        # Only parse syntax. Never execute model-generated code.
        blocks = re.findall(r"```(?:python|py)?\s*([\s\S]*?)```", text)
        try:
            tree = ast.parse("\n".join(blocks) if blocks else text)
            ok = any(isinstance(n, ast.FunctionDef) and n.name == "stable_unique" for n in ast.walk(tree))
            ok &= sum(isinstance(n, ast.Assert) for n in ast.walk(tree)) >= 3
        except (ValueError, SyntaxError):
            ok = False
    return {"body_chars": len(text), "marker_check": ok,
            "body_sha256": hashlib.sha256(text.encode()).hexdigest() if text else None}


def measure(args, key, phase, names, repeat, cap):
    start = time.perf_counter()
    sync = threading.Barrier(len(names))

    def ask(name):
        return benchmark.stream(
            args.url.rstrip("/"), key, PROMPTS[name], cap, True, sync, effort="xhigh",
            answer_check=lambda body: check(name, body),
            batch_start=start,
        )

    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        rows = list(pool.map(ask, names))
    span = max(r["last_event_s_from_batch_start"] for r in rows) - min(r["first_event_s_from_batch_start"] for r in rows)
    count = sum(r["output_tokens"] - (r["first_chunk_tokens"] or 0) for r in rows)
    for name, row in zip(names, rows):
        row["task"] = name
        row["body_chars_s"] = row["body_chars"] / row["body_stream_s"] if row["body_stream_s"] else None
    print(json.dumps(dict(label=args.label, phase=phase, repeat=repeat, effort="xhigh", temperature=0,
                          cap=cap, concurrency=len(rows), sse_tps=count / span,
                          elapsed_s=time.perf_counter() - start, samples=rows)), flush=True)


def report(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    output = {}
    for phase in ("window", "mixed", "answer", "long"):
        sub = [row for row in rows if row["phase"] == phase]
        if not sub:
            continue
        tasks = {}
        for row in sub:
            name = row["samples"][0]["task"] if len(row["samples"]) == 1 else "aggregate"
            tasks.setdefault(name, []).append(row["sse_tps"])
        speeds = {k: statistics.median(v) for k, v in tasks.items()}
        samples = [s for row in sub for s in row["samples"]]
        bodies = [s for s in samples if s["first_body_s"] is not None]
        result = dict(tps=round(statistics.geometric_mean(speeds.values()), 2),
                      rates={k: round(v, 2) for k, v in speeds.items()},
                      n=len(samples), stop=sum(s["finish_reason"] == "stop" for s in samples),
                      bodies=len(bodies), reason=sum(s["reasoning_events"] > 0 for s in samples),
                      errors=[s["task"] for s in samples if s["marker_check"] is False])
        result["total_tokens"] = sum(s["output_tokens"] for s in samples)
        timed = sub if phase == "mixed" else samples
        result["total_elapsed_s"] = round(sum(r["elapsed_s"] for r in timed), 3)
        if phase == "long":
            for state, hits in (("cold", False), ("warm", True)):
                group = [s for s in samples if s.get("cached_input_tokens") is not None and
                         ((s["cached_input_tokens"] >= 0.95 * s["prompt_tokens"]) if hits
                          else s["cached_input_tokens"] <= 64)]
                if group:
                    result[state + "_ttft_s"] = round(statistics.median(s["ttft_s"] for s in group), 3)
                    result[state + "_n"] = len(group)
        if phase != "mixed" and all((s["engine_timings"] or {}).get("predicted_per_second") for s in samples):
            engine = [s["engine_timings"] for s in samples]
            medians = [
                statistics.median(s["engine_timings"]["predicted_per_second"]
                                  for s in samples if s["task"] == name)
                for name in tasks
            ]
            result["engine_tps"] = round(statistics.geometric_mean(medians), 2)
            drafts = sum(t.get("draft_n", 0) for t in engine)
            if drafts:
                result["accepted_fraction"] = round(sum(t["draft_n_accepted"] for t in engine) / drafts, 4)
        if phase in ("answer", "long") and bodies:
            zh = [s for s in bodies if s["task"] in ("notice", "explain", "plan")]
            for prefix, values in (("", bodies), ("zh_", zh)):
                if not values:
                    continue
                for col in ("ttft_s", "first_body_s", "elapsed_s", "body_chars_s"):
                    data = [s[col] for s in values if s[col] is not None]
                    result[prefix + col] = round(statistics.median(data), 3) if data else None
            if zh:
                result["zh_tps"] = round(statistics.geometric_mean(speeds[t] for t in ("notice", "explain", "plan") if t in speeds), 2)
                result["zh_total_elapsed_s"] = round(sum(s["elapsed_s"] for s in zh), 3)
        output[phase] = result
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:18100")
    parser.add_argument("--key-file", type=Path, default=Path(".secrets/upstream.env"))
    parser.add_argument("--label", default="local")
    parser.add_argument("--window", type=int, default=2)
    parser.add_argument("--answer", type=int, default=2)
    parser.add_argument("--long", type=int, default=2)
    parser.add_argument("--ledger-tag", help="Prefix the long prompt with the same fresh tag for each candidate")
    parser.add_argument("--cap", type=int, default=512)
    parser.add_argument("--shortlist", action="store_true", help="Use only the three Chinese writing tasks in the answer phase")
    parser.add_argument("--report", type=Path, nargs="+")
    args = parser.parse_args()
    if args.report:
        for path in args.report:
            print(json.dumps({path.name: report(path)}))
        return
    if min(args.window, args.answer, args.long) < 0 or args.cap < 32:
        parser.error("Invalid repeat count or output window")
    if args.ledger_tag:
        PROMPTS["ledger"] = args.ledger_tag + "\n" + LONG["ledger"]
    key = args.key_file.read_text().strip().removeprefix("VLLM_API_KEY=")
    measure(args, key, "warmup", ["chinese"], 0, 160)
    measure(args, key, "warmup", WINDOW, 0, 96)
    for rep in range(args.window):
        tasks = WINDOW if rep % 2 == 0 else WINDOW[::-1]
        for task in tasks:
            measure(args, key, "window", [task], rep, args.cap)
        measure(args, key, "mixed", tasks, rep, args.cap)
    for rep in range(args.answer):
        tasks = tuple(COMPLETE)[:3] if args.shortlist else tuple(COMPLETE)
        for task in tasks if rep % 2 == 0 else tasks[::-1]:
            measure(args, key, "answer", [task], rep, 8192)
    for rep in range(args.long):
        measure(args, key, "long", ["ledger"], rep, 8192)


if __name__ == "__main__":
    main()
