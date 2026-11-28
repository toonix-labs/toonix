"""Settings loaded from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from None


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 5000
    log_level: str = "INFO"
    data_dir: Path = Path("data")
    log_dir: Path = Path("logs")
    lama_model: Path = Path("models/lama_fp32.onnx")
    bubble_model: Path = Path("models/comic_bubble_detector.onnx")
    max_upload_mb: int = 60
    max_batch_upload_mb: int = 0      # 0 = no limit on the combined size of a chapter
    max_batch_pages: int = 0          # 0 = no limit on the number of pages in a chapter
    max_pixels: int = 150_000_000
    job_ttl_seconds: int = 3600
    workers: int = 1
    max_queue: int = 16
    idle_unload_seconds: int = 300  # free the AI models from RAM after this long without work (0 = never)
    frontend_dir: Path | None = None
    plugins_dir: Path = Path("plugins")   # user-installed plugins (each in its own folder)
    cors_origins: tuple[str, ...] = ()
    # https folder with latest-<channel>.json(+.sig); "" = updates off. Checked only when the user asks.
    update_url: str = "https://github.com/toonix-labs/toonix-releases/releases/download/channels/"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @classmethod
    def from_env(cls) -> "Settings":
        from .paths import app_root, migrate_legacy, models_root, plugins_root, user_data_root
        root = app_root()                      # program files: next to the code, not the current folder
        _load_dotenv(root / ".env")
        e = os.environ
        frontend = e.get("TOONIX_FRONTEND_DIR")
        if frontend and frontend.strip().lower() in {"off", "none"}:
            frontend_dir = None
        elif frontend:
            frontend_dir = Path(frontend)
        else:
            frontend_dir = Path(__file__).resolve().parents[1] / "client"
        return cls(
            host=e.get("TOONIX_HOST", cls.host),
            port=_int("TOONIX_PORT", cls.port),
            log_level=e.get("TOONIX_LOG_LEVEL", cls.log_level).upper(),
            # user data: per-user folder (old <app>/data is copied there once, never deleted); env vars still win
            data_dir=Path(e["TOONIX_DATA_DIR"]) if e.get("TOONIX_DATA_DIR")
            else migrate_legacy(root / "data", user_data_root() / "data"),
            log_dir=Path(e.get("TOONIX_LOG_DIR") or user_data_root() / "logs"),
            lama_model=Path(e.get("TOONIX_LAMA_MODEL") or models_root() / "lama_fp32.onnx"),
            bubble_model=Path(e.get("TOONIX_BUBBLE_MODEL") or models_root() / "comic_bubble_detector.onnx"),
            max_upload_mb=_int("TOONIX_MAX_UPLOAD_MB", cls.max_upload_mb),
            # 0 (default) = unlimited. Memory stays bounded: pages are processed one stitched group at a time.
            max_batch_upload_mb=max(0, _int("TOONIX_MAX_BATCH_UPLOAD_MB", cls.max_batch_upload_mb)),
            max_batch_pages=max(0, _int("TOONIX_MAX_BATCH_PAGES", cls.max_batch_pages)),
            max_pixels=_int("TOONIX_MAX_PIXELS", cls.max_pixels),
            job_ttl_seconds=_int("TOONIX_JOB_TTL_SECONDS", cls.job_ttl_seconds),
            workers=max(1, _int("TOONIX_WORKERS", cls.workers)),
            max_queue=max(1, _int("TOONIX_MAX_QUEUE", cls.max_queue)),
            idle_unload_seconds=max(0, _int("TOONIX_IDLE_UNLOAD_SECONDS", cls.idle_unload_seconds)),
            # The bundled browser editor is served by default; "off" disables it.
            frontend_dir=frontend_dir,
            plugins_dir=Path(e.get("TOONIX_PLUGINS_DIR") or plugins_root()),
            cors_origins=tuple(x.strip() for x in e.get("TOONIX_CORS_ORIGINS", "").split(",") if x.strip()),
            update_url=e.get("TOONIX_UPDATE_URL", cls.update_url).strip(),
        )
