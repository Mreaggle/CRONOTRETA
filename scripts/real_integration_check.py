#!/usr/bin/env python3
"""Optional end-to-end check using the installed Ollama model and eSpeak NG."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import wave
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import PROJECT_ROOT, get_settings
from app.database import Database
from app.services.character_store import CharacterStore
from app.services.dialogue_engine import DialogueEngine
from app.services.events import SessionEventBroker
from app.services.ollama_client import OllamaClient
from app.services.tts_service import TTSService


async def run() -> None:
    configured = get_settings()
    model = os.getenv("REAL_TEST_MODEL", configured.ollama_model or "qwen3:0.6b")
    full_buffer = os.getenv("REAL_TEST_FULL_BUFFER", "0").lower() in {"1", "true", "yes"}
    topic = os.getenv(
        "REAL_TEST_TOPIC", "A consciência pode surgir de uma máquina?"
    ).strip()
    character_ids = [
        item.strip()
        for item in os.getenv("REAL_TEST_CHARACTERS", "socrates,buda").split(",")
        if item.strip()
    ]
    buffer_mode = os.getenv("REAL_TEST_BUFFER_MODE", "economico").strip()
    show_speech = os.getenv("REAL_TEST_SHOW_SPEECH", "0").lower() in {
        "1",
        "true",
        "yes",
    }
    ready_turn_goal = max(1, int(os.getenv("REAL_TEST_READY_TURNS", "1")))
    with tempfile.TemporaryDirectory(prefix="conselho-real-") as temporary:
        settings = replace(
            configured,
            runtime_dir=Path(temporary),
            ollama_model=model,
            browser_auto_open=False,
        )
        settings.ensure_runtime_dirs()
        database = Database(settings.database_path)
        database.initialize()
        characters = CharacterStore(
            PROJECT_ROOT / "app" / "data" / "characters.json",
            settings.custom_characters_path,
        )
        ollama = OllamaClient(settings)
        tts = TTSService(settings)
        events = SessionEventBroker()
        engine = DialogueEngine(settings, database, characters, ollama, tts, events)
        try:
            session = await engine.create_session(
                {
                    "topic": topic,
                    "character_ids": character_ids,
                    "model": model,
                    "num_ctx": 4096,
                    "temperature": 0.7,
                    "max_turns": 8,
                    "buffer_mode": buffer_mode,
                    "auto_tts": True,
                    "volume": 0.8,
                    "playback_rate": 1.0,
                }
            )
            session_id = str(session["id"])
            await engine.prepare(session_id)
            async with asyncio.timeout(240):
                while True:
                    snapshot = await engine.snapshot(session_id)
                    if snapshot["status"] == "error":
                        break
                    if full_buffer and snapshot["status"] == "ready":
                        break
                    if (
                        not full_buffer
                        and snapshot["buffer"]["ready_turns"] >= ready_turn_goal
                    ):
                        break
                    await asyncio.sleep(0.2)
            if snapshot["status"] == "error":
                raise RuntimeError(snapshot.get("error_message") or "O buffer real não ficou pronto")
            ready = [turn for turn in snapshot["turns"] if turn["status"] == "ready"]
            paths = [engine.audio_path(session_id, str(turn["id"])) for turn in ready]
            durations: list[float] = []
            for path in paths:
                with wave.open(str(path), "rb") as wav_file:
                    durations.append(round(wav_file.getnframes() / wav_file.getframerate(), 3))
            print(
                {
                    "status": snapshot["status"],
                    "model": model,
                    "ready_turns": snapshot["buffer"]["ready_turns"],
                    "ready_seconds": snapshot["buffer"]["ready_seconds"],
                    "speakers": [turn["speaker_id"] for turn in ready],
                    "wav_durations": durations,
                    "all_riff": all(path.read_bytes()[:4] == b"RIFF" for path in paths),
                    **(
                        {
                            "speeches": [turn["speech"] for turn in ready],
                            "stances": [turn.get("stance") for turn in ready],
                            "validation_notes": [
                                turn.get("validation_notes", "") for turn in ready
                            ],
                        }
                        if show_speech
                        else {}
                    ),
                }
            )
            if snapshot["status"] == "ready":
                await engine.start(session_id)
                await engine.handle_client_event(
                    session_id,
                    {"type": "turn_started", "payload": {"turn_id": ready[0]["id"]}},
                )
                await engine.handle_client_event(
                    session_id,
                    {"type": "turn_finished", "payload": {"turn_id": ready[0]["id"]}},
                )
            final = await engine.stop(session_id)
            print({"final_status": final["status"], "markdown": True})
        finally:
            await engine.shutdown()
            await ollama.close()
            await events.close()


if __name__ == "__main__":
    asyncio.run(run())
