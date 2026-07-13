"""Configuração centralizada, carregada exclusivamente do ambiente local."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Final
from urllib.parse import urlparse


PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "sim"}


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


def _env_float(name: str, default: float, *, minimum: float = 0.0) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return max(minimum, float(raw))
    except ValueError:
        return default


def _local_ollama_url() -> str:
    default = "http://127.0.0.1:11434"
    value = os.getenv("OLLAMA_BASE_URL", default).strip().rstrip("/")
    try:
        parsed = urlparse(value)
        if (
            parsed.scheme in {"http", "https"}
            and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
            and parsed.username is None
            and parsed.password is None
            and parsed.path in {"", "/"}
            and not parsed.query
            and not parsed.fragment
        ):
            return value
    except ValueError:
        pass
    return default


def low_resource_mode() -> bool:
    override = os.getenv("COUNCIL_LOW_RESOURCE_MODE", "auto").strip().lower()
    if override in {"1", "true", "yes", "on"}:
        return True
    if override in {"0", "false", "no", "off"}:
        return False
    cpu_count = os.cpu_count() or 1
    memory_bytes = 0
    try:
        memory_bytes = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        pass
    memory_is_limited = 0 < memory_bytes <= 9 * 1024**3
    return cpu_count <= 4 or memory_is_limited


@dataclass(frozen=True, slots=True)
class BufferPolicy:
    minimum_ready_turns: int
    minimum_seconds: float
    latency_multiplier: float


BUFFER_POLICIES: Final[dict[str, BufferPolicy]] = {
    "economico": BufferPolicy(5, 18.0, 2.0),
    "equilibrado": BufferPolicy(8, 25.0, 3.0),
    "seguro": BufferPolicy(10, 40.0, 4.0),
}

MODEL_PREFERENCES: Final[tuple[str, ...]] = (
    "qwen3.5:4b",
    "qwen3:4b-instruct",
    "qwen3:4b",
    "gemma3:4b",
    # Alternativas locais observadas no hardware mínimo. O modelo de 1,7 B
    # ainda cabe confortavelmente em CPU/RAM modestos e segue contratos de
    # personalidade muito melhor que a variante de 0,6 B.
    "qwen3:1.7b",
    "qwen3:0.6b",
)

SPEECH_OPTIONS: Final[dict[str, float | int]] = {
    "temperature": 0.8,
    "top_p": 0.9,
    "top_k": 40,
    "repeat_penalty": 1.15,
    "num_predict": 120,
    "num_ctx": 8192,
}

SUMMARY_OPTIONS: Final[dict[str, float | int]] = {
    "temperature": 0.2,
    "top_p": 0.8,
    "repeat_penalty": 1.1,
    "num_predict": 500,
}


@dataclass(frozen=True, slots=True)
class Settings:
    host: str
    port: int
    ollama_base_url: str
    ollama_model: str | None
    ollama_timeout: float
    ollama_connect_timeout: float
    ollama_health_timeout: float
    espeak_path: str | None
    runtime_dir: Path
    log_level: str
    detailed_logs: bool
    max_request_bytes: int
    browser_auto_open: bool

    @property
    def sessions_dir(self) -> Path:
        return self.runtime_dir / "sessions"

    @property
    def audio_dir(self) -> Path:
        return self.runtime_dir / "audio"

    @property
    def logs_dir(self) -> Path:
        return self.runtime_dir / "logs"

    @property
    def database_path(self) -> Path:
        return self.runtime_dir / "council.db"

    @property
    def custom_characters_path(self) -> Path:
        return self.runtime_dir / "custom_characters.json"

    @property
    def log_path(self) -> Path:
        return self.logs_dir / "app.log"

    @property
    def speech_options(self) -> dict[str, float | int]:
        return dict(SPEECH_OPTIONS)

    @property
    def summary_options(self) -> dict[str, float | int]:
        return dict(SUMMARY_OPTIONS)

    def ensure_runtime_dirs(self) -> None:
        for directory in (self.runtime_dir, self.sessions_dir, self.audio_dir, self.logs_dir):
            directory.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    runtime = Path(os.getenv("RUNTIME_DIR", str(PROJECT_ROOT / "runtime"))).expanduser()
    if not runtime.is_absolute():
        runtime = (PROJECT_ROOT / runtime).resolve()
    settings = Settings(
        host=os.getenv("COUNCIL_HOST", "127.0.0.1"),
        port=_env_int("COUNCIL_PORT", 8765),
        ollama_base_url=_local_ollama_url(),
        ollama_model=os.getenv("OLLAMA_MODEL") or None,
        ollama_timeout=_env_float("OLLAMA_TIMEOUT", 180.0, minimum=1.0),
        ollama_connect_timeout=_env_float("OLLAMA_CONNECT_TIMEOUT", 5.0, minimum=0.1),
        ollama_health_timeout=_env_float("OLLAMA_HEALTH_TIMEOUT", 3.0, minimum=0.1),
        espeak_path=os.getenv("ESPEAK_PATH") or None,
        runtime_dir=runtime,
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        detailed_logs=_env_bool("DETAILED_LOGS", False),
        max_request_bytes=_env_int("MAX_REQUEST_BYTES", 1_048_576, minimum=4096),
        browser_auto_open=_env_bool("BROWSER_AUTO_OPEN", True),
    )
    return settings
