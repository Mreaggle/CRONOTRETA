#!/usr/bin/env python3
"""Sobe o servidor local e valida o fluxo HTTP que não requer inferência."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def request_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 3,
) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload else None
    request = urllib.request.Request(
        url,
        data=body,
        method=method,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            decoded = json.loads(response.read().decode("utf-8"))
            return response.status, decoded
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError:
            decoded = {"raw": raw}
        return exc.code, decoded


def request_bytes(url: str, *, timeout: float = 3) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers={"Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def wait_for_health(base_url: str, process: subprocess.Popen[bytes]) -> dict[str, Any]:
    deadline = time.monotonic() + 25
    last_error = "servidor ainda não respondeu"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"servidor encerrou prematuramente com código {process.returncode}")
        try:
            status, response = request_json(f"{base_url}/api/health", timeout=1)
            if status == 200 and response.get("ok") is True:
                return response
            last_error = f"HTTP {status}: {response}"
        except (OSError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = str(exc)
        time.sleep(0.2)
    raise RuntimeError(f"health check excedeu 25 segundos: {last_error}")


def run() -> None:
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="conselho-smoke-") as runtime_dir:
        env = os.environ.copy()
        env.update(
            {
                "COUNCIL_HOST": "127.0.0.1",
                "COUNCIL_PORT": str(port),
                "COUNCIL_OPEN_BROWSER": "0",
                "BROWSER_AUTO_OPEN": "0",
                "RUNTIME_DIR": runtime_dir,
                "DETAILED_LOGS": "false",
                "PYTHONPATH": str(ROOT),
            }
        )
        with tempfile.TemporaryFile() as server_output:
            process = subprocess.Popen(
                [sys.executable, "-m", "app"],
                cwd=ROOT,
                env=env,
                stdout=server_output,
                stderr=subprocess.STDOUT,
            )
            try:
                wait_for_health(base_url, process)

                status, index_html = request_bytes(f"{base_url}/")
                assert status == 200, index_html[:500]
                assert b"CRONOTRETA" in index_html
                assert b'<main id="app"' in index_html

                status, favicon = request_bytes(f"{base_url}/favicon.ico")
                assert status == 200, favicon[:500]
                assert b"<svg" in favicon

                status, application_js = request_bytes(f"{base_url}/static/app.js")
                assert status == 200, application_js[:500]
                assert b"CouncilAudioPlayer" in application_js
                assert b"SessionSocket" in application_js

                status, characters_response = request_json(f"{base_url}/api/characters")
                assert status == 200, characters_response
                assert characters_response.get("ok") is True, characters_response
                characters = characters_response.get("data")
                if isinstance(characters, dict):
                    characters = characters.get("characters", characters.get("items"))
                assert isinstance(characters, list), characters_response
                assert len(characters) >= 40, f"catálogo contém apenas {len(characters)} personagens"
                character_ids = [str(item["id"]) for item in characters[:2]]

                payload = {
                    "topic": "A verdade deve servir à vida ou permanecer independente?",
                    "character_ids": character_ids,
                    "model": "modelo-smoke-local:latest",
                    "num_ctx": 8192,
                    "temperature": 0.8,
                    "max_turns": 20,
                    "buffer_mode": "equilibrado",
                    "auto_tts": True,
                    "volume": 0.8,
                    "playback_rate": 1,
                }
                status, session_response = request_json(
                    f"{base_url}/api/sessions", method="POST", payload=payload
                )
                assert status in {200, 201}, session_response
                assert session_response.get("ok") is True, session_response
                session = session_response.get("data")
                assert isinstance(session, dict) and session.get("id"), session_response

                status, fetched_response = request_json(
                    f"{base_url}/api/sessions/{session['id']}"
                )
                assert status == 200, fetched_response
                assert fetched_response.get("ok") is True, fetched_response
                assert fetched_response["data"]["topic"] == payload["topic"]
                print(
                    "Smoke test aprovado: health, frontend, catálogo e sessão HTTP válidos "
                    f"({len(characters)} personagens)."
                )
            except Exception:
                server_output.seek(0)
                output = server_output.read().decode("utf-8", errors="replace")
                if output:
                    print("\nSaída do servidor:\n" + output[-12_000:], file=sys.stderr)
                raise
            finally:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


if __name__ == "__main__":
    run()
