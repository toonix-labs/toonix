"""Phone access (toonix/api/mobile.py): a real second listener, pairing secret, what the phone may not do."""
import http.client
import socket

import pytest

from .test_scanner import setup  # noqa: F401  (setup = shared fixture)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _phone(port, method, path, cookie=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"Cookie": f"toonix_mobile={cookie}"} if cookie else {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=body, headers=headers)
    r = conn.getresponse()
    out = (r.status, r.getheader("Set-Cookie") or "", r.read())
    conn.close()
    return out


def test_phone_access_pairs_and_keeps_the_computer_only_parts_closed(setup):
    c, det, reads = setup
    mobile = c.app.state.mobile
    mobile.port = _free_port()
    assert c.get("/api/mobile").json() == {"enabled": False, "port": mobile.port}
    with pytest.raises(OSError):
        _phone(mobile.port, "GET", "/api/status")                                   # off: nothing listens
    assert c.post("/api/mobile/enable", json={"hours": 30}).status_code == 422
    assert c.get("/api/mobile/qr.svg").status_code == 404                           # off: no QR
    try:
        on = c.post("/api/mobile/enable", json={"hours": 1}).json()
        assert on["enabled"] and f":{mobile.port}/?pair=" in on["url"]
        secret = on["url"].split("pair=")[1]
        assert _phone(mobile.port, "GET", "/api/status")[0] == 401                 # not paired
        assert _phone(mobile.port, "GET", "/?pair=wrong")[0] == 403
        status, cookie, _ = _phone(mobile.port, "GET", f"/?pair={secret}")
        assert status == 303 and "HttpOnly" in cookie and "SameSite=strict" in cookie.replace("Strict", "strict")
        assert _phone(mobile.port, "GET", "/api/status", secret)[0] == 200         # paired phone works
        qr = c.get("/api/mobile/qr.svg")
        assert qr.status_code == 200 and qr.headers["content-type"].startswith("image/svg+xml")
        assert qr.headers["cache-control"] == "no-store" and b"<svg" in qr.content
        assert _phone(mobile.port, "GET", "/api/mobile/qr.svg", secret)[0] == 403  # the QR never goes to the phone
        assert _phone(mobile.port, "GET", "/api/projects", secret)[0] == 200
        assert _phone(mobile.port, "GET", "/api/diagnostics", secret)[0] == 403    # logs: never from the phone
        assert _phone(mobile.port, "POST", "/api/mobile/disable", secret, "{}")[0] == 403
        assert _phone(mobile.port, "PUT", "/api/translate/providers/openai", secret, '{"api_key": "x"}')[0] == 403
        assert _phone(mobile.port, "GET", "/api/translate/providers", secret)[0] == 200   # read (keys masked)
        assert _phone(mobile.port, "GET", "/api/status", "stale-secret")[0] == 401
        assert c.get("/api/status").status_code == 200                             # the computer needs no pairing
        old = secret
        secret = c.post("/api/mobile/enable", json={"hours": 2}).json()["url"].split("pair=")[1]
        assert secret != old and _phone(mobile.port, "GET", "/api/status", old)[0] == 401   # new secret: re-pair
        for _ in range(10):
            _phone(mobile.port, "GET", "/?pair=guess")
        assert _phone(mobile.port, "GET", f"/?pair={secret}")[0] == 429            # too many wrong links
    finally:
        assert c.post("/api/mobile/disable").json()["enabled"] is False
    with pytest.raises(OSError):
        _phone(mobile.port, "GET", "/api/status")                                   # listener closed


def test_phone_port_is_gated_even_while_the_listener_starts_or_stops(setup):
    """Security review 2026-11-20: the gate used to skip requests when no listener thread was recorded, so the
    moment between disable() and the port really closing let a LAN request through with no secret."""
    c, det, reads = setup
    mobile = c.app.state.mobile
    assert mobile._thread is None and not mobile.active()
    mobile.port = 80                              # the test client's local port: every request now "arrives" on it
    r = c.get("/api/status")
    assert r.status_code == 403 and r.json()["error"]["code"] == "phone_access_off"
