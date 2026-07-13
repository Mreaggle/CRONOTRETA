"""Integração segura e assíncrona com eSpeak NG."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import shutil
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from ..config import Settings
from ..models import TTSGenerationError, TTSUnavailableError
from ..schemas import TTSProfile


logger = logging.getLogger(__name__)

CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
MARKUP_RE = re.compile(r"(?:\*\*|__|~~|`|^\s*#{1,6}\s*|\[([^]]+)\]\([^)]+\))", re.MULTILINE)
EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0000FE00-\U0000FE0F]+",
    re.UNICODE,
)

PRONUNCIATION_DICTIONARY: dict[str, str] = {
    "IA": "iá",
    "CPU": "cê pê u",
    "WAV": "uáv",
}


@dataclass(frozen=True, slots=True)
class TTSDetection:
    available: bool
    executable: str | None
    voice: str | None
    voices: tuple[str, ...] = ()
    error: str | None = None


@dataclass(frozen=True, slots=True)
class TTSResult:
    path: Path
    duration_seconds: float
    spoken_text: str
    voice: str


class TTSService:
    CANDIDATES = (
        "espeak-ng",
        "espeak-ng.exe",
        r"C:\Program Files\eSpeak NG\espeak-ng.exe",
        r"C:\Program Files (x86)\eSpeak NG\espeak-ng.exe",
    )

    def __init__(self, settings: Settings, *, max_workers: int = 2) -> None:
        self.settings = settings
        self._semaphore = asyncio.Semaphore(max(1, min(2, max_workers)))
        self.executable: str | None = None
        self.available_voices: tuple[str, ...] = ()
        self.default_voice = "pt-br"

    @staticmethod
    def sanitize_for_speech(text: str, pronunciations: Mapping[str, str] | None = None) -> str:
        spoken = CONTROL_RE.sub("", text)
        spoken = URL_RE.sub(" endereço eletrônico ", spoken)
        spoken = MARKUP_RE.sub(lambda match: match.group(1) or "", spoken)
        spoken = EMOJI_RE.sub(" ", spoken)
        spoken = spoken.replace("&", " e ").replace("%", " por cento ")
        spoken = spoken.replace("→", " leva a ").replace("=", " igual a ")
        dictionary = dict(PRONUNCIATION_DICTIONARY)
        dictionary.update(pronunciations or {})
        for source, replacement in dictionary.items():
            spoken = re.sub(rf"(?<!\w){re.escape(source)}(?!\w)", replacement, spoken)
        return " ".join(spoken.split()).strip()

    @staticmethod
    def wav_duration(path: str | Path) -> float:
        with wave.open(str(path), "rb") as wav_file:
            frames = wav_file.getnframes()
            rate = wav_file.getframerate()
            if rate <= 0:
                raise TTSGenerationError("Arquivo WAV possui taxa de amostragem inválida")
            return frames / float(rate)

    duration_from_wav = wav_duration

    def locate_executable(self) -> str | None:
        candidates = ([self.settings.espeak_path] if self.settings.espeak_path else []) + list(self.CANDIDATES)
        for candidate in candidates:
            if not candidate:
                continue
            expanded = os.path.expandvars(os.path.expanduser(candidate))
            if Path(expanded).is_file():
                return str(Path(expanded).resolve())
            located = shutil.which(expanded)
            if located:
                return located
        return None

    async def detect(self) -> TTSDetection:
        executable = self.locate_executable()
        if not executable:
            return TTSDetection(False, None, None, error="eSpeak NG não foi encontrado")
        try:
            code, stdout, stderr = await self._execute([executable, "--voices"])
        except (OSError, TTSGenerationError) as exc:
            return TTSDetection(False, executable, None, error=str(exc))
        if code != 0:
            return TTSDetection(False, executable, None, error=self._safe_process_error(stderr))
        voices = self._parse_voices(stdout)
        voice = "pt-br" if self._voice_supported("pt-br", voices) else "pt" if self._voice_supported("pt", voices) else None
        if not voice:
            return TTSDetection(False, executable, None, voices, "Nenhuma voz pt-br ou pt foi encontrada")
        self.settings.ensure_runtime_dirs()
        test_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", dir=self.settings.runtime_dir, delete=False) as handle:
                test_path = Path(handle.name)
            args = [executable, "-v", voice, "-w", str(test_path), "Teste de voz local."]
            code, _, stderr = await self._execute(args)
            if code != 0 or not test_path.is_file() or test_path.stat().st_size < 44:
                return TTSDetection(False, executable, voice, voices, self._safe_process_error(stderr))
            self.wav_duration(test_path)
        except (OSError, EOFError, wave.Error, TTSGenerationError) as exc:
            return TTSDetection(False, executable, voice, voices, str(exc))
        finally:
            if test_path:
                test_path.unlink(missing_ok=True)
        self.executable = executable
        self.available_voices = voices
        self.default_voice = voice
        return TTSDetection(True, executable, voice, voices)

    def build_arguments(
        self,
        text: str,
        output_path: str | Path,
        profile: TTSProfile | Mapping[str, object],
        *,
        executable: str | None = None,
        voice: str | None = None,
    ) -> list[str]:
        parsed = profile if isinstance(profile, TTSProfile) else TTSProfile.model_validate(profile)
        binary = executable or self.executable or self.locate_executable()
        if not binary:
            raise TTSUnavailableError("eSpeak NG não foi encontrado")
        return [
            binary,
            "-v",
            voice or parsed.voice,
            "-s",
            str(parsed.speed),
            "-p",
            str(parsed.pitch),
            "-a",
            str(parsed.amplitude),
            "-g",
            str(parsed.gap),
            "-w",
            str(output_path),
            text,
        ]

    async def generate_wav(
        self,
        text: str,
        output_path: str | Path,
        profile: TTSProfile | Mapping[str, object],
    ) -> TTSResult:
        spoken = self.sanitize_for_speech(text)
        if not spoken:
            raise TTSGenerationError("O texto para voz ficou vazio após a sanitização")
        output = self._safe_output_path(output_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        parsed = profile if isinstance(profile, TTSProfile) else TTSProfile.model_validate(profile)
        if not self.executable:
            detection = await self.detect()
            if not detection.available:
                raise TTSUnavailableError(detection.error or "eSpeak NG indisponível")
        requested_voice = self._usable_voice(parsed.voice)
        try:
            async with self._semaphore:
                code, _, stderr = await self._execute(
                    self.build_arguments(spoken, output, parsed, voice=requested_voice)
                )
                if code != 0 and "+" in requested_voice:
                    requested_voice = requested_voice.split("+", 1)[0]
                    code, _, stderr = await self._execute(
                        self.build_arguments(spoken, output, parsed, voice=requested_voice)
                    )
        except asyncio.CancelledError:
            output.unlink(missing_ok=True)
            raise
        if code != 0:
            output.unlink(missing_ok=True)
            raise TTSGenerationError(
                "eSpeak NG não conseguiu gerar o áudio",
                details={"reason": self._safe_process_error(stderr)},
            )
        try:
            duration = self.wav_duration(output)
        except (OSError, EOFError, wave.Error) as exc:
            output.unlink(missing_ok=True)
            raise TTSGenerationError("O eSpeak NG produziu um WAV inválido") from exc
        return TTSResult(output, duration, spoken, requested_voice)

    async def preview(
        self,
        character_id: str,
        name: str,
        profile: TTSProfile | Mapping[str, object],
    ) -> TTSResult:
        parsed = profile if isinstance(profile, TTSProfile) else TTSProfile.model_validate(profile)
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "-", character_id)[:64] or "character"
        digest = hashlib.sha256(f"{name}|{parsed.model_dump_json()}".encode("utf-8")).hexdigest()[:12]
        path = self.settings.audio_dir / "previews" / f"{safe_id}-{digest}.wav"
        spoken = f"Eu sou {name}. Minha voz atravessa este conselho."
        if path.is_file():
            try:
                return TTSResult(path, self.wav_duration(path), self.sanitize_for_speech(spoken), parsed.voice)
            except (OSError, EOFError, wave.Error):
                path.unlink(missing_ok=True)
        return await self.generate_wav(spoken, path, parsed)

    async def _execute(self, arguments: list[str]) -> tuple[int, str, str]:
        try:
            process = await asyncio.create_subprocess_exec(
                *arguments,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await process.communicate()
        except asyncio.CancelledError:
            if "process" in locals() and process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), 2)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
            raise
        except OSError as exc:
            raise TTSGenerationError("Falha ao executar eSpeak NG") from exc
        return process.returncode or 0, stdout.decode("utf-8", "replace"), stderr.decode("utf-8", "replace")

    def _safe_output_path(self, output_path: str | Path) -> Path:
        root = self.settings.runtime_dir.resolve()
        candidate = Path(output_path)
        if not candidate.is_absolute():
            candidate = self.settings.audio_dir / candidate
        resolved = candidate.resolve()
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise TTSGenerationError("Caminho de áudio fora do diretório runtime") from exc
        if resolved.suffix.casefold() != ".wav":
            raise TTSGenerationError("O arquivo de áudio deve ter extensão .wav")
        return resolved

    def _usable_voice(self, requested: str) -> str:
        if not self.available_voices:
            return requested
        if self._voice_supported(requested, self.available_voices):
            return requested
        base = requested.split("+", 1)[0]
        if self._voice_supported(base, self.available_voices):
            return base
        return self.default_voice

    @staticmethod
    def _voice_supported(voice: str, voices: tuple[str, ...]) -> bool:
        base = voice.split("+", 1)[0].casefold()
        return any(item.casefold() == voice.casefold() or item.casefold() == base for item in voices)

    @staticmethod
    def _parse_voices(output: str) -> tuple[str, ...]:
        voices: list[str] = []
        for line in output.splitlines():
            fields = line.split()
            if len(fields) >= 4 and fields[0].isdigit():
                voices.extend(item for item in (fields[1], fields[3]) if re.fullmatch(r"[A-Za-z0-9_+\-]+", item))
        return tuple(dict.fromkeys(voices))

    @staticmethod
    def _safe_process_error(stderr: str) -> str:
        return " ".join(stderr.split())[:300] or "processo encerrou sem detalhes"
