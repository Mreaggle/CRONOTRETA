from __future__ import annotations

import hashlib
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
ALLOWED_BASE_SIZES = {48, 64, 96}


class AvatarPostprocessError(ValueError):
    code = "AVATAR_POSTPROCESS_FAILED"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


@dataclass(frozen=True, slots=True)
class AvatarArtifacts:
    source: Path
    sizes: dict[int, Path]
    sha256: str


def validate_png_rgba(data: bytes) -> tuple[Image.Image, str]:
    if not data or len(data) < len(PNG_SIGNATURE) or not data.startswith(PNG_SIGNATURE):
        raise AvatarPostprocessError("A resposta não é um PNG válido.", code="INVALID_PNG_SIGNATURE")
    digest = hashlib.sha256(data).hexdigest()
    try:
        image = Image.open(BytesIO(data))
        image.load()
    except Exception as exc:
        raise AvatarPostprocessError("PNG inválido ou corrompido.", code="INVALID_PNG") from exc
    image = image.convert("RGBA")
    alpha = image.getchannel("A")
    if not alpha.getextrema() or alpha.getextrema()[0] >= 255:
        raise AvatarPostprocessError(
            "PNG não contém transparência real.",
            code="TRANSPARENCY_VALIDATION_FAILED",
        )
    return image, digest


def process_avatar_png(
    data: bytes,
    *,
    character_id: str,
    output_root: Path,
    base_size: int = 64,
    force: bool = False,
) -> AvatarArtifacts:
    if base_size not in ALLOWED_BASE_SIZES:
        raise AvatarPostprocessError("AVATAR_PIXEL_BASE_SIZE deve ser 48, 64 ou 96.", code="INVALID_BASE_SIZE")
    source_dir = output_root / "source"
    dirs = {64: output_root / "64", 128: output_root / "128", 256: output_root / "256"}
    source = source_dir / f"{character_id}.png"
    targets = {size: directory / f"{character_id}.png" for size, directory in dirs.items()}
    if not force and (source.exists() or any(path.exists() for path in targets.values())):
        raise AvatarPostprocessError("Avatar já existe. Use --force para sobrescrever.", code="AVATAR_EXISTS")
    image, digest = validate_png_rgba(data)
    for directory in [source_dir, *dirs.values()]:
        directory.mkdir(parents=True, exist_ok=True)
    source.write_bytes(data)
    base = image.resize((base_size, base_size), Image.Resampling.NEAREST)
    for size, path in targets.items():
        if size == base_size:
            output = base
        else:
            output = base.resize((size, size), Image.Resampling.NEAREST)
        output.save(path, format="PNG")
    return AvatarArtifacts(source=source, sizes=targets, sha256=digest)
