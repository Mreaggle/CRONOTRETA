"""Janela ativa de memória com orçamento conservador de tokens."""

from __future__ import annotations

import json
import math
from copy import deepcopy
from typing import Any, Mapping

from ..models import ContextSnapshot


def estimate_context_tokens(value: str | Mapping[str, Any] | list[Any]) -> int:
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return math.ceil(len(value) / 3.5)


class ContextManager:
    def __init__(self, topic: str, num_ctx: int = 8192, *, recent_turn_limit: int = 12) -> None:
        if not topic.strip():
            raise ValueError("Tema não pode estar vazio")
        self.topic = topic.strip()
        self.num_ctx = num_ctx
        self.recent_turn_limit = min(12, max(8, recent_turn_limit))
        self.summary: dict[str, Any] = {}
        self.recent_turns: list[dict[str, Any]] = []
        self.claims_by_agent: dict[str, str] = {}
        self.open_questions: list[str] = []
        self.agreements: list[str] = []
        self.disagreements: list[str] = []
        self.interventions: list[str] = []
        self.avoid_repetition: list[str] = []
        self.last_summary_turn = 0
        self.total_turns = 0

    def add_turn(self, turn: Mapping[str, Any]) -> None:
        compact = {
            "id": str(turn.get("id", "")),
            "speaker_id": str(turn.get("speaker_id", "")),
            "speaker_name": str(turn.get("speaker_name", turn.get("speaker_id", ""))),
            "speech": str(turn.get("speech", ""))[:260],
            "stance": str(turn.get("stance", "nuance")),
            "keywords": [str(item)[:60] for item in turn.get("keywords", [])][:5],
        }
        self.recent_turns.append(compact)
        self.recent_turns = self.recent_turns[-self.recent_turn_limit :]
        self.total_turns = max(self.total_turns + 1, int(turn.get("turn_number", 0)))
        speaker = compact["speaker_id"]
        if speaker:
            self.claims_by_agent[speaker] = compact["speech"]
        if compact["speech"]:
            self.avoid_repetition.append(compact["speech"])
            self.avoid_repetition = self.avoid_repetition[-12:]

    def add_intervention(self, content: str) -> None:
        content = " ".join(content.split()).strip()
        if content:
            self.interventions.append(content[:2000])
            self.interventions = self.interventions[-6:]

    def update_summary(self, summary: Mapping[str, Any], *, at_turn: int | None = None) -> None:
        safe = deepcopy(dict(summary))
        self.summary = safe
        self.claims_by_agent.update({str(k): str(v) for k, v in safe.get("claims_by_agent", {}).items()})
        self.open_questions = [str(item) for item in safe.get("open_questions", [])][:12]
        self.agreements = [str(item) for item in safe.get("agreements", [])][:12]
        self.disagreements = [str(item) for item in safe.get("disagreements", [])][:12]
        self.avoid_repetition = [str(item) for item in safe.get("avoid_repetition", [])][-12:]
        summary_interventions = [str(item) for item in safe.get("user_interventions", [])]
        self.interventions = list(dict.fromkeys(summary_interventions + self.interventions))[-6:]
        self.last_summary_turn = at_turn if at_turn is not None else self.total_turns

    def snapshot(self) -> ContextSnapshot:
        return ContextSnapshot(
            topic=self.topic,
            summary=deepcopy(self.summary),
            recent_turns=deepcopy(self.recent_turns),
            claims_by_agent=dict(self.claims_by_agent),
            open_questions=list(self.open_questions),
            agreements=list(self.agreements),
            disagreements=list(self.disagreements),
            interventions=list(self.interventions),
            avoid_repetition=list(self.avoid_repetition),
        )

    def estimated_tokens(self) -> int:
        return estimate_context_tokens(self.snapshot().__dict__ if hasattr(self.snapshot(), "__dict__") else {
            "topic": self.topic,
            "summary": self.summary,
            "recent_turns": self.recent_turns,
            "claims_by_agent": self.claims_by_agent,
            "open_questions": self.open_questions,
            "agreements": self.agreements,
            "disagreements": self.disagreements,
            "interventions": self.interventions,
            "avoid_repetition": self.avoid_repetition,
        })

    def needs_summary(self, *, buffer_healthy: bool = True) -> bool:
        if not buffer_healthy:
            return False
        unsummarized = self.total_turns - self.last_summary_turn
        return unsummarized >= 10 or self.estimated_tokens() >= math.floor(self.num_ctx * 0.70)

    def compact_to_budget(self, max_tokens: int | None = None) -> ContextSnapshot:
        budget = max_tokens or math.floor(self.num_ctx * 0.70)
        while self.estimated_tokens() > budget and len(self.recent_turns) > 6:
            self.recent_turns.pop(0)
        while self.estimated_tokens() > budget and len(self.avoid_repetition) > 4:
            self.avoid_repetition.pop(0)
        while self.estimated_tokens() > budget and len(self.open_questions) > 3:
            self.open_questions.pop()
        return self.snapshot()
