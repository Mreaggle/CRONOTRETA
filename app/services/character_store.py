from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any


HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")
CUSTOM_CATEGORIES = {"Filosofia", "Religião", "Mitologia", "Ciência", "Misticismo"}


class CharacterStoreError(ValueError):
    pass


class CharacterStore:
    def __init__(self, default_path: Path, custom_path: Path) -> None:
        self.default_path = default_path
        self.custom_path = custom_path
        self._lock = threading.RLock()

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            defaults = self._read_array(self.default_path)
            customs = self._read_array(self.custom_path, missing_ok=True)
        return [self._with_avatar(dict(item, custom=False)) for item in defaults] + [
            self._with_avatar(dict(item, custom=True)) for item in customs
        ]

    def get(self, character_id: str) -> dict[str, Any] | None:
        return next((item for item in self.list() if item.get("id") == character_id), None)

    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        character = self._validate(payload)
        character["id"] = f"custom-{uuid.uuid4()}"
        with self._lock:
            records = self._read_array(self.custom_path, missing_ok=True)
            records.append(character)
            self._write(records)
        return dict(character, custom=True)

    def update(self, character_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not character_id.startswith("custom-"):
            raise CharacterStoreError("Personagens padrão não podem ser sobrescritos.")
        character = self._validate(payload)
        character["id"] = character_id
        with self._lock:
            records = self._read_array(self.custom_path, missing_ok=True)
            for index, current in enumerate(records):
                if current.get("id") == character_id:
                    records[index] = character
                    self._write(records)
                    return dict(character, custom=True)
        raise KeyError(character_id)

    def delete(self, character_id: str) -> None:
        if not character_id.startswith("custom-"):
            raise CharacterStoreError("Personagens padrão não podem ser excluídos.")
        with self._lock:
            records = self._read_array(self.custom_path, missing_ok=True)
            remaining = [item for item in records if item.get("id") != character_id]
            if len(remaining) == len(records):
                raise KeyError(character_id)
            self._write(remaining)

    def duplicate(self, character_id: str) -> dict[str, Any]:
        source = self.get(character_id)
        if source is None:
            raise KeyError(character_id)
        copy = dict(source)
        copy.pop("id", None)
        copy.pop("custom", None)
        copy["name"] = f"{copy['name']} — cópia"
        return self.create(copy)

    def _validate(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = str(payload.get("name", "")).strip()
        symbol = str(payload.get("symbol", "")).strip()
        description = str(payload.get("short_description", payload.get("description", ""))).strip()
        prompt = str(payload.get("agent_prompt", payload.get("prompt", ""))).strip()
        categories = payload.get("categories") or [payload.get("category", "Filosofia")]
        if isinstance(categories, str):
            categories = [categories]
        categories = [str(item).strip().title() for item in categories if str(item).strip()]
        color = str(payload.get("color", "#B88A44"))
        if not 2 <= len(name) <= 80:
            raise CharacterStoreError("O nome deve ter entre 2 e 80 caracteres.")
        if not 1 <= len(symbol) <= 8:
            raise CharacterStoreError("O símbolo deve ter entre 1 e 8 caracteres.")
        if CONTROL_CHARACTERS.search(name) or CONTROL_CHARACTERS.search(symbol):
            raise CharacterStoreError("Nome e símbolo não podem conter caracteres de controle.")
        if not 10 <= len(description) <= 400:
            raise CharacterStoreError("A descrição deve ter entre 10 e 400 caracteres.")
        if not 20 <= len(prompt) <= 2000:
            raise CharacterStoreError("O prompt deve ter entre 20 e 2.000 caracteres.")
        if not categories or any(item not in CUSTOM_CATEGORIES for item in categories):
            raise CharacterStoreError("Escolha somente categorias disponíveis.")
        if not HEX_COLOR.fullmatch(color):
            raise CharacterStoreError("A cor deve usar o formato #RRGGBB.")
        tts_in = payload.get("tts") or {}
        tts = {
            "voice": str(tts_in.get("voice", payload.get("voice", "pt-br+m1"))).strip(),
            "speed": self._range(tts_in.get("speed", payload.get("speed", 150)), 80, 300, "velocidade"),
            "pitch": self._range(tts_in.get("pitch", payload.get("pitch", 40)), 0, 99, "tom"),
            "amplitude": self._range(tts_in.get("amplitude", payload.get("amplitude", 150)), 0, 200, "amplitude"),
            "gap": self._range(tts_in.get("gap", payload.get("gap", 5)), 0, 100, "pausa"),
        }
        if not re.fullmatch(r"[A-Za-z0-9+_-]{2,40}", tts["voice"]):
            raise CharacterStoreError("A variante de voz é inválida.")
        try:
            participation_weight = float(payload.get("participation_weight", 1))
        except (TypeError, ValueError) as exc:
            raise CharacterStoreError("O peso de participação é inválido.") from exc
        avatar_url = str(
            payload.get("avatar_url")
            or payload.get("avatar_path")
            or payload.get("image_url")
            or payload.get("portrait_url")
            or payload.get("avatar")
            or ""
        ).strip()
        if avatar_url and not re.fullmatch(r"(?:https?://|/)[^\x00-\x1f\x7f]{1,299}", avatar_url):
            raise CharacterStoreError("A imagem deve usar uma URL http(s) ou um caminho local iniciado por '/'.")
        return {
            "name": name,
            "symbol": symbol,
            "tradition": str(payload.get("tradition") or categories[0]).strip()[:80],
            "categories": categories,
            "short_description": description,
            "argumentative_style": str(payload.get("argumentative_style") or "Perspectiva autoral e dialógica.").strip()[:300],
            "agent_prompt": prompt,
            "voice_signature": str(
                payload.get("voice_signature")
                or "Voz autoral que transforma a fala anterior por sua perspectiva específica."
            ).strip()[:400],
            "speech_rhythm": str(
                payload.get("speech_rhythm")
                or "Uma ideia central em frases curtas, responsivas e sem bordão repetido."
            ).strip()[:300],
            "rhetorical_moves": self._string_list(payload.get("rhetorical_moves"), 8),
            "lexical_markers": self._string_list(payload.get("lexical_markers"), 12),
            "preferred_concepts": self._string_list(payload.get("preferred_concepts"), 12),
            "avoid": self._string_list(payload.get("avoid"), 12),
            "participation_weight": min(3.0, max(0.25, participation_weight)),
            "color": color.upper(),
            "avatar_url": avatar_url or None,
            "avatar_path": avatar_url or None,
            "visual_description": str(payload.get("visual_description") or "").strip()[:500],
            "visual_tags": self._string_list(payload.get("visual_tags"), 16),
            "avatar_negative_notes": self._string_list(payload.get("avatar_negative_notes"), 16),
            "tts": tts,
        }

    @staticmethod
    def _with_avatar(character: dict[str, Any]) -> dict[str, Any]:
        avatar = character.get("avatar_path") or character.get("avatar_url")
        if not avatar:
            avatar = f"/static/assets/avatars/128/{character.get('id')}.png"
        character["avatar_path"] = avatar
        character.setdefault("avatar_url", avatar)
        return character

    @staticmethod
    def _range(value: Any, low: int, high: int, label: str) -> int:
        try:
            number = int(value)
        except (TypeError, ValueError) as exc:
            raise CharacterStoreError(f"O valor de {label} é inválido.") from exc
        if not low <= number <= high:
            raise CharacterStoreError(f"O valor de {label} deve ficar entre {low} e {high}.")
        return number

    @staticmethod
    def _string_list(value: Any, maximum: int) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(item).strip()[:100] for item in value[:maximum] if str(item).strip()]

    @staticmethod
    def _read_array(path: Path, *, missing_ok: bool = False) -> list[dict[str, Any]]:
        if missing_ok and not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CharacterStoreError(f"Catálogo local inválido: {path.name}") from exc
        if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
            raise CharacterStoreError(f"Catálogo local inválido: {path.name}")
        return raw

    def _write(self, records: list[dict[str, Any]]) -> None:
        self.custom_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.custom_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.custom_path)
