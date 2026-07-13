"""Escalonamento determinístico, justo e testável de participantes."""

from __future__ import annotations

import hashlib
import random
from collections import Counter, deque
from typing import Iterable, Mapping


MOVEMENT_WEIGHTS: tuple[tuple[str, int], ...] = (
    ("discordancia", 30),
    ("nuance", 25),
    ("concordancia", 20),
    ("pergunta", 10),
    ("sintese", 10),
    ("provocacao", 5),
)


class SpeakerScheduler:
    def __init__(
        self,
        character_ids: Iterable[str],
        session_id: str | None = None,
        *,
        seed: str | int | None = None,
        participation_weights: Mapping[str, float] | None = None,
    ) -> None:
        self.character_ids = tuple(dict.fromkeys(character_ids))
        if len(self.character_ids) < 2:
            raise ValueError("O conselho requer ao menos dois personagens")
        if len(self.character_ids) > 12:
            raise ValueError("O conselho aceita no máximo doze personagens")
        seed_source = str(seed if seed is not None else session_id or "conselho")
        stable_seed = int.from_bytes(hashlib.sha256(seed_source.encode("utf-8")).digest()[:8], "big")
        self._random = random.Random(stable_seed)
        self.weights = {item: max(0.1, float((participation_weights or {}).get(item, 1.0))) for item in self.character_ids}
        self.counts: Counter[str] = Counter()
        self.round = 0
        self.position = 0
        self.last_speaker: str | None = None
        self.history: deque[str] = deque(maxlen=max(24, len(self.character_ids) * 3))
        self._round_queue: deque[str] = deque()

    def _new_round(self) -> None:
        candidates = list(self.character_ids)
        self._random.shuffle(candidates)
        # Menor participação relativa vem primeiro; o índice aleatório desempata.
        random_rank = {speaker: index for index, speaker in enumerate(candidates)}
        candidates.sort(key=lambda speaker: (self.counts[speaker] / self.weights[speaker], random_rank[speaker]))
        if candidates and candidates[0] == self.last_speaker:
            candidates.append(candidates.pop(0))
        self._round_queue.extend(candidates)
        self.round += 1
        self.position = 0

    def next_speaker(self, *, after_intervention: bool = False) -> str:
        if not self._round_queue:
            self._new_round()
        candidates = list(self._round_queue)
        eligible = [speaker for speaker in candidates if speaker != self.last_speaker]
        if after_intervention:
            recent = set(list(self.history)[-max(1, len(self.character_ids) // 2) :])
            fresh = [speaker for speaker in eligible if speaker not in recent]
            if fresh:
                eligible = fresh
        if not eligible:
            self._new_round()
            eligible = [speaker for speaker in self._round_queue if speaker != self.last_speaker]
        min_score = min(self.counts[speaker] / self.weights[speaker] for speaker in eligible)
        balanced = [speaker for speaker in eligible if self.counts[speaker] / self.weights[speaker] == min_score]
        chosen = next(speaker for speaker in self._round_queue if speaker in balanced)
        self._round_queue.remove(chosen)
        self.last_speaker = chosen
        self.history.append(chosen)
        self.counts[chosen] += 1
        self.position += 1
        return chosen

    def rhetorical_movement(self) -> str:
        draw = self._random.randrange(100)
        cumulative = 0
        for movement, weight in MOVEMENT_WEIGHTS:
            cumulative += weight
            if draw < cumulative:
                return movement
        return "nuance"

    def force_direct_reference(self, next_turn_number: int) -> bool:
        # Alterna 5 e 6 de forma determinística para evitar uma cadência mecânica.
        return next_turn_number > 1 and next_turn_number % (5 + self._random.randrange(2)) == 0

    def priority_interlocutor(self, speaker: str) -> str | None:
        """Evita duopólios escolhendo alguém pouco presente nas últimas trocas."""
        recent = list(self.history)[-4:]
        frequencies = Counter(recent)
        candidates = [item for item in self.character_ids if item != speaker]
        return min(candidates, key=lambda item: (frequencies[item], self.counts[item] / self.weights[item], item))

    def snapshot(self) -> dict[str, object]:
        return {
            "round": self.round,
            "position": self.position,
            "last_speaker": self.last_speaker,
            "counts": dict(self.counts),
            "pending_round": list(self._round_queue),
            "history": list(self.history),
        }


    def restore(self, state: Mapping[str, object]) -> None:
        counts = state.get("counts", {})
        self.counts = Counter({str(key): int(value) for key, value in dict(counts).items()})
        self.round = int(state.get("round", 0))
        self.position = int(state.get("position", 0))
        last = state.get("last_speaker")
        self.last_speaker = str(last) if last else None
        self._round_queue = deque(str(item) for item in state.get("pending_round", []))
        self.history = deque((str(item) for item in state.get("history", [])), maxlen=max(24, len(self.character_ids) * 3))
