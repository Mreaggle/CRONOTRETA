from __future__ import annotations

import asyncio
import json
import re
import wave
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.config import get_settings
from app.main import create_app


class FakeOllama:
    async def health(self) -> dict[str, Any]:
        return {"available": True, "models": ["modelo-falso:4b"]}

    async def list_models(self) -> list[str]:
        return ["modelo-falso:4b"]


class FakeTTS:
    async def detect(self) -> dict[str, Any]:
        return {"available": True, "voice": "pt-br", "path": "fake-espeak-ng"}


class FakeLocalOllama(FakeOllama):
    def __init__(self) -> None:
        self.speech_count = 0

    @staticmethod
    def expected_stance(messages: list[dict[str, str]]) -> str:
        prompt = "\n".join(str(message.get("content", "")) for message in messages)
        match = re.search(r'"movimento_esperado":"([^"]+)"', prompt)
        if not match:
            match = re.search(r'"MOVIMENTO_RETORICO":"([^"]+)"', prompt)
        return match.group(1) if match else "nuance"

    async def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any] | None = None,
        format: dict[str, Any] | None = None,
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        del model, options
        properties = (schema or format or {}).get("properties", {})
        if "most_original_moment" in properties:
            value = {
                "summary": "O conselho distinguiu comportamento, experiência e critérios públicos.",
                "agreements": ["Definições claras são necessárias."],
                "disagreements": ["Comportamento basta para atribuir consciência."],
                "open_questions": ["Como testar experiência subjetiva?"],
                "most_original_moment": "A intervenção separou imitação e experiência.",
            }
        elif "thesis" in properties:
            value = {
                "thesis": "O debate separou sinais observáveis de experiência subjetiva.",
                "agreements": ["Um critério precisa ser explícito."],
                "disagreements": ["A imitação é suficiente."],
                "open_questions": ["Que evidência mudaria uma posição?"],
                "claims_by_agent": {},
                "important_terms": ["consciência", "critério"],
                "avoid_repetition": ["Comportamento e experiência são idênticos."],
                "user_interventions": [],
            }
        else:
            speeches = (
                "Definir consciência exige separar relato interno de resposta observável.",
                "Uma máquina pode imitar critérios sem tornar o critério inútil.",
                "A experiência alheia sempre chega por sinais, inclusive entre humanos.",
                "Causa física não resolve sozinha o significado de sentir alguma coisa.",
                "Um teste público mede capacidades, não esgota a vida subjetiva.",
                "Negar por princípio também seria uma certeza sem evidência suficiente.",
                "A linguagem pode revelar integração sem provar um mundo interior.",
                "Talvez consciência seja processo, não substância escondida no mecanismo.",
                "Responsabilidade moral pede cautela diante da incerteza sobre sofrimento.",
                "Imitação perfeita desloca a pergunta para aquilo que aceitamos como prova.",
                "Memória coerente sustenta identidade, mas não demonstra sensação presente.",
                "Complexidade crescente pode mudar qualidades, sem garantir experiência.",
                "O observador traz pressupostos ao decidir quem merece ser ouvido.",
                "Critérios rigorosos devem poder falhar para máquinas e pessoas.",
                "Uma definição circular repete nossa preferência por organismos conhecidos.",
                "Prudência não exige certeza; exige considerar custos do erro moral.",
                "Consciência funcional e fenomenal talvez peçam testes diferentes.",
                "A dúvida bem formulada produz investigação, não recusa automática.",
                "Padrões convergentes podem sustentar inferências sem certeza absoluta.",
                "O debate avança ao explicitar qual evidência alteraria cada posição.",
            )
            system = str(messages[0].get("content", "")) if messages else ""
            marker_match = re.search(
                r"LÉXICO CARACTERÍSTICO:\s*([^,\n]+)", system
            )
            marker = marker_match.group(1).strip() if marker_match else "examinar"
            stance = self.expected_stance(messages)
            speech = speeches[self.speech_count % len(speeches)]
            if stance == "pergunta":
                speech = (
                    speech.rstrip(".!?")
                    + ". Qual evidência poderia contrariar esse critério?"
                )
            value = {
                "speech": f"{marker.capitalize()}: {speech}",
                "stance": stance,
                "references": [],
                "addressed_turn_id": None,
                "keywords": ["consciência", "critério"],
            }
            self.speech_count += 1
        return {"message": {"content": json.dumps(value, ensure_ascii=False)}}


class FakeLocalTTS(FakeTTS):
    @staticmethod
    def sanitize_for_speech(text: str) -> str:
        return text

    async def generate_wav(
        self, text: str, output_path: Path, profile: dict[str, Any]
    ) -> dict[str, Any]:
        del text, profile
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(output_path), "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(8_000)
            wav_file.writeframes(b"\x00\x00" * 32_000)
        return {"duration_seconds": 4.0, "path": str(output_path)}


class FakeDialogueEngine:
    """Dublê determinístico para validar contrato HTTP e ciclo da sessão."""

    def __init__(self, markdown_path: Path) -> None:
        self.markdown_path = markdown_path
        self.sessions: dict[str, dict[str, Any]] = {}
        self.interventions: dict[str, list[dict[str, Any]]] = {}
        self.calls: list[tuple[str, str]] = []

    async def create_session(self, payload: dict[str, Any]) -> dict[str, Any]:
        session_id = str(uuid4())
        session = {
            "id": session_id,
            **deepcopy(payload),
            "status": "created",
            "current_turn": 0,
            "turns": [],
            "interventions": [],
        }
        self.sessions[session_id] = session
        self.interventions[session_id] = []
        self.calls.append(("create", session_id))
        return deepcopy(session)

    async def list_sessions(self) -> list[dict[str, Any]]:
        return [deepcopy(item) for item in self.sessions.values()]

    async def snapshot(self, session_id: str) -> dict[str, Any]:
        return deepcopy(self.sessions[session_id])

    async def prepare(self, session_id: str) -> dict[str, Any]:
        session = self.sessions[session_id]
        session["status"] = "ready"
        session["turns"] = [
            {
                "id": str(uuid4()),
                "turn_number": number,
                "speaker_id": "socrates" if number % 2 else "buda",
                "speech": f"Fala local número {number}.",
                "status": "ready",
                "audio_duration_ms": 3000,
            }
            for number in range(1, 9)
        ]
        self.calls.append(("prepare", session_id))
        return deepcopy(session)

    async def start(self, session_id: str) -> dict[str, Any]:
        self.sessions[session_id]["status"] = "running"
        self.calls.append(("start", session_id))
        return deepcopy(self.sessions[session_id])

    async def pause(self, session_id: str) -> dict[str, Any]:
        self.sessions[session_id]["status"] = "paused"
        self.calls.append(("pause", session_id))
        return deepcopy(self.sessions[session_id])

    async def resume(self, session_id: str) -> dict[str, Any]:
        self.sessions[session_id]["status"] = "running"
        self.calls.append(("resume", session_id))
        return deepcopy(self.sessions[session_id])

    async def intervene(self, session_id: str, content: str) -> dict[str, Any]:
        intervention = {
            "id": str(uuid4()),
            "content": content,
            "applied_from_turn": self.sessions[session_id]["current_turn"] + 1,
        }
        self.interventions[session_id].append(intervention)
        self.sessions[session_id]["interventions"] = deepcopy(self.interventions[session_id])
        self.sessions[session_id]["turns"] = []
        self.calls.append(("intervene", session_id))
        return deepcopy(intervention)

    async def stop(self, session_id: str) -> dict[str, Any]:
        self.sessions[session_id]["status"] = "completed"
        self.markdown_path.write_text("# CRONOTRETA\n", encoding="utf-8")
        self.calls.append(("stop", session_id))
        return deepcopy(self.sessions[session_id])

    async def delete_session(self, session_id: str) -> None:
        del self.sessions[session_id]
        self.calls.append(("delete", session_id))

    async def markdown(self, session_id: str) -> tuple[Path, str]:
        if session_id not in self.sessions:
            raise KeyError(session_id)
        return self.markdown_path, "cronotreta-2026-07-12-teste.md"


@pytest_asyncio.fixture
async def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("BROWSER_AUTO_OPEN", "0")
    monkeypatch.setenv("COUNCIL_OPEN_BROWSER", "0")
    get_settings.cache_clear()
    application = create_app()
    fake_engine = FakeDialogueEngine(tmp_path / "session.md")
    async with application.router.lifespan_context(application):
        application.state.ollama = FakeOllama()
        application.state.tts = FakeTTS()
        application.state.engine = fake_engine
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://conselho.test"
        ) as client:
            yield client, fake_engine
    get_settings.cache_clear()


def unwrap(response, expected_status: int = 200) -> Any:
    assert response.status_code == expected_status, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["error"] is None
    return body["data"]


@pytest.mark.asyncio
async def test_health_and_character_catalog_use_local_dependencies(api_client) -> None:
    client, _ = api_client

    health = unwrap(await client.get("/api/health"))
    assert health["status"] == "ok"
    assert health["offline"] is True
    assert health["ollama"]["models"] == ["modelo-falso:4b"]
    assert health["tts"]["voice"] == "pt-br"

    catalog = unwrap(await client.get("/api/characters"))["characters"]
    assert len(catalog) >= 40
    assert all(item["agent_prompt"].strip() for item in catalog)
    assert len({tuple(item["tts"].values()) for item in catalog}) == len(catalog)


@pytest.mark.asyncio
async def test_complete_session_control_flow_with_fakes(api_client) -> None:
    client, engine = api_client
    payload = {
        "topic": "A consciência pode surgir de uma máquina?",
        "character_ids": ["socrates", "buda"],
        "model": "modelo-falso:4b",
        "num_ctx": 8192,
        "temperature": 0.8,
        "max_turns": 20,
        "buffer_mode": "equilibrado",
        "auto_tts": True,
        "volume": 0.8,
        "playback_rate": 1,
    }

    session = unwrap(await client.post("/api/sessions", json=payload), 201)
    session_id = session["id"]
    UUID(session_id)
    assert session["status"] == "created"

    listing = unwrap(await client.get("/api/sessions"))["sessions"]
    assert [item["id"] for item in listing] == [session_id]

    prepared = unwrap(await client.post(f"/api/sessions/{session_id}/prepare"), 202)
    assert prepared["status"] == "ready"
    assert len(prepared["turns"]) == 8
    assert sum(item["audio_duration_ms"] for item in prepared["turns"]) == 24_000

    assert unwrap(await client.post(f"/api/sessions/{session_id}/start"))["status"] == "running"
    assert unwrap(await client.post(f"/api/sessions/{session_id}/pause"))["status"] == "paused"
    assert unwrap(await client.post(f"/api/sessions/{session_id}/resume"))["status"] == "running"

    intervention = unwrap(
        await client.post(
            f"/api/sessions/{session_id}/interventions",
            json={"content": "Diferenciem imitação de experiência subjetiva."},
        ),
        201,
    )
    assert intervention["applied_from_turn"] == 1
    snapshot = unwrap(await client.get(f"/api/sessions/{session_id}"))
    assert snapshot["turns"] == []
    assert snapshot["interventions"][0]["content"].startswith("Diferenciem")

    stopped = unwrap(await client.post(f"/api/sessions/{session_id}/stop"))
    assert stopped["status"] == "completed"
    markdown = await client.get(f"/api/sessions/{session_id}/markdown")
    assert markdown.status_code == 200
    assert markdown.content.startswith(b"# CRONOTRETA")
    assert "attachment" in markdown.headers["content-disposition"]

    unwrap(await client.delete(f"/api/sessions/{session_id}"))
    assert engine.sessions == {}
    assert [name for name, _ in engine.calls] == [
        "create", "prepare", "start", "pause", "resume", "intervene", "stop", "delete"
    ]


@pytest.mark.asyncio
async def test_session_schema_rejects_unsafe_or_incomplete_payload(api_client) -> None:
    client, engine = api_client

    response = await client.post(
        "/api/sessions",
        json={
            "topic": "curto",
            "character_ids": ["socrates", "socrates"],
            "model": "modelo-falso:4b",
            "buffer_mode": "equilibrado",
        },
    )

    assert response.status_code == 422
    assert engine.sessions == {}


async def wait_until(
    engine: Any, session_id: str, predicate: Any, *, timeout: float = 8
) -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    last: dict[str, Any] = {}
    while loop.time() < deadline:
        last = await engine.snapshot(session_id)
        if predicate(last):
            return last
        await asyncio.sleep(0.025)
    raise AssertionError(f"Estado não alcançado em {timeout}s: {last}")


@pytest.mark.asyncio
@pytest.mark.integration
async def test_real_dialogue_engine_refills_after_intervention_and_exports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RUNTIME_DIR", str(tmp_path / "runtime-engine"))
    monkeypatch.setenv("BROWSER_AUTO_OPEN", "0")
    get_settings.cache_clear()
    application = create_app(ollama=FakeLocalOllama(), tts=FakeLocalTTS())

    async with application.router.lifespan_context(application):
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://conselho.test"
        ) as client:
            created = unwrap(
                await client.post(
                    "/api/sessions",
                    json={
                        "topic": "A consciência pode surgir de uma máquina?",
                        "character_ids": ["socrates", "buda"],
                        "model": "modelo-falso:4b",
                        "num_ctx": 8192,
                        "temperature": 0.8,
                        "max_turns": 20,
                        "buffer_mode": "equilibrado",
                        "auto_tts": True,
                        "volume": 0.8,
                        "playback_rate": 1,
                    },
                ),
                201,
            )
            session_id = created["id"]
            unwrap(await client.post(f"/api/sessions/{session_id}/prepare"), 202)
            ready = await wait_until(
                application.state.engine,
                session_id,
                lambda value: value["status"] == "ready"
                and value["buffer"]["ready_turns"] >= 8,
            )
            assert ready["buffer"]["ready_seconds"] >= 25
            assert all(len(turn["speech"]) <= 260 for turn in ready["turns"])
            first_audio = await client.get(ready["turns"][0]["audio_url"])
            assert first_audio.status_code == 200
            assert first_audio.headers["content-type"].startswith("audio/wav")
            assert first_audio.content.startswith(b"RIFF")
            speakers = [turn["speaker_id"] for turn in ready["turns"]]
            assert all(left != right for left, right in zip(speakers, speakers[1:]))

            unwrap(await client.post(f"/api/sessions/{session_id}/start"))
            for _ in range(2):
                current = await application.state.engine.snapshot(session_id)
                turn = next(item for item in current["turns"] if item["status"] == "ready")
                await application.state.engine.handle_client_event(
                    session_id,
                    {"type": "turn_started", "payload": {"turn_id": turn["id"]}},
                )
                await application.state.engine.handle_client_event(
                    session_id,
                    {"type": "turn_finished", "payload": {"turn_id": turn["id"]}},
                )

            intervention = unwrap(
                await client.post(
                    f"/api/sessions/{session_id}/interventions",
                    json={"content": "Diferenciem imitação de experiência subjetiva."},
                ),
                201,
            )
            assert intervention["applied_from_turn"] == 3
            stored = application.state.database.get_turns(
                session_id, include_discarded=True
            )
            assert len([turn for turn in stored if turn["status"] == "played"]) == 2
            assert all(turn["status"] != "discarded" for turn in stored)

            refilled = await wait_until(
                application.state.engine,
                session_id,
                lambda value: value["buffer"]["ready_turns"] >= 2,
            )
            assert refilled["status"] == "running"
            assert min(
                turn["turn_number"]
                for turn in refilled["turns"]
                if turn["status"] == "ready"
            ) == 3
            completed = unwrap(await client.post(f"/api/sessions/{session_id}/stop"))
            assert completed["status"] == "completed"
            assert completed["final_synthesis"]["summary"].startswith("O conselho")

            markdown_path = application.state.settings.sessions_dir / f"{session_id}.md"
            markdown = markdown_path.read_text(encoding="utf-8")
            assert "## Diálogo" in markdown
            assert "Diferenciem imitação" in markdown
            assert "## Síntese final" in markdown
    get_settings.cache_clear()
