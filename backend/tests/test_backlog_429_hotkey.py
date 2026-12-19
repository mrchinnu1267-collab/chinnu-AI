from __future__ import annotations

import asyncio
import ctypes
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from ai_windows.providers.adapters import ProviderAdapter

ENGINE_EXE = Path(r"C:\Users\mrchi\.gemini\antigravity\scratch\ai-windows\native\windows\target\release\chinnu-engine.exe")


def _resp(status: int, body: dict, headers: dict | None = None) -> httpx.Response:
    req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    return httpx.Response(status, json=body, headers=headers or {}, request=req)


@pytest.mark.asyncio
async def test_429_retry_after_and_status_callback() -> None:
    adapter = ProviderAdapter("oai", "openai", "https://api.openai.com/v1", api_key="test")
    calls = 0
    statuses: list[str] = []

    async def fake_post(self, url, **kwargs):
        nonlocal calls
        calls += 1
        if calls < 3:
            return _resp(429, {"error": "rate_limit"}, {"Retry-After": "0.05"})
        return _resp(200, {"choices": [{"message": {"content": "ok-after-429"}}]})

    with patch.object(httpx.AsyncClient, "post", new=fake_post):
        out = await adapter.chat_completion(
            "gpt-4o-mini",
            [{"role": "user", "content": "hi"}],
            on_retry_status=statuses.append,
        )
    assert out == "ok-after-429"
    assert calls == 3
    assert len(statuses) == 2 and "rate-limited (429)" in statuses[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [400, 401, 403])
async def test_no_retry_on_400_401_403(code: int) -> None:
    adapter = ProviderAdapter("oai", "openai", "https://api.openai.com/v1", api_key="bad")
    calls = 0

    async def fake_post(self, url, **kwargs):
        nonlocal calls
        calls += 1
        return _resp(code, {"error": "client_error"})

    with patch.object(httpx.AsyncClient, "post", new=fake_post):
        with pytest.raises(httpx.HTTPStatusError):
            await adapter.chat_completion("gpt-4o-mini", [{"role": "user", "content": "hi"}])
    assert calls == 1


@pytest.mark.asyncio
async def test_cancel_during_429_backoff() -> None:
    adapter = ProviderAdapter("oai", "openai", "https://api.openai.com/v1", api_key="test")
    cancel_ev = asyncio.Event()

    async def fake_post(self, url, **kwargs):
        asyncio.get_running_loop().call_later(0.05, cancel_ev.set)
        return _resp(429, {"error": "rate_limit"}, {"Retry-After": "10"})

    with patch.object(httpx.AsyncClient, "post", new=fake_post):
        with pytest.raises(asyncio.CancelledError):
            await adapter.chat_completion(
                "gpt-4o-mini",
                [{"role": "user", "content": "hi"}],
                cancel_event=cancel_ev,
            )


def test_real_windows_hotkey_conflict_1409() -> None:
    if sys.platform != "win32" or not ENGINE_EXE.exists():
        pytest.skip("Windows chinnu-engine.exe required")

    user32 = ctypes.windll.user32
    mod_ctrl_shift_alt = 0x0001 | 0x0002 | 0x0004
    vk_f12 = 0x7B
    assert user32.RegisterHotKey(None, 7777, mod_ctrl_shift_alt, vk_f12) != 0

    env = os.environ.copy()
    env["CHINNU_IPC_TOKEN"] = "hk-test"
    proc = subprocess.Popen(
        [str(ENGINE_EXE)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        # 1. Conflict without LL-hook fallback: must surface 1409 and NOT silently fall back
        req1 = {
            "id": "hk1",
            "token": "hk-test",
            "op": "register_hotkey_check",
            "params": {"id": 9001, "modifiers": mod_ctrl_shift_alt, "vk": vk_f12, "allow_ll_hook_fallback": False},
        }
        proc.stdin.write(json.dumps(req1) + "\n")
        proc.stdin.flush()
        res1 = json.loads(proc.stdout.readline())
        assert res1["ok"] is False
        assert res1["data"]["conflict"] is True
        assert res1["data"]["error_code"] == 1409
        assert res1["data"]["ll_hook_fallback_active"] is False

        # 2. Explicit user choice to enable LL-hook fallback
        req2 = {
            "id": "hk2",
            "token": "hk-test",
            "op": "register_hotkey_check",
            "params": {"id": 9001, "modifiers": mod_ctrl_shift_alt, "vk": vk_f12, "allow_ll_hook_fallback": True},
        }
        proc.stdin.write(json.dumps(req2) + "\n")
        proc.stdin.flush()
        res2 = json.loads(proc.stdout.readline())
        assert res2["ok"] is True
        assert res2["data"]["conflict"] is True
        assert res2["data"]["ll_hook_fallback_active"] is True
    finally:
        proc.terminate()
        user32.UnregisterHotKey(None, 7777)
