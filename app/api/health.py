from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Request

from app.api.responses import success
from app.config import MODEL_PREFERENCES


router = APIRouter(prefix="/api", tags=["health"])


async def _safe_call(target: Any, method: str, fallback: dict[str, Any]) -> dict[str, Any]:
    try:
        result = getattr(target, method)()
        if asyncio.iscoroutine(result):
            result = await result
        if isinstance(result, dict):
            normalized = dict(result)
            if "available" not in normalized and "connected" in normalized:
                normalized["available"] = bool(normalized["connected"])
            return normalized
        if hasattr(result, "available"):
            return {
                "available": bool(result.available),
                "executable": getattr(result, "executable", None),
                "voice": getattr(result, "voice", None),
                "voices": list(getattr(result, "voices", ())),
                "error": getattr(result, "error", None),
            }
        return dict(fallback, available=bool(result))
    except Exception as exc:
        return dict(fallback, available=False, error=str(exc))


@router.get("/health")
async def health(request: Request):
    ollama, tts = await asyncio.gather(
        _safe_call(request.app.state.ollama, "health", {"available": False}),
        _safe_call(request.app.state.tts, "detect", {"available": False}),
    )
    models = ollama.get("models", [])
    configured_model = getattr(request.app.state.settings, "ollama_model", None)
    selected = (configured_model if configured_model in models else None) or ollama.get("selected_model") or next(
        (model for model in MODEL_PREFERENCES if model in models),
        models[0] if models else None,
    )
    return success(
        {
            "status": (
                "ok"
                if ollama.get("available") and tts.get("available") and selected
                else "degraded"
            ),
            "ollama": ollama,
            "tts": tts,
            "model": selected,
            "offline": True,
            "version": "1.0.0",
        }
    )


@router.get("/models")
async def models(request: Request):
    try:
        data = await request.app.state.ollama.list_models()
    except Exception:
        data = []
    if isinstance(data, dict):
        data = data.get("models", [])
    configured = getattr(request.app.state.settings, "ollama_model", None)
    selected = configured if configured in data else next(
        (model for model in MODEL_PREFERENCES if model in data),
        data[0] if data else None,
    )
    ordered = ([selected] if selected else []) + [model for model in data if model != selected]
    return success({"models": ordered, "selected": selected})


@router.get("/settings")
async def get_settings(request: Request):
    stored = request.app.state.database.get_settings()
    return success(
        {
            "ollama_base_url": stored.get(
                "ollama_base_url", getattr(request.app.state.settings, "ollama_base_url", "http://127.0.0.1:11434")
            ),
            "ollama_model": stored.get("ollama_model", getattr(request.app.state.settings, "ollama_model", None)),
            "espeak_path": stored.get("espeak_path", getattr(request.app.state.settings, "espeak_path", None)),
            "detailed_logs": stored.get("detailed_logs", getattr(request.app.state.settings, "detailed_logs", False)),
            "ollama_timeout": stored.get("ollama_timeout", getattr(request.app.state.settings, "ollama_timeout", 180)),
        }
    )


@router.put("/settings")
async def put_settings(payload: dict[str, Any], request: Request):
    allowed: dict[str, Any] = {}
    if "ollama_base_url" in payload:
        value = str(payload["ollama_base_url"]).strip().rstrip("/")
        try:
            parsed = urlparse(value)
            valid_port = parsed.port is not None or parsed.scheme in {"http", "https"}
        except ValueError:
            parsed, valid_port = None, False
        if (
            parsed is None
            or parsed.scheme not in {"http", "https"}
            or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or bool(parsed.query)
            or bool(parsed.fragment)
            or not valid_port
        ):
            from app.api.responses import failure

            return failure("INVALID_SETTING", "Na V1, o Ollama deve usar um endereço local.")
        allowed["ollama_base_url"] = value
    if "ollama_model" in payload:
        allowed["ollama_model"] = str(payload["ollama_model"]).strip()[:160] or None
    if "espeak_path" in payload:
        allowed["espeak_path"] = str(payload["espeak_path"]).strip()[:500] or None
    if "detailed_logs" in payload:
        allowed["detailed_logs"] = bool(payload["detailed_logs"])
    if "ollama_timeout" in payload:
        try:
            timeout = float(payload["ollama_timeout"])
        except (TypeError, ValueError):
            timeout = 0
        if not 1 <= timeout <= 1800:
            from app.api.responses import failure

            return failure("INVALID_SETTING", "O timeout deve ficar entre 1 e 1.800 segundos.")
        allowed["ollama_timeout"] = timeout
    request.app.state.database.save_settings(allowed)
    return success({"saved": allowed, "restart_required": bool(allowed)})
