from __future__ import annotations

from app.services.context_manager import ContextManager, estimate_context_tokens


def make_turn(number: int) -> dict[str, object]:
    return {
        "id": f"turn-{number}",
        "turn_number": number,
        "speaker_id": f"agent-{number % 3}",
        "speaker_name": f"Agente {number % 3}",
        "speech": f"Argumento contextual número {number}. " + "detalhe " * 50,
        "stance": "nuance",
        "keywords": ["contexto", "memória"],
    }


def test_preserves_topic_and_keeps_only_recent_turn_window() -> None:
    manager = ContextManager("  O universo precisa de um criador?  ", recent_turn_limit=10)
    for number in range(1, 21):
        manager.add_turn(make_turn(number))

    snapshot = manager.snapshot()
    assert snapshot.topic == "O universo precisa de um criador?"
    assert len(snapshot.recent_turns) == 10
    assert snapshot.recent_turns[0]["id"] == "turn-11"
    assert snapshot.recent_turns[-1]["id"] == "turn-20"
    assert "turn-1" not in {turn["id"] for turn in snapshot.recent_turns}
    assert set(snapshot.claims_by_agent) == {"agent-0", "agent-1", "agent-2"}


def test_summary_preserves_positions_questions_and_interventions() -> None:
    manager = ContextManager("Tema filosófico longo")
    manager.add_intervention("  Considerem   as condições materiais. ")
    manager.update_summary(
        {
            "thesis": "A escolha depende das condições.",
            "agreements": ["Há limites."],
            "disagreements": ["O limite elimina toda liberdade."],
            "open_questions": ["Qual limite é decisivo?"],
            "claims_by_agent": {"socrates": "A definição está incompleta."},
            "avoid_repetition": ["Liberdade é ausência de causa."],
            "user_interventions": ["Distingam coerção e causa."],
        },
        at_turn=10,
    )

    snapshot = manager.snapshot()
    assert snapshot.summary["thesis"].startswith("A escolha")
    assert snapshot.claims_by_agent["socrates"].startswith("A definição")
    assert snapshot.open_questions == ["Qual limite é decisivo?"]
    assert snapshot.agreements == ["Há limites."]
    assert snapshot.disagreements
    assert snapshot.interventions == [
        "Distingam coerção e causa.",
        "Considerem as condições materiais.",
    ]


def test_summary_trigger_respects_buffer_health_and_ten_turn_interval() -> None:
    manager = ContextManager("A ordem é superior ao caos?")
    for number in range(1, 11):
        manager.add_turn(make_turn(number))

    assert manager.needs_summary(buffer_healthy=False) is False
    assert manager.needs_summary(buffer_healthy=True) is True
    manager.update_summary({"thesis": "Resumo curto."}, at_turn=10)
    assert manager.needs_summary(buffer_healthy=True) is False


def test_compaction_removes_old_content_but_keeps_six_latest_turns() -> None:
    manager = ContextManager("A consciência pode surgir de uma máquina?", num_ctx=4096)
    for number in range(1, 13):
        manager.add_turn(make_turn(number))
    before = manager.estimated_tokens()

    compacted = manager.compact_to_budget(max_tokens=250)

    assert compacted.topic == "A consciência pode surgir de uma máquina?"
    assert len(compacted.recent_turns) == 6
    assert compacted.recent_turns[-1]["id"] == "turn-12"
    assert manager.estimated_tokens() < before
    assert estimate_context_tokens("a" * 35) == 10
