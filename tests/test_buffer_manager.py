from __future__ import annotations

import pytest

from app.services.buffer_manager import BufferManager, adaptive_minimum_ready_turns


@pytest.mark.parametrize(
    ("mode", "minimum_turns", "minimum_seconds", "multiplier"),
    [
        ("economico", 5, 18.0, 2.0),
        ("equilibrado", 8, 25.0, 3.0),
        ("seguro", 10, 40.0, 4.0),
    ],
)
def test_target_changes_by_mode_and_latency(
    mode: str, minimum_turns: int, minimum_seconds: float, multiplier: float
) -> None:
    manager = BufferManager(mode)
    assert manager.minimum_ready_turns == minimum_turns
    assert manager.target_seconds == minimum_seconds

    manager.record_generation(20)

    assert manager.target_seconds == min(90.0, max(minimum_seconds, 20 * multiplier))


def test_ready_seconds_are_added_and_consumed_exactly() -> None:
    manager = BufferManager("equilibrado")
    for duration in (3.25, 4.5, 2.0):
        manager.add_ready(duration)

    assert manager.metrics.ready_turns == 3
    assert manager.metrics.ready_seconds == pytest.approx(9.75)
    assert manager.metrics.average_audio_seconds == pytest.approx(3.25)
    assert manager.consume_ready() == pytest.approx(3.25)
    assert manager.metrics.ready_turns == 2
    assert manager.metrics.ready_seconds == pytest.approx(6.5)


def test_can_start_requires_both_turn_count_and_audio_margin() -> None:
    manager = BufferManager("equilibrado")
    for _ in range(8):
        manager.add_ready(3.0)
    assert manager.metrics.ready_seconds == 24
    assert manager.can_start() is False

    manager.add_ready(3.0)
    assert manager.can_start() is True


def test_long_audio_relaxes_turn_floor_when_it_protects_the_target() -> None:
    manager = BufferManager("equilibrado")
    manager.record_generation(10.0)
    for _ in range(3):
        manager.add_ready(26.0)

    assert manager.target_seconds == 30.0
    assert manager.metrics.ready_seconds == 78.0
    assert manager.effective_minimum_ready_turns == 3
    assert manager.can_start() is True


def test_short_audio_keeps_configured_turn_floor() -> None:
    effective = adaptive_minimum_ready_turns(
        8,
        ready_turns=3,
        ready_seconds=30.0,
        target_seconds=25.0,
        average_audio_seconds=10.0,
        ewma_generation_seconds=4.0,
    )

    assert effective == 8


def test_low_high_starvation_and_generation_decisions() -> None:
    manager = BufferManager("economico")
    manager.record_generation(4)
    assert manager.is_starved() is True
    assert manager.is_low() is True
    assert manager.should_generate() is True
    assert manager.metrics.recovery_mode is True

    for _ in range(10):
        manager.add_ready(4)

    assert manager.is_high() is True
    assert manager.should_generate() is False
    assert manager.should_generate(paused=True) is False
    assert manager.metrics.recovery_mode is False


def test_ewma_p95_tts_and_pipeline_metrics_react_to_samples() -> None:
    manager = BufferManager("equilibrado", ewma_alpha=0.5)
    for sample in (2, 4, 10, 3, 5):
        manager.record_generation(sample)
    manager.record_tts(1)
    manager.record_tts(3)
    manager.set_pipeline_counts(generating=1, awaiting_tts=2)

    metrics = manager.as_dict()
    assert metrics["ewma_generation_seconds"] == pytest.approx(4.875, abs=0.001)
    assert metrics["p95_generation_seconds"] == 10
    assert metrics["average_tts_seconds"] == 2
    assert metrics["generating_turns"] == 1
    assert metrics["awaiting_tts"] == 2
