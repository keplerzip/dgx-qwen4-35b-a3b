"""Synthetic Responses fixtures for Mini gateway checks."""

import contextlib
import io
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch


VERIFY = runpy.run_path(str(Path(__file__).resolve().parents[1] / "verify-summary.py"))
CHECK = VERIFY["check"]
NOTICE = VERIFY["UNSUPPORTED"]


class SummaryTests(unittest.TestCase):
    def probe(self, *, summary="", delta="", stream=True, final="117", raw="test-only reasoning"):
        done = {"model": VERIFY["MODEL"], "status": "completed", "reasoning": {"effort": "xhigh"},
                "output": [{"type": "reasoning", "content": [{"type": "reasoning_text", "text": raw}],
                            "summary": [{"type": "summary_text", "text": summary}] if summary else []},
                           {"type": "message", "content": [{"type": "output_text", "text": final}]}]}
        data = [{"type": "response.reasoning_text.delta", "delta": raw},
                {"type": "response.output_text.delta", "delta": "117"}]
        if delta:
            for part in (delta[:10], delta[10:]):
                data.append({"type": "response.reasoning_summary_text.delta", "delta": part})
        data.append({"type": "response.completed", "response": done})
        wire = "".join("data: " + json.dumps(row) + "\n\n" for row in data) if stream else json.dumps(done)
        response = io.BytesIO(wire.encode())
        response.status = 200
        out = io.StringIO()
        with patch.dict(CHECK.__globals__, urlopen=lambda *args, **kwargs: response), contextlib.redirect_stdout(out):
            result = CHECK("http://localhost", "fixture-key", "auto", stream)
        for secret in ("fixture-key", "test-only reasoning", NOTICE):
            self.assertNotIn(secret, out.getvalue())
        return result, json.loads(out.getvalue())

    def test_stream_and_json(self):
        for streaming in (True, False):
            ok, result = self.probe(stream=streaming)
            self.assertTrue(ok)
            self.assertFalse(result["unsupported_summary"])

    def test_placeholder_is_detected_even_when_split(self):
        for params in ({"delta": NOTICE}, {"summary": NOTICE}, {"summary": NOTICE, "stream": False}):
            ok, result = self.probe(**params)
            self.assertFalse(ok)
            self.assertTrue(result["unsupported_summary"])

    def test_empty_reasoning_or_inconsistent_final(self):
        self.assertFalse(self.probe(raw="")[0])
        self.assertFalse(self.probe(final="88")[0])

    def test_unexpected_format_is_distinct_from_protocol_failure(self):
        ok, result = self.probe(final="答案为 117。", stream=False)
        self.assertFalse(ok)
        self.assertTrue(result["protocol_ok"])
        self.assertTrue(result["last_number_matches"])
        self.assertFalse(result["exact_answer"])
        self.assertFalse(self.probe(final="", stream=False)[1]["protocol_ok"])
