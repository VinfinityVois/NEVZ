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
    if provider == "ollama" and base_url and not base_url.endswith("/v1"):
        base_url += "/v1"
    default_model = "qwen2.5:3b" if provider == "ollama" else "qwen3.5-flash"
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


def _ollama_tags_url(base_url: str) -> str:
    """Ollama native model discovery endpoint; base_url is usually /v1."""
    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    return root + "/api/tags"


async def check_connection() -> dict[str, Any]:
    config = get_qwen_config()
    if not config["configured"]:
        return {"configured": False, "reachable": False, "error": "Параметры подключения не заданы"}

    headers = {"Authorization": f"Bearer {config['api_key'] or 'ollama'}"}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(4.0, connect=2.0)) as client:
            if config["provider"] == "ollama":
                # Ollama native API is /api/tags. Its OpenAI compatibility endpoint
                # does not expose /v1/models consistently across all installed versions.
                response = await client.get(_ollama_tags_url(config["base_url"]))
                if response.status_code == 404:
                    response = await client.get(config["base_url"] + "/models", headers=headers)
            else:
                response = await client.get(config["base_url"] + "/models", headers=headers)

        if response.status_code >= 400:
            return {
                "configured": True,
                "reachable": False,
                "error": f"Сервис обнаружения моделей вернул HTTP {response.status_code}",
            }

        try:
            payload = response.json()
        except ValueError:
            payload = {}
        listed = payload.get("data") or payload.get("models") or []
        model_names = []
        for item in listed:
            if not isinstance(item, dict):
                continue
            name = str(item.get("id") or item.get("name") or item.get("model") or "").strip()
            if name:
                model_names.append(name)

        if config["provider"] == "ollama" and not model_names:
            requested = config["model"]
            return {
                "configured": True,
                "reachable": True,
                "model_available": False,
                "error": (
                    "Ollama доступен, но список установленных моделей пуст. "
                    f"Выполните: ollama pull {requested}"
                ),
            }

        if model_names:
            requested = config["model"]
            exact_or_tag_match = any(
                name == requested or name.split("@", 1)[0] == requested
                for name in model_names
            )
            if not exact_or_tag_match:
                return {
                    "configured": True,
                    "reachable": True,
                    "model_available": False,
                    "error": f"Сервер доступен, но модель {requested} не найдена. Установленные: {', '.join(model_names[:8])}",
                }

        # Some OpenAI-compatible gateways do not expose model discovery.
        # Reachability is known, but model availability is unknown until first chat request.
        model_available = (
            any(
                name == config["model"] or name.split("@", 1)[0] == config["model"]
                for name in model_names
            )
            if model_names else None
        )
        return {
            "configured": True,
            "reachable": True,
            "model_available": model_available,
            "error": None,
        }
    except Exception as exc:
        return {"configured": True, "reachable": False, "error": str(exc)}
