"""Tipos de domínio independentes da persistência e da API."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SessionStatus(StrEnum):
    CREATED = "created"
    PREPARING = "preparing"
    READY = "ready"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPING = "stopping"
    COMPLETED = "completed"
    INTERRUPTED = "interrupted"
    ERROR = "error"


ALLOWED_SESSION_TRANSITIONS: dict[SessionStatus, set[SessionStatus]] = {
    SessionStatus.CREATED: {SessionStatus.PREPARING, SessionStatus.ERROR},
    SessionStatus.PREPARING: {
        SessionStatus.READY,
        SessionStatus.STOPPING,
        SessionStatus.INTERRUPTED,
        SessionStatus.ERROR,
    },
    SessionStatus.READY: {
        SessionStatus.RUNNING,
        SessionStatus.STOPPING,
        SessionStatus.INTERRUPTED,
        SessionStatus.ERROR,
    },
    SessionStatus.RUNNING: {
        SessionStatus.PAUSED,
        SessionStatus.STOPPING,
        SessionStatus.INTERRUPTED,
        SessionStatus.ERROR,
    },
    SessionStatus.PAUSED: {
        SessionStatus.RUNNING,
        SessionStatus.STOPPING,
        SessionStatus.INTERRUPTED,
        SessionStatus.ERROR,
    },
    SessionStatus.STOPPING: {SessionStatus.COMPLETED, SessionStatus.INTERRUPTED, SessionStatus.ERROR},
    SessionStatus.INTERRUPTED: {SessionStatus.PREPARING, SessionStatus.ERROR},
    SessionStatus.COMPLETED: set(),
    SessionStatus.ERROR: set(),
}


def can_transition(current: SessionStatus | str, target: SessionStatus | str) -> bool:
    return SessionStatus(target) in ALLOWED_SESSION_TRANSITIONS[SessionStatus(current)]


class TurnStatus(StrEnum):
    GENERATING = "generating"
    GENERATED = "generated"
    TTS_PENDING = "tts_pending"
    READY = "ready"
    PLAYING = "playing"
    PLAYED = "played"
    DISCARDED = "discarded"
    ERROR = "error"


class Stance(StrEnum):
    AGREEMENT = "concordancia"
    DISAGREEMENT = "discordancia"
    NUANCE = "nuance"
    QUESTION = "pergunta"
    SYNTHESIS = "sintese"
    PROVOCATION = "provocacao"


class BufferMode(StrEnum):
    ECONOMY = "economico"
    BALANCED = "equilibrado"
    SAFE = "seguro"


@dataclass(slots=True)
class DialogueTurn:
    id: str
    session_id: str
    turn_number: int
    speaker_id: str
    speech: str
    spoken_text: str = ""
    stance: str = Stance.NUANCE
    references: list[str] = field(default_factory=list)
    addressed_turn_id: str | None = None
    keywords: list[str] = field(default_factory=list)
    status: TurnStatus = TurnStatus.GENERATED
    generation_ms: int = 0
    tts_ms: int = 0
    audio_duration_ms: int = 0
    audio_path: Path | None = None
    created_at: datetime = field(default_factory=utc_now)
    was_repaired: bool = False
    validation_notes: str = ""


@dataclass(slots=True)
class BufferMetrics:
    ready_turns: int = 0
    ready_seconds: float = 0.0
    generating_turns: int = 0
    awaiting_tts: int = 0
    ewma_generation_seconds: float = 0.0
    p95_generation_seconds: float = 0.0
    average_tts_seconds: float = 0.0
    average_audio_seconds: float = 0.0
    recovery_mode: bool = False


@dataclass(slots=True)
class ContextSnapshot:
    topic: str
    summary: dict[str, Any] = field(default_factory=dict)
    recent_turns: list[dict[str, Any]] = field(default_factory=list)
    claims_by_agent: dict[str, str] = field(default_factory=dict)
    open_questions: list[str] = field(default_factory=list)
    agreements: list[str] = field(default_factory=list)
    disagreements: list[str] = field(default_factory=list)
    interventions: list[str] = field(default_factory=list)
    avoid_repetition: list[str] = field(default_factory=list)


class CouncilError(Exception):
    code = "COUNCIL_ERROR"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class OllamaUnavailableError(CouncilError):
    code = "OLLAMA_UNAVAILABLE"


class ModelNotFoundError(CouncilError):
    code = "MODEL_NOT_FOUND"


class OllamaTimeoutError(CouncilError):
    code = "OLLAMA_TIMEOUT"


class OllamaResponseError(CouncilError):
    code = "OLLAMA_INVALID_RESPONSE"


class TTSUnavailableError(CouncilError):
    code = "TTS_UNAVAILABLE"


class TTSGenerationError(CouncilError):
    code = "TTS_GENERATION_FAILED"


class ValidationError(CouncilError):
    code = "VALIDATION_FAILED"
