from __future__ import annotations

import os
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from app.config import get_settings


def _open_when_ready(url: str) -> None:
    health_url = f"{url}/api/health"
    for _ in range(80):
        try:
            with urllib.request.urlopen(health_url, timeout=0.5) as response:
                if response.status == 200:
                    webbrowser.open(url)
                    return
        except OSError:
            time.sleep(0.25)


def main() -> None:
    settings = get_settings()
    enabled = os.getenv("COUNCIL_OPEN_BROWSER", str(settings.browser_auto_open)).lower()
    if enabled not in {"0", "false", "no", "off"}:
        url = f"http://{settings.host}:{settings.port}"
        threading.Thread(target=_open_when_ready, args=(url,), daemon=True).start()
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        reload=False,
    )


if __name__ == "__main__":
    main()
