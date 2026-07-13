from __future__ import annotations

from typing import Any


SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "thesis": {"type": "string"},
        "agreements": {"type": "array", "items": {"type": "string"}},
        "disagreements": {"type": "array", "items": {"type": "string"}},
        "open_questions": {"type": "array", "items": {"type": "string"}},
        "claims_by_agent": {"type": "object", "additionalProperties": {"type": "string"}},
        "important_terms": {"type": "array", "items": {"type": "string"}},
        "avoid_repetition": {"type": "array", "items": {"type": "string"}},
        "user_interventions": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "thesis", "agreements", "disagreements", "open_questions", "claims_by_agent",
        "important_terms", "avoid_repetition", "user_interventions",
    ],
    "additionalProperties": False,
}

FINAL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "agreements": {"type": "array", "items": {"type": "string"}},
        "disagreements": {"type": "array", "items": {"type": "string"}},
        "open_questions": {"type": "array", "items": {"type": "string"}},
        "most_original_moment": {"type": "string"},
    },
    "required": [
        "summary", "agreements", "disagreements", "open_questions", "most_original_moment",
    ],
    "additionalProperties": False,
}


def fallback_final(summary: dict[str, Any]) -> dict[str, Any]:
    return {
        "summary": summary.get("thesis") or "A sessão foi encerrada sem síntese adicional.",
        "agreements": list(summary.get("agreements") or []),
        "disagreements": list(summary.get("disagreements") or []),
        "open_questions": list(summary.get("open_questions") or []),
        "most_original_moment": "Não identificado pelo resumo disponível.",
    }
