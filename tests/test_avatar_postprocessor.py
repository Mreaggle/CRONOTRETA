from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image

from app.services.avatar_postprocessor import (
    AvatarPostprocessError,
    process_avatar_png,
    validate_png_rgba,
)


def png_bytes(*, alpha: bool = True) -> bytes:
    image = Image.new("RGBA", (32, 32), (255, 0, 0, 0 if alpha else 255))
    image.putpixel((10, 10), (0, 255, 0, 255))
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def test_validate_png_requires_alpha() -> None:
    image, digest = validate_png_rgba(png_bytes(alpha=True))
    assert image.mode == "RGBA"
    assert len(digest) == 64
    with pytest.raises(AvatarPostprocessError) as failure:
        validate_png_rgba(png_bytes(alpha=False))
    assert failure.value.code == "TRANSPARENCY_VALIDATION_FAILED"


def test_creates_all_resolutions_with_nearest_neighbor(tmp_path) -> None:
    artifacts = process_avatar_png(
        png_bytes(alpha=True),
        character_id="jesus",
        output_root=tmp_path,
        base_size=64,
    )
    assert artifacts.source.is_file()
    for size in (64, 128, 256):
        path = artifacts.sizes[size]
        assert path.is_file()
        with Image.open(path) as image:
            assert image.size == (size, size)
            assert image.mode == "RGBA"
    with pytest.raises(AvatarPostprocessError) as failure:
        process_avatar_png(png_bytes(alpha=True), character_id="jesus", output_root=tmp_path)
    assert failure.value.code == "AVATAR_EXISTS"
