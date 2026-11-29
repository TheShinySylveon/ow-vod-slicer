"""Desktop-mode request guard: only the app itself may talk to the local API.

The backend listens on 127.0.0.1 with no login (it's a single-user desktop
app), so the threat is web pages open in the user's browser:

- **DNS rebinding:** a page on evil.example resolves its own hostname to
  127.0.0.1 and becomes "same-origin" with the API. Its requests still carry
  `Host: evil.example:<port>`, so only Host values naming the loopback
  address are accepted.
- **Cross-site requests:** browsers attach an `Origin` header to every
  cross-origin fetch/XHR and to every non-GET request (including form posts).
  Only the Tauri webview's origins are accepted. Requests with no Origin come
  from the Tauri shell's own proxy (Rust), or from plain media/navigation
  loads (`<video src>`, `<img src>`, links), whose responses another site
  cannot read.

Extra origins (e.g. the Vite dev server during development) can be allowed
with EXTRA_ALLOWED_ORIGINS="http://localhost:5173,...".
"""

import json
import logging
import os
from typing import Iterable, Set

logger = logging.getLogger(__name__)

# Origins the Tauri v2 webview uses: Windows (WebView2) serves the app from
# http(s)://tauri.localhost, macOS/Linux use the tauri:// scheme.
TAURI_ORIGINS = (
    "http://tauri.localhost",
    "https://tauri.localhost",
    "tauri://localhost",
)


def allowed_origins() -> Set[str]:
    extra = os.environ.get("EXTRA_ALLOWED_ORIGINS", "")
    return set(TAURI_ORIGINS) | {o.strip().rstrip("/") for o in extra.split(",") if o.strip()}


def allowed_hosts(port: int) -> Set[str]:
    return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}


class DesktopRequestGuard:
    """ASGI middleware rejecting requests whose Host or Origin isn't the app's."""

    def __init__(self, app, port: int, origins: Iterable[str]):
        self.app = app
        self.hosts = allowed_hosts(port)
        self.origins = set(origins)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host", "").lower()
        origin = headers.get("origin")

        if host not in self.hosts:
            return await self._reject(send, scope, f"host {host!r}")
        if origin is not None and origin.rstrip("/") not in self.origins:
            return await self._reject(send, scope, f"origin {origin!r}")
        return await self.app(scope, receive, send)

    async def _reject(self, send, scope, reason: str):
        logger.warning(f"Blocked {scope.get('method')} {scope.get('path')}: untrusted {reason}")
        body = json.dumps({"detail": "Request blocked: not from the OW VOD Slicer app."}).encode()
        await send({
            "type": "http.response.start",
            "status": 403,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        })
        await send({"type": "http.response.body", "body": body})
