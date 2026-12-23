"""Exact model selection and fail-closed CLI telemetry for evidence-only queries."""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from localmm_rag.source_transport import run_guarded, selected_model


def entry(slug):
    return {
        "slug": slug,
        "input_modalities": ["text", "image"],
        "supported_reasoning_levels": [{"effort": "low"}],
        "experimental_supported_tools": ["send_user_message_async"],
        "base_instructions": "Catalog-side content",
    }


class SelectedModelTests(unittest.TestCase):
    def test_exact_authenticated_record_can_be_newer_than_bundled_catalog(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            (home / "models_cache.json").write_text(json.dumps({"models": [entry("new-model")]}), encoding="utf-8")
            bundled = Mock(side_effect=AssertionError("A live record is available"))
            model = selected_model(home, "new-model", "low", bundled)
            self.assertEqual(model["slug"], "new-model")
            self.assertFalse(model["use_responses_lite"])
            self.assertIsNone(model["apply_patch_tool_type"])
            self.assertFalse(model["experimental_supported_tools"])
            self.assertNotIn("Catalog-side", model["base_instructions"])
            bundled.assert_not_called()

    def test_missing_ambiguous_and_unknown_efforts_cannot_select_another_model(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            cache = home / "models_cache.json"
            for models, effort in (([entry("other")], "low"), ([entry("new")] * 2, "low"), ([entry("new")], "high")):
                with self.subTest(models=models, effort=effort):
                    cache.write_text(json.dumps({"models": models}), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        selected_model(home, "new", effort, lambda: [entry("new")])

    def test_absent_cache_allows_only_the_exact_bundled_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            self.assertEqual(selected_model(home, "known", "low", lambda: [entry("known")])["slug"], "known")
            with self.assertRaises(ValueError):
                selected_model(home, "missing", "low", lambda: [entry("known")])


@unittest.skipUnless(os.name == "posix", "The supervised transport and its process group require Linux")
class GuardedTransportTests(unittest.TestCase):
    def run_fixture(self, events, *, rows=None, last_message="fixture"):
        lines = [f'2026-12-12T00:00:00Z INFO codex_otel.trace_safe: event.name="{event}" synthetic=true' for event in events]
        if rows is None:
            rows = [{"type": "turn.started"}, {"type": "item.completed", "item": {"type": "agent_message", "text": "fixture"}},
                    {"type": "turn.completed", "usage": {"input_tokens": 50, "output_tokens": 10}}]
        script = ("import sys\nfor row in " + repr([json.dumps(row) for row in rows]) + ": print(row, flush=True)\n"
                  "for line in " + repr(lines) + ": print(line, file=sys.stderr, flush=True)\n")
        with tempfile.TemporaryDirectory() as folder:
            receipt = Path(folder) / "receipt.json"
            answer = Path(folder) / "answer.json"
            answer.write_text(last_message, encoding="utf-8")
            code = run_guarded([sys.executable, "-c", script], os.environ.copy(), folder,
                               receipt, answer, "fixture-model", "low", io.BytesIO())
            return code, json.loads(receipt.read_text(encoding="utf-8"))

    def test_one_measured_request_with_stream_events_can_deliver(self):
        code, receipt = self.run_fixture(["codex.api_request", "codex.sse_event"])
        self.assertEqual(code, 0)
        self.assertTrue(receipt["validated"])
        self.assertEqual(receipt["logical_calls"], 1)
        self.assertEqual(receipt["http_request_events"], 1)

    def test_completed_provider_turn_can_use_a_stream_without_a_request_counter(self):
        for events in (["codex.sse_event"], ["codex.websocket.request", "codex.websocket.event"],
                       ["codex.api_request", "codex.api_request", "codex.sse_event"]):
            with self.subTest(events=events):
                code, receipt = self.run_fixture(events)
                self.assertEqual(code, 0)
                self.assertEqual(receipt["terminal_usage"], {"input_tokens": 50, "output_tokens": 10})
                self.assertTrue(receipt["answer_matches"])

    def test_missing_monitoring_and_tool_events_fail_closed(self):
        for events in ([], ["codex.api_request"],
                       ["codex.api_request", "codex.sse_event", "codex.tool_call_received"]):
            with self.subTest(events=events):
                code, receipt = self.run_fixture(events)
                self.assertNotEqual(code, 0)
                self.assertFalse(receipt["validated"])

    def test_missing_answer_usage_duplicate_turn_or_mismatched_output_fails(self):
        started = {"type": "turn.started"}
        answer = {"type": "item.completed", "item": {"type": "agent_message", "text": "fixture"}}
        completed = {"type": "turn.completed", "usage": {"input_tokens": 3, "output_tokens": 1}}
        for rows, last in (([started, completed], "fixture"), ([started, answer, {"type": "turn.completed"}], "fixture"),
                           ([started, started, answer, completed], "fixture"), ([started, answer, completed], "changed")):
            self.assertNotEqual(self.run_fixture(["codex.sse_event"], rows=rows, last_message=last)[0], 0)
