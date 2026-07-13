from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class AvatarGenerationError(RuntimeError):
    code = "AVATAR_GENERATION_FAILED"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


class OpenAIKeyNotConfigured(AvatarGenerationError):
    code = "OPENAI_API_KEY_NOT_CONFIGURED"


@dataclass(frozen=True, slots=True)
class ImageRequest:
    prompt: str
    model: str
    quality: str
    size: str
    output_format: str
    background: str


class ImageProvider(Protocol):
    def generate(self, request: ImageRequest) -> bytes:
        """Return one generated image as raw bytes."""
