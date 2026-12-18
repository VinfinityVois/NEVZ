import os
import unittest
from unittest.mock import patch

from ai.qwen_gateway import get_qwen_config


class QwenGatewayConfigTests(unittest.TestCase):
    def test_local_ollama_defaults_are_configured_without_api_key(self):
        with patch.dict(os.environ, {"NEVZ_QWEN_PROVIDER": "ollama"}, clear=True):
            config = get_qwen_config()
        self.assertTrue(config["configured"])
        self.assertEqual(config["base_url"], "http://127.0.0.1:11434/v1")
        self.assertEqual(config["model"], "qwen3.5:4b")
        self.assertEqual(config["api_key"], "")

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


if __name__ == "__main__":
    unittest.main()
