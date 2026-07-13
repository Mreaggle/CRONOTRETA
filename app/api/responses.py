from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse


def success(data: Any = None, *, status_code: int = 200) -> JSONResponse:
    return JSONResponse({"ok": True, "data": data, "error": None}, status_code=status_code)


def failure(
    code: str,
    message: str,
    *,
    status_code: int = 400,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    return JSONResponse(
        {
            "ok": False,
            "data": None,
            "error": {"code": code, "message": message, "details": details or {}},
        },
        status_code=status_code,
    )
