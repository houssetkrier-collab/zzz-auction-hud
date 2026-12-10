"""Zero-dependency LAN Web Mirror serving the Mobile PWA + live PC HUD JSON API."""

from __future__ import annotations

import json
import mimetypes
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


class LanWebMirror:
    """Serves the responsive Mobile PWA (docs/) and live read-only /api/state endpoint."""

    def __init__(self, state_provider: Callable[[], Dict[str, Any]], port: int = 18765) -> None:
        self._state_provider = state_provider
        self.port = port
        self._docs_dir = Path(__file__).resolve().parents[2] / "docs"
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def url(self) -> str:
        return f"http://{get_lan_ip()}:{self.port}"

    def start(self) -> str:
        if self._server is not None:
            return self.url

        provider = self._state_provider
        docs_dir = self._docs_dir

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                clean_path = self.path.split("?", 1)[0]
                if clean_path == "/api/state":
                    data = json.dumps(provider(), ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return

                rel = "index.html" if clean_path in ("", "/") else clean_path.lstrip("/")
                target = (docs_dir / rel).resolve()
                # Prevent path traversal outside docs_dir
                if not str(target).startswith(str(docs_dir.resolve())) or not target.is_file():
                    self.send_error(404, "Not Found")
                    return

                ctype, _ = mimetypes.guess_type(str(target))
                if target.suffix == ".json":
                    ctype = "application/json; charset=utf-8"
                elif target.suffix == ".html":
                    ctype = "text/html; charset=utf-8"
                body = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype or "application/octet-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._server = ThreadingHTTPServer(("0.0.0.0", self.port), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, name="zzz-web-mirror", daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
            self._thread = None
