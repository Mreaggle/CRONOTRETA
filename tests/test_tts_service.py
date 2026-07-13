from __future__ import annotations

import json
import wave
from pathlib import Path

import pytest

from app.config import Settings
from app.models import TTSGenerationError
from app.services.tts_service import TTSService


def settings_for(tmp_path: Path, espeak_path: str | None = None) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8765,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model=None,
        ollama_timeout=180,
        ollama_connect_timeout=5,
        ollama_health_timeout=3,
        espeak_path=espeak_path,
        runtime_dir=tmp_path / "runtime",
        log_level="INFO",
        detailed_logs=False,
        max_request_bytes=1_048_576,
        browser_auto_open=False,
    )


PROFILE = {
    "voice": "pt-br+m3",
    "speed": 128,
    "pitch": 32,
    "amplitude": 142,
    "gap": 9,
}


def test_default_characters_have_unique_expressive_pitch_profiles() -> None:
    catalog_path = Path(__file__).parents[1] / "app" / "data" / "characters.json"
    characters = json.loads(catalog_path.read_text(encoding="utf-8"))
    pitches = [character["tts"]["pitch"] for character in characters]

    assert len(characters) == 40
    assert len(set(pitches)) == len(characters)
    assert min(pitches) >= 10
    assert max(pitches) <= 90
    assert max(pitches) - min(pitches) >= 70

    # A distribuição por toda a faixa útil evita concentrar as vozes no mesmo
    # registro mesmo quando duas personagens compartilham uma variante eSpeak.
    assert len({pitch // 20 for pitch in pitches}) >= 4


def test_catalog_pitch_is_forwarded_to_espeak_for_every_character(tmp_path: Path) -> None:
    catalog_path = Path(__file__).parents[1] / "app" / "data" / "characters.json"
    characters = json.loads(catalog_path.read_text(encoding="utf-8"))
    service = TTSService(settings_for(tmp_path))
    service.executable = "/fake/espeak-ng"

    for character in characters:
        output = tmp_path / "runtime" / "audio" / f"{character['id']}.wav"
        arguments = service.build_arguments("Prévia local.", output, character["tts"])

        assert arguments[arguments.index("-p") + 1] == str(character["tts"]["pitch"])
        assert arguments[arguments.index("-s") + 1] == str(character["tts"]["speed"])
        assert arguments[arguments.index("-v") + 1] == character["tts"]["voice"]


def write_wav(path: Path, *, frames: int = 8000, rate: int = 8000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(rate)
        wav_file.writeframes(b"\x00\x00" * frames)


def test_builds_espeak_arguments_as_a_list_without_shell(tmp_path: Path) -> None:
    service = TTSService(settings_for(tmp_path))
    service.executable = "/fake/espeak-ng"
    output = tmp_path / "runtime" / "audio" / "turn.wav"

    arguments = service.build_arguments("Fala segura; $(não executa)", output, PROFILE)

    assert arguments == [
        "/fake/espeak-ng",
        "-v",
        "pt-br+m3",
        "-s",
        "128",
        "-p",
        "32",
        "-a",
        "142",
        "-g",
        "9",
        "-w",
        str(output),
        "Fala segura; $(não executa)",
    ]
    assert all(isinstance(argument, str) for argument in arguments)


def test_sanitizes_only_spoken_text_and_preserves_accents() -> None:
    original = "**Ética** da IA → 50% em https://exemplo.test\x00"

    spoken = TTSService.sanitize_for_speech(original)

    assert spoken == "Ética da iá leva a 50 por cento em endereço eletrônico"
    assert original.startswith("**Ética**")


def test_calculates_real_wav_duration(tmp_path: Path) -> None:
    wav_path = tmp_path / "sample.wav"
    write_wav(wav_path, frames=4_000, rate=8_000)

    assert TTSService.wav_duration(wav_path) == pytest.approx(0.5)


class RecordingTTS(TTSService):
    def __init__(self, settings: Settings, *, fail_variant: bool = False) -> None:
        super().__init__(settings)
        self.executable = "/fake/espeak-ng"
        self.available_voices = ("pt-br",)
        self.fail_variant = fail_variant
        self.executions: list[list[str]] = []

    async def _execute(self, arguments: list[str]) -> tuple[int, str, str]:
        self.executions.append(list(arguments))
        voice = arguments[arguments.index("-v") + 1]
        if self.fail_variant and "+" in voice:
            return 1, "", "variante ausente"
        output = Path(arguments[arguments.index("-w") + 1])
        write_wav(output, frames=8_000, rate=8_000)
        return 0, "", ""


@pytest.mark.asyncio
async def test_falls_back_from_variant_to_base_voice(tmp_path: Path) -> None:
    service = RecordingTTS(settings_for(tmp_path), fail_variant=True)

    result = await service.generate_wav("Texto para o conselho.", "session/turn.wav", PROFILE)

    voices = [call[call.index("-v") + 1] for call in service.executions]
    assert voices == ["pt-br+m3", "pt-br"]
    assert result.voice == "pt-br"
    assert result.duration_seconds == pytest.approx(1)
    assert result.path.is_file()


@pytest.mark.asyncio
async def test_rejects_path_traversal_before_running_subprocess(tmp_path: Path) -> None:
    service = RecordingTTS(settings_for(tmp_path))
    outside = tmp_path / "outside.wav"

    with pytest.raises(TTSGenerationError, match="fora do diretório runtime"):
        await service.generate_wav("Texto seguro.", outside, PROFILE)

    assert service.executions == []
    assert outside.exists() is False


def test_voice_parser_finds_portuguese_variants(tmp_path: Path) -> None:
    service = TTSService(settings_for(tmp_path))
    output = """Pty Language Age/Gender VoiceName File Other Languages
 5  pt-br          M  Brazilian Portuguese       pt
 5  pt             F  Portuguese                 pt
"""

    voices = service._parse_voices(output)

    assert "pt-br" in voices
    assert "pt" in voices
    assert service._voice_supported("pt-br+m3", voices) is True
