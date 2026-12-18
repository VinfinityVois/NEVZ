"""OpenAI-compatible Qwen gateway (Ollama local or Alibaba Model Studio)."""
from __future__ import annotations

import os
from typing import Any

import httpx


def get_qwen_config() -> dict[str, Any]:
    provider = os.getenv("NEVZ_QWEN_PROVIDER", "ollama").strip().lower()
    if provider not in {"ollama", "dashscope", "openai_compatible"}:
        provider = "openai_compatible"
    default_base = "http://127.0.0.1:11434/v1" if provider == "ollama" else ""
    base_url = os.getenv("NEVZ_QWEN_BASE_URL", default_base).strip().rstrip("/")
    default_model = "qwen3.5:4b" if provider == "ollama" else "qwen3.5-flash"
    model = os.getenv("NEVZ_QWEN_MODEL", default_model).strip()
    api_key = os.getenv("NEVZ_QWEN_API_KEY", "").strip()
    configured = bool(base_url and model and (provider == "ollama" or api_key))
    return {
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "configured": configured,
    }


async def complete_chat(messages: list[dict[str, str]]) -> dict[str, Any]:
    config = get_qwen_config()
    if not config["configured"]:
        raise RuntimeError(
            "Qwen не настроен. Для локального режима запустите Ollama; "
            "для облачного задайте NEVZ_QWEN_BASE_URL и NEVZ_QWEN_API_KEY."
        )
    token = config["api_key"] or "ollama"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    payload = {
        "model": config["model"],
        "messages": messages,
        "temperature": 0.2,
        "stream": False,
    }
    async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=5.0)) as client:
        response = await client.post(
            config["base_url"] + "/chat/completions",
            headers=headers,
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("Qwen вернул пустой ответ")
    content = (choices[0].get("message") or {}).get("content")
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Qwen не вернул текстовый ответ")
    return {
        "content": content.strip(),
        "model": data.get("model") or config["model"],
        "usage": data.get("usage") or {},
        "provider": config["provider"],
    }


async def check_connection() -> dict[str, Any]:
    config = get_qwen_config()
    if not config["configured"]:
        return {"configured": False, "reachable": False, "error": "Параметры подключения не заданы"}
    headers = {"Authorization": f"Bearer {config['api_key'] or 'ollama'}"}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(4.0, connect=2.0)) as client:
            response = await client.get(config["base_url"] + "/models", headers=headers)
        if response.status_code >= 400:
            return {"configured": True, "reachable": False, "error": f"Сервис вернул HTTP {response.status_code}"}
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        listed = payload.get("data") or payload.get("models") or []
        model_names = [
            str(item.get("id") or item.get("name") or "")
            for item in listed if isinstance(item, dict)
        ]
        if model_names and config["model"] not in model_names:
            return {
                "configured": True, "reachable": False,
                "error": f"Модель {config['model']} не найдена в подключённом сервисе",
            }
        return {"configured": True, "reachable": True, "error": None}
    except Exception as exc:
        return {"configured": True, "reachable": False, "error": str(exc)}
