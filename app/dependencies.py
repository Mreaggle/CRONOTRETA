from __future__ import annotations

from fastapi import Request

from app.database import Database
from app.services.dialogue_engine import DialogueEngine


def get_database(request: Request) -> Database:
    return request.app.state.database


def get_engine(request: Request) -> DialogueEngine:
    return request.app.state.engine
