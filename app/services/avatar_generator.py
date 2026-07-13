from __future__ import annotations

import json
import os
import re
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from app.config import PROJECT_ROOT
from app.services.avatar_postprocessor import (
    AvatarPostprocessError,
    process_avatar_png,
)
from app.services.image_provider import AvatarGenerationError, ImageProvider, ImageRequest


SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")


@dataclass(frozen=True, slots=True)
class AvatarConfig:
    model: str
    quality: str
    size: str
    output_format: str
    background: str
    max_batch: int
    pixel_base_size: int
    output_root: Path
    jobs_dir: Path

    @classmethod
    def from_env(
        cls,
        *,
        output_root: Path | None = None,
        model: str | None = None,
        quality: str | None = None,
        max_images: int | None = None,
    ) -> "AvatarConfig":
        runtime = Path(os.getenv("RUNTIME_DIR", str(PROJECT_ROOT / "runtime"))).resolve()
        configured_max = int(os.getenv("AVATAR_MAX_BATCH", "5") or "5")
        return cls(
            model=model or os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-1-mini"),
            quality=quality or os.getenv("AVATAR_IMAGE_QUALITY", "low"),
            size=os.getenv("AVATAR_IMAGE_SIZE", "1024x1024"),
            output_format=os.getenv("AVATAR_OUTPUT_FORMAT", "png"),
            background=os.getenv("AVATAR_BACKGROUND", "transparent"),
            max_batch=max(1, int(max_images or configured_max)),
            pixel_base_size=int(os.getenv("AVATAR_PIXEL_BASE_SIZE", "64") or "64"),
            output_root=(output_root or PROJECT_ROOT / "app" / "static" / "assets" / "avatars").resolve(),
            jobs_dir=(runtime / "avatar-jobs").resolve(),
        )


@dataclass(slots=True)
class AvatarResult:
    character_id: str
    status: str
    message: str = ""
    avatar_path: str | None = None
    sha256: str | None = None


class AvatarGenerator:
    def __init__(
        self,
        *,
        provider: ImageProvider,
        config: AvatarConfig | None = None,
        default_path: Path | None = None,
        custom_path: Path | None = None,
        prompt_path: Path | None = None,
    ) -> None:
        self.provider = provider
        self.config = config or AvatarConfig.from_env()
        self.default_path = default_path or PROJECT_ROOT / "app" / "data" / "characters.json"
        self.custom_path = custom_path or PROJECT_ROOT / "runtime" / "custom_characters.json"
        self.prompt_path = prompt_path or PROJECT_ROOT / "app" / "data" / "avatar_prompt.txt"

    def load_characters(self) -> list[dict[str, Any]]:
        records = self._read_array(self.default_path, missing_ok=False, custom=False)
        records.extend(self._read_array(self.custom_path, missing_ok=True, custom=True))
        return records

    def select(
        self,
        *,
        character_id: str | None = None,
        all_characters: bool = False,
        missing: bool = True,
        force: bool = False,
        max_images: int | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        characters = self.load_characters()
        if character_id:
            self._validate_id(character_id)
            characters = [item for item in characters if item.get("id") == character_id]
            if not characters:
                raise KeyError(character_id)
        elif not all_characters and missing:
            pass
        selected: list[dict[str, Any]] = []
        skipped_existing = 0
        for character in characters:
            cid = str(character.get("id", ""))
            self._validate_id(cid)
            exists = self.avatar_exists(cid)
            if exists and not force:
                skipped_existing += 1
                continue
            selected.append(character)
        if max_images is not None:
            selected = selected[: max(0, max_images)]
        return selected, skipped_existing

    def avatar_exists(self, character_id: str) -> bool:
        return (self.config.output_root / "128" / f"{character_id}.png").is_file()

    def build_prompt(self, character: dict[str, Any]) -> str:
        template = self.prompt_path.read_text(encoding="utf-8")
        descriptor = self._descriptor(character)
        prompt = template.replace("[CHARACTER]", descriptor)
        visual_notes = self._visual_notes(character)
        if visual_notes:
            prompt = f"{prompt.rstrip()}\n\nCHARACTER-SPECIFIC VISUAL NOTES:\n{visual_notes}"
        return prompt

    def generate_many(
        self,
        characters: Iterable[dict[str, Any]],
        *,
        force: bool = False,
        dry_run: bool = False,
        make_zip: bool = False,
    ) -> tuple[list[AvatarResult], Path | None]:
        results: list[AvatarResult] = []
        for character in characters:
            cid = str(character["id"])
            if dry_run:
                results.append(AvatarResult(cid, "dry_run", "Chamada paga não executada."))
                continue
            if self.avatar_exists(cid) and not force:
                results.append(AvatarResult(cid, "skipped", "Avatar existente ignorado."))
                continue
            try:
                result = self.generate_one(character, force=force)
            except (AvatarGenerationError, AvatarPostprocessError, ValueError) as exc:
                code = getattr(exc, "code", "failed")
                self._write_metadata(
                    cid,
                    status=str(code).lower(),
                    sha256=None,
                    message=str(exc),
                )
                results.append(AvatarResult(cid, "failed", str(exc)))
                continue
            results.append(result)
        archive = self.create_zip() if make_zip and not dry_run else None
        return results, archive

    def generate_one(self, character: dict[str, Any], *, force: bool = False) -> AvatarResult:
        cid = str(character["id"])
        self._validate_id(cid)
        request = ImageRequest(
            prompt=self.build_prompt(character),
            model=self.config.model,
            quality=self.config.quality,
            size=self.config.size,
            output_format=self.config.output_format,
            background=self.config.background,
        )
        data = self.provider.generate(request)
        artifacts = process_avatar_png(
            data,
            character_id=cid,
            output_root=self.config.output_root,
            base_size=self.config.pixel_base_size,
            force=force,
        )
        avatar_path = f"/static/assets/avatars/128/{cid}.png"
        if character.get("custom"):
            self._update_custom_avatar(cid, avatar_path)
        self._write_metadata(cid, status="completed", sha256=artifacts.sha256)
        return AvatarResult(cid, "completed", avatar_path=avatar_path, sha256=artifacts.sha256)

    def create_zip(self) -> Path:
        self.config.jobs_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
        archive = self.config.jobs_dir / f"conselho-arquetipos-avatars-{stamp}.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as output:
            for size in (64, 128, 256):
                directory = self.config.output_root / str(size)
                if not directory.is_dir():
                    continue
                for path in sorted(directory.glob("*.png")):
                    output.write(path, f"avatars/{size}/{path.name}")
        return archive

    def _write_metadata(self, character_id: str, *, status: str, sha256: str | None, message: str = "") -> Path:
        self.config.jobs_dir.mkdir(parents=True, exist_ok=True)
        job_id = str(uuid.uuid4())
        payload = {
            "job_id": job_id,
            "character_id": character_id,
            "model": self.config.model,
            "quality": self.config.quality,
            "size": self.config.size,
            "background": self.config.background,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "sha256": sha256,
            "status": status,
        }
        if message:
            payload["message"] = message[:300]
        path = self.config.jobs_dir / f"{job_id}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def _update_custom_avatar(self, character_id: str, avatar_path: str) -> None:
        records = self._read_array(self.custom_path, missing_ok=True, custom=True)
        changed = False
        for record in records:
            if record.get("id") == character_id:
                record["avatar_path"] = avatar_path
                changed = True
        if changed:
            self.custom_path.parent.mkdir(parents=True, exist_ok=True)
            self.custom_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _descriptor(character: dict[str, Any]) -> str:
        name = str(character.get("avatar_subject") or character.get("name", "")).strip()
        short = str(character.get("short_description", "")).strip()
        return f"{name}, represented as {short[:220]}".strip(" ,")

    @staticmethod
    def _visual_notes(character: dict[str, Any]) -> str:
        parts: list[str] = []
        description = str(character.get("visual_description") or "").strip()
        if description:
            parts.append(description[:500])
        tags = [str(item).strip() for item in character.get("visual_tags", []) if str(item).strip()]
        if tags:
            parts.append("Visual tags: " + ", ".join(tags[:16]) + ".")
        negatives = [str(item).strip() for item in character.get("avatar_negative_notes", []) if str(item).strip()]
        if negatives:
            parts.append("Avoid: " + ", ".join(negatives[:16]) + ".")
        return "\n".join(parts)

    @staticmethod
    def _validate_id(character_id: str) -> None:
        if not SAFE_ID_RE.fullmatch(character_id):
            raise ValueError("ID de personagem inválido.")

    @staticmethod
    def _read_array(path: Path, *, missing_ok: bool, custom: bool) -> list[dict[str, Any]]:
        if missing_ok and not path.exists():
            return []
        records = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            raise ValueError(f"Catálogo inválido: {path}")
        return [dict(item, custom=custom) for item in records if isinstance(item, dict)]
