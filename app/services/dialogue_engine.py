from __future__ import annotations

import asyncio
import json
import logging
import statistics
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import BUFFER_POLICIES, Settings, low_resource_mode
from app.database import Database, utc_now
from app.models import CouncilError, SessionStatus, Stance, can_transition
from app.schemas import SPEECH_JSON_SCHEMA, GeneratedSpeech
from app.services.buffer_manager import adaptive_minimum_ready_turns
from app.services.character_store import CharacterStore
from app.services.events import SessionEventBroker
from app.services.markdown_exporter import MarkdownExporter
from app.services.prompt_builder import PromptBuilder, topic_focus, topic_terms
from app.services.rhetorical_policy import RhetoricalDecision, RhetoricalPolicy
from app.services.speaker_scheduler import SpeakerScheduler
from app.services.summarizer import FINAL_SCHEMA, SUMMARY_SCHEMA, fallback_final
from app.services.validators import (
    ResponseValidator,
    has_false_opening_anchor,
    is_near_duplicate,
)

DEGRADED_START_MIN_READY_TURNS = 3
DEGRADED_START_REPAIRED_THRESHOLD = 3
DEGRADED_START_FAILURE_THRESHOLD = 2


class SessionNotFound(CouncilError):
    code = "SESSION_NOT_FOUND"


class InvalidSessionState(CouncilError):
    code = "INVALID_SESSION_STATE"


class IntegrationUnavailable(CouncilError):
    pass


@dataclass(slots=True)
class SessionRuntime:
    session_id: str
    scheduler: Any
    generation_queue: asyncio.PriorityQueue[tuple[int, int, dict[str, Any]]] = field(
        default_factory=asyncio.PriorityQueue
    )
    tts_queue: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)
    ready_playback_queue: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)
    tasks: list[asyncio.Task[Any]] = field(default_factory=list)
    stopping: asyncio.Event = field(default_factory=asyncio.Event)
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    sequence: int = 0
    epoch: int = 0
    generation_active: bool = False
    tts_active: int = 0
    consecutive_generation_failures: int = 0
    summary_pending: bool = False
    last_summary_turn: int = 0
    last_summary_at: str | None = None
    generation_latencies: deque[float] = field(default_factory=lambda: deque(maxlen=50))
    tts_latencies: deque[float] = field(default_factory=lambda: deque(maxlen=50))
    audio_durations: deque[float] = field(default_factory=lambda: deque(maxlen=50))
    repaired_count: int = 0
    current_speaker: str | None = None
    next_speaker: str | None = None
    intervention_pending: bool = False
    finalize_started: bool = False
    starved: bool = False
    published_ready_ids: set[str] = field(default_factory=set)
    last_metrics_emit: float = 0.0


class DialogueEngine:
    """Coordinates one sequential model worker and two lightweight TTS workers per session."""

    def __init__(
        self,
        settings: Settings,
        database: Database,
        characters: CharacterStore,
        ollama: Any,
        tts: Any,
        events: SessionEventBroker,
    ) -> None:
        self.settings = settings
        self.database = database
        self.characters = characters
        self.ollama = ollama
        self.tts = tts
        self.events = events
        self.exporter = MarkdownExporter()
        self.validator = ResponseValidator(similarity_threshold=0.72)
        self.rhetorical_policy = RhetoricalPolicy()
        self.runtimes: dict[str, SessionRuntime] = {}
        self._runtime_lock = asyncio.Lock()
        self.low_resource_mode = low_resource_mode()
        self.tts_worker_count = 1 if self.low_resource_mode else 2
        self.logger = logging.getLogger(__name__)

    async def create_session(self, payload: dict[str, Any]) -> dict[str, Any]:
        selected: list[dict[str, Any]] = []
        for character_id in payload["character_ids"]:
            character = self.characters.get(str(character_id))
            if character is None:
                raise CouncilError(f"Personagem desconhecido: {character_id}")
            selected.append(character)
        now = utc_now()
        session_id = str(uuid.uuid4())
        settings_json = {
            "volume": float(payload.get("volume", 0.85)),
            "playback_rate": float(payload.get("playback_rate", 1.0)),
            "max_duration_minutes": payload.get("max_duration_minutes"),
            "character_snapshots": selected,
        }
        record = {
            "id": session_id,
            "topic": payload["topic"],
            "status": SessionStatus.CREATED.value,
            "created_at": now,
            "updated_at": now,
            "model": payload["model"],
            "num_ctx": int(payload.get("num_ctx", 8192)),
            "temperature": float(payload.get("temperature", 0.8)),
            "max_turns": int(payload.get("max_turns", 60)),
            "buffer_mode": str(payload.get("buffer_mode", "equilibrado")),
            "auto_tts": int(bool(payload.get("auto_tts", True))),
            "current_turn": 0,
            "summary_json": "{}",
            "settings_json": json.dumps(settings_json, ensure_ascii=False),
        }
        self.database.create_session(record, selected)
        self.logger.info("Sessão criada session=%s characters=%s", session_id, len(selected))
        return await self.snapshot(session_id)

    async def list_sessions(self) -> list[dict[str, Any]]:
        result = []
        for session in self.database.list_sessions():
            ids = self.database.get_session_character_ids(str(session["id"]))
            catalog = self._session_catalog(str(session["id"]))
            result.append(
                {
                    **self._session_dict(session),
                    "character_ids": ids,
                    "participants": [catalog[item] for item in ids if item in catalog],
                }
            )
        return result

    async def snapshot(self, session_id: str) -> dict[str, Any]:
        session = self._require_session(session_id)
        ids = self.database.get_session_character_ids(session_id)
        catalog = self._session_catalog(session_id)
        turns = [self._turn_dict(item) for item in self.database.get_turns(session_id)]
        runtime = self.runtimes.get(session_id)
        return {
            **self._session_dict(session),
            "character_ids": ids,
            "participants": [catalog[item] for item in ids if item in catalog],
            "turns": turns,
            "interventions": self.database.get_interventions(session_id),
            "buffer": self._metrics(session_id, runtime),
            "next_turn": next(
                (turn for turn in turns if turn["status"] == "ready"), None
            ),
        }

    def event_snapshot(self, session_id: str) -> dict[str, Any]:
        return {
            "type": "session_state",
            "session_id": session_id,
            "timestamp": datetime.now(UTC).isoformat(),
            "payload": self._snapshot_sync(session_id),
        }

    async def prepare(self, session_id: str) -> dict[str, Any]:
        session = self._require_session(session_id)
        if session["status"] not in {"created", "interrupted", "error"}:
            if session["status"] in {"preparing", "ready"}:
                return await self.snapshot(session_id)
            raise InvalidSessionState("Esta sessão não pode ser preparada no estado atual.")
        old_runtime = self.runtimes.get(session_id)
        if old_runtime:
            await self._cancel_runtime(old_runtime)
        if session["status"] == "error":
            self.database.update_session(session_id, status="interrupted", error_message=None)
        self._transition(session_id, "preparing")
        await self.events.emit(
            session_id,
            "preparation_progress",
            {"stage": "verificando_ollama", "ready_turns": 0, "ready_seconds": 0},
        )
        try:
            await self._verify_integrations(str(session["model"]))
        except Exception as exc:
            self.database.update_session(session_id, status="error", error_message=str(exc)[:500])
            await self.events.emit(
                session_id,
                "error",
                {"code": getattr(exc, "code", "INTEGRATION_UNAVAILABLE"), "message": str(exc)},
            )
            raise
        if self._require_session(session_id)["status"] != "preparing":
            return await self.snapshot(session_id)
        runtime = self._new_runtime(session_id)
        async with self._runtime_lock:
            self.runtimes[session_id] = runtime
        runtime.tasks = [
            asyncio.create_task(self._producer(runtime), name=f"producer-{session_id}"),
            asyncio.create_task(self._model_worker(runtime), name=f"model-{session_id}"),
        ]
        runtime.tasks.extend(
            asyncio.create_task(
                self._tts_worker(runtime, worker),
                name=f"tts{worker}-{session_id}",
            )
            for worker in range(1, self.tts_worker_count + 1)
        )
        await self.events.emit(session_id, "session_state", {"status": "preparing"})
        await self.events.emit(
            session_id,
            "preparation_progress",
            self._progress(runtime, None, "organizando_conselho"),
        )
        await self._publish_ready_in_order(runtime)
        await self._maybe_ready(runtime)
        runtime.wake.set()
        return await self.snapshot(session_id)

    async def start(self, session_id: str) -> dict[str, Any]:
        session = self._require_session(session_id)
        if session["status"] == "running":
            return await self.snapshot(session_id)
        if session["status"] != "ready":
            raise InvalidSessionState("A discussão ainda não possui margem de áudio suficiente.")
        self._transition(session_id, "running", started_at=session.get("started_at") or utc_now())
        await self.events.emit(session_id, "session_state", {"status": "running"})
        await self.events.emit(session_id, "playback_command", {"command": "start"})
        return await self.snapshot(session_id)

    async def pause(self, session_id: str) -> dict[str, Any]:
        self._transition(session_id, "paused")
        await self.events.emit(session_id, "session_state", {"status": "paused"})
        await self.events.emit(session_id, "playback_command", {"command": "pause"})
        return await self.snapshot(session_id)

    async def resume(self, session_id: str) -> dict[str, Any]:
        self._transition(session_id, "running")
        runtime = self.runtimes.get(session_id)
        if runtime:
            runtime.wake.set()
        await self.events.emit(session_id, "session_state", {"status": "running"})
        await self.events.emit(session_id, "playback_command", {"command": "resume"})
        return await self.snapshot(session_id)

    async def stop(self, session_id: str) -> dict[str, Any]:
        session = self._require_session(session_id)
        if session["status"] == "completed":
            return await self.snapshot(session_id)
        if session["status"] not in {"running", "paused", "ready", "preparing", "interrupted"}:
            raise InvalidSessionState("Esta sessão não pode ser encerrada no estado atual.")
        if session["status"] == "interrupted":
            self.database.update_session(session_id, status="stopping")
        else:
            self._transition(session_id, "stopping")
        await self.events.emit(session_id, "session_state", {"status": "stopping"})
        await self.events.emit(session_id, "playback_command", {"command": "stop"})
        runtime = self.runtimes.get(session_id)
        if runtime:
            runtime.stopping.set()
            runtime.wake.set()
            for path in self.database.delete_unplayed_turns(session_id):
                self._safe_audio_unlink(Path(path))
            await self._cancel_runtime(runtime, current_task=asyncio.current_task())
        await self._finalize(session_id)
        return await self.snapshot(session_id)

    async def intervene(self, session_id: str, content: str) -> dict[str, Any]:
        session = self._require_session(session_id)
        if session["status"] not in {"preparing", "ready", "running", "paused"}:
            raise InvalidSessionState("A intervenção não pode ser aplicada agora.")
        runtime = self.runtimes.get(session_id)
        if runtime is None:
            raise InvalidSessionState("O motor desta sessão não está ativo.")
        intervention = {
            "id": str(uuid.uuid4()),
            "session_id": session_id,
            "content": content.strip(),
            "created_at": utc_now(),
            "applied_from_turn": int(session.get("current_turn") or 0) + 1,
        }
        self.database.add_intervention(intervention)
        async with runtime.lock:
            runtime.epoch += 1
            runtime.intervention_pending = True
            for path in self.database.delete_unplayed_turns(session_id):
                self._safe_audio_unlink(Path(path))
            self._drain_queue(runtime.generation_queue)
            self._drain_queue(runtime.tts_queue)
            self._drain_queue(runtime.ready_playback_queue)
            preserved_summary = self._summary_from_preserved_turns(session_id, runtime)
            self.database.update_session(
                session_id, summary_json=json.dumps(preserved_summary, ensure_ascii=False)
            )
            # Reconstituir a escala somente com falas preservadas evita que turnos
            # descartados influenciem quem responde à intervenção.
            runtime.scheduler = self._new_runtime(session_id).scheduler
            runtime.wake.set()
        self.logger.info("Intervenção aplicada session=%s from=%s", session_id, intervention["applied_from_turn"])
        await self.events.emit(
            session_id,
            "intervention_applied",
            {"intervention": intervention, "message": "O conselho recebeu sua intervenção"},
        )
        await self.events.emit(
            session_id, "playback_command", {"command": "discard_pending"}
        )
        return intervention

    async def delete_session(self, session_id: str) -> None:
        self._require_session(session_id)
        runtime = self.runtimes.pop(session_id, None)
        if runtime:
            await self._cancel_runtime(runtime)
        session_audio = (self.settings.audio_dir / session_id).resolve()
        if session_audio.is_relative_to(self.settings.audio_dir.resolve()) and session_audio.is_dir():
            for path in session_audio.glob("*.wav"):
                path.unlink(missing_ok=True)
            try:
                session_audio.rmdir()
            except OSError:
                pass
        (self.settings.sessions_dir / f"{session_id}.md").unlink(missing_ok=True)
        self.database.delete_session(session_id)

    def audio_path(self, session_id: str, turn_id: str) -> Path:
        turn = self.database.get_turn(session_id, turn_id)
        if not turn or turn.get("status") == "discarded" or not turn.get("audio_path"):
            raise SessionNotFound("Áudio não encontrado.")
        path = Path(str(turn["audio_path"])).resolve()
        allowed = (self.settings.audio_dir / session_id).resolve()
        if not path.is_relative_to(allowed) or not path.is_file():
            raise SessionNotFound("Áudio não encontrado.")
        return path

    async def markdown(self, session_id: str) -> tuple[Path, str]:
        session = self._require_session(session_id)
        path = self.settings.sessions_dir / f"{session_id}.md"
        if session["status"] != "completed" or not path.is_file():
            path = self._export_markdown(session_id)
        return path, self.exporter.download_filename(session)

    async def handle_client_event(self, session_id: str, event: dict[str, Any]) -> None:
        event_type = str(event.get("type", ""))
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        if event_type in {"client_ready", "request_state"}:
            await self.events.emit(session_id, "session_state", await self.snapshot(session_id))
        elif event_type in {"turn_started", "playback_started"}:
            await self._turn_started(session_id, str(payload.get("turn_id", "")))
        elif event_type in {"turn_finished", "playback_finished"}:
            await self._turn_finished(session_id, str(payload.get("turn_id", "")))
        elif event_type == "pause":
            await self.pause(session_id)
        elif event_type == "resume":
            await self.resume(session_id)
        elif event_type == "stop":
            await self.stop(session_id)
        elif event_type == "intervention":
            content = str(payload.get("content", "")).strip()
            if 2 <= len(content) <= 2000:
                await self.intervene(session_id, content)

    async def shutdown(self) -> None:
        for session_id, runtime in list(self.runtimes.items()):
            session = self.database.get_session(session_id)
            if session and session["status"] in {"preparing", "ready", "running", "paused", "stopping"}:
                self.database.update_session(session_id, status="interrupted")
            await self._cancel_runtime(runtime)
        self.runtimes.clear()

    async def _producer(self, runtime: SessionRuntime) -> None:
        try:
            while not runtime.stopping.is_set():
                session = self._require_session(runtime.session_id)
                if session["status"] not in {"preparing", "ready", "running", "paused"}:
                    return
                if self._duration_exceeded(session):
                    asyncio.create_task(
                        self.stop(runtime.session_id), name=f"time-limit-{runtime.session_id}"
                    )
                    return
                active = self.database.get_turns(runtime.session_id)
                metrics = self._metrics(
                    runtime.session_id,
                    runtime,
                    session=session,
                    turns=active,
                )
                target = float(metrics["target_seconds"])
                active_count = len(active)
                pending_model = runtime.generation_queue.qsize() + int(runtime.generation_active)
                tts_backlog = runtime.tts_queue.qsize() + runtime.tts_active
                tts_backlog_limit = max(2, self.tts_worker_count * 2)
                if active_count + pending_model < int(session["max_turns"]):
                    needs_startup_turns = (
                        session["status"] == "preparing"
                        and metrics["ready_turns"] < metrics["minimum_ready_turns"]
                    )
                    keep_generating_in_background = session["status"] == "running"
                    fill_multiplier = 2.6
                    if tts_backlog < tts_backlog_limit and (
                        keep_generating_in_background
                        or metrics["ready_seconds"] < target * fill_multiplier
                        or needs_startup_turns
                    ) and pending_model == 0:
                        runtime.sequence += 1
                        await runtime.generation_queue.put(
                            (0, runtime.sequence, {"kind": "speech", "epoch": runtime.epoch})
                        )
                summary_due = (
                    active_count >= runtime.last_summary_turn + 10
                    or (
                        self._estimate_context_tokens(session, active)
                        > int(session["num_ctx"]) * 0.7
                        and active_count > runtime.last_summary_turn
                    )
                )
                if (
                    summary_due
                    and not runtime.summary_pending
                    and metrics["ready_seconds"] >= target
                ):
                    runtime.sequence += 1
                    runtime.summary_pending = True
                    await runtime.generation_queue.put(
                        (10, runtime.sequence, {"kind": "summary", "epoch": runtime.epoch})
                    )
                await self._emit_metrics(runtime, metrics)
                runtime.wake.clear()
                try:
                    await asyncio.wait_for(
                        runtime.wake.wait(),
                        timeout=1.0 if self.low_resource_mode else 0.5,
                    )
                except TimeoutError:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._runtime_error(runtime, exc)

    async def _model_worker(self, runtime: SessionRuntime) -> None:
        try:
            while not runtime.stopping.is_set():
                _, _, task = await runtime.generation_queue.get()
                if task.get("epoch") != runtime.epoch:
                    runtime.generation_queue.task_done()
                    continue
                try:
                    if task["kind"] == "summary":
                        await self._generate_summary(runtime)
                    else:
                        runtime.generation_active = True
                        await self._generate_speech(runtime, int(task["epoch"]))
                finally:
                    runtime.generation_active = False
                    runtime.generation_queue.task_done()
                    runtime.wake.set()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._runtime_error(runtime, exc)

    def _apply_rhetorical_validation(
        self,
        result: Any,
        decision: RhetoricalDecision,
        *,
        is_opening_turn: bool = False,
    ) -> None:
        """Transforma divergência entre decisão e stance em erro reparável."""
        if not result.valid or result.value is None:
            return
        stance_conflict = self.rhetorical_policy.stance_conflict(
            decision,
            str(
                result.value.stance.value
                if hasattr(result.value.stance, "value")
                else result.value.stance
            ),
        )
        speech_conflict = self.rhetorical_policy.speech_conflict(
            decision,
            result.value.speech,
            is_opening_turn=is_opening_turn,
        )
        if speech_conflict:
            result.valid = False
            result.errors.extend(
                f"relação retórica incompatível: {conflict}"
                for conflict in [item for item in (stance_conflict, speech_conflict) if item]
            )
        elif stance_conflict:
            # Modelos pequenos frequentemente acertam a polaridade no texto e
            # erram apenas o rótulo JSON. Canonizar aqui evita uma chamada
            # emergencial cara para um problema que a barreira final já tratava
            # como metadado reparável.
            result.value.stance = Stance(decision.movement)
            result.repaired = True
            result.errors.append(f"stance canonizado para {decision.movement}")

    async def _generate_speech(self, runtime: SessionRuntime, epoch: int) -> None:
        session = self._require_session(runtime.session_id)
        catalog = self._session_catalog(runtime.session_id)
        participant_ids = self.database.get_session_character_ids(runtime.session_id)
        participant_names = [catalog[item]["name"] for item in participant_ids if item in catalog]
        turns = self.database.get_turns(runtime.session_id)
        last_persisted_speaker = str(turns[-1]["speaker_id"]) if turns else None
        speaker_id = self._next_speaker(
            runtime,
            intervention=runtime.intervention_pending,
        )
        # Uma inferência descartada já avançou o scheduler, mas não virou fala.
        # Ao tentar novamente, compare também com o último turno persistido para
        # preservar a regra pública de nunca repetir o agente consecutivamente.
        for _ in range(len(participant_ids) - 1):
            if speaker_id != last_persisted_speaker:
                break
            speaker_id = self._next_speaker(runtime, intervention=False)
        if speaker_id == last_persisted_speaker:
            raise RuntimeError("Não foi possível escolher um interlocutor diferente")
        runtime.intervention_pending = False
        character = catalog[speaker_id]
        runtime.current_speaker = speaker_id
        runtime.next_speaker = speaker_id
        is_opening_turn = not turns
        summary = self._json_object(session.get("summary_json"))
        interventions = self.database.get_interventions(runtime.session_id)
        recent_intervention = interventions[-1]["content"] if interventions else None
        last_speaker = turns[-1]["speaker_id"] if turns else None
        rhetorical = self.rhetorical_policy.choose(
            speaker_id=speaker_id,
            interlocutor_id=last_speaker,
            seed=f"{runtime.session_id}:{len(turns)}:{epoch}:{speaker_id}:{last_speaker or '-'}",
        )
        movement = rhetorical.movement
        generation_metrics = self._metrics(runtime.session_id, runtime)
        recovery_mode = bool(generation_metrics["recovery_mode"])
        prompt = PromptBuilder(int(session["num_ctx"])).build(
            character=character,
            topic=str(session["topic"]),
            summary=summary,
            recent_turns=[dict(turn, speaker_name=catalog.get(turn["speaker_id"], {}).get("name")) for turn in turns[-12:]],
            claims_by_agent=summary.get("claims_by_agent", {}),
            open_questions=summary.get("open_questions", []),
            avoid_repetition=(summary.get("avoid_repetition", []) + [turn["speech"] for turn in turns[-12:]]),
            movement=movement,
            priority_interlocutor=catalog.get(last_speaker, {}).get("name") if last_speaker else None,
            relationship_guidance={
                "relacao": rhetorical.relationship,
                "movimento_esperado": rhetorical.movement,
                "instrucao": rhetorical.guidance,
                "tensao_forte": rhetorical.strict_tension,
            },
            recent_intervention=recent_intervention,
            force_direct_reference=(len(turns) + 1) % 6 == 0,
            max_speech_chars=150 if recovery_mode else 220,
        )
        options = self.settings.speech_options
        options.update(
            {
                "temperature": float(session["temperature"]),
                "num_ctx": int(session["num_ctx"]),
                "num_predict": 100 if recovery_mode else 120,
            }
        )

        async def emit_generation_status(message: str, stage: str = "gerando_argumentos") -> None:
            payload = self._progress(
                runtime,
                character["name"],
                stage,
                status_message=message,
                current_character_id=speaker_id,
            )
            await self.events.emit(runtime.session_id, "preparation_progress", payload)

        def generation_wait_message() -> str:
            if runtime.consecutive_generation_failures >= 2:
                return f"{character['name']} está formulando argumentos irrefutáveis..."
            return f"{character['name']} está raciocinando..."

        await self.events.emit(
            runtime.session_id,
            "preparation_progress",
            self._progress(
                runtime,
                character["name"],
                "aquecendo_modelo" if not runtime.generation_latencies else "gerando_argumentos",
                status_message=generation_wait_message(),
                current_character_id=speaker_id,
            ),
        )
        started = time.perf_counter()
        raw = await self._ollama_chat(
            model=str(session["model"]), messages=prompt, schema=SPEECH_JSON_SCHEMA, options=options
        )
        latency = time.perf_counter() - started
        result = self.validator.validate(
            raw,
            speaker_name=character["name"],
            participant_names=participant_names,
            recent_speeches=[turn["speech"] for turn in turns[-12:]],
            personality_markers=character.get("lexical_markers", []),
            is_opening_turn=is_opening_turn,
        )
        self._apply_rhetorical_validation(
            result,
            rhetorical,
            is_opening_turn=is_opening_turn,
        )
        repaired = result.repaired
        notes = list(result.errors)
        generated_from_rescue: Any | None = None
        divergent_rescue_attempted = False

        async def local_continuation(reason: str) -> GeneratedSpeech | None:
            """Airbag anti-loop: mantém o diálogo andando quando o modelo trava.

            Esta rota não substitui o modelo em condições normais. Ela entra
            somente depois de uma falha/repetição persistente e ainda passa
            pelas barreiras finais de duplicidade e polaridade antes de virar
            turno real.
            """
            topic = str(session["topic"])
            terms = topic_terms(topic)
            if not terms:
                terms = [
                    word
                    for word in topic.replace("?", " ").split()
                    if len(word) > 3
                ][:4]
            focus = topic_focus(topic)
            secondary = terms[2] if len(terms) >= 3 else (terms[-1] if terms else "essa ideia")
            marker_values = [
                str(marker).strip()
                for marker in character.get("lexical_markers", [])
                if str(marker).strip()
            ]
            marker = marker_values[0] if marker_values else "clareza"
            concepts = [
                str(item).strip()
                for item in character.get("preferred_concepts", [])
                if str(item).strip()
            ]
            concept = concepts[0] if concepts else secondary
            persona_images = {
                "satanas": ("acusação", "quem lucra com a virtude encenada"),
                "jesus-cristo": ("próximo ferido", "quem é tratado como descartável"),
                "buda": ("apego", "onde a mente fabrica sofrimento"),
                "exu": ("encruzilhada", "qual caminho cobra seu preço"),
                "platao": ("caverna", "qual aparência governa a cidade"),
                "socrates": ("definição", "que premissa ainda não foi examinada"),
                "maome": ("comunidade", "que justiça protege o fraco"),
                "atena": ("estratégia", "qual risco a prudência antecipa"),
                "friedrich-nietzsche": ("genealogia", "que ressentimento se disfarça de valor"),
                "albert-einstein": ("observador", "que relação permanece invariável"),
                "alan-turing": ("teste", "qual critério muda o resultado"),
            }
            image, test = persona_images.get(
                speaker_id,
                (concept, "qual consequência concreta aparece"),
            )
            interlocutor_names = [name for name in participant_names if name != character["name"]]
            interlocutor = (
                catalog.get(last_speaker, {}).get("name")
                if last_speaker and last_speaker in catalog and catalog[last_speaker]["name"] != character["name"]
                else (interlocutor_names[0] if interlocutor_names else "")
            )
            recent_speeches = [str(turn["speech"]) for turn in turns[-12:]]
            prefix = f"{interlocutor}, " if interlocutor and not is_opening_turn else ""

            if is_opening_turn:
                templates = {
                    "pergunta": [
                        f"Em {focus}, que evidência concreta mostra {test} antes de aceitar a tese?",
                        f"Que definição de {focus} separa aparência, interesse e consequência verificável?",
                    ],
                    "provocacao": [
                        f"{focus.capitalize()} não deve virar slogan: a {image} precisa revelar quem ganha, quem perde e qual custo fica oculto.",
                    ],
                    "discordancia": [
                        f"Contesto a resposta fácil sobre {focus}; sem {concept}, a {image} vira máscara para evitar a pergunta central.",
                    ],
                    "concordancia": [
                        f"{focus.capitalize()} merece acolhida parcial, desde que {marker} mostre efeito concreto e não apenas intenção bonita.",
                    ],
                    "sintese": [
                        f"Em síntese, {focus} exige duas coisas: reconhecer a {image} e medir sua consequência concreta.",
                    ],
                    "nuance": [
                        f"{focus.capitalize()} pede distinção: uma coisa é a intenção declarada, outra é o efeito que a {image} revela.",
                    ],
                }
            else:
                templates = {
                    "pergunta": [
                        f"{prefix}em {focus}, que evidência mostra {test} sem repetir a conclusão?",
                        f"{prefix}que definição de {focus} muda a consequência prática do argumento?",
                    ],
                    "provocacao": [
                        f"{prefix}a resposta fácil sobre {focus} esconde o custo: a {image} mostra quem se beneficia da narrativa.",
                        f"{prefix}o incômodo é este: {focus} sem {concept} vira frase forte e pouca responsabilidade real.",
                    ],
                    "discordancia": [
                        f"{prefix}contesto essa rota: {focus} não se sustenta sem mostrar onde {concept} altera a consequência.",
                        f"{prefix}não aceito reduzir {focus} a consenso; a {image} ainda deixa uma tensão sem resposta.",
                    ],
                    "concordancia": [
                        f"{prefix}aceito esse limite, mas {focus} ainda precisa de {concept} para não virar afirmação vazia.",
                        f"{prefix}aceito parte da premissa: {focus} ganha força quando a {image} mostra efeito concreto.",
                    ],
                    "sintese": [
                        f"{prefix}em síntese, {focus} não pede vencedor; pede uma distinção que preserve a tensão e avance a ideia.",
                        f"{prefix}a síntese possível é estreita: {focus} vale quando {concept} impede fuga e repetição.",
                    ],
                    "nuance": [
                        f"{prefix}faço uma ressalva: {focus} muda de sentido quando sai da intenção e entra na consequência.",
                        f"{prefix}a {image} ajuda a separar motivo, efeito e responsabilidade antes de concluir sobre {focus}.",
                    ],
                }
            candidate_texts = templates.get(rhetorical.movement, templates["nuance"])
            keywords = list(dict.fromkeys([*terms[:3], marker, concept]))[:5]
            references = [interlocutor] if interlocutor and not is_opening_turn else []
            addressed_turn_id = str(turns[-1]["id"]) if turns and not is_opening_turn else None

            for speech in candidate_texts:
                speech = " ".join(speech.split()).strip()
                if len(speech) > 260:
                    speech = speech[:257].rsplit(" ", 1)[0].rstrip(" ,;:") + "."
                if self.rhetorical_policy.speech_conflict(
                    rhetorical,
                    speech,
                    is_opening_turn=is_opening_turn,
                ):
                    continue
                if is_opening_turn and has_false_opening_anchor(speech, participant_names):
                    continue
                if is_near_duplicate(speech, recent_speeches, self.validator.similarity_threshold):
                    continue
                self.logger.warning(
                    "Continuação local anti-loop usada session=%s reason=%s movement=%s",
                    runtime.session_id,
                    reason,
                    rhetorical.movement,
                )
                await self.events.emit(
                    runtime.session_id,
                    "warning",
                    {
                        "code": "LOCAL_CONTINUATION_FALLBACK",
                        "message": f"{character['name']} consolidou uma fala de continuidade para evitar travamento.",
                    },
                )
                notes.append(f"continuação local anti-loop: {reason}")
                return GeneratedSpeech(
                    speech=speech,
                    stance=Stance(rhetorical.movement),
                    references=references,
                    addressed_turn_id=addressed_turn_id,
                    keywords=keywords,
                )
            return None

        async def divergent_rescue(reason: str, details: str = "") -> Any | None:
            nonlocal divergent_rescue_attempted
            divergent_rescue_attempted = True
            forbidden_speeches = [str(turn["speech"]) for turn in turns[-12:]]
            marker_values = [
                str(marker).strip()
                for marker in character.get("lexical_markers", [])
                if str(marker).strip()
            ]
            marker_hint = ", ".join(marker_values[:4]) or "um termo caracteristico"
            term_hint = ", ".join(topic_terms(str(session["topic"]))) or str(session["topic"])[:120]
            interlocutor_names = [name for name in participant_names if name != character["name"]]
            interlocutor_hint = ", ".join(interlocutor_names[:4]) or "outro participante"
            recent_anchor = (
                str(turns[-1]["speech"])[:220]
                if turns and not is_opening_turn
                else str(session["topic"])[:220]
            )
            compact_forbidden = "\n".join(
                f"- {speech[:220]}" for speech in forbidden_speeches[-6:]
            )
            if is_opening_turn and not forbidden_speeches:
                rescue_instruction = (
                    "TENTATIVA DE ABERTURA COM FOCO AUTORAL.\n"
                    f"Motivo do descarte: {reason}.\n"
                    + (f"Detalhes: {details}\n" if details else "")
                    + f"Personagem: {character['name']}.\n"
                    f"Tema original do usuario: {session['topic']}.\n"
                    f"Termos ancora do tema: {term_hint}.\n"
                    f"Essencia do personagem: {character.get('agent_prompt', '')}\n"
                    f"Lexico/metodo a preservar: {marker_hint}.\n"
                    "Este e o primeiro turno: responda diretamente a ideia, duvida ou proposicao central do usuario. "
                    "Nao concorde, nao discorde de participante anterior e nao cite falas passadas. "
                    "Use pelo menos um termo do tema ou uma variacao proxima. "
                    "Escreva uma fala curta, concreta, com uma ideia central, voz do personagem e pontuacao final. "
                    "Retorne exclusivamente um objeto JSON completo no schema pedido, sem Markdown, "
                    "sem bloco Thinking e sem explicacao do raciocinio."
                )
            else:
                rescue_instruction = (
                    "TENTATIVA DE EMERGENCIA DIVERGENTE.\n"
                    f"Motivo do descarte: {reason}.\n"
                    + (f"Detalhes: {details}\n" if details else "")
                    + f"Personagem: {character['name']}.\n"
                    f"Tema original do usuario: {session['topic']}.\n"
                    f"Termos ancora do tema: {term_hint}.\n"
                    f"Interlocutores que podem ser mencionados: {interlocutor_hint}.\n"
                    f"Argumento ou tema a responder agora: {recent_anchor}.\n"
                    f"Movimento retorico esperado: {rhetorical.movement}.\n"
                    f"Essencia do personagem: {character.get('agent_prompt', '')}\n"
                    f"Lexico/metodo a preservar: {marker_hint}.\n"
                    "O modelo entrou em repeticao, formato invalido ou resposta fraca. "
                    "Nao tente corrigir a resposta anterior; produza uma nova fala. "
                    "Mantenha foco na ideia central do usuario, responda tambem ao interlocutor recente "
                    "e mencione explicitamente outro personagem pelo nome se isso tornar a resposta mais dialogica. "
                    "Mude o eixo da contribuicao: use uma distincao, consequencia, exemplo, objeção ou pergunta "
                    "que ainda nao apareceu, preservando a voz do personagem.\n"
                    "E proibido repetir, parafrasear de perto ou reutilizar cinco palavras consecutivas "
                    "das falas abaixo:\n"
                    f"{compact_forbidden or '- nenhuma fala anterior'}\n"
                    "Retorne exclusivamente um objeto JSON completo no schema pedido, sem Markdown, "
                    "sem bloco Thinking e sem explicacao do raciocinio."
                )
            rescue_prompt = [*prompt, {"role": "user", "content": rescue_instruction}]
            opening_rescue = is_opening_turn and not forbidden_speeches
            rescue_options = {
                **options,
                "temperature": (
                    min(0.9, max(0.65, float(session["temperature"])))
                    if opening_rescue
                    else min(0.98, max(0.75, float(session["temperature"]) + 0.1))
                ),
                "top_p": 0.9 if opening_rescue else 0.93,
                "top_k": 30 if opening_rescue else 40,
                "repeat_penalty": 1.12 if opening_rescue else 1.25,
                "repeat_last_n": 256,
                "num_predict": 130,
                "seed": int((time.time() * 1_000_000) % 2_147_483_647),
            }
            await emit_generation_status(generation_wait_message(), "reformulando_argumento")
            self.logger.warning(
                "Prompt emergencial anti-loop acionado session=%s failures=%s reason=%s",
                runtime.session_id,
                runtime.consecutive_generation_failures,
                reason,
            )
            await self.events.emit(
                runtime.session_id,
                "warning",
                {
                    "code": "MODEL_DIVERGENT_FALLBACK",
                    "message": f"{character['name']} está tentando outro caminho para responder ao tema.",
                },
            )
            rescue_raw = await self._ollama_chat(
                model=str(session["model"]),
                messages=rescue_prompt,
                schema=SPEECH_JSON_SCHEMA,
                options=rescue_options,
            )
            rescue_result = self.validator.validate(
                rescue_raw,
                speaker_name=character["name"],
                participant_names=participant_names,
                recent_speeches=forbidden_speeches,
                personality_markers=character.get("lexical_markers", []),
                is_opening_turn=is_opening_turn,
            )
            self._apply_rhetorical_validation(
                rescue_result,
                rhetorical,
                is_opening_turn=is_opening_turn,
            )
            if rescue_result.valid and rescue_result.value is not None:
                notes.append(f"prompt emergencial anti-loop usado: {reason}")
                return rescue_result.value
            try:
                rescued = self.validator.fallback(
                    rescue_raw,
                    speaker_name=character["name"],
                    participant_names=participant_names,
                    recent_speeches=forbidden_speeches,
                    personality_markers=[] if opening_rescue else marker_values,
                    is_opening_turn=is_opening_turn,
                )
            except ValueError as exc:
                notes.extend(rescue_result.errors)
                self.logger.warning(
                    "Prompt emergencial anti-loop também falhou session=%s reason=%s error=%s",
                    runtime.session_id,
                    reason,
                    exc,
                )
                return None
            notes.append(f"prompt emergencial anti-loop reparado: {reason}")
            return rescued

        async def defer_failure_if_buffering() -> bool:
            if await self._maybe_ready(runtime):
                return True
            session_state = self._require_session(runtime.session_id)["status"]
            metrics = self._metrics(runtime.session_id, runtime)
            tts_backlog = runtime.tts_queue.qsize() + runtime.tts_active
            buffered_or_pending = sum(
                1
                for turn in self.database.get_turns(runtime.session_id)
                if str(turn["status"]) in {"ready", "tts_pending"}
            )
            if buffered_or_pending >= DEGRADED_START_MIN_READY_TURNS:
                await asyncio.sleep(0.05)
                if await self._maybe_ready(runtime):
                    return True
            if (
                session_state == "preparing"
                and metrics["fallback_pressure"]
                and (
                    tts_backlog > 0
                    or buffered_or_pending >= DEGRADED_START_MIN_READY_TURNS
                )
            ):
                self.logger.warning(
                    "Falha de geração adiada para preservar buffer parcial session=%s "
                    "ready_turns=%s pending_or_ready=%s tts_backlog=%s failures=%s",
                    runtime.session_id,
                    metrics["ready_turns"],
                    buffered_or_pending,
                    tts_backlog,
                    runtime.consecutive_generation_failures,
                )
                return True
            return False

        if not result.valid:
            repeated_output = any("repete" in error for error in result.errors)
            personality_failure = any(
                "marcador lexical" in error or "pontuação final" in error
                for error in result.errors
            )
            rhetorical_failure = any("relação retórica" in error for error in result.errors)
            opening_failure = any("primeira fala" in error for error in result.errors)
            content_failure = (
                repeated_output
                or personality_failure
                or rhetorical_failure
                or opening_failure
            )
            rescued = await divergent_rescue(
                "resposta do modelo inválida",
                "; ".join(result.errors),
            )
            if rescued is not None:
                generated_from_rescue = rescued
                repaired = True
            elif content_failure:
                generated_from_rescue = await local_continuation(
                    "prompt emergencial falhou após resposta inválida"
                )
                repaired = generated_from_rescue is not None
            repair_prompt = [*prompt]
            # Reapresentar uma cópia ao modelo pequeno tende a ancorá-lo ainda
            # mais nela. Para erros estruturais, porém, o objeto original ajuda
            # a correção do formato.
            if generated_from_rescue is None and not content_failure:
                repair_prompt.append(
                    {"role": "assistant", "content": self._raw_text(raw)}
                )
            if generated_from_rescue is not None:
                repair_instruction = ""
            elif opening_failure:
                repair_instruction = (
                    "A abertura foi descartada porque fingia responder a uma fala anterior. "
                    "Este é o primeiro turno: responda diretamente ao TEMA_ORIGINAL, sem começar "
                    "por concordância ou discordância, sem citar interlocutor e sem usar expressões "
                    "como 'essa fala' ou 'como foi dito'. Retorne somente o objeto JSON completo."
                )
            elif rhetorical_failure:
                repair_instruction = (
                    "A fala anterior contradiz a relação retórica solicitada: "
                    + "; ".join(error for error in result.errors if "relação retórica" in error)
                    + ". Reescreva a ideia cumprindo o movimento esperado, sem inventar conflito e "
                    "sem copiar o interlocutor. Retorne somente um objeto JSON completo."
                )
            elif repeated_output:
                repair_instruction = (
                    "A fala anterior foi descartada porque copia uma fala recente. "
                    "Crie uma ideia central realmente diferente, guiada pela orientação exclusiva "
                    "deste personagem. Não reutilize uma sequência de cinco palavras da conversa. "
                    "Retorne somente um objeto JSON completo e válido."
                )
            elif personality_failure:
                repair_instruction = (
                    "A fala anterior foi descartada por ser genérica ou incompleta. "
                    "Aplique o FOCO_AUTORAL_OBRIGATORIO, use naturalmente ao menos um termo de "
                    "LÉXICO CARACTERÍSTICO e termine a fala com pontuação. Acrescente uma ideia "
                    "nova em no máximo 220 caracteres. Retorne somente o objeto JSON."
                )
            else:
                repair_instruction = (
                    "A resposta foi inválida: "
                    + "; ".join(result.errors)
                    + ". Retorne outro objeto JSON completo, menor, sem emojis e válido."
                )
            if generated_from_rescue is None:
                repair_prompt.append({"role": "user", "content": repair_instruction})
                repair_options = {
                    **options,
                    "temperature": (
                        min(0.95, max(0.65, float(session["temperature"])))
                        if content_failure
                        else 0.2
                    ),
                    "top_p": 0.9 if content_failure else 0.8,
                    "top_k": 20,
                    "repeat_penalty": 1.3 if content_failure else 1.15,
                    "num_predict": 160,
                }
                retry_raw = await self._ollama_chat(
                    model=str(session["model"]),
                    messages=repair_prompt,
                    schema=SPEECH_JSON_SCHEMA,
                    options=repair_options,
                )
                result = self.validator.validate(
                    retry_raw,
                    speaker_name=character["name"],
                    participant_names=participant_names,
                    recent_speeches=[turn["speech"] for turn in turns[-12:]],
                    personality_markers=character.get("lexical_markers", []),
                    is_opening_turn=is_opening_turn,
                )
                self._apply_rhetorical_validation(
                    result,
                    rhetorical,
                    is_opening_turn=is_opening_turn,
                )
                raw = retry_raw
                repaired = True
                notes.extend(result.errors)
        if generated_from_rescue is not None:
            generated = generated_from_rescue
        elif result.valid and result.value is not None:
            generated = result.value
        else:
            try:
                generated = self.validator.fallback(
                    raw,
                    speaker_name=character["name"],
                    participant_names=participant_names,
                    recent_speeches=[turn["speech"] for turn in turns[-12:]],
                    personality_markers=character.get("lexical_markers", []),
                    is_opening_turn=is_opening_turn,
                )
                repaired = True
            except ValueError as exc:
                runtime.consecutive_generation_failures += 1
                self.logger.warning(
                    "Saída sem fala extraível descartada session=%s failures=%s",
                    runtime.session_id,
                    runtime.consecutive_generation_failures,
                )
                await self.events.emit(
                    runtime.session_id,
                    "warning",
                    {
                        "code": "MODEL_OUTPUT_DISCARDED",
                        "message": "Uma resposta local inválida foi descartada; o conselho tentará novamente.",
                    },
                )
                if runtime.consecutive_generation_failures < 3:
                    rescued = (
                        None
                        if divergent_rescue_attempted
                        else await divergent_rescue(
                            "saída sem fala extraível ou fala repetida",
                            str(exc),
                        )
                    )
                    if rescued is not None:
                        generated = rescued
                        repaired = True
                    else:
                        local = await local_continuation(
                            "fallback do validador falhou antes de três tentativas"
                        )
                        if local is None:
                            await self._maybe_ready(runtime)
                            return
                        generated = local
                        repaired = True
                else:
                    rescued = (
                        None
                        if divergent_rescue_attempted
                        else await divergent_rescue(
                            "saída sem fala extraível ou fala repetida",
                            str(exc),
                        )
                    )
                    if rescued is None:
                        local = await local_continuation(
                            "três respostas consecutivas inválidas ou repetidas"
                        )
                        if local is None:
                            if await defer_failure_if_buffering():
                                return
                            raise ValueError(
                                "O modelo retornou três respostas consecutivas inválidas ou repetidas"
                            ) from exc
                        generated = local
                        repaired = True
                    else:
                        generated = rescued
                        repaired = True
        # Defesa final: qualquer futura rota de reparo ou transformação deve
        # passar por esta barreira antes de persistir texto e agendar o áudio.
        stance_conflict = self.rhetorical_policy.stance_conflict(
            rhetorical,
            str(generated.stance.value if hasattr(generated.stance, "value") else generated.stance),
        )
        speech_conflict = self.rhetorical_policy.speech_conflict(
            rhetorical,
            generated.speech,
            is_opening_turn=is_opening_turn,
        )
        if speech_conflict:
            runtime.consecutive_generation_failures += 1
            self.logger.warning(
                "Polaridade textual incompatível descartada session=%s relation=%s "
                "movement=%s failures=%s",
                runtime.session_id,
                rhetorical.relationship,
                rhetorical.movement,
                runtime.consecutive_generation_failures,
            )
            rescued = (
                None
                if divergent_rescue_attempted
                else await divergent_rescue(
                    "polaridade textual incompatível com a relação retórica",
                    str(speech_conflict),
                )
            )
            if rescued is not None:
                generated = rescued
                repaired = True
                speech_conflict = self.rhetorical_policy.speech_conflict(
                    rhetorical,
                    generated.speech,
                    is_opening_turn=is_opening_turn,
                )
            if speech_conflict:
                local = await local_continuation(
                    "polaridade textual incompatível com a relação retórica"
                )
                if local is not None:
                    generated = local
                    repaired = True
                    speech_conflict = self.rhetorical_policy.speech_conflict(
                        rhetorical,
                        generated.speech,
                        is_opening_turn=is_opening_turn,
                    )
            if speech_conflict:
                if runtime.consecutive_generation_failures < 3:
                    await self._maybe_ready(runtime)
                    return
                if await defer_failure_if_buffering():
                    return
                raise ValueError(
                    "O modelo contrariou a relação retórica em três tentativas consecutivas"
                )
            stance_conflict = self.rhetorical_policy.stance_conflict(
                rhetorical,
                str(generated.stance.value if hasattr(generated.stance, "value") else generated.stance),
            )
        if stance_conflict:
            # Depois de uma tentativa explícita de reparo, trate o rótulo JSON
            # como metadado. Modelos compactos frequentemente repetem
            # ``sintese`` em todos os objetos mesmo quando o texto realiza o
            # movimento pedido. A polaridade textual acima continua sendo a
            # barreira dura; aqui apenas canonizamos o rótulo persistido.
            generated.stance = Stance(rhetorical.movement)
            repaired = True
            notes.append(f"stance canonizado para {rhetorical.movement}")
            self.logger.info(
                "Stance canonizado session=%s relation=%s movement=%s",
                runtime.session_id,
                rhetorical.relationship,
                rhetorical.movement,
            )
        if is_opening_turn and (
            has_false_opening_anchor(generated.speech, participant_names)
            or bool(generated.references)
            or generated.addressed_turn_id is not None
        ):
            runtime.consecutive_generation_failures += 1
            self.logger.warning(
                "Abertura com interlocutor inexistente descartada session=%s failures=%s",
                runtime.session_id,
                runtime.consecutive_generation_failures,
            )
            local = await local_continuation(
                "primeira fala simulou interlocutor anterior"
            )
            if local is not None:
                generated = local
                repaired = True
            if is_opening_turn and (
                has_false_opening_anchor(generated.speech, participant_names)
                or bool(generated.references)
                or generated.addressed_turn_id is not None
            ):
                if runtime.consecutive_generation_failures < 3:
                    await self._maybe_ready(runtime)
                    return
                raise ValueError(
                    "O modelo simulou um interlocutor anterior em três aberturas consecutivas"
                )
        if is_near_duplicate(generated.speech, [turn["speech"] for turn in turns[-12:]]):
            runtime.consecutive_generation_failures += 1
            self.logger.warning(
                "Fala repetida descartada antes do TTS session=%s failures=%s",
                runtime.session_id,
                runtime.consecutive_generation_failures,
            )
            await self.events.emit(
                runtime.session_id,
                "warning",
                {
                    "code": "REPEATED_SPEECH_DISCARDED",
                    "message": "Uma fala repetida foi descartada; o conselho formulará outra ideia.",
                },
            )
            rescued = (
                None
                if divergent_rescue_attempted
                else await divergent_rescue(
                    "fala repetida antes do TTS",
                    str(generated.speech),
                )
            )
            if rescued is not None:
                generated = rescued
                repaired = True
            if is_near_duplicate(generated.speech, [turn["speech"] for turn in turns[-12:]]):
                local = await local_continuation("fala repetida antes do TTS")
                if local is not None:
                    generated = local
                    repaired = True
            if is_near_duplicate(generated.speech, [turn["speech"] for turn in turns[-12:]]):
                if runtime.consecutive_generation_failures < 3:
                    await self._maybe_ready(runtime)
                    return
                if await defer_failure_if_buffering():
                    return
                raise ValueError("O modelo repetiu falas em três tentativas consecutivas")
        runtime.consecutive_generation_failures = 0
        latency = time.perf_counter() - started
        runtime.generation_latencies.append(latency)
        if epoch != runtime.epoch or runtime.stopping.is_set():
            return
        all_turns = self.database.get_turns(runtime.session_id, include_discarded=True)
        turn_number = max((int(turn["turn_number"]) for turn in all_turns), default=0) + 1
        turn_id = str(uuid.uuid4())
        spoken_text = self._sanitize_speech(generated.speech)
        turn = {
            "id": turn_id,
            "session_id": runtime.session_id,
            "turn_number": turn_number,
            "speaker_id": speaker_id,
            "speech": generated.speech,
            "spoken_text": spoken_text,
            "stance": str(generated.stance.value if hasattr(generated.stance, "value") else generated.stance),
            "references_json": json.dumps(generated.references, ensure_ascii=False),
            "addressed_turn_id": generated.addressed_turn_id,
            "keywords_json": json.dumps(generated.keywords, ensure_ascii=False),
            "status": "tts_pending",
            "generation_ms": round(latency * 1000),
            "tts_ms": 0,
            "audio_duration_ms": 0,
            "audio_path": None,
            "created_at": utc_now(),
            "was_repaired": int(repaired),
            "validation_notes": "; ".join(notes)[:1000],
        }
        self.database.insert_turn(turn)
        if repaired:
            runtime.repaired_count += 1
            self.logger.warning("Saída reparada session=%s turn=%s", runtime.session_id, turn_number)
        await runtime.tts_queue.put({"turn": turn, "character": character, "epoch": epoch})
        await self.events.emit(
            runtime.session_id,
            "preparation_progress",
            self._progress(
                runtime,
                character["name"],
                "raciocinando",
                status_message=f"{character['name']} está raciocinando...",
                current_character_id=speaker_id,
            ),
        )

    async def _tts_worker(self, runtime: SessionRuntime, worker_number: int) -> None:
        try:
            while not runtime.stopping.is_set():
                task = await runtime.tts_queue.get()
                turn = task["turn"]
                runtime.tts_active += 1
                try:
                    current = self.database.get_turn(runtime.session_id, turn["id"])
                    if task["epoch"] != runtime.epoch or not current or current["status"] == "discarded":
                        continue
                    destination = self.settings.audio_dir / runtime.session_id / f"{turn['id']}.wav"
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    started = time.perf_counter()
                    result = await self.tts.generate_wav(
                        turn["spoken_text"], destination, task["character"]["tts"]
                    )
                    elapsed = time.perf_counter() - started
                    duration = self._tts_duration(destination, result)
                    if task["epoch"] != runtime.epoch:
                        destination.unlink(missing_ok=True)
                        continue
                    runtime.tts_latencies.append(elapsed)
                    runtime.audio_durations.append(duration)
                    self.database.update_turn(
                        turn["id"],
                        status="ready",
                        tts_ms=round(elapsed * 1000),
                        audio_duration_ms=round(duration * 1000),
                        audio_path=str(destination),
                    )
                    await self._publish_ready_in_order(runtime)
                    await self._maybe_ready(runtime)
                    metrics = self._metrics(runtime.session_id, runtime)
                    recovery_ready_seconds = max(
                        float(metrics["low_water_seconds"]),
                        min(
                            float(metrics["target_seconds"]),
                            float(metrics["ewma_generation_seconds"]) * 0.6,
                        ),
                    )
                    if (
                        runtime.starved
                        and metrics["ready_turns"] >= 1
                        and metrics["ready_seconds"] >= recovery_ready_seconds
                    ):
                        runtime.starved = False
                        await self.events.emit(
                            runtime.session_id,
                            "playback_command",
                            {"command": "resume", "reason": "raciocinio_recuperado"},
                        )
                finally:
                    runtime.tts_active = max(0, runtime.tts_active - 1)
                    runtime.tts_queue.task_done()
                    runtime.wake.set()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._runtime_error(runtime, exc)

    async def _maybe_ready(self, runtime: SessionRuntime) -> bool:
        session = self._require_session(runtime.session_id)
        metrics = self._metrics(runtime.session_id, runtime)
        await self.events.emit(
            runtime.session_id,
            "preparation_progress",
            self._progress(runtime, None, "calculando_margem"),
        )
        if (
            session["status"] == "preparing"
            and (
                (
                    metrics["ready_turns"] >= metrics["minimum_ready_turns"]
                    and metrics["ready_seconds"] >= metrics["target_seconds"]
                )
                or metrics["degraded_start_available"]
            )
        ):
            self._transition(runtime.session_id, "ready")
            await self.events.emit(
                runtime.session_id,
                "session_state",
                {"status": "ready", "buffer": metrics},
            )
            return True
        return False

    async def _publish_ready_in_order(self, runtime: SessionRuntime) -> None:
        async with runtime.lock:
            for turn in self.database.get_turns(runtime.session_id):
                status = str(turn["status"])
                if status in {"played", "playing"}:
                    continue
                if status != "ready":
                    break
                turn_id = str(turn["id"])
                if turn_id in runtime.published_ready_ids:
                    continue
                ready = self._turn_dict(turn)
                runtime.published_ready_ids.add(turn_id)
                await runtime.ready_playback_queue.put(ready)
                await self.events.emit(runtime.session_id, "turn_ready", ready)

    async def _generate_summary(self, runtime: SessionRuntime) -> None:
        try:
            session = self._require_session(runtime.session_id)
            all_turns = self.database.get_turns(runtime.session_id)
            turns = all_turns[-30:]
            if not all_turns:
                return
            existing = self._json_object(session.get("summary_json"))
            prompt = [
                {
                    "role": "system",
                    "content": "Resuma factualmente o diálogo em português. Preserve divergências, não introduza ideias e retorne somente o JSON solicitado.",
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "topic": session["topic"],
                            "previous_summary": existing,
                            "turns": self._compact_turns_for_model(turns),
                        },
                        ensure_ascii=False,
                        default=str,
                    ),
                },
            ]
            raw = await self._ollama_chat(
                model=str(session["model"]),
                messages=prompt,
                schema=SUMMARY_SCHEMA,
                options=self.settings.summary_options,
            )
            summary = self._json_from_response(raw)
            if all(key in summary for key in SUMMARY_SCHEMA["required"]):
                self.database.update_session(
                    runtime.session_id, summary_json=json.dumps(summary, ensure_ascii=False)
                )
                runtime.last_summary_turn = len(all_turns)
                runtime.last_summary_at = utc_now()
                await self.events.emit(runtime.session_id, "summary_updated", summary)
        except Exception as exc:
            self.logger.warning("Resumo adiado session=%s error=%s", runtime.session_id, exc)
        finally:
            runtime.summary_pending = False

    async def _turn_started(self, session_id: str, turn_id: str) -> None:
        turn = self.database.get_turn(session_id, turn_id)
        if not turn or turn["status"] not in {"ready", "playing"}:
            return
        self.database.update_turn(turn_id, status="playing", played_at=utc_now())
        self.database.update_session(session_id, current_turn=int(turn["turn_number"]))
        await self.events.emit(session_id, "turn_updated", {**self._turn_dict(turn), "status": "playing"})
        runtime = self.runtimes.get(session_id)
        if runtime:
            runtime.wake.set()

    async def _turn_finished(self, session_id: str, turn_id: str) -> None:
        turn = self.database.get_turn(session_id, turn_id)
        if not turn or turn["status"] == "played":
            return
        if turn["status"] not in {"playing", "ready"}:
            return
        self.database.update_turn(turn_id, status="played", finished_at=utc_now())
        await self.events.emit(session_id, "turn_updated", {**self._turn_dict(turn), "status": "played"})
        session = self._require_session(session_id)
        played = [item for item in self.database.get_turns(session_id) if item["status"] == "played"]
        runtime = self.runtimes.get(session_id)
        if runtime:
            runtime.wake.set()
        if len(played) >= int(session["max_turns"]):
            if runtime:
                runtime.stopping.set()
                await self._cancel_runtime(runtime, current_task=asyncio.current_task())
            self.database.update_session(session_id, status="stopping")
            await self._finalize(session_id)
        else:
            metrics = self._metrics(session_id, runtime)
            if metrics["ready_turns"] == 0 and session["status"] == "running":
                if runtime:
                    runtime.starved = True
                self.logger.warning("buffer_starvation session=%s", session_id)
                await self.events.emit(
                    session_id,
                    "warning",
                    {
                        "code": "BUFFER_STARVATION",
                        "message": "O raciocínio continua em segundo plano.",
                    },
                )
                await self.events.emit(
                    session_id,
                    "playback_command",
                    {"command": "wait", "message": "O raciocínio continua em segundo plano."},
                )

    async def _finalize(self, session_id: str) -> None:
        runtime = self.runtimes.get(session_id)
        if runtime and runtime.finalize_started:
            return
        if runtime:
            runtime.finalize_started = True
        session = self._require_session(session_id)
        summary = self._json_object(session.get("summary_json"))
        final = fallback_final(summary)
        turns = self.database.get_turns(session_id)
        try:
            if not turns:
                raise ValueError("Sessão sem falas; síntese local suficiente")
            raw = await self._ollama_chat(
                model=str(session["model"]),
                messages=[
                    {
                        "role": "system",
                        "content": "Sintetize somente o debate ocorrido, sem declarar vencedor ou fazer ranking. Retorne exclusivamente JSON.",
                    },
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "topic": session["topic"],
                                "summary": summary,
                                "recent_turns": self._compact_turns_for_model(turns[-24:]),
                                "interventions": self._compact_interventions_for_model(
                                    self.database.get_interventions(session_id)
                                ),
                            },
                            ensure_ascii=False,
                            default=str,
                        ),
                    },
                ],
                schema=FINAL_SCHEMA,
                options=self.settings.summary_options,
            )
            candidate = self._json_from_response(raw)
            if all(key in candidate for key in FINAL_SCHEMA["required"]):
                final = candidate
        except Exception as exc:
            self.logger.warning("Síntese final usou fallback session=%s error=%s", session_id, exc)
        self.database.update_session(
            session_id,
            status="completed",
            completed_at=utc_now(),
            final_synthesis=json.dumps(final, ensure_ascii=False),
        )
        self._export_markdown(session_id)
        await self.events.emit(session_id, "session_completed", {"synthesis": final})
        await self.events.emit(session_id, "session_state", {"status": "completed"})
        self.logger.info("Sessão concluída session=%s", session_id)

    async def _verify_integrations(self, model: str) -> None:
        try:
            health = await self.ollama.health()
        except Exception as exc:
            raise IntegrationUnavailable("O Ollama local não está acessível.") from exc
        available = health.get("available", health.get("connected", False)) if isinstance(health, dict) else bool(health)
        if not available:
            error = IntegrationUnavailable("O Ollama local não está acessível.")
            error.code = "OLLAMA_UNAVAILABLE"
            raise error
        try:
            models = await self.ollama.list_models()
        except Exception:
            models = health.get("models", []) if isinstance(health, dict) else []
        names = self._model_names(models)
        if names and model not in names:
            error = IntegrationUnavailable(f"O modelo '{model}' não está instalado no Ollama.")
            error.code = "MODEL_NOT_FOUND"
            raise error
        try:
            detection = await self.tts.detect()
        except Exception as exc:
            error = IntegrationUnavailable("O eSpeak NG não foi detectado.")
            error.code = "TTS_UNAVAILABLE"
            raise error from exc
        detected = (
            detection.get("available", detection.get("detected", False))
            if isinstance(detection, dict)
            else bool(getattr(detection, "available", detection))
        )
        if not detected:
            error = IntegrationUnavailable("O eSpeak NG não foi detectado.")
            error.code = "TTS_UNAVAILABLE"
            raise error

    def _new_runtime(self, session_id: str) -> SessionRuntime:
        ids = self.database.get_session_character_ids(session_id)
        catalog = self._session_catalog(session_id)
        weights = {item: float(catalog[item].get("participation_weight", 1)) for item in ids}
        try:
            scheduler = SpeakerScheduler(ids, seed=session_id, participation_weights=weights)
        except TypeError:
            try:
                scheduler = SpeakerScheduler(ids, session_id=session_id, participation_weights=weights)
            except TypeError:
                scheduler = SpeakerScheduler(ids, session_id)
        runtime = SessionRuntime(session_id=session_id, scheduler=scheduler)
        existing = self.database.get_turns(session_id)
        history = [str(turn["speaker_id"]) for turn in existing]
        if history and hasattr(scheduler, "restore"):
            counts: dict[str, int] = {}
            for speaker in history:
                counts[speaker] = counts.get(speaker, 0) + 1
            scheduler.restore(
                {
                    "round": len(history) // max(1, len(ids)),
                    "position": len(history) % max(1, len(ids)),
                    "last_speaker": history[-1],
                    "counts": counts,
                    "pending_round": [],
                    "history": history,
                }
            )
        else:
            for turn in existing:
                self._scheduler_record(scheduler, str(turn["speaker_id"]))
        return runtime

    def _next_speaker(self, runtime: SessionRuntime, *, intervention: bool) -> str:
        scheduler = runtime.scheduler
        for name in ("next_speaker", "next"):
            method = getattr(scheduler, name, None)
            if not method:
                continue
            for kwargs in (
                {"after_intervention": intervention},
                {"intervention": intervention},
                {},
            ):
                try:
                    value = method(**kwargs)
                    if isinstance(value, tuple):
                        value = value[0]
                    return str(value)
                except TypeError:
                    continue
        raise RuntimeError("SpeakerScheduler não oferece next_speaker")

    @staticmethod
    def _scheduler_record(scheduler: Any, speaker_id: str) -> None:
        for name in ("record_speaker", "record", "register_turn"):
            method = getattr(scheduler, name, None)
            if method:
                try:
                    method(speaker_id)
                except TypeError:
                    pass
                return

    async def _ollama_chat(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        options: dict[str, Any],
    ) -> Any:
        try:
            result = await self.ollama.chat(
                model=model, messages=messages, schema=schema, options=options
            )
        except TypeError:
            result = await self.ollama.chat(
                model=model, messages=messages, format=schema, options=options
            )
        if isinstance(result, dict) and isinstance(result.get("message"), dict):
            content = result["message"].get("content")
            return content if isinstance(content, str) else result
        return result

    def _metrics(
        self,
        session_id: str,
        runtime: SessionRuntime | None,
        *,
        session: dict[str, Any] | None = None,
        turns: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        session = session or self._require_session(session_id)
        turns = turns if turns is not None else self.database.get_turns(session_id)
        ready: list[dict[str, Any]] = []
        for turn in turns:
            if turn["status"] in {"played", "playing"}:
                continue
            if turn["status"] != "ready":
                break
            ready.append(turn)
        ready_seconds = sum(int(turn.get("audio_duration_ms") or 0) for turn in ready) / 1000
        policy = BUFFER_POLICIES.get(str(session["buffer_mode"]), BUFFER_POLICIES["equilibrado"])
        latencies = list(runtime.generation_latencies) if runtime else []
        ewma = 0.0
        for value in latencies:
            ewma = value if ewma == 0 else 0.25 * value + 0.75 * ewma
        target = min(90.0, max(policy.minimum_seconds, ewma * policy.latency_multiplier))
        p95 = 0.0
        if latencies:
            ordered = sorted(latencies)
            p95 = ordered[min(len(ordered) - 1, max(0, round(0.95 * len(ordered)) - 1))]
        low_water = ready_seconds < max(policy.minimum_seconds * 0.45, target * 0.4)
        average_audio = ready_seconds / len(ready) if ready else 0.0
        minimum_ready_turns = adaptive_minimum_ready_turns(
            policy.minimum_ready_turns,
            ready_turns=len(ready),
            ready_seconds=ready_seconds,
            target_seconds=target,
            average_audio_seconds=average_audio,
            ewma_generation_seconds=ewma,
        )
        repaired_failures = runtime.repaired_count if runtime else 0
        consecutive_failures = runtime.consecutive_generation_failures if runtime else 0
        fallback_pressure = (
            repaired_failures >= DEGRADED_START_REPAIRED_THRESHOLD
            or consecutive_failures >= DEGRADED_START_FAILURE_THRESHOLD
        )
        strong_turn_margin = len(ready) >= max(
            policy.minimum_ready_turns + DEGRADED_START_MIN_READY_TURNS,
            DEGRADED_START_MIN_READY_TURNS,
        )
        degraded_start_available = (
            fallback_pressure
            and len(ready) >= DEGRADED_START_MIN_READY_TURNS
            and (
                ready_seconds >= max(
                    policy.minimum_seconds,
                    min(target, max(ewma * 1.25, average_audio * DEGRADED_START_MIN_READY_TURNS)),
                )
                or strong_turn_margin
                or len(turns) >= int(session["max_turns"])
            )
        )
        return {
            "ready_turns": len(ready),
            "ready_seconds": round(ready_seconds, 2),
            "generating_turns": int(runtime.generation_active) if runtime else 0,
            "awaiting_tts": runtime.tts_queue.qsize() if runtime else 0,
            "target_seconds": round(target, 2),
            "low_water_seconds": round(max(policy.minimum_seconds * 0.45, target * 0.4), 2),
            "high_water_seconds": round(target * 2.0, 2),
            "minimum_ready_turns": minimum_ready_turns,
            "configured_minimum_ready_turns": policy.minimum_ready_turns,
            "adaptive_start": minimum_ready_turns < policy.minimum_ready_turns,
            "degraded_start_available": degraded_start_available,
            "fallback_pressure": fallback_pressure,
            "consecutive_generation_failures": consecutive_failures,
            "ewma_generation_seconds": round(ewma, 2),
            "p95_generation_seconds": round(p95, 2),
            "average_tts_seconds": round(statistics.fmean(runtime.tts_latencies), 2) if runtime and runtime.tts_latencies else 0,
            "average_audio_seconds": round(statistics.fmean(runtime.audio_durations), 2) if runtime and runtime.audio_durations else 0,
            "recovery_mode": bool(low_water and session["status"] in {"running", "paused"}),
            "next_agent": runtime.next_speaker if runtime else None,
            "repaired_failures": repaired_failures,
            "last_summary_at": runtime.last_summary_at if runtime else None,
            "estimated_context_tokens": self._estimate_context_tokens(session, turns),
            "low_resource_mode": self.low_resource_mode,
            "tts_workers": self.tts_worker_count,
        }

    async def _emit_metrics(
        self,
        runtime: SessionRuntime,
        metrics: dict[str, Any] | None = None,
    ) -> None:
        now = time.monotonic()
        minimum_interval = 1.0 if self.low_resource_mode else 0.5
        if now - runtime.last_metrics_emit < minimum_interval:
            return
        runtime.last_metrics_emit = now
        await self.events.emit(
            runtime.session_id,
            "buffer_metrics",
            metrics or self._metrics(runtime.session_id, runtime),
        )

    def _progress(
        self,
        runtime: SessionRuntime,
        participant: str | None,
        stage: str,
        *,
        status_message: str | None = None,
        current_character_id: str | None = None,
    ) -> dict[str, Any]:
        metrics = self._metrics(runtime.session_id, runtime)
        return {
            "stage": stage,
            "ready_turns": metrics["ready_turns"],
            "ready_seconds": metrics["ready_seconds"],
            "target_seconds": metrics["target_seconds"],
            "minimum_ready_turns": metrics["minimum_ready_turns"],
            "configured_minimum_ready_turns": metrics["configured_minimum_ready_turns"],
            "adaptive_start": metrics["adaptive_start"],
            "degraded_start_available": metrics["degraded_start_available"],
            "fallback_pressure": metrics["fallback_pressure"],
            "average_generation_seconds": metrics["ewma_generation_seconds"],
            "current_participant": participant,
            "current_character_id": current_character_id,
            "status_message": status_message,
        }

    async def _runtime_error(self, runtime: SessionRuntime, exc: Exception) -> None:
        if runtime.stopping.is_set():
            return
        runtime.stopping.set()
        message = str(exc)[:500] or exc.__class__.__name__
        self.database.update_session(runtime.session_id, status="error", error_message=message)
        self.logger.exception("Falha no runtime session=%s", runtime.session_id)
        await self.events.emit(
            runtime.session_id,
            "error",
            {"code": getattr(exc, "code", "SESSION_RUNTIME_ERROR"), "message": message},
        )
        await self.events.emit(runtime.session_id, "session_state", {"status": "error"})

    async def _cancel_runtime(
        self, runtime: SessionRuntime, current_task: asyncio.Task[Any] | None = None
    ) -> None:
        runtime.stopping.set()
        runtime.wake.set()
        tasks = [task for task in runtime.tasks if task is not current_task and not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _transition(self, session_id: str, target: str, **extra: Any) -> None:
        session = self._require_session(session_id)
        current = str(session["status"])
        if current == target:
            return
        if not can_transition(current, target):
            raise InvalidSessionState(f"Transição inválida: {current} → {target}.")
        self.database.update_session(session_id, status=target, **extra)
        self.logger.info("Estado da sessão session=%s %s->%s", session_id, current, target)

    def _require_session(self, session_id: str) -> dict[str, Any]:
        session = self.database.get_session(session_id)
        if not session:
            raise SessionNotFound("Sessão não encontrada.")
        return session

    def _snapshot_sync(self, session_id: str) -> dict[str, Any]:
        session = self._require_session(session_id)
        ids = self.database.get_session_character_ids(session_id)
        catalog = self._session_catalog(session_id)
        return {
            **self._session_dict(session),
            "character_ids": ids,
            "participants": [catalog[item] for item in ids if item in catalog],
            "turns": [self._turn_dict(item) for item in self.database.get_turns(session_id)],
            "interventions": self.database.get_interventions(session_id),
            "buffer": self._metrics(session_id, self.runtimes.get(session_id)),
        }

    def _session_dict(self, session: dict[str, Any]) -> dict[str, Any]:
        result = dict(session)
        result["auto_tts"] = bool(result.get("auto_tts"))
        result["summary"] = self._json_object(result.pop("summary_json", "{}"))
        result["settings"] = self._json_object(result.pop("settings_json", "{}"))
        result["settings"].pop("character_snapshots", None)
        raw_final = result.get("final_synthesis")
        if raw_final:
            result["final_synthesis"] = self._json_object(raw_final)
        return result

    @staticmethod
    def _turn_dict(turn: dict[str, Any]) -> dict[str, Any]:
        result = dict(turn)
        result["references"] = DialogueEngine._json_array(result.pop("references_json", "[]"))
        result["keywords"] = DialogueEngine._json_array(result.pop("keywords_json", "[]"))
        result["was_repaired"] = bool(result.get("was_repaired"))
        result.pop("audio_path", None)
        if result.get("status") in {"ready", "playing", "played"}:
            result["audio_url"] = f"/api/sessions/{result['session_id']}/audio/{result['id']}"
        return result

    def _export_markdown(self, session_id: str) -> Path:
        session = self._require_session(session_id)
        catalog = self._session_catalog(session_id)
        characters = [
            catalog.get(item, {"id": item, "name": item, "short_description": ""})
            for item in self.database.get_session_character_ids(session_id)
        ]
        return self.exporter.export(
            self.settings.sessions_dir / f"{session_id}.md",
            session,
            characters,
            self.database.get_turns(session_id),
            self.database.get_interventions(session_id),
        )

    def _sanitize_speech(self, text: str) -> str:
        for name in ("sanitize_for_speech", "sanitize_text"):
            method = getattr(self.tts, name, None)
            if method:
                return str(method(text))
        return text

    def _tts_duration(self, path: Path, result: Any) -> float:
        if isinstance(result, (int, float)) and result > 0:
            return float(result)
        if isinstance(result, dict):
            for key in ("duration", "duration_seconds"):
                if isinstance(result.get(key), (int, float)):
                    return float(result[key])
        for name in ("wav_duration", "get_wav_duration", "duration"):
            method = getattr(self.tts, name, None)
            if method:
                return float(method(path))
        raise RuntimeError("Não foi possível calcular a duração do WAV")

    def _safe_audio_unlink(self, path: Path) -> None:
        try:
            resolved = path.resolve()
            if resolved.is_relative_to(self.settings.audio_dir.resolve()):
                resolved.unlink(missing_ok=True)
        except OSError:
            pass

    def _estimated_context_tokens(self, session_id: str) -> int:
        session = self._require_session(session_id)
        turns = self.database.get_turns(session_id)
        return self._estimate_context_tokens(session, turns)

    @staticmethod
    def _estimate_context_tokens(
        session: dict[str, Any], turns: list[dict[str, Any]]
    ) -> int:
        turns = turns[-12:]
        content = str(session.get("topic", "")) + str(session.get("summary_json", ""))
        content += "".join(str(turn.get("speech", "")) for turn in turns)
        return (2 * len(content) + 6) // 7

    def _compact_turns_for_model(
        self, turns: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Keep only conversational evidence needed by summary prompts."""
        return [
            {
                "turn_number": int(turn.get("turn_number") or 0),
                "turn_id": str(turn.get("id") or ""),
                "speaker_id": str(turn.get("speaker_id") or ""),
                "speech": str(turn.get("speech") or ""),
                "stance": str(turn.get("stance") or ""),
                "references": self._json_array(turn.get("references_json")),
                "addressed_turn_id": turn.get("addressed_turn_id"),
                "keywords": self._json_array(turn.get("keywords_json")),
            }
            for turn in turns
        ]

    @staticmethod
    def _compact_interventions_for_model(
        interventions: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        return [
            {
                "content": str(intervention.get("content") or ""),
                "applied_from_turn": int(intervention.get("applied_from_turn") or 0),
            }
            for intervention in interventions
        ]

    def _session_catalog(self, session_id: str) -> dict[str, dict[str, Any]]:
        catalog = {str(item["id"]): item for item in self.characters.list()}
        session = self._require_session(session_id)
        settings = self._json_object(session.get("settings_json"))
        snapshots = settings.get("character_snapshots", [])
        if isinstance(snapshots, list):
            for item in snapshots:
                if isinstance(item, dict) and item.get("id"):
                    character_id = str(item["id"])
                    # Correções de prompt e voz dos personagens padrão devem
                    # valer também ao retomar sessões antigas. Personagens locais
                    # continuam congelados no snapshot da sessão.
                    if character_id.startswith("custom-") or character_id not in catalog:
                        catalog[character_id] = item
        return catalog

    def _summary_from_preserved_turns(
        self, session_id: str, runtime: SessionRuntime
    ) -> dict[str, Any]:
        preserved = [
            turn
            for turn in self.database.get_turns(session_id)
            if turn["status"] in {"played", "playing"}
        ]
        existing = self._json_object(self._require_session(session_id).get("summary_json"))
        existing_is_safe = bool(
            runtime.last_summary_turn and runtime.last_summary_turn <= len(preserved)
        )
        claims: dict[str, str] = {}
        terms: list[str] = []
        for turn in preserved:
            claims[str(turn["speaker_id"])] = str(turn["speech"])
            terms.extend(str(item) for item in self._json_array(turn.get("keywords_json")))
        summary = {
            "thesis": (
                existing.get("thesis", "Memória factual das falas já reproduzidas.")
                if existing_is_safe
                else "Memória factual das falas já reproduzidas."
            ),
            "agreements": list(existing.get("agreements", [])) if existing_is_safe else [],
            "disagreements": list(existing.get("disagreements", [])) if existing_is_safe else [],
            "open_questions": list(existing.get("open_questions", [])) if existing_is_safe else [],
            "claims_by_agent": claims,
            "important_terms": list(dict.fromkeys(terms))[-20:],
            "avoid_repetition": [str(turn["speech"]) for turn in preserved[-12:]],
            "user_interventions": [
                str(item["content"]) for item in self.database.get_interventions(session_id)
            ],
        }
        runtime.last_summary_turn = len(preserved)
        runtime.last_summary_at = utc_now()
        return summary

    @staticmethod
    def _duration_exceeded(session: dict[str, Any]) -> bool:
        if session.get("status") != "running" or not session.get("started_at"):
            return False
        try:
            settings = json.loads(session.get("settings_json") or "{}")
            limit = settings.get("max_duration_minutes")
            started = datetime.fromisoformat(str(session["started_at"]))
        except (json.JSONDecodeError, TypeError, ValueError):
            return False
        if not limit:
            return False
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        return (datetime.now(UTC) - started).total_seconds() >= float(limit) * 60

    @staticmethod
    def _drain_queue(queue: Any) -> None:
        while True:
            try:
                queue.get_nowait()
                queue.task_done()
            except asyncio.QueueEmpty:
                return

    @staticmethod
    def _raw_text(raw: Any) -> str:
        if isinstance(raw, str):
            return raw
        return json.dumps(raw, ensure_ascii=False, default=str)

    @classmethod
    def _json_from_response(cls, raw: Any) -> dict[str, Any]:
        if isinstance(raw, dict):
            if isinstance(raw.get("message"), dict) and "content" in raw["message"]:
                raw = raw["message"]["content"]
            elif "content" in raw:
                raw = raw["content"]
            else:
                return raw
        if isinstance(raw, str):
            return json.loads(raw)
        raise ValueError("Resposta JSON inválida")

    @staticmethod
    def _json_object(raw: Any) -> dict[str, Any]:
        if isinstance(raw, dict):
            return raw
        try:
            parsed = json.loads(raw or "{}")
            return parsed if isinstance(parsed, dict) else {}
        except (json.JSONDecodeError, TypeError):
            return {}

    @staticmethod
    def _json_array(raw: Any) -> list[Any]:
        if isinstance(raw, list):
            return raw
        try:
            parsed = json.loads(raw or "[]")
            return parsed if isinstance(parsed, list) else []
        except (json.JSONDecodeError, TypeError):
            return []

    @staticmethod
    def _model_names(models: Any) -> list[str]:
        if isinstance(models, dict):
            models = models.get("models", [])
        result = []
        for item in models or []:
            result.append(str(item.get("name", item.get("model", ""))) if isinstance(item, dict) else str(item))
        return [item for item in result if item]
