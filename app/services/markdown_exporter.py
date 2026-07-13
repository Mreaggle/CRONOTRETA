from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any


def markdown_text(value: Any) -> str:
    text = str(value or "").replace("\x00", "").replace("\r\n", "\n")
    text = text.replace("\\", "\\\\").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"([`*_\[\]#+!|])", r"\\\1", text)
    return re.sub(r"(?m)^([ \t]*)([-+])(?=\s)", r"\1\\\2", text)


def quote(value: Any) -> str:
    text = markdown_text(value).strip() or "—"
    return "\n".join(f"> {line}" if line else ">" for line in text.splitlines())


def safe_filename_fragment(topic: str, limit: int = 48) -> str:
    normalized = topic.lower().strip()
    normalized = re.sub(r"[^a-z0-9áàâãéêíóôõúç]+", "-", normalized, flags=re.IGNORECASE)
    normalized = normalized.strip("-")[:limit].rstrip("-")
    return normalized or "sessao"


class MarkdownExporter:
    def render(
        self,
        session: dict[str, Any],
        characters: list[dict[str, Any]],
        turns: list[dict[str, Any]],
        interventions: list[dict[str, Any]],
    ) -> str:
        character_by_id = {str(item["id"]): item for item in characters}
        synthesis = self._parse_object(session.get("final_synthesis"))
        summary = self._parse_object(session.get("summary_json"))
        started = session.get("started_at") or session.get("created_at") or "—"
        participant_names = ", ".join(
            character_by_id.get(str(item.get("character_id", item.get("id"))), item).get(
                "name", str(item.get("character_id", item.get("id", "?")))
            )
            for item in characters
        )
        completed_turns = [turn for turn in turns if turn.get("status") != "discarded"]
        duration_ms = sum(int(turn.get("audio_duration_ms") or 0) for turn in completed_turns)
        lines = [
            "# CRONOTRETA", "", "## Tema", "",
            markdown_text(session.get("topic", "")), "", "## Informações da sessão", "",
            f"- Data: {markdown_text(started)}",
            f"- Modelo: {markdown_text(session.get('model', '—'))}",
            f"- Contexto: {int(session.get('num_ctx') or 0):,} tokens".replace(",", "."),
            f"- Participantes: {markdown_text(participant_names)}",
            f"- Número de falas: {len(completed_turns)}",
            f"- Duração de áudio: {duration_ms / 1000:.1f} segundos",
            f"- Estado: {markdown_text(session.get('status', '—'))}",
            "", "## Participantes", "",
        ]
        for character in characters:
            lines.extend(
                [
                    f"### {markdown_text(character.get('name', character.get('character_id', '?')))}",
                    "", markdown_text(character.get("short_description", "")), "",
                ]
            )
        lines.extend(["## Diálogo", ""])
        for turn in completed_turns:
            character = character_by_id.get(str(turn.get("speaker_id")), {})
            name = character.get("name", turn.get("speaker_id", "Desconhecido"))
            lines.extend(
                [
                    f"### {int(turn.get('turn_number') or 0):03d} — {markdown_text(name)}",
                    "", quote(turn.get("speech", "")), "",
                ]
            )
        lines.extend(["## Intervenções do usuário", ""])
        if interventions:
            for index, intervention in enumerate(interventions, 1):
                lines.extend([f"### Intervenção {index}", "", quote(intervention.get("content")), ""])
        else:
            lines.extend(["Nenhuma intervenção.", ""])
        final_summary = synthesis.get("summary") or summary.get("thesis") or "Síntese indisponível."
        lines.extend(["## Síntese final", "", markdown_text(final_summary), ""])
        for heading, key in (
            ("Acordos", "agreements"),
            ("Divergências", "disagreements"),
            ("Questões abertas", "open_questions"),
        ):
            values = synthesis.get(key) or summary.get(key) or []
            lines.extend([f"## {heading}", ""])
            lines.extend(f"- {markdown_text(item)}" for item in values)
            if not values:
                lines.append("- Nenhum item registrado.")
            lines.append("")
        lines.extend(["---", "", "*Gerado localmente por CRONOTRETA.*", ""])
        return "\n".join(lines)

    def export(
        self,
        destination: Path,
        session: dict[str, Any],
        characters: list[dict[str, Any]],
        turns: list[dict[str, Any]],
        interventions: list[dict[str, Any]],
    ) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            self.render(session, characters, turns, interventions), encoding="utf-8"
        )
        return destination

    def download_filename(self, session: dict[str, Any]) -> str:
        raw_date = str(session.get("created_at") or "")[:10]
        try:
            date = datetime.fromisoformat(raw_date).date().isoformat()
        except ValueError:
            date = datetime.now().date().isoformat()
        return f"cronotreta-{date}-{safe_filename_fragment(str(session.get('topic', '')))}.md"

    @staticmethod
    def _parse_object(raw: Any) -> dict[str, Any]:
        if isinstance(raw, dict):
            return raw
        try:
            parsed = json.loads(raw or "{}")
            return parsed if isinstance(parsed, dict) else {}
        except (json.JSONDecodeError, TypeError):
            return {}
