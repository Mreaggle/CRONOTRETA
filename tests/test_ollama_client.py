from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.services.ollama_client import OllamaClient


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8765,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model=None,
        ollama_timeout=5,
        ollama_connect_timeout=1,
        ollama_health_timeout=1,
        espeak_path=None,
        runtime_dir=tmp_path / "runtime",
        log_level="WARNING",
        detailed_logs=False,
        max_request_bytes=1_048_576,
        browser_auto_open=False,
    )


@pytest.mark.asyncio
async def test_health_prefers_requested_model_order(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(
            200,
            json={"models": [{"name": "zeta:1b"}, {"name": "qwen3:4b"}]},
        )

    http = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://127.0.0.1:11434"
    )
    client = OllamaClient(make_settings(tmp_path), client=http)
    try:
        health = await client.health()
        assert health["connected"] is True
        assert health["selected_model"] == "qwen3:4b"
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_automatic_fallback_prefers_1_7b_over_ultralight_0_6b(
    tmp_path: Path,
) -> None:
    http = httpx.AsyncClient()
    client = OllamaClient(make_settings(tmp_path), client=http)
    try:
        assert client.select_model(["qwen3:0.6b", "qwen3:1.7b"]) == "qwen3:1.7b"
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_chat_sends_schema_and_retries_without_unsupported_think(tmp_path: Path) -> None:
    payloads: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        payloads.append(payload)
        if len(payloads) == 1:
            return httpx.Response(400, json={"error": "campo think não é suportado"})
        return httpx.Response(200, json={"message": {"content": '{"ok":true}'}})

    http = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://127.0.0.1:11434"
    )
    client = OllamaClient(make_settings(tmp_path), client=http)
    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }
    try:
        content = await client.chat_content(
            [{"role": "user", "content": "Responda em JSON."}],
            model="qwen3:4b",
            schema=schema,
            options={"temperature": 0, "num_predict": 20},
        )
    finally:
        await http.aclose()

    assert content == '{"ok":true}'
    assert payloads[0]["stream"] is False
    assert payloads[0]["think"] is False
    assert payloads[0]["format"] == schema
    assert "think" not in payloads[1]


@pytest.mark.asyncio
async def test_chat_serializes_heavy_inferences_across_callers(tmp_path: Path) -> None:
    active = 0
    maximum_active = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, maximum_active
        active += 1
        maximum_active = max(maximum_active, active)
        await asyncio.sleep(0.04)
        active -= 1
        return httpx.Response(200, json={"message": {"content": "{}"}})

    http = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://127.0.0.1:11434"
    )
    client = OllamaClient(make_settings(tmp_path), client=http)
    try:
        await asyncio.gather(
            client.chat([{"role": "user", "content": "um"}], model="qwen3:4b"),
            client.chat([{"role": "user", "content": "dois"}], model="qwen3:4b"),
        )
    finally:
        await http.aclose()

    assert maximum_active == 1
