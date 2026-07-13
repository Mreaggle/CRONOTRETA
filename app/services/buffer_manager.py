"""Métricas e decisões do buffer adaptativo em três estágios."""

from __future__ import annotations

import math
import statistics
from collections import deque

from ..config import BUFFER_POLICIES
from ..models import BufferMetrics, BufferMode


def adaptive_minimum_ready_turns(
    configured_minimum: int,
    *,
    ready_turns: int,
    ready_seconds: float,
    target_seconds: float,
    average_audio_seconds: float,
    ewma_generation_seconds: float,
) -> int:
    """Relax the turn floor only when real audio provides ample protection."""
    configured = max(1, int(configured_minimum))
    if ready_turns < 3 or average_audio_seconds <= 0:
        return configured
    ample_margin = ready_seconds >= max(
        target_seconds * 1.5,
        target_seconds + max(0.0, ewma_generation_seconds),
    )
    if not ample_margin:
        return configured
    turns_for_target = math.ceil(target_seconds / average_audio_seconds) + 1
    return max(3, min(configured, turns_for_target))


class BufferManager:
    def __init__(self, mode: BufferMode | str = BufferMode.BALANCED, *, ewma_alpha: float = 0.3) -> None:
        self.mode = BufferMode(mode)
        self.policy = BUFFER_POLICIES[self.mode.value]
        self.ewma_alpha = min(1.0, max(0.01, ewma_alpha))
        self.metrics = BufferMetrics()
        self._ready_durations: deque[float] = deque()
        self._generation_samples: deque[float] = deque(maxlen=50)
        self._tts_samples: deque[float] = deque(maxlen=50)
        self._audio_samples: deque[float] = deque(maxlen=50)

    @property
    def target_seconds(self) -> float:
        latency_target = self.metrics.ewma_generation_seconds * self.policy.latency_multiplier
        return min(90.0, max(self.policy.minimum_seconds, latency_target))

    @property
    def low_water_seconds(self) -> float:
        return max(2.0, self.target_seconds * 0.45)

    @property
    def high_water_seconds(self) -> float:
        return self.target_seconds * 2.0

    @property
    def minimum_ready_turns(self) -> int:
        return self.policy.minimum_ready_turns

    @property
    def effective_minimum_ready_turns(self) -> int:
        return adaptive_minimum_ready_turns(
            self.minimum_ready_turns,
            ready_turns=self.metrics.ready_turns,
            ready_seconds=self.metrics.ready_seconds,
            target_seconds=self.target_seconds,
            average_audio_seconds=self.metrics.average_audio_seconds,
            ewma_generation_seconds=self.metrics.ewma_generation_seconds,
        )

    def add_ready(self, duration_seconds: float) -> None:
        duration = max(0.0, float(duration_seconds))
        self._ready_durations.append(duration)
        self.metrics.ready_turns = len(self._ready_durations)
        self.metrics.ready_seconds = sum(self._ready_durations)
        if duration:
            self._audio_samples.append(duration)
            self.metrics.average_audio_seconds = statistics.fmean(self._audio_samples)
        self._refresh_recovery()

    def consume_ready(self, duration_seconds: float | None = None) -> float:
        if self._ready_durations:
            consumed = self._ready_durations.popleft()
        else:
            consumed = max(0.0, float(duration_seconds or 0))
        self.metrics.ready_turns = len(self._ready_durations)
        self.metrics.ready_seconds = max(0.0, sum(self._ready_durations))
        self._refresh_recovery()
        return consumed

    remove_ready = consume_ready

    def clear_ready(self) -> None:
        self._ready_durations.clear()
        self.metrics.ready_turns = 0
        self.metrics.ready_seconds = 0.0
        self._refresh_recovery()

    def record_generation(self, seconds: float) -> None:
        sample = max(0.0, float(seconds))
        self._generation_samples.append(sample)
        current = self.metrics.ewma_generation_seconds
        self.metrics.ewma_generation_seconds = sample if current <= 0 else self.ewma_alpha * sample + (1 - self.ewma_alpha) * current
        ordered = sorted(self._generation_samples)
        index = max(0, math.ceil(0.95 * len(ordered)) - 1)
        self.metrics.p95_generation_seconds = ordered[index] if ordered else 0.0
        self._refresh_recovery()

    def record_tts(self, seconds: float) -> None:
        self._tts_samples.append(max(0.0, float(seconds)))
        self.metrics.average_tts_seconds = statistics.fmean(self._tts_samples)

    def set_pipeline_counts(self, *, generating: int | None = None, awaiting_tts: int | None = None) -> None:
        if generating is not None:
            self.metrics.generating_turns = max(0, generating)
        if awaiting_tts is not None:
            self.metrics.awaiting_tts = max(0, awaiting_tts)

    def can_start(self) -> bool:
        return (
            self.metrics.ready_turns >= self.effective_minimum_ready_turns
            and self.metrics.ready_seconds >= self.target_seconds
        )

    def is_low(self) -> bool:
        return self.metrics.ready_seconds < self.low_water_seconds

    def should_generate(self, paused: bool = False) -> bool:
        limit = self.high_water_seconds
        if paused:
            return self.metrics.ready_seconds < limit
        return self.metrics.ready_seconds < self.target_seconds or self.metrics.ready_turns < self.minimum_ready_turns

    def is_high(self) -> bool:
        return self.metrics.ready_seconds >= self.high_water_seconds

    def is_starved(self) -> bool:
        return self.metrics.ready_turns == 0 or self.metrics.ready_seconds <= 0

    def _refresh_recovery(self) -> None:
        self.metrics.recovery_mode = self.is_low() and bool(self._generation_samples)

    def as_dict(self) -> dict[str, float | int | bool | str]:
        return {
            "mode": self.mode.value,
            "ready_turns": self.metrics.ready_turns,
            "ready_seconds": round(self.metrics.ready_seconds, 3),
            "generating_turns": self.metrics.generating_turns,
            "awaiting_tts": self.metrics.awaiting_tts,
            "target_seconds": round(self.target_seconds, 3),
            "minimum_ready_turns": self.effective_minimum_ready_turns,
            "configured_minimum_ready_turns": self.minimum_ready_turns,
            "low_water_seconds": round(self.low_water_seconds, 3),
            "high_water_seconds": round(self.high_water_seconds, 3),
            "ewma_generation_seconds": round(self.metrics.ewma_generation_seconds, 3),
            "p95_generation_seconds": round(self.metrics.p95_generation_seconds, 3),
            "average_tts_seconds": round(self.metrics.average_tts_seconds, 3),
            "average_audio_seconds": round(self.metrics.average_audio_seconds, 3),
            "recovery_mode": self.metrics.recovery_mode,
        }
