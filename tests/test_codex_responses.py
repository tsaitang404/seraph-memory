"""Offline contract tests for Seraph's Codex Responses route.

All provider configuration and HTTP responses are mocked; these tests never
read credentials, access Hermes user configuration, or make network requests.
"""
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location("seraph_llm_extract_test", ROOT / "llm_extract.py")
llm_extract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(llm_extract)


class FakeResponse:
    def __init__(self, payload):
        if isinstance(payload, bytes):
            self.payload = payload
        else:
            self.payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class CodexResponsesRouteTests(unittest.TestCase):
    def setUp(self):
        llm_extract._resolve_endpoint = Mock(
            return_value=("https://codex.example/v1/", "offline-key", "gpt-6-luna", "codex_responses")
        )

    def test_chat_posts_codex_responses_payload_and_extracts_assistant_text(self):
        llm_extract._resolve_endpoint = Mock(
            return_value=("https://codex.example/v1/", "offline-key", "gpt-6-luna", "codex_responses")
        )
        response = {
            "status": "completed",
            "output": [
                {"type": "reasoning", "summary": []},
                {"type": "message", "role": "assistant", "content": [
                    {"type": "output_text", "text": "[\"node-a\"]"},
                ]},
                {"type": "message", "role": "user", "content": [
                    {"type": "output_text", "text": "must not leak"},
                ]},
            ],
        }
        with patch.object(llm_extract.urllib.request, "urlopen", return_value=FakeResponse(response)) as urlopen:
            result = llm_extract._chat("sample fact", "system rules")

        self.assertEqual(result, '["node-a"]')
        urlopen.assert_called_once()
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://codex.example/v1/responses")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer offline-key")
        payload = json.loads(request.data)
        self.assertEqual(set(payload), {
            "model", "instructions", "input", "reasoning", "max_output_tokens", "store", "stream"
        })
        self.assertEqual(payload, {
            "model": "gpt-6-luna",
            "instructions": "system rules",
            "input": [{"role": "user", "content": "Extract from: sample fact"}],
            "reasoning": {"effort": "low"},
            "max_output_tokens": 1500,
            "store": False,
            "stream": True,
        })

    def test_streaming_responses_sse_collects_text_and_requires_completed_event(self):
        events = [
            {"type": "response.created", "response": {"status": "in_progress"}},
            {"type": "response.output_text.delta", "delta": '{"node-a": {"keep": '},
            {"type": "response.output_text.delta", "delta": "true}}"},
            {"type": "response.output_text.done", "text": '{"node-a": {"keep": true}}'},
            {"type": "response.completed", "response": {"status": "completed"}},
        ]
        body = "".join(f"data: {json.dumps(event)}\n\n" for event in events).encode()
        with patch.object(llm_extract.urllib.request, "urlopen", return_value=FakeResponse(body)):
            self.assertEqual(llm_extract._chat("fact", "rules"), '{"node-a": {"keep": true}}')

        incomplete = "".join(
            f"data: {json.dumps(event)}\n\n" for event in events[:-1]
        ).encode()
        with patch.object(llm_extract.urllib.request, "urlopen", return_value=FakeResponse(incomplete)):
            self.assertEqual(llm_extract._chat("fact", "rules"), "")

    def test_non_completed_response_is_ignored(self):
        llm_extract._resolve_endpoint = Mock(
            return_value=("https://codex.example/v1", "offline-key", "gpt-6-luna", "codex_responses")
        )
        with patch.object(llm_extract.urllib.request, "urlopen", return_value=FakeResponse({
            "status": "incomplete",
            "output": [{"type": "message", "role": "assistant", "content": [
                {"type": "output_text", "text": "partial"},
            ]}],
        })):
            self.assertEqual(llm_extract._chat("fact", "rules"), "")

    def test_missing_route_fails_closed_without_http_or_fallback(self):
        llm_extract._resolve_endpoint = Mock(return_value=("", "", "", ""))
        with patch.object(llm_extract.urllib.request, "urlopen") as urlopen:
            self.assertEqual(llm_extract._chat("fact", "rules"), "")
        urlopen.assert_not_called()

    def test_wrong_api_mode_fails_closed_without_http_or_fallback(self):
        llm_extract._resolve_endpoint = Mock(
            return_value=("https://legacy.example/v1", "offline-key", "some-model", "chat_completions")
        )
        with patch.object(llm_extract.urllib.request, "urlopen") as urlopen:
            self.assertEqual(llm_extract._chat("fact", "rules"), "")
        urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
