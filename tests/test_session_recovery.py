from __future__ import annotations

import json
import uuid
from pathlib import Path

from app.database import Database, utc_now
from app.services.session_recovery import SessionRecovery


def test_recovery_discards_orphan_tts_pending_turn(tmp_path: Path) -> None:
    database = Database(tmp_path / "runtime" / "council.db")
    database.initialize()
    session_id = str(uuid.uuid4())
    now = utc_now()
    database.create_session(
        {
            "id": session_id,
            "topic": "Uma pergunta suficientemente longa?",
            "status": "preparing",
            "created_at": now,
            "updated_at": now,
            "model": "fake:latest",
            "num_ctx": 8192,
            "temperature": 0.8,
            "max_turns": 20,
            "buffer_mode": "equilibrado",
            "auto_tts": 1,
            "current_turn": 0,
            "summary_json": "{}",
            "settings_json": "{}",
        },
        [{"id": "a"}, {"id": "b"}],
    )
    database.insert_turn(
        {
            "id": str(uuid.uuid4()),
            "session_id": session_id,
            "turn_number": 1,
            "speaker_id": "a",
            "speech": "Fala gerada sem áudio.",
            "spoken_text": "Fala gerada sem áudio.",
            "stance": "nuance",
            "references_json": "[]",
            "addressed_turn_id": None,
            "keywords_json": "[]",
            "status": "tts_pending",
            "generation_ms": 10,
            "tts_ms": 0,
            "audio_duration_ms": 0,
            "audio_path": None,
            "created_at": now,
            "was_repaired": 0,
            "validation_notes": "",
        }
    )

    recovered = SessionRecovery(database, tmp_path / "runtime" / "audio").recover()

    assert recovered == 1
    assert database.get_session(session_id)["status"] == "interrupted"
    assert database.get_turns(session_id) == []
    stored = database.get_turns(session_id, include_discarded=True)
    assert stored[0]["status"] == "discarded"


def test_recovery_removes_ready_turn_that_would_speak_model_metadata(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    database = Database(runtime / "council.db")
    database.initialize()
    session_id = str(uuid.uuid4())
    turn_id = str(uuid.uuid4())
    now = utc_now()
    database.create_session(
        {
            "id": session_id,
            "topic": "Uma pergunta suficientemente longa?",
            "status": "interrupted",
            "created_at": now,
            "updated_at": now,
            "model": "fake:latest",
            "num_ctx": 8192,
            "temperature": 0.8,
            "max_turns": 20,
            "buffer_mode": "equilibrado",
            "auto_tts": 1,
            "current_turn": 0,
            "summary_json": "{}",
            "settings_json": "{}",
        },
        [{"id": "a"}, {"id": "b"}],
    )
    audio_path = runtime / "audio" / session_id / f"{turn_id}.wav"
    audio_path.parent.mkdir(parents=True)
    audio_path.write_bytes(b"RIFFdados-incompletos-suficientes-para-o-teste")
    database.insert_turn(
        {
            "id": turn_id,
            "session_id": session_id,
            "turn_number": 1,
            "speaker_id": "a",
            "speech": "{'speech': 'texto', 'stance': 'nuance'} 🤖",
            "spoken_text": "speech stance nuance",
            "stance": "nuance",
            "references_json": "[]",
            "addressed_turn_id": None,
            "keywords_json": "[]",
            "status": "ready",
            "generation_ms": 10,
            "tts_ms": 10,
            "audio_duration_ms": 1000,
            "audio_path": str(audio_path),
            "created_at": now,
            "was_repaired": 1,
            "validation_notes": "",
        }
    )

    SessionRecovery(database, runtime / "audio").recover()

    assert database.get_turns(session_id, include_discarded=True) == []
    assert not audio_path.exists()
