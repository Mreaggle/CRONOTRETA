"""Cliente assíncrono tipado para o Ollama local."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Mapping, Sequence

import httpx

from ..config import MODEL_PREFERENCES, Settings
from ..models import ModelNotFoundError, OllamaResponseError, OllamaTimeoutError, OllamaUnavailableError


logger = logging.getLogger(__name__)


class OllamaClient:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=settings.ollama_base_url,
            timeout=httpx.Timeout(
                connect=settings.ollama_connect_timeout,
                read=settings.ollama_timeout,
                write=30.0,
                pool=settings.ollama_connect_timeout,
            ),
            limits=httpx.Limits(max_connections=4, max_keepalive_connections=2),
        )
        self._model_lock = asyncio.Lock()

    async def __aenter__(self) -> "OllamaClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def health(self) -> dict[str, Any]:
        try:
            response = await self._client.get(
                "/api/tags",
                timeout=httpx.Timeout(self.settings.ollama_health_timeout),
            )
            response.raise_for_status()
            names = self._parse_model_names(response.json())
            selected = self.select_model(names, required=False)
            return {"connected": True, "models": names, "selected_model": selected, "error": None}
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            logger.info("Ollama indisponível: %s", type(exc).__name__)
            return {"connected": False, "models": [], "selected_model": None, "error": "OLLAMA_UNAVAILABLE"}
        except httpx.TimeoutException:
            return {"connected": False, "models": [], "selected_model": None, "error": "OLLAMA_TIMEOUT"}
        except (httpx.HTTPStatusError, json.JSONDecodeError, ValueError):
            return {"connected": False, "models": [], "selected_model": None, "error": "OLLAMA_INVALID_RESPONSE"}

    async def list_models(self) -> list[str]:
        try:
            response = await self._client.get("/api/tags", timeout=self.settings.ollama_health_timeout)
            response.raise_for_status()
            return self._parse_model_names(response.json())
        except httpx.TimeoutException as exc:
            raise OllamaTimeoutError("O Ollama não respondeu ao listar modelos") from exc
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise OllamaUnavailableError("O Ollama local não está acessível") from exc
        except httpx.HTTPStatusError as exc:
            raise OllamaUnavailableError("O Ollama recusou a listagem de modelos", details={"status": exc.response.status_code}) from exc
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            raise OllamaResponseError("O Ollama retornou uma lista de modelos inválida") from exc

    def select_model(self, installed: Sequence[str], *, required: bool = True) -> str | None:
        installed = list(installed)
        if self.settings.ollama_model:
            if self.settings.ollama_model in installed:
                return self.settings.ollama_model
            if required:
                raise ModelNotFoundError(
                    f'O modelo configurado "{self.settings.ollama_model}" não está instalado',
                    details={"model": self.settings.ollama_model},
                )
        for preferred in MODEL_PREFERENCES:
            if preferred in installed:
                return preferred
        if installed:
            return installed[0]
        if required:
            raise ModelNotFoundError("Nenhum modelo de texto foi encontrado no Ollama")
        return None

    async def chat(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str | None = None,
        schema: Mapping[str, Any] | None = None,
        options: Mapping[str, Any] | None = None,
        keep_alive: str = "15m",
        think: bool = False,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        chosen = model
        if chosen is None:
            chosen = self.select_model(await self.list_models())
        payload: dict[str, Any] = {
            "model": chosen,
            "messages": [dict(message) for message in messages],
            "stream": False,
            "think": think,
            "keep_alive": keep_alive,
            "options": dict(options or self.settings.speech_options),
        }
        if schema is not None:
            payload["format"] = dict(schema)
        try:
            # Uma única inferência pesada por vez, inclusive quando várias sessões
            # estão abertas. Resumos aguardam a mesma fila natural do cliente.
            async with self._model_lock:
                response = await self._client.post("/api/chat", json=payload, timeout=timeout or self.settings.ollama_timeout)
                # Versões antigas não conhecem `think`; compatibilidade sem mascarar outros 400.
                if response.status_code == 400 and "think" in response.text.casefold():
                    payload.pop("think", None)
                    response = await self._client.post(
                        "/api/chat", json=payload, timeout=timeout or self.settings.ollama_timeout
                    )
            response.raise_for_status()
            body = response.json()
        except httpx.TimeoutException as exc:
            raise OllamaTimeoutError("A geração local excedeu o tempo limite") from exc
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise OllamaUnavailableError("O Ollama local foi desconectado durante a geração") from exc
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            detail = self._safe_error_detail(exc.response)
            if code == 404 or "model" in detail.casefold() and "not found" in detail.casefold():
                raise ModelNotFoundError(f'O modelo "{chosen}" não foi encontrado', details={"model": chosen}) from exc
            raise OllamaResponseError("O Ollama recusou a solicitação", details={"status": code, "reason": detail}) from exc
        except asyncio.CancelledError:
            logger.info("Requisição ao Ollama cancelada")
            raise
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            raise OllamaResponseError("O Ollama retornou JSON inválido") from exc
        if not isinstance(body, dict) or not isinstance(body.get("message"), dict):
            raise OllamaResponseError("Resposta do Ollama sem campo message")
        content = body["message"].get("content")
        if not isinstance(content, str):
            raise OllamaResponseError("Resposta do Ollama sem conteúdo textual")
        return body

    async def chat_content(self, *args: Any, **kwargs: Any) -> str:
        response = await self.chat(*args, **kwargs)
        return str(response["message"]["content"])

    @staticmethod
    def _parse_model_names(body: Any) -> list[str]:
        if not isinstance(body, dict) or not isinstance(body.get("models"), list):
            raise ValueError("Campo models ausente")
        names: list[str] = []
        for item in body["models"]:
            if isinstance(item, dict):
                name = item.get("name") or item.get("model")
                if isinstance(name, str) and name:
                    names.append(name)
        return sorted(dict.fromkeys(names))

    @staticmethod
    def _safe_error_detail(response: httpx.Response) -> str:
        try:
            value = response.json().get("error", "")
        except (json.JSONDecodeError, AttributeError):
            value = ""
        return str(value)[:300] or f"HTTP {response.status_code}"
