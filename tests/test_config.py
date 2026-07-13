from __future__ import annotations

import os

from app.config import low_resource_mode


def test_low_resource_mode_respects_explicit_override(monkeypatch) -> None:
    monkeypatch.setenv("COUNCIL_LOW_RESOURCE_MODE", "true")
    assert low_resource_mode() is True

    monkeypatch.setenv("COUNCIL_LOW_RESOURCE_MODE", "false")
    assert low_resource_mode() is False


def test_low_resource_mode_auto_detects_small_cpu(monkeypatch) -> None:
    monkeypatch.setenv("COUNCIL_LOW_RESOURCE_MODE", "auto")
    monkeypatch.setattr(os, "cpu_count", lambda: 2)

    assert low_resource_mode() is True
