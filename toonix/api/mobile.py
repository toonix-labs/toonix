"""Phone access on the home network (PWA option A, decided by the user 2026-11-20): off by default, HTTP on the LAN.

Turning it on (Settings, on this computer) starts a SECOND listener on 0.0.0.0:<TOONIX_MOBILE_PORT> (default: the
main port + 1) inside this process; the main server stays on 127.0.0.1. Every request on that listener needs the
pairing secret: the link http://<lan-ip>:<port>/?pair=<secret> stores it in an HttpOnly cookie. The secret lives
only in memory (a restart turns phone access off) and phone access turns itself off after `hours`.
From the phone: no logs/diagnostics, no changes to settings, API keys, updates, store, plugins, fonts or models.
Traffic is not encrypted inside the home network (the user's choice: option A).

Routes (this computer only; refused from the phone):
  GET  /api/mobile                      {"enabled", "port", "url"?, "expires_at"?}
  GET  /api/mobile/qr.svg               QR code of the pairing link (404 while off; never cached)
  POST /api/mobile/enable  {"hours"?}   1-12 (default 4): new secret, starts the listener
  POST /api/mobile/disable
"""
from __future__ import annotations

import hmac
import logging
import os
import secrets
import socket
import threading
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from ..config import Settings
from ..errors import InvalidOptionsError, ToonixError

log = logging.getLogger("toonix.mobile")

COOKIE = "toonix_mobile"
MAX_FAILURES = 10                      # wrong secrets from one address before it is refused for the session
ALWAYS_BLOCKED = ("/api/mobile", "/api/diagnostics", "/api/release", "/api/window")
WRITE_BLOCKED = ("/api/settings", "/api/onboarding/preconfig", "/api/update", "/api/store", "/api/translate/providers", "/api/translate/router",
                 "/api/translate/usage", "/api/translate/models", "/api/plugins", "/api/fonts", "/api/ocr/engines")


def lan_ip() -> str:
    """This computer's address on the home network (no packet is sent: a UDP connect only picks the route)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _under(path: str, prefixes: tuple[str, ...]) -> bool:
    return any(path == p or path.startswith(p + "/") for p in prefixes)


class MobileAccess:
    def __init__(self, app: FastAPI, settings: Settings) -> None:
        self.app = app
        self.port = int(os.environ.get("TOONIX_MOBILE_PORT") or settings.port + 1)
        self.secret: str | None = None
        self.expires_at = 0.0
        self.failures: dict[str, int] = {}
        self._server = None
        self._thread: threading.Thread | None = None
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()

    # ---- state ------------------------------------------------------------------------------------
    def active(self) -> bool:
        return self.secret is not None and time.time() < self.expires_at

    def status(self) -> dict:
        if not self.active():
            return {"enabled": False, "port": self.port}
        return {"enabled": True, "port": self.port, "expires_at": self.expires_at,
                "url": f"http://{lan_ip()}:{self.port}/?pair={self.secret}"}

    def enable(self, hours: object = 4) -> dict:
        try:
            hours = float(hours)
        except (TypeError, ValueError):
            raise InvalidOptionsError("Hours must be a number from 1 to 12.") from None
        if not 1 <= hours <= 12:
            raise InvalidOptionsError("Hours must be a number from 1 to 12.")
        with self._lock:
            self.secret = secrets.token_urlsafe(32)      # a new secret: phones paired before must pair again
            self.expires_at = time.time() + hours * 3600
            self.failures.clear()
            if self._timer:
                self._timer.cancel()
            self._timer = threading.Timer(hours * 3600, self.disable)
            self._timer.daemon = True
            self._timer.start()
            if self._thread is None or not self._thread.is_alive():
                try:
                    self._start()
                except Exception:
                    self.secret, self.expires_at = None, 0.0
                    raise
        log.info("Phone access on: port %d for %.1f h", self.port, hours)
        return self.status()

    def disable(self) -> dict:
        with self._lock:
            self.secret, self.expires_at = None, 0.0
            if self._timer:
                self._timer.cancel()
                self._timer = None
            server, thread = self._server, self._thread
            self._server = self._thread = None
        if server is not None:
            server.should_exit = True
        if thread is not None and thread is not threading.current_thread():
            thread.join(10)
        log.info("Phone access off")
        return self.status()

    def _start(self) -> None:
        import uvicorn
        config = uvicorn.Config(self.app, host="0.0.0.0", port=self.port, log_config=None, lifespan="off")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True, name="toonix-phone-access")
        thread.start()
        deadline = time.time() + 10
        while not server.started:
            if not thread.is_alive() or time.time() > deadline:
                server.should_exit = True
                raise ToonixError(f"Could not open port {self.port} for phone access (in use or blocked). "
                                  "Set TOONIX_MOBILE_PORT to a free port.")
            time.sleep(0.05)
        self._server, self._thread = server, thread

    # ---- the gate (app.py middleware) ---------------------------------------------------------------
    def from_phone(self, request: Request) -> bool:
        """Arrived on the phone listener: decided by the local socket the request came in on, which the
        phone cannot choose (the main server listens only on 127.0.0.1). Only the port decides: while the listener
        is starting or stopping, its requests must still meet the gate (which refuses them when off)."""
        server = request.scope.get("server") or (None, None)
        return server[1] == self.port

    def gate(self, request: Request):
        """None = let the request through; otherwise the response that refuses it."""
        if not self.from_phone(request):
            return None
        client = (request.client.host if request.client else "") or "?"
        if not self.active():
            return _refuse(403, "phone_access_off", "Phone access is off. Turn it on in Settings → Updates · phone on the computer.")
        if self.failures.get(client, 0) >= MAX_FAILURES:
            return _refuse(429, "too_many_attempts", "Too many wrong pairing links from this device.")
        pair = request.query_params.get("pair")
        if pair is not None:
            if not hmac.compare_digest(pair.encode(), self.secret.encode()):
                self.failures[client] = self.failures.get(client, 0) + 1
                return _refuse(403, "pairing_failed", "This pairing link is not valid any more. Open the new one.")
            response = RedirectResponse("/", status_code=303)
            response.set_cookie(COOKIE, self.secret, max_age=max(1, int(self.expires_at - time.time())),
                                httponly=True, samesite="strict", path="/")
            return response
        cookie = request.cookies.get(COOKIE)
        if not cookie:
            return _refuse(401, "not_paired", "Open the pairing link shown on the computer (Settings).")
        if not hmac.compare_digest(cookie.encode(), self.secret.encode()):
            self.failures[client] = self.failures.get(client, 0) + 1
            return _refuse(401, "not_paired", "This phone must pair again: open the new link shown on the computer.")
        path = request.url.path
        if _under(path, ALWAYS_BLOCKED) or (request.method not in ("GET", "HEAD") and _under(path, WRITE_BLOCKED)):
            return _refuse(403, "not_from_phone", "Only on the computer: settings, API keys, updates, store and plugins.")
        return None


def _refuse(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "details": {}}}, status_code=status)


def register_mobile(app: FastAPI, settings: Settings) -> MobileAccess:
    mobile = MobileAccess(app, settings)

    async def body_of(request: Request) -> dict:
        try:
            body = await request.json()
        except Exception:
            body = None
        if body is not None and not isinstance(body, dict):
            raise InvalidOptionsError("Send a JSON object.")
        return body or {}

    @app.get("/api/mobile")
    def mobile_status():
        return mobile.status()

    @app.get("/api/mobile/qr.svg")
    def mobile_qr():
        status = mobile.status()
        if not status["enabled"]:
            return _refuse(404, "phone_access_off", "Phone access is off.")
        import io

        import segno
        out = io.BytesIO()
        segno.make(status["url"], error="m").save(out, kind="svg", scale=6, border=2, dark="#111", light="#fff")
        return Response(out.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    @app.post("/api/mobile/enable")
    async def mobile_enable(request: Request):
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(mobile.enable, (await body_of(request)).get("hours", 4))

    @app.post("/api/mobile/disable")
    async def mobile_disable():
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(mobile.disable)

    return mobile
