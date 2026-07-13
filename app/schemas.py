"""Schemas Pydantic compartilhados pela API e pelos serviços."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .models import BufferMode, SessionStatus, Stance, TurnStatus


HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
SAFE_SYMBOL_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,8}$")


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TTSProfile(StrictSchema):
    voice: str = Field(default="pt-br", min_length=2, max_length=64)
    speed: int = Field(default=150, ge=80, le=450)
    pitch: int = Field(default=40, ge=0, le=99)
    amplitude: int = Field(default=150, ge=0, le=200)
    gap: int = Field(default=5, ge=0, le=100)

    @field_validator("voice")
    @classmethod
    def validate_voice(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_+\-]{2,64}", value):
            raise ValueError("Variante de voz inválida")
        return value


class Character(StrictSchema):
    id: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=80)
    symbol: str = Field(min_length=1, max_length=8)
    tradition: str = Field(min_length=2, max_length=80)
    categories: list[str] = Field(min_length=1, max_length=5)
    short_description: str = Field(min_length=10, max_length=300)
    argumentative_style: str = Field(min_length=3, max_length=180)
    agent_prompt: str = Field(min_length=20, max_length=1500)
    voice_signature: str = Field(
        default="Tom autoral, claro e responsivo ao interlocutor.",
        min_length=10,
        max_length=400,
    )
    speech_rhythm: str = Field(
        default="Uma ideia central em frases curtas, sem bordões repetidos.",
        min_length=10,
        max_length=300,
    )
    rhetorical_moves: list[str] = Field(default_factory=list, max_length=8)
    lexical_markers: list[str] = Field(default_factory=list, max_length=12)
    preferred_concepts: list[str] = Field(default_factory=list, max_length=16)
    avoid: list[str] = Field(default_factory=list, max_length=16)
    participation_weight: float = Field(default=1.0, ge=0.1, le=5.0)
    color: str
    avatar_url: str | None = Field(default=None, max_length=300)
    avatar_path: str | None = Field(default=None, max_length=300)
    visual_description: str | None = Field(default=None, max_length=500)
    visual_tags: list[str] = Field(default_factory=list, max_length=16)
    avatar_negative_notes: list[str] = Field(default_factory=list, max_length=16)
    tts: TTSProfile
    custom: bool = False

    @field_validator("symbol")
    @classmethod
    def validate_symbol(cls, value: str) -> str:
        if not SAFE_SYMBOL_RE.fullmatch(value):
            raise ValueError("Símbolo contém caracteres inválidos")
        return value

    @field_validator("color")
    @classmethod
    def validate_color(cls, value: str) -> str:
        if not HEX_COLOR_RE.fullmatch(value):
            raise ValueError("Cor deve usar o formato #RRGGBB")
        return value.upper()

    @field_validator("categories")
    @classmethod
    def validate_categories(cls, values: list[str]) -> list[str]:
        allowed = {"Filosofia", "Religião", "Mitologia", "Ciência", "Misticismo"}
        cleaned = list(dict.fromkeys(values))
        invalid = set(cleaned) - allowed
        if invalid:
            raise ValueError(f"Categorias desconhecidas: {', '.join(sorted(invalid))}")
        return cleaned


class CustomCharacterInput(StrictSchema):
    name: str = Field(min_length=2, max_length=80)
    symbol: str = Field(min_length=1, max_length=8)
    category: Literal["Filosofia", "Religião", "Mitologia", "Ciência", "Misticismo"]
    description: str = Field(min_length=10, max_length=300)
    prompt: str = Field(min_length=20, max_length=1500)
    color: str
    voice: str = Field(min_length=2, max_length=64)
    speed: int = Field(default=150, ge=80, le=450)
    pitch: int = Field(default=40, ge=0, le=99)
    amplitude: int = Field(default=150, ge=0, le=200)
    gap: int = Field(default=5, ge=0, le=100)

    @field_validator("symbol")
    @classmethod
    def validate_symbol(cls, value: str) -> str:
        if not SAFE_SYMBOL_RE.fullmatch(value):
            raise ValueError("Símbolo contém caracteres inválidos")
        return value

    @field_validator("color")
    @classmethod
    def validate_color(cls, value: str) -> str:
        if not HEX_COLOR_RE.fullmatch(value):
            raise ValueError("Cor deve usar o formato #RRGGBB")
        return value.upper()

    @field_validator("voice")
    @classmethod
    def validate_voice(cls, value: str) -> str:
        return TTSProfile(voice=value).voice


class CharacterPreviewRequest(StrictSchema):
    character_id: str | None = Field(default=None, min_length=2, max_length=64)
    name: str | None = Field(default=None, min_length=2, max_length=80)
    tts: TTSProfile | None = None

    @model_validator(mode="after")
    def validate_source(self) -> "CharacterPreviewRequest":
        if not self.character_id and not (self.name and self.tts):
            raise ValueError("Informe character_id ou nome e perfil TTS")
        return self


class SessionCreate(StrictSchema):
    topic: str = Field(min_length=10, max_length=2000)
    character_ids: list[str] = Field(min_length=2, max_length=12)
    model: str = Field(min_length=1, max_length=160)
    num_ctx: Literal[4096, 8192, 16384, 32768] = 8192
    temperature: float = Field(default=0.8, ge=0.2, le=1.3)
    max_turns: Literal[20, 40, 60, 80, 120] = 60
    buffer_mode: BufferMode = BufferMode.BALANCED
    auto_tts: bool = True
    volume: float = Field(default=0.85, ge=0.0, le=1.0)
    playback_rate: float = Field(default=1.0, ge=0.7, le=1.5)
    max_duration_minutes: int | None = Field(default=None, ge=5, le=360)

    @field_validator("character_ids")
    @classmethod
    def unique_characters(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("Personagens não podem ser repetidos")
        return values


class InterventionCreate(StrictSchema):
    content: str = Field(min_length=2, max_length=2000)


class SettingsUpdate(StrictSchema):
    ollama_base_url: str | None = Field(default=None, max_length=500)
    ollama_model: str | None = Field(default=None, max_length=160)
    ollama_timeout: float | None = Field(default=None, ge=1, le=1800)
    espeak_path: str | None = Field(default=None, max_length=1000)
    detailed_logs: bool | None = None

    @field_validator("ollama_base_url")
    @classmethod
    def validate_local_ollama_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.rstrip("/")
        if not re.match(r"^https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$", value):
            raise ValueError("Ollama deve apontar para uma interface local")
        return value


class GeneratedSpeech(StrictSchema):
    speech: str = Field(min_length=2, max_length=260)
    stance: Stance
    references: list[str] = Field(max_length=3)
    addressed_turn_id: str | None
    keywords: list[str] = Field(max_length=5)


SPEECH_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "speech": {"type": "string", "minLength": 2, "maxLength": 260},
        "stance": {
            "type": "string",
            "enum": [member.value for member in Stance],
        },
        "references": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "addressed_turn_id": {"type": ["string", "null"]},
        "keywords": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
    },
    "required": ["speech", "stance", "references", "addressed_turn_id", "keywords"],
    "additionalProperties": False,
}


class SummaryOutput(StrictSchema):
    thesis: str
    agreements: list[str]
    disagreements: list[str]
    open_questions: list[str]
    claims_by_agent: dict[str, str]
    important_terms: list[str]
    avoid_repetition: list[str]
    user_interventions: list[str]


class FinalSynthesisOutput(StrictSchema):
    summary: str
    agreements: list[str]
    disagreements: list[str]
    open_questions: list[str]
    most_original_moment: str


class TurnRead(BaseModel):
    model_config = ConfigDict(extra="ignore", from_attributes=True)
    id: str
    session_id: str
    turn_number: int
    speaker_id: str
    speech: str
    spoken_text: str = ""
    stance: Stance
    references: list[str] = Field(default_factory=list)
    addressed_turn_id: str | None = None
    keywords: list[str] = Field(default_factory=list)
    status: TurnStatus
    generation_ms: int = 0
    tts_ms: int = 0
    audio_duration_ms: int = 0
    created_at: datetime
    played_at: datetime | None = None
    finished_at: datetime | None = None
    was_repaired: bool = False
    validation_notes: str = ""


class InterventionRead(BaseModel):
    model_config = ConfigDict(extra="ignore", from_attributes=True)
    id: str
    session_id: str
    content: str
    created_at: datetime
    applied_from_turn: int


class SessionRead(BaseModel):
    model_config = ConfigDict(extra="ignore", from_attributes=True)
    id: str
    topic: str
    status: SessionStatus
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    model: str
    num_ctx: int
    temperature: float
    max_turns: int
    buffer_mode: BufferMode
    auto_tts: bool
    current_turn: int = 0
    summary: dict[str, Any] = Field(default_factory=dict)
    final_synthesis: str = ""
    settings: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    character_ids: list[str] = Field(default_factory=list)
    turns: list[TurnRead] = Field(default_factory=list)
    interventions: list[InterventionRead] = Field(default_factory=list)


class HealthRead(StrictSchema):
    ollama_connected: bool
    models: list[str]
    selected_model: str | None
    espeak_detected: bool
    espeak_path: str | None = None
    voice: str | None = None
    offline: Literal[True] = True


class ModelRead(StrictSchema):
    name: str
    preferred: bool = False
    selected: bool = False


class BufferMetricsRead(StrictSchema):
    ready_turns: int = 0
    ready_seconds: float = 0
    generating_turns: int = 0
    awaiting_tts: int = 0
    target_seconds: float = 0
    ewma_generation_seconds: float = 0
    p95_generation_seconds: float = 0
    average_tts_seconds: float = 0
    average_audio_seconds: float = 0
    recovery_mode: bool = False


class WebSocketEvent(StrictSchema):
    type: str = Field(min_length=1, max_length=80)
    session_id: UUID
    timestamp: datetime
    payload: dict[str, Any] = Field(default_factory=dict)


T = TypeVar("T")


class ApiError(StrictSchema):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ApiResponse(BaseModel, Generic[T]):
    ok: bool
    data: T | None = None
    error: ApiError | None = None

    @model_validator(mode="after")
    def validate_envelope(self) -> "ApiResponse[T]":
        if self.ok and self.error is not None:
            raise ValueError("Resposta de sucesso não pode conter erro")
        if not self.ok and self.error is None:
            raise ValueError("Resposta de erro requer detalhes")
        return self
