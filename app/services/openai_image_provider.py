from __future__ import annotations

import base64
import os
import time

from app.services.image_provider import (
    AvatarGenerationError,
    ImageProvider,
    ImageRequest,
    OpenAIKeyNotConfigured,
)


class OpenAIImageProvider(ImageProvider):
    def __init__(self, *, api_key: str | None = None, timeout: float = 120.0) -> None:
        self.api_key = api_key if api_key is not None else os.environ.get("OPENAI_API_KEY")
        self.timeout = timeout
        if not self.api_key:
            raise OpenAIKeyNotConfigured("OPENAI_API_KEY_NOT_CONFIGURED")

    def generate(self, request: ImageRequest) -> bytes:
        try:
            from openai import OpenAI
            from openai import APIConnectionError, APIStatusError, APITimeoutError, RateLimitError
        except ImportError as exc:
            raise AvatarGenerationError(
                "Dependência openai ausente. Instale requirements.txt antes de gerar avatares.",
                code="OPENAI_SDK_NOT_INSTALLED",
            ) from exc

        client = OpenAI(api_key=self.api_key, timeout=self.timeout)
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                response = client.images.generate(
                    model=request.model,
                    prompt=request.prompt,
                    n=1,
                    quality=request.quality,
                    size=request.size,
                    background=request.background,
                    output_format=request.output_format,
                )
                if not response.data or not getattr(response.data[0], "b64_json", None):
                    raise AvatarGenerationError("Resposta da API não contém imagem válida.", code="INVALID_IMAGE_RESPONSE")
                return base64.b64decode(response.data[0].b64_json)
            except (APITimeoutError, APIConnectionError, RateLimitError) as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(1.5)
                    continue
                raise AvatarGenerationError(str(exc), code="TRANSIENT_IMAGE_API_FAILURE") from exc
            except APIStatusError as exc:
                message = str(getattr(exc, "message", "") or exc)
                body = getattr(exc, "body", None)
                code = ""
                param = ""
                if isinstance(body, dict):
                    code = str(body.get("code") or body.get("error", {}).get("code") or "")
                    param = str(body.get("param") or body.get("error", {}).get("param") or "")
                lowered = message.lower()
                if param or code == "invalid_value":
                    detail = message
                    if isinstance(body, dict):
                        detail = str(body.get("message") or body.get("error", {}).get("message") or message)
                    raise AvatarGenerationError(detail, code="IMAGE_API_INVALID_PARAMETER") from exc
                if "model" in lowered or code in {"model_not_found", "model_not_available"}:
                    raise AvatarGenerationError(
                        f"Modelo de imagem indisponível: {request.model}. Altere OPENAI_IMAGE_MODEL.",
                        code="IMAGE_MODEL_UNAVAILABLE",
                    ) from exc
                raise AvatarGenerationError(message, code="IMAGE_API_STATUS_ERROR") from exc
        raise AvatarGenerationError(str(last_error or "Falha desconhecida na API de imagens."))
