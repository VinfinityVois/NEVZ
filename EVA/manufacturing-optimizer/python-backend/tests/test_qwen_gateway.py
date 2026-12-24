import os
import unittest
from unittest.mock import patch

from ai.qwen_gateway import _ollama_tags_url, check_connection, get_qwen_config


class QwenGatewayConfigTests(unittest.TestCase):
    def test_local_ollama_defaults_are_configured_without_api_key(self):
        with patch.dict(os.environ, {"NEVZ_QWEN_PROVIDER": "ollama"}, clear=True):
            config = get_qwen_config()
        self.assertTrue(config["configured"])
        self.assertEqual(config["base_url"], "http://127.0.0.1:11434/v1")
        self.assertEqual(config["model"], "qwen2.5:3b")
        self.assertEqual(config["api_key"], "")

    def test_ollama_root_url_is_normalized_to_openai_compatible_v1(self):
        with patch.dict(os.environ, {
            "NEVZ_QWEN_PROVIDER": "ollama",
            "NEVZ_QWEN_BASE_URL": "http://127.0.0.1:11434",
        }, clear=True):
            config = get_qwen_config()
        self.assertTrue(config["configured"])
        self.assertEqual(config["base_url"], "http://127.0.0.1:11434/v1")

    def test_cloud_provider_requires_endpoint_and_api_key(self):
        with patch.dict(os.environ, {
            "NEVZ_QWEN_PROVIDER": "dashscope",
            "NEVZ_QWEN_BASE_URL": "https://workspace.example/compatible-mode/v1",
        }, clear=True):
            config = get_qwen_config()
        self.assertFalse(config["configured"])
        with patch.dict(os.environ, {
            "NEVZ_QWEN_PROVIDER": "dashscope",
            "NEVZ_QWEN_BASE_URL": "https://workspace.example/compatible-mode/v1",
            "NEVZ_QWEN_API_KEY": "test-key",
        }, clear=True):
            config = get_qwen_config()
        self.assertTrue(config["configured"])

    def test_ollama_uses_native_tags_endpoint_instead_of_v1_models(self):
        self.assertEqual(
            _ollama_tags_url("http://127.0.0.1:11434/v1"),
            "http://127.0.0.1:11434/api/tags",
        )


class _FakeResponse:
    status_code = 200

    def json(self):
        return {"models": [{"name": "qwen2.5:3b", "model": "qwen2.5:3b"}]}


class _FakeAsyncClient:
    requested_urls = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url, **kwargs):
        self.requested_urls.append(url)
        return _FakeResponse()


class QwenGatewayConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_ollama_connection_checks_installed_model(self):
        _FakeAsyncClient.requested_urls = []
        with patch.dict(os.environ, {"NEVZ_QWEN_PROVIDER": "ollama"}, clear=True):
            with patch("ai.qwen_gateway.httpx.AsyncClient", _FakeAsyncClient):
                result = await check_connection()

        self.assertTrue(result["configured"])
        self.assertTrue(result["reachable"])
        self.assertTrue(result["model_available"])
        self.assertEqual(
            _FakeAsyncClient.requested_urls,
            ["http://127.0.0.1:11434/api/tags"],
        )


class _FakeEmptyResponse:
    status_code = 200

    def json(self):
        return {"models": []}


class _FakeEmptyAsyncClient:
    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url, **kwargs):
        return _FakeEmptyResponse()


class QwenGatewayEmptyModelListTests(unittest.IsolatedAsyncioTestCase):
    async def test_ollama_with_no_installed_models_is_not_reported_ready(self):
        with patch.dict(os.environ, {"NEVZ_QWEN_PROVIDER": "ollama"}, clear=True):
            with patch("ai.qwen_gateway.httpx.AsyncClient", _FakeEmptyAsyncClient):
                result = await check_connection()

        self.assertTrue(result["configured"])
        self.assertTrue(result["reachable"])
        self.assertFalse(result["model_available"])
        self.assertIn("ollama pull qwen2.5:3b", result["error"])


if __name__ == "__main__":
    unittest.main()
