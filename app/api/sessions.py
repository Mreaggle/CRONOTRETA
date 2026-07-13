from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.api.responses import failure, success
from app.models import CouncilError
from app.schemas import InterventionCreate, SessionCreate


router = APIRouter(prefix="/api/sessions", tags=["sessions"])
logger = logging.getLogger(__name__)


def _engine_error(exc: Exception):
    if isinstance(exc, CouncilError):
        status = 404 if exc.code.endswith("NOT_FOUND") else 409
        if exc.code in {"OLLAMA_UNAVAILABLE", "TTS_UNAVAILABLE", "MODEL_NOT_FOUND"}:
            status = 503
        return failure(exc.code, exc.message, status_code=status, details=exc.details)
    if isinstance(exc, KeyError):
        return failure("SESSION_NOT_FOUND", "Sessão não encontrada.", status_code=404)
    logger.exception("Falha interna em uma operação de sessão")
    return failure(
        "SESSION_OPERATION_FAILED",
        "A operação local falhou. Consulte runtime/logs/app.log para detalhes.",
        status_code=500,
    )


@router.post("")
async def create_session(payload: SessionCreate, request: Request):
    try:
        data = await request.app.state.engine.create_session(payload.model_dump(mode="json"))
    except Exception as exc:
        return _engine_error(exc)
    return success(data, status_code=201)


@router.get("")
async def list_sessions(request: Request):
    return success({"sessions": await request.app.state.engine.list_sessions()})


@router.get("/{session_id}")
async def get_session(session_id: UUID, request: Request):
    try:
        data = await request.app.state.engine.snapshot(str(session_id))
    except Exception as exc:
        return _engine_error(exc)
    return success(data)


@router.delete("/{session_id}")
async def delete_session(session_id: UUID, request: Request):
    try:
        await request.app.state.engine.delete_session(str(session_id))
    except Exception as exc:
        return _engine_error(exc)
    return success({"deleted": str(session_id)})


@router.post("/{session_id}/prepare")
async def prepare_session(session_id: UUID, request: Request):
    try:
        data = await request.app.state.engine.prepare(str(session_id))
    except Exception as exc:
        return _engine_error(exc)
    return success(data, status_code=202)


@router.post("/{session_id}/start")
async def start_session(session_id: UUID, request: Request):
    try:
        data = await request.app.state.engine.start(str(session_id))
    except Exception as exc:
        return _engine_error(exc)
    return success(data)


@router.post("/{session_id}/pause")
async def pause_session(session_id: UUID, request: Request):
    try:
        data = await request.app.state.engine.pause(str(session_id))
    except Exception as exc:
        return _engine_error(exc)
    return success(data)


@router.post("/{session_id}/resume")
async def resume_session(session_id: UUID, request: Request):
    try:
        data = await request.app.state.engine.resume(str(session_id))
    except Exception as exc:
        return _engine_error(exc)
    return success(data)


@router.post("/{session_id}/stop")
async def stop_session(session_id: UUID, request: Request):
    try:
        data = await request.app.state.engine.stop(str(session_id))
    except Exception as exc:
        return _engine_error(exc)
    return success(data)


@router.post("/{session_id}/interventions")
async def intervene(session_id: UUID, payload: InterventionCreate, request: Request):
    try:
        data = await request.app.state.engine.intervene(str(session_id), payload.content)
    except Exception as exc:
        return _engine_error(exc)
    return success(data, status_code=201)


@router.get("/{session_id}/markdown")
async def download_markdown(session_id: UUID, request: Request):
    try:
        path, filename = await request.app.state.engine.markdown(str(session_id))
    except Exception as exc:
        return _engine_error(exc)
    return Response(
        path.read_bytes(),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{session_id}/audio/{turn_id}")
async def get_audio(session_id: UUID, turn_id: UUID, request: Request):
    try:
        path = request.app.state.engine.audio_path(str(session_id), str(turn_id))
    except Exception as exc:
        return _engine_error(exc)
    return Response(
        path.read_bytes(),
        media_type="audio/wav",
        headers={"Content-Disposition": f'inline; filename="turno-{turn_id}.wav"'},
    )
