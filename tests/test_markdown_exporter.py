from __future__ import annotations

from pathlib import Path

from app.services.markdown_exporter import MarkdownExporter, safe_filename_fragment


def sample_data() -> tuple[
    dict[str, object],
    list[dict[str, object]],
    list[dict[str, object]],
    list[dict[str, object]],
]:
    session: dict[str, object] = {
        "id": "session-id",
        "topic": "A verdade deve ser útil?",
        "status": "completed",
        "created_at": "2026-07-12T10:00:00+00:00",
        "started_at": "2026-07-12T10:01:00+00:00",
        "model": "modelo-local:4b",
        "num_ctx": 8192,
        "summary_json": {
            "thesis": "Utilidade e verdade não são equivalentes.",
            "agreements": ["A evidência importa."],
            "disagreements": ["O valor prático basta."],
            "open_questions": ["O que conta como útil?"],
        },
        "final_synthesis": {
            "summary": "O conselho preservou a tensão entre precisão e consequência.",
            "agreements": ["A evidência importa."],
            "disagreements": ["O valor prático basta."],
            "open_questions": ["O que conta como útil?"],
            "most_original_moment": "A distinção entre efeito e fundamento.",
        },
    }
    characters: list[dict[str, object]] = [
        {
            "id": "socrates",
            "character_id": "socrates",
            "name": "Sócrates",
            "short_description": "Examina definições.",
        },
        {
            "id": "buda",
            "character_id": "buda",
            "name": "Buda",
            "short_description": "Dissolve falsos extremos.",
        },
    ]
    turns: list[dict[str, object]] = [
        {
            "turn_number": 1,
            "speaker_id": "socrates",
            "speech": "Se é útil, isso já a torna verdadeira?",
            "status": "played",
            "audio_duration_ms": 2400,
        },
        {
            "turn_number": 2,
            "speaker_id": "buda",
            "speech": "Sócrates, efeito e fundamento não precisam coincidir.",
            "status": "played",
            "audio_duration_ms": 3100,
        },
        {
            "turn_number": 3,
            "speaker_id": "buda",
            "speech": "Esta fala não deve aparecer.",
            "status": "discarded",
            "audio_duration_ms": 1000,
        },
    ]
    interventions: list[dict[str, object]] = [
        {"content": "E quando uma crença <útil> causa dano?"},
    ]
    return session, characters, turns, interventions


def test_exports_participants_turns_interventions_and_synthesis(tmp_path: Path) -> None:
    session, characters, turns, interventions = sample_data()
    exporter = MarkdownExporter()

    destination = exporter.export(
        tmp_path / "session.md", session, characters, turns, interventions
    )
    content = destination.read_text(encoding="utf-8")

    assert "# CRONOTRETA" in content
    assert "### Sócrates" in content
    assert "Examina definições." in content
    assert "### 001 — Sócrates" in content
    assert "> Se é útil, isso já a torna verdadeira?" in content
    assert "Esta fala não deve aparecer." not in content
    assert "### Intervenção 1" in content
    assert "&lt;útil&gt;" in content
    assert "O conselho preservou a tensão" in content
    assert "## Acordos" in content
    assert "## Divergências" in content
    assert "## Questões abertas" in content


def test_escapes_content_that_could_become_html_or_markdown_quote() -> None:
    session, characters, turns, interventions = sample_data()
    session["topic"] = "<script>alert(1)</script>"
    turns[0]["speech"] = "linha 1\n\nlinha 2 <tag>"

    content = MarkdownExporter().render(session, characters, turns, interventions)

    assert "<script>" not in content
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in content
    assert "> linha 1\n>\n> linha 2 &lt;tag&gt;" in content


def test_escapes_markdown_structure_in_user_content() -> None:
    session, characters, turns, interventions = sample_data()
    session["topic"] = "# Título\n- item *forte*"

    content = MarkdownExporter().render(session, characters, turns, interventions)

    assert "\\# Título" in content
    assert "\\- item \\*forte\\*" in content


def test_download_filename_is_sanitized_and_dated() -> None:
    session, *_ = sample_data()
    session["topic"] = "  Verdade / utilidade: qual? ../../segredo  "

    filename = MarkdownExporter().download_filename(session)

    assert filename.startswith("cronotreta-2026-07-12-")
    assert filename.endswith(".md")
    assert "/" not in filename
    assert ".." not in filename
    assert safe_filename_fragment("***") == "sessao"
