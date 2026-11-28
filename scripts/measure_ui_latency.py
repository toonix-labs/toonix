"""Measure how fast the Settings screen's API calls answer while a chapter is being cleaned.

Fase M2 da Modernização (docs/ARCHITECTURE_AUDIT.md §2 P1). Starts a real Toonix server on a free port with a
throw-away data folder (never touches data/), queues a synthetic chapter and samples the latency of the routes the
Settings screen calls, before and during the cleanup.

    .venv313/Scripts/python.exe scripts/measure_ui_latency.py [--pages 16] [--profile balanced]
"""
from __future__ import annotations

import argparse
import io
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import cv2
import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
ROUTES = ["/api/health", "/api/settings", "/api/plugins", "/api/ocr/engines", "/api/translate/engines",
          "/api/translate/providers", "/api/translate/router", "/api/status"]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def page(i: int) -> bytes:
    img = np.full((2400, 800, 3), 235, np.uint8)
    rng = np.random.default_rng(i)
    img[:] = rng.integers(150, 235, (1, 1, 3), dtype=np.uint8)
    for k in range(5):
        cx, cy = 400, 250 + k * 450
        cv2.ellipse(img, (cx, cy), (260, 120), 0, 0, 360, (255, 255, 255), -1)
        cv2.ellipse(img, (cx, cy), (260, 120), 0, 0, 360, (0, 0, 0), 3)
        for j, line in enumerate(("HELLO THERE", "WHAT ARE YOU", "DOING HERE?")):
            cv2.putText(img, line, (cx - 190, cy - 40 + j * 45), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (0, 0, 0), 3)
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes()


def sample(client: httpx.Client, rounds: int) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {r: [] for r in ROUTES}
    for _ in range(rounds):
        for route in ROUTES:
            t = time.perf_counter()
            client.get(route).raise_for_status()
            out[route].append((time.perf_counter() - t) * 1000)
    return out


def report(title: str, data: dict[str, list[float]]) -> None:
    print(f"\n{title}")
    print(f"  {'route':28} {'n':>3} {'median ms':>10} {'p90 ms':>8} {'max ms':>8}")
    for route, values in data.items():
        if not values:
            continue
        values = sorted(values)
        p90 = values[min(len(values) - 1, int(len(values) * 0.9))]
        print(f"  {route:28} {len(values):3d} {statistics.median(values):10.1f} {p90:8.1f} {values[-1]:8.1f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=16)
    ap.add_argument("--profile", default="balanced", choices=["eco", "balanced", "fast"])
    args = ap.parse_args()

    port = free_port()
    with tempfile.TemporaryDirectory(prefix="toonix-m2-") as tmp:
        env = {**os.environ, "TOONIX_PORT": str(port), "TOONIX_HOST": "127.0.0.1", "TOONIX_DATA_DIR": f"{tmp}/data",
               "TOONIX_LOG_DIR": f"{tmp}/logs", "TOONIX_OPEN_BROWSER": "0", "TOONIX_LOG_LEVEL": "WARNING",
               "TOONIX_LAMA_MODEL": str(ROOT / "models/lama_fp32.onnx"),
               "TOONIX_BUBBLE_MODEL": str(ROOT / "models/comic_bubble_detector.onnx")}
        server = subprocess.Popen([sys.executable, "-m", "toonix"], cwd=ROOT, env=env)
        try:
            base = f"http://127.0.0.1:{port}"
            with httpx.Client(base_url=base, timeout=120) as client:
                for _ in range(120):
                    try:
                        if client.get("/api/health").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.5)
                else:
                    print("server did not start", file=sys.stderr)
                    return 1
                sample(client, 2)                                   # warm imports/caches, not counted
                report("IDLE (no work running)", sample(client, 10))

                files = [("files", (f"p{i:03d}.png", io.BytesIO(page(i)), "image/png")) for i in range(args.pages)]
                t0 = time.perf_counter()
                batch = client.post("/api/batches", files=files, data={"performance": args.profile}).json()["batch"]
                busy: dict[str, list[float]] = {r: [] for r in ROUTES}
                status = batch["status"]
                while status in {"queued", "running"}:
                    for route, values in sample(client, 1).items():
                        busy[route].extend(values)
                    status = client.get(f"/api/batches/{batch['id']}?summary=true").json()["batch"]["status"]
                elapsed = time.perf_counter() - t0
                report(f"DURING CLEANUP ({args.pages} pages, profile={args.profile}, "
                       f"{elapsed:.0f} s, final status={status})", busy)

                # Translation plugin flow: one page at a time, scan then OCR (store/plugins/translation/regions-panel.js)
                errors: list[str] = []

                def ocr_pages() -> None:
                    with httpx.Client(base_url=base, timeout=600) as worker:
                        for n in range(1, args.pages + 1):
                            root = f"/api/batches/{batch['id']}/pages/{n}"
                            for path in (f"{root}/scan", f"{root}/regions/ocr"):
                                r = worker.post(path, json={})
                                if r.status_code >= 400:
                                    errors.append(f"{path}: {r.status_code} {r.text[:120]}")

                worker = threading.Thread(target=ocr_pages)
                t0 = time.perf_counter()
                worker.start()
                busy = {r: [] for r in ROUTES}
                while worker.is_alive():
                    for route, values in sample(client, 1).items():
                        busy[route].extend(values)
                report(f"DURING PLUGIN OCR ({args.pages} pages, {time.perf_counter() - t0:.0f} s, "
                       f"errors={len(errors)})", busy)
                for line in errors[:3]:
                    print("  error:", line)
        finally:
            server.terminate()
            server.wait(timeout=30)
    return 0


if __name__ == "__main__":
    sys.exit(main())
