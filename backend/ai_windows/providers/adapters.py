from __future__ import annotations

import asyncio
import os
import random
from dataclasses import dataclass
from typing import Any, Callable, Optional

import httpx


@dataclass
class ProviderCapabilities:
    vision: bool = True
    tools: bool = True
    live: bool = False
    local: bool = False


class ProviderAdapter:
    """Unified interface for all cloud and local AI model providers."""

    def __init__(self, provider_id: str, kind: str, base_url: str, api_key: Optional[str] = None, is_local: bool = False) -> None:
        self.provider_id = provider_id
        self.kind = kind
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.is_local = is_local

    async def test_connection(self) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                if self.kind == "ollama":
                    r = await client.get(f"{self.base_url}/api/tags")
                    r.raise_for_status()
                    models = [m["name"] for m in r.json().get("models", [])]
                    return {"ok": True, "models": models, "message": f"Connected to Ollama ({len(models)} models)"}
                if self.kind in {"lmstudio", "vllm", "openai-compatible", "openai", "openrouter", "deepseek"}:
                    headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
                    r = await client.get(f"{self.base_url}/models", headers=headers)
                    r.raise_for_status()
                    data = r.json().get("data", [])
                    models = [m.get("id", "") for m in data[:50]]
                    return {"ok": True, "models": models, "message": f"Connected ({len(models)} models listed)"}
                if self.kind == "gemini":
                    r = await client.get(f"{self.base_url}/models", params={"key": self.api_key or ""})
                    r.raise_for_status()
                    models = [m.get("name", "").replace("models/", "") for m in r.json().get("models", [])[:40]]
                    return {"ok": True, "models": models, "message": f"Connected to Gemini ({len(models)} models)"}
                if self.kind == "anthropic":
                    if not self.api_key:
                        return {"ok": False, "models": [], "message": "Anthropic API key is missing"}
                    return {"ok": True, "models": ["claude-sonnet-4-5", "claude-3-7-sonnet-latest"], "message": "Anthropic key configured"}
        except Exception as exc:
            return {"ok": False, "models": [], "message": str(exc)}
        return {"ok": False, "models": [], "message": f"Unsupported provider kind: {self.kind}"}

    async def _post_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        max_retries: int = 5,
        cancel_event: Optional[asyncio.Event] = None,
        on_retry_status: Optional[Callable[[str], None]] = None,
        **kwargs: Any,
    ) -> httpx.Response:
        for attempt in range(max_retries + 1):
            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError("Cancelled before model request")
            r = await client.post(url, **kwargs)
            if r.status_code in {429, 503} and attempt < max_retries:
                ra = r.headers.get("Retry-After")
                if ra is not None:
                    try:
                        delay = max(0.05, float(ra))
                    except ValueError:
                        delay = float(2**attempt)
                else:
                    base = min(32.0, float(2**attempt))
                    delay = base * random.uniform(0.8, 1.2)
                if on_retry_status is not None:
                    on_retry_status(
                        f"Model is rate-limited ({r.status_code}), retrying in {delay:.1f}s (attempt {attempt + 1}/{max_retries})"
                    )
                if cancel_event is not None:
                    try:
                        await asyncio.wait_for(cancel_event.wait(), timeout=delay)
                        raise asyncio.CancelledError("Cancelled during rate-limit backoff")
                    except asyncio.TimeoutError:
                        pass
                else:
                    await asyncio.sleep(delay)
                continue
            r.raise_for_status()
            return r
        raise httpx.HTTPStatusError("Max retries exceeded", request=r.request, response=r)

    async def chat_completion(
        self,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.2,
        image_base64: Optional[str] = None,
        json_mode: bool = False,
        json_schema: Optional[dict[str, Any]] = None,
        max_retries: int = 5,
        cancel_event: Optional[asyncio.Event] = None,
        on_retry_status: Optional[Callable[[str], None]] = None,
    ) -> str:
        async with httpx.AsyncClient(timeout=45.0) as client:
            if self.kind == "ollama":
                ollama_msgs = []
                for m in messages:
                    entry: dict[str, Any] = {"role": m["role"], "content": m["content"]}
                    if image_base64 and m["role"] == "user":
                        entry["images"] = [image_base64]
                    ollama_msgs.append(entry)
                payload: dict[str, Any] = {
                    "model": model,
                    "messages": ollama_msgs,
                    "stream": False,
                    "keep_alive": -1,
                    "options": {
                        "temperature": temperature,
                        "num_predict": 512,
                        "repeat_penalty": 1.3,
                        "num_ctx": 4096,
                    },
                }
                if json_schema is not None:
                    payload["format"] = json_schema
                elif json_mode:
                    payload["format"] = "json"
                r = await self._post_with_retry(
                    client,
                    f"{self.base_url}/api/chat",
                    json=payload,
                    max_retries=max_retries,
                    cancel_event=cancel_event,
                    on_retry_status=on_retry_status,
                )
                return r.json().get("message", {}).get("content", "")

            if self.kind in {"openai", "openrouter", "deepseek", "lmstudio", "vllm", "openai-compatible"}:
                headers = {"Content-Type": "application/json"}
                if self.api_key:
                    headers["Authorization"] = f"Bearer {self.api_key}"
                oai_msgs: list[dict[str, Any]] = []
                for m in messages:
                    if image_base64 and m["role"] == "user":
                        oai_msgs.append({
                            "role": "user",
                            "content": [
                                {"type": "text", "text": m["content"]},
                                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}},
                            ],
                        })
                    else:
                        oai_msgs.append({"role": m["role"], "content": m["content"]})
                payload = {"model": model, "messages": oai_msgs, "temperature": temperature}
                if json_mode and self.kind in {"openai", "openrouter", "deepseek"}:
                    payload["response_format"] = {"type": "json_object"}
                r = await self._post_with_retry(
                    client,
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                    max_retries=max_retries,
                    cancel_event=cancel_event,
                    on_retry_status=on_retry_status,
                )
                return r.json()["choices"][0]["message"]["content"]

            if self.kind == "anthropic":
                headers = {
                    "x-api-key": self.api_key or "",
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                }
                sys_prompt = "\n".join(m["content"] for m in messages if m["role"] == "system")
                ant_msgs = []
                for m in messages:
                    if m["role"] == "system":
                        continue
                    if image_base64 and m["role"] == "user":
                        ant_msgs.append({
                            "role": m["role"],
                            "content": [
                                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image_base64}},
                                {"type": "text", "text": m["content"]},
                            ],
                        })
                    else:
                        ant_msgs.append({"role": m["role"], "content": m["content"]})
                payload = {"model": model, "max_tokens": 1024, "temperature": temperature, "messages": ant_msgs}
                if sys_prompt:
                    payload["system"] = sys_prompt
                r = await self._post_with_retry(
                    client,
                    f"{self.base_url}/messages",
                    headers=headers,
                    json=payload,
                    max_retries=max_retries,
                    cancel_event=cancel_event,
                    on_retry_status=on_retry_status,
                )
                return r.json()["content"][0]["text"]

            if self.kind == "gemini":
                parts: list[dict[str, Any]] = []
                for m in messages:
                    parts.append({"text": f"{m['role'].upper()}: {m['content']}"})
                if image_base64:
                    parts.append({"inline_data": {"mime_type": "image/jpeg", "data": image_base64}})
                payload = {
                    "contents": [{"parts": parts}],
                    "generationConfig": {"temperature": temperature},
                }
                if json_mode:
                    payload["generationConfig"]["responseMimeType"] = "application/json"
                r = await self._post_with_retry(
                    client,
                    f"{self.base_url}/models/{model}:generateContent",
                    params={"key": self.api_key or ""},
                    json=payload,
                    max_retries=max_retries,
                    cancel_event=cancel_event,
                    on_retry_status=on_retry_status,
                )
                return r.json()["candidates"][0]["content"]["parts"][0]["text"]

        raise ValueError(f"Unsupported provider kind: {self.kind}")


def resolve_api_key(provider_id: str, explicit_key: Optional[str] = None) -> Optional[str]:
    if explicit_key:
        return explicit_key
    env_map = {
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
        "deepseek": "DEEPSEEK_API_KEY",
    }
    env_var = env_map.get(provider_id.lower())
    return os.getenv(env_var) if env_var else None
