"""Offline checks for the streaming and per-task benchmark summaries."""

import io
import json
import runpy
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import benchmark


BENCH = runpy.run_path(str(Path(__file__).resolve().parents[1] / "bench-spark.py"))


class TestBenchmark(unittest.TestCase):
    def test_content_clock_and_privacy(self):
        messages = [
            {"choices": [{"delta": {"reasoning_content": "hidden"}}]},
            {"choices": [{"delta": {"content": "缓存"}}]},
            {"choices": [{"delta": {"content": "过期"}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 10}},
        ]
        data = "".join("data: " + json.dumps(m) + "\n\n" for m in messages)
        wire = io.BytesIO((data + "data: [DONE]\n\n").encode())
        with patch.object(benchmark, "request_json", return_value=wire), \
                patch("time.perf_counter", side_effect=[0, 0.5, 1, 1.5, 2]):
            result = benchmark.stream(
                "", "", None, 64, True, threading.Barrier(1), effort="xhigh",
                answer_check=lambda text: BENCH["check"]("explain", text),
            )
        self.assertTrue(result["marker_check"])
        self.assertEqual(result["body_chars"], 4)
        self.assertEqual(result["ttft_s"], 0.5)
        self.assertEqual(result["first_body_s"], 1)
        self.assertEqual(result["body_stream_s"], 0.5)
        self.assertNotIn("缓存", repr(result))
        self.assertNotIn("hidden", repr(result))

    def test_basic_checks(self):
        check = BENCH["check"]
        self.assertFalse(check("python", "print(1)")["marker_check"])
        self.assertTrue(check("python", "def stable_unique(xs):return list(dict.fromkeys(xs))\n"
                                        "assert 1\nassert 2\nassert 3")["marker_check"])
        self.assertFalse(check("notice", "西区停水")["marker_check"])
        self.assertFalse(check("arithmetic", "170件")["marker_check"])
        self.assertTrue(check("arithmetic", "172件")["marker_check"])

    def test_median_per_task_and_mixed_batch(self):
        def row(phase, speed, *tasks):
            return dict(phase=phase, elapsed_s=2, sse_tps=speed, samples=[
                dict(task=t, output_tokens=512, reasoning_events=1, first_body_s=None, elapsed_s=2,
                     finish_reason="length", marker_check=None,
                     engine_timings=dict(predicted_per_second=speed - 1, draft_n=10,
                                         draft_n_accepted=6)) for t in tasks
            ])

        rows = [
            row("warmup", 1, "a"),
            row("window", 90, "a"), row("window", 110, "a"), row("window", 225, "b"),
            row("mixed", 300, "a", "b", "c", "d"),
        ]
        for cached, ttft in [(0, 3.4), (500, 2.1), (19990, 0.04), (None, 1.0)]:
            sample = row("long", 150, "ledger")
            sample["samples"][0].update(cached_input_tokens=cached, prompt_tokens=20000, ttft_s=ttft)
            rows.append(sample)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "samples.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in rows))
            report = BENCH["report"](path)
        self.assertNotIn("warmup", report)
        self.assertEqual(report["window"]["tps"], 150)
        self.assertEqual(report["window"]["accepted_fraction"], 0.6)
        self.assertEqual(report["window"]["bodies"], 0)
        self.assertEqual(report["mixed"]["tps"], 300)
        self.assertEqual(report["mixed"]["total_tokens"], 2048)
        self.assertEqual(report["mixed"]["total_elapsed_s"], 2)
        self.assertNotIn("engine_tps", report["mixed"])
        self.assertEqual(report["long"]["cold_n"], 1)
        self.assertEqual(report["long"]["warm_n"], 1)
        self.assertEqual(report["long"]["cold_ttft_s"], 3.4)
        self.assertEqual(report["long"]["warm_ttft_s"], 0.04)


if __name__ == "__main__":
    unittest.main()
