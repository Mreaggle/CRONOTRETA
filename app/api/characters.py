from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.api.responses import failure, success
from app.services.character_store import CharacterStoreError


router = APIRouter(prefix="/api/characters", tags=["characters"])


@router.get("")
async def list_characters(request: Request):
    return success({"characters": request.app.state.characters.list()})


@router.post("/preview")
async def preview_voice(payload: dict[str, Any], request: Request):
    character = None
    if payload.get("character_id"):
        character = request.app.state.characters.get(str(payload["character_id"]))
    if character is None and payload.get("name"):
        character = {
            "name": str(payload["name"])[:80],
            "tts": payload.get("tts") or {},
        }
    if character is None:
        return failure("CHARACTER_NOT_FOUND", "Personagem não encontrado.", status_code=404)
    fingerprint = hashlib.sha256(
        f"{character['name']}|{character.get('tts', {})}".encode("utf-8")
    ).hexdigest()[:20]
    destination = request.app.state.settings.audio_dir / "previews" / f"{fingerprint}.wav"
    if not destination.is_file():
        destination.parent.mkdir(parents=True, exist_ok=True)
        text = f"Eu sou {character['name']}. Minha voz atravessa este conselho."
        try:
            await request.app.state.tts.generate_wav(text, destination, character.get("tts", {}))
        except Exception as exc:
            return failure("TTS_UNAVAILABLE", str(exc), status_code=503)
    return Response(
        destination.read_bytes(),
        media_type="audio/wav",
        headers={"Content-Disposition": f'inline; filename="previa-{fingerprint}.wav"'},
    )


@router.post("/custom")
async def create_custom(payload: dict[str, Any], request: Request):
    try:
        character = request.app.state.characters.create(payload)
    except CharacterStoreError as exc:
        return failure("INVALID_CHARACTER", str(exc), status_code=422)
    return success(character, status_code=201)


@router.put("/custom/{character_id}")
async def update_custom(character_id: str, payload: dict[str, Any], request: Request):
    try:
        character = request.app.state.characters.update(character_id, payload)
    except KeyError:
        return failure("CHARACTER_NOT_FOUND", "Personagem não encontrado.", status_code=404)
    except CharacterStoreError as exc:
        return failure("INVALID_CHARACTER", str(exc), status_code=422)
    return success(character)


@router.delete("/custom/{character_id}")
async def delete_custom(character_id: str, request: Request):
    try:
        request.app.state.characters.delete(character_id)
    except KeyError:
        return failure("CHARACTER_NOT_FOUND", "Personagem não encontrado.", status_code=404)
    except CharacterStoreError as exc:
        return failure("IMMUTABLE_CHARACTER", str(exc), status_code=409)
    return success({"deleted": character_id})


@router.post("/{character_id}/duplicate")
async def duplicate_character(character_id: str, request: Request):
    try:
        character = request.app.state.characters.duplicate(character_id)
    except KeyError:
        return failure("CHARACTER_NOT_FOUND", "Personagem não encontrado.", status_code=404)
    return success(character, status_code=201)
