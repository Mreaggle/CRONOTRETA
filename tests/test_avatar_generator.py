from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from app.services.avatar_generator import AvatarConfig, AvatarGenerator
from app.services.image_provider import ImageRequest, OpenAIKeyNotConfigured
from app.services.openai_image_provider import OpenAIImageProvider


class FakeProvider:
    def __init__(self) -> None:
        self.requests: list[ImageRequest] = []

    def generate(self, request: ImageRequest) -> bytes:
        self.requests.append(request)
        image = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        image.putpixel((5, 5), (255, 255, 255, 255))
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()


def write_catalog(path: Path) -> None:
    path.write_text(
        json.dumps(
            [
                {
                    "id": "jesus",
                    "name": "Jesus Cristo",
                    "short_description": "Uma interpretação literária centrada em compaixão.",
                    "visual_description": "Shoulder-length dark hair and simple robe.",
                    "visual_tags": ["dark hair", "robe"],
                    "avatar_negative_notes": ["no halo"],
                    "agent_prompt": "x",
                }
            ]
        ),
        encoding="utf-8",
    )


def generator(tmp_path: Path, provider: FakeProvider | None = None) -> AvatarGenerator:
    catalog = tmp_path / "characters.json"
    write_catalog(catalog)
    custom = tmp_path / "custom.json"
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("Create [CHARACTER].", encoding="utf-8")
    config = AvatarConfig(
        model="gpt-image-1-mini",
        quality="low",
        size="1024x1024",
        output_format="png",
        background="transparent",
        max_batch=5,
        pixel_base_size=64,
        output_root=tmp_path / "avatars",
        jobs_dir=tmp_path / "jobs",
    )
    return AvatarGenerator(
        provider=provider or FakeProvider(),
        config=config,
        default_path=catalog,
        custom_path=custom,
        prompt_path=prompt,
    )


def test_prompt_uses_visual_fields_without_agent_prompt(tmp_path) -> None:
    gen = generator(tmp_path)
    character = gen.load_characters()[0]
    prompt = gen.build_prompt(character)
    assert "Jesus Cristo" in prompt
    assert "Shoulder-length dark hair" in prompt
    assert "dark hair" in prompt
    assert "no halo" in prompt
    assert "agent_prompt" not in prompt


def test_prompt_can_use_avatar_subject_instead_of_character_name(tmp_path) -> None:
    gen = generator(tmp_path)
    character = gen.load_characters()[0]
    character["avatar_subject"] = "A neutral symbolic teacher"
    prompt = gen.build_prompt(character)
    assert "A neutral symbolic teacher" in prompt
    assert "Jesus Cristo" not in prompt


def test_dry_run_does_not_call_provider(tmp_path) -> None:
    provider = FakeProvider()
    gen = generator(tmp_path, provider)
    selected, skipped = gen.select()
    results, archive = gen.generate_many(selected, dry_run=True, make_zip=True)
    assert skipped == 0
    assert results[0].status == "dry_run"
    assert archive is None
    assert provider.requests == []


def test_generates_one_image_and_zip_without_env_or_key(tmp_path) -> None:
    provider = FakeProvider()
    gen = generator(tmp_path, provider)
    selected, _ = gen.select()
    results, archive = gen.generate_many(selected, make_zip=True)
    assert len(provider.requests) == 1
    assert results[0].status == "completed"
    assert archive and archive.is_file()
    assert not any(".env" in name for name in __import__("zipfile").ZipFile(archive).namelist())


def test_invalid_id_blocks_path_traversal(tmp_path) -> None:
    gen = generator(tmp_path)
    with pytest.raises(ValueError):
        gen.select(character_id="../secret")


def test_openai_provider_requires_key(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(OpenAIKeyNotConfigured):
        OpenAIImageProvider()
