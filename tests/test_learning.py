"""Valida integração com o SDK real usando respostas remotas simuladas."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
from google import genai
from google.genai import types

from rpa.jobs import Job
from rpa.learning import learn
from rpa.schema import Flow

BASE = Path(__file__).resolve().parents[1]


class LearningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.video = Path(self.temp.name) / "test.mp4"
        self.video.write_bytes(b"test fixture, not a real video")
        self.client = MagicMock()
        self.upload = SimpleNamespace(name="files/test", uri="https://example.com/video", mime_type="video/mp4",
                                      state=SimpleNamespace(name="ACTIVE"))
        self.client.files.upload.return_value = self.upload
        self.client.models.generate_content.return_value = SimpleNamespace(
            text=(BASE / "examples/fluxo_demo.json").read_text(encoding="utf-8"))

    def test_schema_upload_and_cleanup(self):
        job = Job()
        with patch("rpa.learning.genai.Client", return_value=self.client):
            learn(job, self.video, "fake-test-key", "gemini-2.5-pro", 2.0)
        self.client.files.delete.assert_called_once_with(name="files/test")
        self.client.close.assert_called_once()
        kwargs = self.client.models.generate_content.call_args.kwargs
        self.assertEqual(kwargs["model"], "gemini-2.5-pro")
        self.assertEqual(kwargs["config"].response_mime_type, "application/json")
        self.assertEqual(kwargs["contents"][0].parts[0].video_metadata.fps, 2.0)
        self.assertTrue(any(e["kind"] == "learned" for e in job.events.queue))
        self.assertTrue(self.video.exists())  # Original preservado.

    def test_failed_processing_still_cleans_up(self):
        self.upload.state.name = "FAILED"
        with patch("rpa.learning.genai.Client", return_value=self.client):
            with self.assertRaises(RuntimeError):
                learn(Job(), self.video, "fake-test-key", "gemini-2.5-flash", 1, remove_local=True)
        self.client.files.delete.assert_called_once()
        self.client.models.generate_content.assert_not_called()
        self.assertFalse(self.video.exists())

    def test_invalid_json_is_not_published(self):
        self.client.models.generate_content.return_value.text = "not json"
        job = Job()
        with patch("rpa.learning.genai.Client", return_value=self.client):
            with self.assertRaises(ValueError):
                learn(job, self.video, "fake-test-key", "gemini-2.5-pro", 1)
        self.assertFalse(any(e["kind"] == "learned" for e in job.events.queue))
        self.client.files.delete.assert_called_once()

    def test_real_sdk_serializes_schema_without_network(self):
        requests = []
        answer = (BASE / "examples/fluxo_demo.json").read_text(encoding="utf-8")

        def respond(request):
            requests.append(request)
            return httpx.Response(200, json={"candidates": [{"content": {
                "role": "model", "parts": [{"text": answer}]}, "finishReason": "STOP"}]})

        client = genai.Client(api_key="fake-test-key", http_options=types.HttpOptions(
            client_args={"transport": httpx.MockTransport(respond)}))
        try:
            response = client.models.generate_content(
                model="gemini-2.5-pro", contents="test fixture",
                config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=Flow))
            self.assertIsInstance(response.parsed, Flow)
            self.assertEqual(len(requests), 1)
            self.assertIn(b"responseSchema", requests[0].content)
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
