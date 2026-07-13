from __future__ import annotations

import asyncio
import json
import re
import wave
from pathlib import Path
from typing import Any

import pytest

from app.config import PROJECT_ROOT, Settings
from app.database import Database
from app.services.character_store import CharacterStore
from app.services.dialogue_engine import DialogueEngine


class RecordingEvents:
    def __init__(self) -> None:
        self.items: list[tuple[str, str, dict[str, Any]]] = []

    async def emit(self, session_id: str, event_type: str, payload: dict[str, Any]) -> None:
        self.items.append((session_id, event_type, payload))


class PipelineOllama:
    distinct_speeches = [
        "Definir consciência exige separar relato subjetivo de comportamento observável.",
        "Um teste público mede respostas, mas não alcança sozinho a experiência privada.",
        "A origem material de um processo não determina previamente o seu significado.",
        "Buda, apegar-se a uma única medida pode ocultar aspectos relevantes do problema.",
        "Sócrates, uma definição útil também precisa indicar em que condições pode falhar.",
        "A continuidade da memória oferece um critério diferente da simples imitação verbal.",
        "Reconhecer incerteza protege a investigação contra conclusões prematuras.",
        "Máquinas e organismos podem compartilhar funções sem possuir histórias equivalentes.",
        "A pergunta ética começa antes da certeza quando existe risco de sofrimento.",
        "Explicar um mecanismo não elimina a necessidade de examinar seus efeitos vividos.",
        "Critérios graduais descrevem melhor capacidades que surgem em níveis distintos.",
        "A linguagem revela estados internos, embora também permita simulação convincente.",
        "Comparar previsões rivais torna a divergência filosófica empiricamente mais clara.",
        "O observador participa do critério ao escolher quais sinais considera decisivos.",
        "Responsabilidade pode depender de autonomia prática, não de uma essência misteriosa.",
        "Uma hipótese fértil abre experiências capazes de contrariá-la.",
        "A dúvida metódica impede que familiaridade seja confundida com evidência.",
        "Diferentes arquiteturas podem realizar relações causais funcionalmente semelhantes.",
        "Consciência e inteligência não precisam designar exatamente a mesma capacidade.",
        "O desacordo persiste porque cada critério responde a uma pergunta parcialmente diferente.",
    ]

    def __init__(self) -> None:
        self.speech_count = 0

    @staticmethod
    def expected_stance(messages: list[dict[str, str]]) -> str:
        prompt = "\n".join(str(message.get("content", "")) for message in messages)
        match = re.search(r'"movimento_esperado":"([^"]+)"', prompt)
        if not match:
            match = re.search(r'"MOVIMENTO_RETORICO":"([^"]+)"', prompt)
        return match.group(1) if match else "nuance"

    async def health(self) -> dict[str, Any]:
        return {"available": True, "models": ["modelo-local:4b"]}

    async def list_models(self) -> list[str]:
        return ["modelo-local:4b"]

    async def chat(self, messages, *, model=None, schema=None, options=None, **kwargs):
        properties = (schema or {}).get("properties", {})
        if "speech" in properties:
            self.speech_count += 1
            system = str(messages[0].get("content", "")) if messages else ""
            marker_match = re.search(
                r"LÉXICO CARACTERÍSTICO:\s*([^,\n]+)", system
            )
            marker = marker_match.group(1).strip() if marker_match else "examinar"
            base_speech = self.distinct_speeches[
                (self.speech_count - 1) % len(self.distinct_speeches)
            ]
            stance = self.expected_stance(messages)
            if stance == "pergunta":
                base_speech = (
                    base_speech.rstrip(".!?")
                    + ". Qual evidência distinguiria essas hipóteses?"
                )
            content = {
                "speech": f"{marker.capitalize()}: {base_speech}",
                "stance": stance,
                "references": [],
                "addressed_turn_id": None,
                "keywords": [f"ideia-{self.speech_count}"],
            }
        elif "most_original_moment" in properties:
            content = {
                "summary": "O conselho confrontou consequências diferentes sem declarar vencedor.",
                "agreements": ["O tema exige critérios claros."],
                "disagreements": ["As consequências receberam pesos distintos."],
                "open_questions": ["Qual critério deve prevalecer?"],
                "most_original_moment": "A comparação entre critérios.",
            }
        else:
            content = {
                "thesis": "O tema foi examinado por perspectivas distintas.",
                "agreements": [],
                "disagreements": [],
                "open_questions": ["Como decidir entre as perspectivas?"],
                "claims_by_agent": {},
                "important_terms": ["perspectiva"],
                "avoid_repetition": [],
                "user_interventions": [],
            }
        return {"message": {"content": json.dumps(content, ensure_ascii=False)}}


class PipelineTTS:
    def __init__(self, duration: float = 4.0) -> None:
        self.duration = duration

    async def detect(self) -> dict[str, Any]:
        return {"available": True, "voice": "pt-br"}

    @staticmethod
    def sanitize_for_speech(text: str) -> str:
        return text

    async def generate_wav(self, text: str, output_path: Path, profile: dict[str, Any]):
        if "Definir consciência" in text:
            await asyncio.sleep(0.08)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        rate = 8000
        duration = self.duration
        with wave.open(str(output_path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(rate)
            output.writeframes(b"\x00\x00" * int(rate * duration))
        return {"duration_seconds": duration}

    @staticmethod
    def wav_duration(path: Path) -> float:
        with wave.open(str(path), "rb") as source:
            return source.getnframes() / source.getframerate()


class RecoveringPipelineOllama(PipelineOllama):
    def __init__(self) -> None:
        super().__init__()
        self.raw_speech_calls = 0

    async def chat(self, messages, *, model=None, schema=None, options=None, **kwargs):
        if "speech" in (schema or {}).get("properties", {}):
            self.raw_speech_calls += 1
            if self.raw_speech_calls <= 2:
                return {"message": {"content": "{'speech': {'objeto': true}} 🤖"}}
        return await super().chat(
            messages, model=model, schema=schema, options=options, **kwargs
        )


class WrongStanceLabelOllama(PipelineOllama):
    """Simula modelo compacto que realiza o texto, mas erra o rótulo JSON."""

    async def chat(self, messages, *, model=None, schema=None, options=None, **kwargs):
        response = await super().chat(
            messages,
            model=model,
            schema=schema,
            options=options,
            **kwargs,
        )
        if "speech" not in (schema or {}).get("properties", {}):
            return response
        content = json.loads(response["message"]["content"])
        expected = self.expected_stance(messages)
        content["stance"] = "sintese" if expected != "sintese" else "nuance"
        response["message"]["content"] = json.dumps(content, ensure_ascii=False)
        return response


class OpeningRescueOllama(PipelineOllama):
    def __init__(self) -> None:
        super().__init__()
        self.raw_speech_calls = 0
        self.rescue_messages: list[list[dict[str, str]]] = []

    async def chat(self, messages, *, model=None, schema=None, options=None, **kwargs):
        if "speech" not in (schema or {}).get("properties", {}):
            return await super().chat(
                messages, model=model, schema=schema, options=options, **kwargs
            )
        self.raw_speech_calls += 1
        if messages[-1]["content"].startswith("TENTATIVA DE ABERTURA"):
            self.rescue_messages.append(messages)
            stance = self.expected_stance(messages)
            speech = "A questao pede primeiro separar fato observavel e criterio de julgamento."
            if stance == "pergunta":
                speech = "Que criterio separa fato observavel e julgamento nessa derrota?"
            content = {
                "speech": speech,
                "stance": stance,
                "references": [],
                "addressed_turn_id": None,
                "keywords": ["criterio"],
            }
            return {"message": {"content": json.dumps(content, ensure_ascii=False)}}
        if self.raw_speech_calls <= 6:
            return {"message": {"content": "{'speech': {'objeto': true}}"}}
        return await super().chat(
            messages, model=model, schema=schema, options=options, **kwargs
        )


class PartialBufferThenLoopOllama(PipelineOllama):
    def __init__(self, valid_turns: int = 3) -> None:
        super().__init__()
        self.valid_turns = valid_turns
        self.raw_speech_calls = 0

    async def chat(self, messages, *, model=None, schema=None, options=None, **kwargs):
        if "speech" not in (schema or {}).get("properties", {}):
            return await super().chat(
                messages, model=model, schema=schema, options=options, **kwargs
            )
        self.raw_speech_calls += 1
        if self.raw_speech_calls <= self.valid_turns:
            system = str(messages[0].get("content", "")) if messages else ""
            marker_match = re.search(
                r"LÉXICO CARACTERÍSTICO:\s*([^,\n]+)", system
            )
            marker = marker_match.group(1).strip() if marker_match else "examinar"
            stance = self.expected_stance(messages)
            angles = [
                "preparo fisico antes do jogo",
                "leitura tatica durante a pressao",
                "acaso em um lance decisivo",
                "controle emocional apos o erro",
                "qualidade coletiva da resposta",
                "criterio usado para chamar surpresa",
                "ritmo imposto pelo adversario",
                "ajuste feito tarde demais",
                "custo de uma escolha conservadora",
            ]
            angle = angles[(self.raw_speech_calls - 1) % len(angles)]
            speech = (
                f"{marker.capitalize()} desloca o foco para {angle}."
            )
            if stance == "discordancia":
                speech = (
                    f"Contesto a causa unica: {marker} exige olhar para {angle}."
                )
            elif stance == "concordancia":
                speech = (
                    f"Concordo com esse ponto limitado: {marker} destaca {angle}."
                )
            if stance == "pergunta":
                speech = speech.rstrip(".") + "; que evidência separa esses fatores?"
            content = {
                "speech": speech,
                "stance": stance,
                "references": [],
                "addressed_turn_id": None,
                "keywords": ["causa"],
            }
            return {"message": {"content": json.dumps(content, ensure_ascii=False)}}
        return {"message": {"content": "{'speech': {'objeto': true}}"}}


class CopyLoopOllama(PipelineOllama):
    copied = (
        "Examinar o apego revela que a derrota decorre da qualidade do jogo, "
        "não apenas do resultado final?"
    )

    def __init__(
        self,
        *,
        recover_after_calls: int | None = None,
        rescue_distinct: bool = False,
    ) -> None:
        super().__init__()
        self.raw_speech_calls = 0
        self.recover_after_calls = recover_after_calls
        self.rescue_distinct = rescue_distinct
        self.repair_messages: list[list[dict[str, str]]] = []
        self.rescue_messages: list[list[dict[str, str]]] = []

    async def chat(self, messages, *, model=None, schema=None, options=None, **kwargs):
        if "speech" not in (schema or {}).get("properties", {}):
            return await super().chat(
                messages, model=model, schema=schema, options=options, **kwargs
            )
        self.raw_speech_calls += 1
        if messages[-1]["content"].startswith("A fala anterior foi descartada"):
            self.repair_messages.append(messages)
        if (
            messages[-1]["content"].startswith("TENTATIVA DE EMERGENCIA DIVERGENTE")
            or messages[-1]["content"].startswith("TENTATIVA DE ABERTURA")
        ):
            self.rescue_messages.append(messages)
            if self.rescue_distinct:
                system = str(messages[0].get("content", "")) if messages else ""
                marker_match = re.search(
                    r"LÉXICO CARACTERÍSTICO:\s*([^,\n]+)", system
                )
                marker = marker_match.group(1).strip() if marker_match else "examinar"
                rescue_index = len(self.rescue_messages)
                angles = [
                    "preparo, acaso e leitura tática não se reduzem ao placar",
                    "pressão, ritmo e escolhas pequenas mudam o curso do jogo",
                    "o erro pontual precisa ser separado da forma geral da equipe",
                ]
                stance = self.expected_stance(messages)
                speech = (
                    f"{marker.capitalize()} abre outro eixo: "
                    f"{angles[(rescue_index - 1) % len(angles)]}."
                )
                if stance == "pergunta":
                    speech = speech.rstrip(".") + "; que evidência separaria essas causas?"
                content = {
                    "speech": speech,
                    "stance": stance,
                    "references": [],
                    "addressed_turn_id": None,
                    "keywords": ["eixo"],
                }
                return {"message": {"content": json.dumps(content, ensure_ascii=False)}}
        if self.raw_speech_calls == 1:
            content: dict[str, Any] | str = {
                "speech": self.copied,
                "stance": self.expected_stance(messages),
                "references": [],
                "addressed_turn_id": None,
                "keywords": ["qualidade"],
            }
        elif self.recover_after_calls and self.raw_speech_calls > self.recover_after_calls:
            distinct = self.distinct_speeches[
                (self.raw_speech_calls - self.recover_after_calls - 1)
                % len(self.distinct_speeches)
            ].rstrip(".!?")
            content = {
                "speech": (
                    "Examinar o apego abre outra via. "
                    + distinct
                    + "?"
                ),
                "stance": self.expected_stance(messages),
                "references": [],
                "addressed_turn_id": None,
                "keywords": ["preparação"],
            }
        elif self.raw_speech_calls % 2:
            # Simula exatamente a forma malformada observada na sessão real.
            return {"message": {"content": f"''{self.copied}'',"}}
        else:
            content = {
                "speech": self.copied,
                "stance": self.expected_stance(messages),
                "references": [],
                "addressed_turn_id": None,
                "keywords": ["resultado"],
            }
        return {"message": {"content": json.dumps(content, ensure_ascii=False)}}


def settings_for(runtime: Path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8765,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="modelo-local:4b",
        ollama_timeout=5,
        ollama_connect_timeout=1,
        ollama_health_timeout=1,
        espeak_path=None,
        runtime_dir=runtime,
        log_level="WARNING",
        detailed_logs=False,
        max_request_bytes=1_048_576,
        browser_auto_open=False,
    )


async def wait_until(predicate, timeout: float = 5.0) -> None:
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.02)


@pytest.mark.asyncio
@pytest.mark.integration
async def test_real_engine_buffers_intervenes_and_exports(tmp_path: Path) -> None:
    settings = settings_for(tmp_path / "runtime")
    settings.ensure_runtime_dirs()
    database = Database(settings.database_path)
    database.initialize()
    characters = CharacterStore(
        PROJECT_ROOT / "app" / "data" / "characters.json",
        settings.custom_characters_path,
    )
    ollama = PipelineOllama()
    events = RecordingEvents()
    engine = DialogueEngine(settings, database, characters, ollama, PipelineTTS(), events)

    session = await engine.create_session(
        {
            "topic": "A consciência pode surgir de uma máquina?",
            "character_ids": ["socrates", "buda"],
            "model": "modelo-local:4b",
            "num_ctx": 8192,
            "temperature": 0.8,
            "max_turns": 20,
            "buffer_mode": "equilibrado",
            "auto_tts": True,
            "volume": 0.8,
            "playback_rate": 1.0,
        }
    )
    session_id = session["id"]
    try:
        await engine.prepare(session_id)
        await wait_until(lambda: database.get_session(session_id)["status"] == "ready")
        prepared = await engine.snapshot(session_id)
        assert prepared["buffer"]["ready_turns"] >= 8
        assert prepared["buffer"]["ready_seconds"] >= 25
        ready = [turn for turn in prepared["turns"] if turn["status"] == "ready"]
        assert all(turn["audio_url"].startswith("/api/sessions/") for turn in ready)
        ready_event_numbers = [
            int(payload["turn_number"])
            for _, event_type, payload in events.items
            if event_type == "turn_ready"
        ]
        assert ready_event_numbers == sorted(ready_event_numbers)

        await engine.start(session_id)
        first = ready[0]
        await engine.handle_client_event(session_id, {"type": "turn_started", "payload": {"turn_id": first["id"]}})
        await engine.handle_client_event(session_id, {"type": "turn_finished", "payload": {"turn_id": first["id"]}})
        intervention = await engine.intervene(
            session_id, "Diferenciem comportamento observável de experiência subjetiva."
        )
        assert intervention["applied_from_turn"] >= 2
        await wait_until(
            lambda: any(turn["status"] == "ready" for turn in database.get_turns(session_id))
        )

        active_turns = database.get_turns(session_id)
        speakers = [turn["speaker_id"] for turn in active_turns]
        assert all(left != right for left, right in zip(speakers, speakers[1:]))
        assert any(event_type == "intervention_applied" for _, event_type, _ in events.items)

        completed = await engine.stop(session_id)
        assert completed["status"] == "completed"
        markdown_path = settings.sessions_dir / f"{session_id}.md"
        assert markdown_path.is_file()
        exported = markdown_path.read_text(encoding="utf-8")
        assert "Diferenciem comportamento" in exported
        assert "## Síntese final" in exported
    finally:
        await engine.shutdown()


@pytest.mark.asyncio
@pytest.mark.integration
async def test_engine_reaches_ready_with_three_long_protected_turns(tmp_path: Path) -> None:
    settings = settings_for(tmp_path / "runtime")
    settings.ensure_runtime_dirs()
    database = Database(settings.database_path)
    database.initialize()
    characters = CharacterStore(
        PROJECT_ROOT / "app" / "data" / "characters.json",
        settings.custom_characters_path,
    )
    events = RecordingEvents()
    engine = DialogueEngine(
        settings,
        database,
        characters,
        PipelineOllama(),
        PipelineTTS(duration=26.0),
        events,
    )

    session = await engine.create_session(
        {
            "topic": "A consciência pode surgir de uma máquina?",
            "character_ids": ["socrates", "buda"],
            "model": "modelo-local:4b",
            "num_ctx": 8192,
            "temperature": 0.8,
            "max_turns": 20,
            "buffer_mode": "equilibrado",
            "auto_tts": True,
            "volume": 0.8,
            "playback_rate": 1.0,
        }
    )
    session_id = session["id"]
    try:
        await engine.prepare(session_id)
        await wait_until(lambda: database.get_session(session_id)["status"] == "ready")

        snapshot = await engine.snapshot(session_id)
        assert snapshot["buffer"]["ready_turns"] >= 3
        assert snapshot["buffer"]["ready_seconds"] >= 78.0
        assert snapshot["buffer"]["minimum_ready_turns"] == 3
        assert snapshot["buffer"]["configured_minimum_ready_turns"] == 8
        assert snapshot["buffer"]["adaptive_start"] is True
    finally:
        await engine.shutdown()


@pytest.mark.asyncio
@pytest.mark.integration
async def test_engine_keeps_generating_while_running_even_with_full_buffer(
    tmp_path: Path,
) -> None:
    settings = settings_for(tmp_path / "runtime")
    settings.ensure_runtime_dirs()
    database = Database(settings.database_path)
    database.initialize()
    characters = CharacterStore(
        PROJECT_ROOT / "app" / "data" / "characters.json",
        settings.custom_characters_path,
    )
    engine = DialogueEngine(
        settings,
        database,
        characters,
        PipelineOllama(),
        PipelineTTS(duration=10.0),
        RecordingEvents(),
    )
    session = await engine.create_session(
        {
            "topic": "A consciência pode surgir de uma máquina?",
            "character_ids": ["socrates", "buda"],
            "model": "modelo-local:4b",
            "num_ctx": 8192,
            "temperature": 0.8,
            "max_turns": 12,
            "buffer_mode": "equilibrado",
            "auto_tts": True,
            "volume": 0.8,
            "playback_rate": 1.0,
        }
    )
    session_id = session["id"]
    try:
        await engine.prepare(session_id)
        await wait_until(lambda: database.get_session(session_id)["status"] == "ready")

        prepared_turn_count = len(database.get_turns(session_id))
        assert prepared_turn_count == 8
        assert engine._metrics(session_id, engine.runtimes[session_id])["ready_seconds"] > 65

        await engine.start(session_id)
        await wait_until(lambda: len(database.get_turns(session_id)) > prepared_turn_count)

        assert len(database.get_turns(session_id)) > prepared_turn_count
    finally:
        await engine.shutdown()


@pytest.mark.asyncio
@pytest.mark.integration
async def test_engine_discards_one_broken_generation_and_recovers(tmp_path: Path) -> None:
    settings = settings_for(tmp_path / "runtime")
    settings.ensure_runtime_dirs()
    database = Database(settings.database_path)
    database.initialize()
    characters = CharacterStore(
        PROJECT_ROOT / "app" / "data" / "characters.json",
        settings.custom_characters_path,
    )
    events = RecordingEvents()
    ollama = RecoveringPipelineOllama()
    engine = DialogueEngine(
        settings,
        database,
        characters,
        ollama,
        PipelineTTS(duration=12.0),
        events,
    )
    session = await engine.create_session(
        {
            "topic": "A consciência pode surgir de uma máquina?",
            "character_ids": ["socrates", "buda"],
            "model": "modelo-local:4b",
            "num_ctx": 8192,
            "temperature": 0.8,
            "max_turns": 20,
            "buffer_mode": "economico",
            "auto_tts": True,
            "volume": 0.8,
            "playback_rate": 1.0,
        }
    )
    session_id = session["id"]
    try:
        await engine.prepare(session_id)
        await wait_until(lambda: database.get_session(session_id)["status"] == "ready")

        snapshot = await engine.snapshot(session_id)
        assert snapshot["status"] == "ready"
        assert all("objeto" not in turn["speech"] for turn in snapshot["turns"])
        assert any(
            event_type == "warning" and payload.get("code") == "MODEL_DIVERGENT_FALLBACK"
            for _, event_type, payload in events.items
        )
    finally:
        await engine.shutdown()


@pytest.mark.asyncio
@pytest.mark.integration
async def test_engine_canonicalizes_wrong_stance_label_after_textual_guard(
    tmp_path: Path,
) -> None:
    settings = settings_for(tmp_path / "runtime")
    settings.ensure_runtime_dirs()
    database = Database(settings.database_path)
    database.initialize()
    characters = CharacterStore(
        PROJECT_ROOT / "app" / "data" / "characters.json",
        settings.custom_characters_path,
    )
    engine = DialogueEngine(
        settings,
        database,
        characters,
        WrongStanceLabelOllama(),
        PipelineTTS(duration=12.0),
        RecordingEvents(),
    )
    session = await engine.create_session(
        {
            "topic": "A consciência pode surgir de uma máquina?",
            "character_ids": ["socrates", "buda"],
            "model": "modelo-local:4b",
            "num_ctx": 8192,
            "temperature": 0.8,
            "max_turns": 8,
            "buffer_mode": "economico",
            "auto_tts": True,
            "volume": 0.8,
            "playback_rate": 1.0,
        }
    )
    session_id = session["id"]
    try:
        await engine.prepare(session_id)
        await wait_until(lambda: database.get_session(session_id)["status"] == "ready")

        turns = database.get_turns(session_id)
        assert turns
        assert all("stance canonizado para" in turn["validation_notes"] for turn in turns)
        assert all(turn["audio_path"] for turn in turns)
    finally:
        await engine.shutdown()


@pytest.mark.asyncio
@pytest.mark.integration
async def test_engine_rescues_opening_after_three_invalid_outputs(tmp_path: Path) -> None:
    settings = settings_for(tmp_path / "runtime")
    settings.ensure_runtime_dirs()
    database = Database(settings.database_path)
    database.initialize()
    characters = CharacterStore(
        PROJECT_ROOT / "app" / "data" / "characters.json",
        settings.custom_characters_path,
    )
    events = RecordingEvents()
    ollama = OpeningRescueOllama()
    engine = DialogueEngine(
        settings, database, characters, ollama, PipelineTTS(duration=12.0), events
    )
    session = await engine.create_session(
        {
            "topic": "Quais fatores explicam uma derrota esportiva inesperada?",
            "character_ids": ["socrates", "buda"],
            "model": "modelo-local:4b",
            "num_ctx": 8192,
            "temperature": 0.8,
            "max_turns": 4,
            "buffer_mode": "economico",
            "auto_tts": True,
            "volume": 0.8,
            "playback_rate": 1.0,
        }
    )
    session_id = session["id"]
    try:
        await engine.prepare(session_id)
        await wait_until(lambda: database.get_session(session_id)["status"] == "ready")

        turns = database.get_turns(session_id)
        assert turns
        assert (
            turns[0]["speech"].startswith("A questao pede primeiro")
            or turns[0]["speech"].startswith("Que criterio separa")
        )
        assert ollama.rescue_messages
        assert any(
            event_type == "warning" and payload.get("code") == "MODEL_DIVERGENT_FALLBACK"
            for _, event_type, payload in events.items
        )
    finally:
        await engine.shutdown()


@pytest.mark.asyncio
@pytest.mark.integration
async def test_engine_starts_with_partial_buffer_when_fallback_pressure_is_high(
    tmp_path: Path,
) -> None:
    settings = settings_for(tmp_path / "runtime")
    settings.ensure_runtime_dirs()
    database = Database(settings.database_path)
    database.initialize()
    characters = CharacterStore(
        PROJECT_ROOT / "app" / "data" / "characters.json",
        settings.custom_characters_path,
    )
    engine = DialogueEngine(
        settings,
        database,
        characters,
            PartialBufferThenLoopOllama(valid_turns=9),
            PipelineTTS(duration=1.0),
        RecordingEvents(),
    )
    session = await engine.create_session(
        {
            "topic": "Quais fatores explicam uma derrota esportiva inesperada?",
            "character_ids": ["socrates", "buda"],
            "model": "modelo-local:4b",
            "num_ctx": 8192,
            "temperature": 0.8,
            "max_turns": 12,
            "buffer_mode": "economico",
            "auto_tts": True,
            "volume": 0.8,
            "playback_rate": 1.0,
        }
    )
    session_id = session["id"]
    try:
        await engine.prepare(session_id)
        await wait_until(lambda: database.get_session(session_id)["status"] == "ready")

        snapshot = await engine.snapshot(session_id)
        assert snapshot["buffer"]["ready_turns"] >= 3
        assert snapshot["buffer"]["ready_seconds"] < snapshot["buffer"]["target_seconds"]
        assert snapshot["buffer"]["configured_minimum_ready_turns"] == 5
        assert snapshot["buffer"]["degraded_start_available"] is True
        assert snapshot["buffer"]["fallback_pressure"] is True
    finally:
        await engine.shutdown()


@pytest.mark.asyncio
@pytest.mark.integration
async def test_engine_discards_copied_repair_then_regenerates_distinct_turns(
    tmp_path: Path,
) -> None:
    settings = settings_for(tmp_path / "runtime")
    settings.ensure_runtime_dirs()
    database = Database(settings.database_path)
    database.initialize()
    characters = CharacterStore(
        PROJECT_ROOT / "app" / "data" / "characters.json",
        settings.custom_characters_path,
    )
    events = RecordingEvents()
    ollama = CopyLoopOllama(recover_after_calls=3)
    engine = DialogueEngine(
        settings, database, characters, ollama, PipelineTTS(duration=12.0), events
    )
    session = await engine.create_session(
        {
            "topic": "Quais fatores explicam uma derrota esportiva inesperada?",
            "character_ids": ["socrates", "buda"],
            "model": "modelo-local:4b",
            "num_ctx": 8192,
            "temperature": 0.8,
            "max_turns": 12,
            "buffer_mode": "economico",
            "auto_tts": True,
            "volume": 0.8,
            "playback_rate": 1.0,
        }
    )
    session_id = session["id"]
    try:
        await engine.prepare(session_id)
        await wait_until(lambda: database.get_session(session_id)["status"] == "ready")

        turns = database.get_turns(session_id)
        assert sum(turn["speech"] == ollama.copied for turn in turns) == 1
        assert len({turn["speech"] for turn in turns}) == len(turns)
        assert any(
            event_type == "warning" and payload.get("code") == "MODEL_DIVERGENT_FALLBACK"
            for _, event_type, payload in events.items
        )
        assert any(
            event_type == "warning" and payload.get("code") == "LOCAL_CONTINUATION_FALLBACK"
            for _, event_type, payload in events.items
        )
    finally:
        await engine.shutdown()


@pytest.mark.asyncio
@pytest.mark.integration
async def test_engine_uses_divergent_fallback_after_bounded_copy_loop(
    tmp_path: Path,
) -> None:
    settings = settings_for(tmp_path / "runtime")
    settings.ensure_runtime_dirs()
    database = Database(settings.database_path)
    database.initialize()
    characters = CharacterStore(
        PROJECT_ROOT / "app" / "data" / "characters.json",
        settings.custom_characters_path,
    )
    events = RecordingEvents()
    ollama = CopyLoopOllama(rescue_distinct=True)
    engine = DialogueEngine(
        settings, database, characters, ollama, PipelineTTS(duration=12.0), events
    )
    session = await engine.create_session(
        {
            "topic": "Quais fatores explicam uma derrota esportiva inesperada?",
            "character_ids": ["socrates", "buda"],
            "model": "modelo-local:4b",
            "num_ctx": 8192,
            "temperature": 0.8,
            "max_turns": 4,
            "buffer_mode": "economico",
            "auto_tts": True,
            "volume": 0.8,
            "playback_rate": 1.0,
        }
    )
    session_id = session["id"]
    try:
        await engine.prepare(session_id)
        await wait_until(lambda: database.get_session(session_id)["status"] == "ready")

        turns = database.get_turns(session_id)
        assert len({turn["speech"] for turn in turns}) == len(turns)
        assert any("abre outro eixo" in turn["speech"] for turn in turns)
        assert ollama.rescue_messages
        assert any(
            event_type == "warning" and payload.get("code") == "MODEL_DIVERGENT_FALLBACK"
            for _, event_type, payload in events.items
        )
    finally:
        await engine.shutdown()


@pytest.mark.asyncio
@pytest.mark.integration
async def test_engine_continues_after_bounded_copy_loop_without_speaking_duplicates(
    tmp_path: Path,
) -> None:
    settings = settings_for(tmp_path / "runtime")
    settings.ensure_runtime_dirs()
    database = Database(settings.database_path)
    database.initialize()
    characters = CharacterStore(
        PROJECT_ROOT / "app" / "data" / "characters.json",
        settings.custom_characters_path,
    )
    events = RecordingEvents()
    ollama = CopyLoopOllama()
    engine = DialogueEngine(
        settings, database, characters, ollama, PipelineTTS(duration=12.0), events
    )
    session = await engine.create_session(
        {
            "topic": "Quais fatores explicam uma derrota esportiva inesperada?",
            "character_ids": ["socrates", "buda"],
            "model": "modelo-local:4b",
            "num_ctx": 8192,
            "temperature": 0.8,
            "max_turns": 12,
            "buffer_mode": "economico",
            "auto_tts": True,
            "volume": 0.8,
            "playback_rate": 1.0,
        }
    )
    session_id = session["id"]
    try:
        await engine.prepare(session_id)
        await wait_until(lambda: database.get_session(session_id)["status"] == "ready", timeout=10)

        turns = database.get_turns(session_id)
        assert sum(turn["speech"] == ollama.copied for turn in turns) == 1
        assert len({turn["speech"] for turn in turns}) == len(turns)
        assert ollama.rescue_messages
        assert any(
            event_type == "warning" and payload.get("code") == "MODEL_DIVERGENT_FALLBACK"
            for _, event_type, payload in events.items
        )
        assert any(
            event_type == "warning" and payload.get("code") == "LOCAL_CONTINUATION_FALLBACK"
            for _, event_type, payload in events.items
        )
    finally:
        await engine.shutdown()
