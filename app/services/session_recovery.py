from __future__ import annotations

import logging
from pathlib import Path

from app.database import Database
from app.services.validators import speech_has_forbidden_content


class SessionRecovery:
    def __init__(self, database: Database, audio_root: Path) -> None:
        self.database = database
        self.audio_root = audio_root.resolve()
        self.logger = logging.getLogger(__name__)

    def recover(self) -> int:
        recovered = self.database.recover_interrupted_sessions()
        for session in self.database.list_sessions():
            if session.get("status") != "interrupted":
                continue
            for turn in self.database.get_turns(str(session["id"]), include_discarded=True):
                if turn.get("status") == "ready" and speech_has_forbidden_content(
                    str(turn.get("speech") or "")
                ):
                    if turn.get("audio_path"):
                        self._safe_unlink(Path(str(turn["audio_path"])))
                    self.database.execute("DELETE FROM turns WHERE id = ?", (str(turn["id"]),))
                    self.logger.warning(
                        "Turno estruturalmente inválido removido na recuperação session=%s turn=%s",
                        session["id"],
                        turn.get("turn_number"),
                    )
                    continue
                if turn.get("status") == "ready":
                    candidate = Path(str(turn.get("audio_path") or ""))
                    try:
                        valid = (
                            candidate.resolve().is_relative_to(self.audio_root)
                            and candidate.is_file()
                            and int(turn.get("audio_duration_ms") or 0) > 0
                        )
                    except OSError:
                        valid = False
                    if not valid:
                        self.database.update_turn(str(turn["id"]), status="discarded")
                        continue
                if turn.get("status") != "discarded" or not turn.get("audio_path"):
                    continue
                self._safe_unlink(Path(str(turn["audio_path"])))
        if recovered:
            self.logger.warning("Sessões recuperáveis marcadas como interrompidas: %s", recovered)
        return recovered

    def _safe_unlink(self, candidate: Path) -> None:
        try:
            resolved = candidate.resolve()
            if resolved.is_relative_to(self.audio_root) and resolved.is_file():
                resolved.unlink()
        except OSError as exc:
            self.logger.warning("Não foi possível limpar áudio incompleto: %s", exc)
