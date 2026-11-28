"""Download every model Toonix needs: `python -m toonix.setup_models`.

Idempotent: files that already exist with the right SHA-256 are skipped. Downloads go to a
`.download` file first and are only moved into place after the size and hash match.
"""
from __future__ import annotations

import hashlib
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .config import Settings


@dataclass(frozen=True)
class ModelFile:
    label: str
    url: str
    sha256: str
    size: int
    required: bool


def _models(settings: Settings) -> list[tuple[ModelFile, Path]]:
    return [
        (ModelFile(
            label="Speech-balloon detector (ogkalu/comic-text-and-bubble-detector, Apache-2.0)",
            url="https://huggingface.co/ogkalu/comic-text-and-bubble-detector/resolve/main/detector-v4-s_int8.onnx?download=true",
            sha256="5fe9e4f576e49d4e7e8b0e029d6d3cdc252abd4694113e1cae120e62c931ea79",
            size=11_120_765,
            required=True,
        ), settings.bubble_model),
        (ModelFile(
            label="LaMa inpainting (Carve/LaMa-ONNX lama_fp32.onnx, Apache-2.0)",
            url="https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx?download=true",
            sha256="1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6",
            size=208_044_816,
            required=False,  # without it Toonix falls back to OpenCV inpainting
        ), settings.lama_model),
    ]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _download(model: ModelFile, target: Path, attempts: int = 3) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".download")
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        digest = hashlib.sha256()
        total = 0
        started = time.monotonic()
        try:
            request = urllib.request.Request(model.url, headers={"User-Agent": "Toonix-setup/1.0"})
            with urllib.request.urlopen(request, timeout=60) as response, partial.open("wb") as out:
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > model.size * 1.1:
                        raise ValueError("download is larger than expected")
                    digest.update(chunk)
                    out.write(chunk)
                    pct = total * 100 // model.size
                    speed = total / max(0.1, time.monotonic() - started) / 1e6
                    print(f"\r    {pct:3d}%  {total / 1e6:6.1f} / {model.size / 1e6:.1f} MB  ({speed:.1f} MB/s)  ",
                          end="", flush=True)
            print()
            if total != model.size or digest.hexdigest() != model.sha256:
                raise ValueError("integrity check failed (size or SHA-256 mismatch)")
            partial.replace(target)
            return
        except (OSError, urllib.error.URLError, ValueError) as exc:
            print()
            last_error = exc
            partial.unlink(missing_ok=True)
            print(f"    Attempt {attempt}/{attempts} failed: {exc}")
            if attempt < attempts:
                time.sleep(3 * attempt)
    raise RuntimeError(f"could not download {model.label}: {last_error}")


def ensure_models(settings: Settings | None = None) -> bool:
    """Return True when every required model is present and verified."""
    settings = settings or Settings.from_env()
    ok = True
    for model, path in _models(settings):
        print(f"[models] {model.label}")
        if path.is_file():
            if path.stat().st_size == model.size and _sha256(path) == model.sha256:
                print(f"    OK: {path}")
                continue
            if path.stat().st_size != model.size:
                # Custom models set through TOONIX_*_MODEL are kept untouched.
                print(f"    Using existing custom file: {path}")
                continue
            print("    File is damaged; downloading again.")
            path.unlink()
        print(f"    Downloading to {path} ...")
        try:
            _download(model, path)
            print(f"    OK: {path}")
        except RuntimeError as exc:
            print(f"    ERROR: {exc}")
            if model.required:
                ok = False
            else:
                print("    Toonix will still work using OpenCV inpainting (lower quality).")
    return ok


def main() -> int:
    return 0 if ensure_models() else 1


if __name__ == "__main__":
    sys.exit(main())
