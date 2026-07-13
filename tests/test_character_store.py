from __future__ import annotations

from pathlib import Path

import pytest

from app.services.character_store import CharacterStore, CharacterStoreError


def payload(name: str = "Oráculo Local") -> dict[str, object]:
    return {
        "name": name,
        "symbol": "◇",
        "categories": ["Misticismo"],
        "tradition": "Criação local",
        "short_description": "Uma interpretação criada e armazenada somente nesta máquina.",
        "argumentative_style": "Questionamento cuidadoso.",
        "agent_prompt": "Examine premissas e consequências sem inventar citações ou autoridades.",
        "voice_signature": "Serenidade investigativa que distingue premissa e consequência.",
        "speech_rhythm": "Frases breves com uma distinção concreta.",
        "rhetorical_moves": ["isolar uma premissa"],
        "lexical_markers": ["premissa", "consequência"],
        "preferred_concepts": ["limite"],
        "avoid": ["certeza vazia"],
        "participation_weight": 1,
        "color": "#AA8844",
        "tts": {"voice": "pt-br+m1", "speed": 150, "pitch": 40, "amplitude": 150, "gap": 5},
    }


def test_custom_character_crud_is_local_and_does_not_change_defaults(tmp_path: Path) -> None:
    default_path = tmp_path / "defaults.json"
    default_path.write_text("[]", encoding="utf-8")
    custom_path = tmp_path / "runtime" / "custom_characters.json"
    store = CharacterStore(default_path, custom_path)

    created = store.create(payload())
    assert created["id"].startswith("custom-")
    assert created["custom"] is True
    assert created["lexical_markers"] == ["premissa", "consequência"]
    updated = store.update(created["id"], payload("Oráculo Revisado"))
    assert updated["name"] == "Oráculo Revisado"
    assert store.get(created["id"])["name"] == "Oráculo Revisado"

    store.delete(created["id"])
    assert store.list() == []
    assert default_path.read_text(encoding="utf-8") == "[]"


def test_custom_character_rejects_control_characters(tmp_path: Path) -> None:
    default_path = tmp_path / "defaults.json"
    default_path.write_text("[]", encoding="utf-8")
    store = CharacterStore(default_path, tmp_path / "custom.json")

    with pytest.raises(CharacterStoreError, match="controle"):
        store.create(payload("Nome\nquebrado"))
