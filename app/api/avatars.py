from __future__ import annotations

import asyncio
import os
import time
from typing import Any

from fastapi import APIRouter, Request

from app.api.responses import failure, success
from app.services.avatar_generator import AvatarConfig, AvatarGenerator
from app.services.image_provider import AvatarGenerationError, OpenAIKeyNotConfigured
from app.services.openai_image_provider import OpenAIImageProvider


router = APIRouter(prefix="/api/avatars", tags=["avatars"])
_lock = asyncio.Lock()
_last_request = 0.0


@router.post("/generate")
async def generate_avatar(payload: dict[str, Any], request: Request):
    global _last_request
    character_id = str(payload.get("character_id") or "").strip()
    force = bool(payload.get("force", False))
    if not character_id:
        return failure("INVALID_CHARACTER", "Informe character_id.", status_code=422)
    if "OPENAI_API_KEY" not in os.environ:
        return failure(
            "OPENAI_API_KEY_NOT_CONFIGURED",
            "A geração por IA não está configurada neste computador. Defina OPENAI_API_KEY no backend ou envie um avatar manualmente.",
            status_code=503,
        )
    if _lock.locked():
        return failure("AVATAR_GENERATION_BUSY", "Já existe uma geração de avatar em andamento.", status_code=429)
    now = time.monotonic()
    if now - _last_request < 3:
        return failure("AVATAR_RATE_LIMIT", "Aguarde alguns segundos antes de gerar outro avatar.", status_code=429)
    character = request.app.state.characters.get(character_id)
    if character is None:
        return failure("CHARACTER_NOT_FOUND", "Personagem não encontrado.", status_code=404)
    async with _lock:
        _last_request = time.monotonic()
        try:
            generator = AvatarGenerator(
                provider=OpenAIImageProvider(),
                config=AvatarConfig.from_env(),
                custom_path=request.app.state.settings.custom_characters_path,
            )
            result = await asyncio.to_thread(generator.generate_one, character, force=force)
        except OpenAIKeyNotConfigured:
            return failure("OPENAI_API_KEY_NOT_CONFIGURED", "OPENAI_API_KEY não configurada no backend.", status_code=503)
        except AvatarGenerationError as exc:
            return failure(exc.code, str(exc), status_code=503)
        except Exception:
            return failure("AVATAR_GENERATION_FAILED", "Falha ao gerar avatar. Consulte os logs locais.", status_code=500)
    refreshed = request.app.state.characters.get(character_id) or character
    refreshed["avatar_path"] = result.avatar_path or refreshed.get("avatar_path")
    refreshed["avatar_url"] = refreshed["avatar_path"]
    return success({"character": refreshed, "avatar_path": result.avatar_path, "sha256": result.sha256})
