from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.config import get_settings
from app.main import create_app


class AvailableOllama:
    async def health(self) -> dict[str, Any]:
        return {"available": True, "models": ["fake:1b"]}

    async def list_models(self) -> list[str]:
        return ["fake:1b"]


class AvailableTTS:
    async def detect(self) -> dict[str, Any]:
        return {"available": True, "voice": "pt-br"}


@pytest.mark.asyncio
async def test_saved_local_settings_are_applied_on_next_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RUNTIME_DIR", str(tmp_path / "runtime"))
    get_settings.cache_clear()
    first = create_app(ollama=AvailableOllama(), tts=AvailableTTS())
    async with first.router.lifespan_context(first):
        first.state.database.save_settings(
            {
                "ollama_base_url": "http://localhost:22444",
                "ollama_model": "fake:1b",
                "ollama_timeout": 77,
                "espeak_path": "/opt/espeak-ng",
                "detailed_logs": True,
            }
        )

    get_settings.cache_clear()
    second = create_app(ollama=AvailableOllama(), tts=AvailableTTS())
    async with second.router.lifespan_context(second):
        assert second.state.settings.ollama_base_url == "http://localhost:22444"
        assert second.state.settings.ollama_model == "fake:1b"
        assert second.state.settings.ollama_timeout == 77
        assert second.state.settings.espeak_path == "/opt/espeak-ng"
        assert second.state.settings.detailed_logs is True
    get_settings.cache_clear()
