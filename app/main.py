from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, AsyncIterator
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from app.api.characters import router as characters_router
from app.api.avatars import router as avatars_router
from app.api.health import router as health_router
from app.api.sessions import router as sessions_router
from app.api.websocket import router as websocket_router
from app.config import PROJECT_ROOT, Settings, get_settings
from app.database import Database
from app.logging_config import configure_logging
from app.services.character_store import CharacterStore
from app.services.dialogue_engine import DialogueEngine
from app.services.events import SessionEventBroker
from app.services.ollama_client import OllamaClient
from app.services.session_recovery import SessionRecovery
from app.services.tts_service import TTSService


def create_app(
    *,
    settings: Settings | None = None,
    ollama: Any | None = None,
    tts: Any | None = None,
) -> FastAPI:
    configured = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configured.ensure_runtime_dirs()
        database = Database(configured.database_path)
        database.initialize()
        persisted = database.get_settings()
        persisted_url = str(persisted.get("ollama_base_url") or configured.ollama_base_url)
        try:
            parsed_url = urlparse(persisted_url)
            if (
                parsed_url.scheme not in {"http", "https"}
                or parsed_url.hostname not in {"127.0.0.1", "localhost", "::1"}
                or parsed_url.username is not None
                or parsed_url.password is not None
                or parsed_url.path not in {"", "/"}
                or parsed_url.query
                or parsed_url.fragment
            ):
                persisted_url = configured.ollama_base_url
        except ValueError:
            persisted_url = configured.ollama_base_url
        try:
            persisted_timeout = float(persisted.get("ollama_timeout", configured.ollama_timeout))
            if not 1 <= persisted_timeout <= 1800:
                raise ValueError
        except (TypeError, ValueError):
            persisted_timeout = configured.ollama_timeout
        effective = replace(
            configured,
            ollama_base_url=persisted_url,
            ollama_model=persisted.get("ollama_model", configured.ollama_model) or None,
            ollama_timeout=persisted_timeout,
            espeak_path=persisted.get("espeak_path", configured.espeak_path) or None,
            detailed_logs=bool(persisted.get("detailed_logs", configured.detailed_logs)),
        )
        configure_logging(effective)
        logger = logging.getLogger(__name__)
        characters = CharacterStore(
            PROJECT_ROOT / "app" / "data" / "characters.json",
            effective.custom_characters_path,
        )
        ollama_client = ollama or OllamaClient(effective)
        tts_service = tts or TTSService(effective)
        events = SessionEventBroker()
        engine = DialogueEngine(
            effective, database, characters, ollama_client, tts_service, events
        )
        app.state.settings = effective
        app.state.database = database
        app.state.characters = characters
        app.state.ollama = ollama_client
        app.state.tts = tts_service
        app.state.events = events
        app.state.engine = engine
        recovered = SessionRecovery(database, effective.audio_dir).recover()
        logger.info(
            "CRONOTRETA iniciado host=%s port=%s recovered=%s",
            effective.host,
            effective.port,
            recovered,
        )
        try:
            yield
        finally:
            await engine.shutdown()
            await events.close()
            close = getattr(ollama_client, "close", None)
            if close:
                result = close()
                if hasattr(result, "__await__"):
                    await result
            logger.info("CRONOTRETA encerrado")

    app = FastAPI(
        title="CRONOTRETA",
        version="1.0.0",
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def enforce_request_size(request: Request, call_next):
        length = request.headers.get("content-length")
        if length:
            try:
                too_large = int(length) > configured.max_request_bytes
            except ValueError:
                too_large = True
            if too_large:
                return JSONResponse(
                    {
                        "ok": False,
                        "data": None,
                        "error": {
                            "code": "PAYLOAD_TOO_LARGE",
                            "message": "O conteúdo enviado excede o limite local.",
                            "details": {},
                        },
                    },
                    status_code=413,
                )
        if request.method in {"POST", "PUT", "PATCH"}:
            body = await request.body()
            if len(body) > configured.max_request_bytes:
                return JSONResponse(
                    {
                        "ok": False,
                        "data": None,
                        "error": {
                            "code": "PAYLOAD_TOO_LARGE",
                            "message": "O conteúdo enviado excede o limite local.",
                            "details": {},
                        },
                    },
                    status_code=413,
                )
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        details = [
            {"field": ".".join(str(part) for part in error["loc"]), "message": error["msg"]}
            for error in exc.errors()
        ]
        return JSONResponse(
            {
                "ok": False,
                "data": None,
                "error": {
                    "code": "INVALID_REQUEST",
                    "message": "Revise os campos informados.",
                    "details": {"fields": details},
                },
            },
            status_code=422,
        )

    app.include_router(health_router)
    app.include_router(avatars_router)
    app.include_router(characters_router)
    app.include_router(sessions_router)
    app.include_router(websocket_router)

    static_dir = PROJECT_ROOT / "app" / "static"
    static_types = {
        "styles.css": "text/css; charset=utf-8",
        "app.js": "text/javascript; charset=utf-8",
        "api.js": "text/javascript; charset=utf-8",
        "state.js": "text/javascript; charset=utf-8",
        "audio-player.js": "text/javascript; charset=utf-8",
        "websocket.js": "text/javascript; charset=utf-8",
        "components.js": "text/javascript; charset=utf-8",
    }

    @app.get("/static/{asset_name}", include_in_schema=False)
    async def static_asset(asset_name: str) -> Response:
        media_type = static_types.get(asset_name)
        if media_type is None:
            return Response(status_code=404)
        return Response((static_dir / asset_name).read_bytes(), media_type=media_type)

    @app.get("/static/assets/{asset_path:path}", include_in_schema=False)
    async def static_asset_nested(asset_path: str) -> Response:
        root = (static_dir / "assets").resolve()
        path = (root / asset_path).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return Response(status_code=404)
        media_type = "image/png" if path.suffix.casefold() == ".png" else "application/octet-stream"
        return Response(path.read_bytes(), media_type=media_type)

    @app.get("/", include_in_schema=False)
    async def index() -> Response:
        return Response((static_dir / "index.html").read_bytes(), media_type="text/html; charset=utf-8")

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> Response:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            '<rect width="64" height="64" rx="12" fill="#090c14"/>'
            '<path d="M32 7 55 32 32 57 9 32Z" fill="none" stroke="#c49a5a" stroke-width="4"/>'
            '<circle cx="32" cy="32" r="8" fill="#7454a8"/>'
            "</svg>"
        )
        return Response(svg, media_type="image/svg+xml")

    return app


app = create_app()
