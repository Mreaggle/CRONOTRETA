from __future__ import annotations

from collections import Counter

import pytest

from app.services.speaker_scheduler import SpeakerScheduler


@pytest.mark.parametrize("size", [2, 8, 12])
def test_never_repeats_and_distributes_speakers(size: int) -> None:
    speakers = [f"agent-{index}" for index in range(size)]
    scheduler = SpeakerScheduler(speakers, session_id="session-distribution")
    sequence = [scheduler.next_speaker() for _ in range(size * 8)]

    assert all(left != right for left, right in zip(sequence, sequence[1:]))
    counts = Counter(sequence)
    assert set(counts) == set(speakers)
    assert max(counts.values()) - min(counts.values()) <= 1
    for start in range(0, len(sequence), size):
        assert set(sequence[start : start + size]) == set(speakers)


def test_same_seed_produces_identical_schedule_and_movements() -> None:
    speakers = ["buda", "socrates", "spinoza", "atena"]
    left = SpeakerScheduler(speakers, seed="id-estavel")
    right = SpeakerScheduler(speakers, seed="id-estavel")

    left_result = [(left.next_speaker(), left.rhetorical_movement()) for _ in range(40)]
    right_result = [(right.next_speaker(), right.rhetorical_movement()) for _ in range(40)]

    assert left_result == right_result


def test_intervention_prefers_someone_outside_recent_exchange() -> None:
    speakers = ["a", "b", "c", "d", "e", "f"]
    scheduler = SpeakerScheduler(speakers, seed="intervencao")
    for _ in range(5):
        scheduler.next_speaker()
    recent = set(list(scheduler.history)[-3:])

    chosen = scheduler.next_speaker(after_intervention=True)

    assert chosen not in recent
    assert chosen != list(scheduler.history)[-2]


def test_participation_weight_affects_long_term_opportunity_without_monopoly() -> None:
    scheduler = SpeakerScheduler(
        ["a", "b", "c"], seed="pesos", participation_weights={"a": 2, "b": 1, "c": 1}
    )
    sequence = [scheduler.next_speaker() for _ in range(60)]

    assert all(left != right for left, right in zip(sequence, sequence[1:]))
    counts = Counter(sequence)
    assert counts["a"] >= counts["b"]
    assert counts["b"] > 0 and counts["c"] > 0


def test_rejects_invalid_council_size() -> None:
    with pytest.raises(ValueError):
        SpeakerScheduler(["sozinho"])
    with pytest.raises(ValueError):
        SpeakerScheduler([str(index) for index in range(13)])
