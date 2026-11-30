"""Onboarding (first run, tutorial progress, recommended settings): toonix/api/onboarding.py.

Mission 2026-11-30, scenarios 1-6, 11 and 12 on the server side: the welcome shows once on a new installation only,
"Not now" keeps the tutorial available, progress survives a restart/update (same data folder, new process), the
pre-configuration never overwrites saved settings and never runs on an existing installation.
"""
import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from tests.helpers import FakeDetector  # noqa: E402
from toonix.api.app import create_app  # noqa: E402
from toonix.api.onboarding import recommend  # noqa: E402
from toonix.config import Settings  # noqa: E402
from toonix.core.inpaint import OpenCVInpainter  # noqa: E402
from toonix.core.pipeline import CleaningPipeline  # noqa: E402


def _start(tmp_path):
    """One Toonix process on the data folder of tmp_path (call again = restart / updated version)."""
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    return TestClient(base_url="http://127.0.0.1", app=create_app(settings, CleaningPipeline(FakeDetector(), None, OpenCVInpainter())))


def _state(c):
    return c.get("/api/onboarding").json()["onboarding"]


def test_new_installation_shows_welcome_once_and_keeps_progress_across_restarts(tmp_path):
    with _start(tmp_path) as c:
        s = _state(c)
        assert s["install"] == "new" and s["show_welcome"] is True and s["status"] == "not_started"
        assert s["preconfig"]["state"] == "pending"
        # "Start tutorial": welcome seen, tutorial running at its first step
        s = c.post("/api/onboarding", json={"welcome_seen": True, "status": "in_progress", "track": "full",
                                            "step": "intro.welcome"}).json()["onboarding"]
        assert s["show_welcome"] is False and s["status"] == "in_progress"
        c.post("/api/onboarding", json={"step": "project.new"})               # the user moves on, then closes Toonix
    with _start(tmp_path) as c:                                                 # restart (or an updated version)
        s = _state(c)
        assert s["show_welcome"] is False, "the welcome is never shown again"
        assert s["status"] == "in_progress" and s["step"] == "project.new" and s["track"] == "full"
    assert json.loads((tmp_path / "data" / "onboarding.json").read_text(encoding="utf-8"))["step"] == "project.new"


def test_not_now_keeps_the_tutorial_available(tmp_path):
    with _start(tmp_path) as c:
        s = c.post("/api/onboarding", json={"welcome_seen": True, "status": "skipped"}).json()["onboarding"]
        assert s["status"] == "skipped" and s["show_welcome"] is False and s["completed_count"] == 0
        # later, from the home screen: starts normally
        s = c.post("/api/onboarding", json={"status": "in_progress", "step": "intro.welcome"}).json()["onboarding"]
        assert s["status"] == "in_progress"


def test_completed_is_saved_and_the_tutorial_can_run_again(tmp_path):
    with _start(tmp_path) as c:
        c.post("/api/onboarding", json={"welcome_seen": True, "status": "in_progress", "step": "intro.welcome"})
        s = c.post("/api/onboarding", json={"status": "completed", "step": None}).json()["onboarding"]
        assert s["status"] == "completed" and s["completed_count"] == 1
        assert c.post("/api/onboarding", json={"status": "completed"}).json()["onboarding"]["completed_count"] == 1
        s = c.post("/api/onboarding", json={"status": "in_progress", "step": "intro.welcome"}).json()["onboarding"]
        assert s["status"] == "in_progress"
        s = c.post("/api/onboarding", json={"status": "completed"}).json()["onboarding"]
        assert s["completed_count"] == 2
    with _start(tmp_path) as c:
        assert _state(c)["status"] == "completed"


def test_existing_installation_gets_no_popup_and_no_preconfiguration(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    custom = {"idle_unload_seconds": 1800, "ocr_engine": "easyocr", "request_log": True}
    (data / "app-settings.json").write_text(json.dumps(custom), encoding="utf-8")
    with _start(tmp_path) as c:                                   # first start of the version with onboarding
        s = _state(c)
        assert s["install"] == "existing" and s["show_welcome"] is False and s["preconfig"]["state"] == "skipped"
        out = c.post("/api/onboarding/preconfig", json={"mode": "first_run"}).json()
        assert out["applied"] is False
        settings = c.get("/api/settings").json()["settings"]
        assert settings["idle_unload_seconds"] == 1800 and settings["ocr_engine"] == "easyocr" and settings["request_log"] is True


def test_first_run_preconfig_writes_only_unsaved_settings_once(tmp_path):
    with _start(tmp_path) as c:
        # the user changed one setting before the client applied the recommendation
        c.post("/api/settings", json={"idle_unload_seconds": 1800})
        out = c.post("/api/onboarding/preconfig", json={"mode": "first_run"}).json()
        assert out["applied"] is True and "idle_unload_seconds" not in out["server"]
        assert c.get("/api/settings").json()["settings"]["idle_unload_seconds"] == 1800
        assert out["recommended"]["client"]["interfaceMode"] == "auto"
        again = c.post("/api/onboarding/preconfig", json={"mode": "first_run"}).json()
        assert again["applied"] is False and again["reason"] == "applied"
    with _start(tmp_path) as c:
        assert _state(c)["preconfig"]["state"] == "applied"


def test_restore_is_the_users_request_and_sets_the_recommended_values(tmp_path):
    with _start(tmp_path) as c:
        c.post("/api/settings", json={"idle_unload_seconds": 0, "ocr_engine": "easyocr"})
        out = c.post("/api/onboarding/preconfig", json={"mode": "restore"}).json()
        assert out["applied"] is True
        settings = c.get("/api/settings").json()["settings"]
        assert settings["idle_unload_seconds"] == out["recommended"]["server"]["idle_unload_seconds"]
        assert settings["ocr_engine"] == "rapidocr"


def test_recommendation_reports_hardware_and_never_enables_paid_or_downloads(tmp_path):
    with _start(tmp_path) as c:
        rec = c.get("/api/onboarding/recommendation").json()
        assert {"ram_gb", "logical_cpus", "gpu", "disk_free_gb"} <= set(rec["hardware"])
        assert set(rec["models"]) == {"lama", "balloon_detector", "offline_translation"}
        client = rec["recommended"]["client"]
        assert client["translateEngine"] == "argos", "offline and free; never an API provider"
        assert client["balloonPrefetch"] is False and client["statusPolling"] is False
        providers = c.get("/api/translate/providers").json()
        assert not any(p.get("has_key") for p in providers.get("providers", []))


@pytest.mark.parametrize("hw, profile, strategy, idle", [
    ({"ram_gb": 4, "logical_cpus": 4}, "eco", "single", 120),
    ({"ram_gb": 8, "logical_cpus": 2}, "eco", "single", 300),
    ({"ram_gb": 8, "logical_cpus": 8}, "balanced", "joined", 300),
    ({"ram_gb": 32, "logical_cpus": 16}, "fast", "joined", 300),
    ({"ram_gb": None, "logical_cpus": None}, "eco", "single", 120),       # unknown computer: the safe side
])
def test_recommend_balances_by_hardware(hw, profile, strategy, idle):
    rec = recommend({**hw, "gpu": "none"}, {"offline_translation": True})
    assert rec["profile"] == profile and rec["client"]["performance"] == profile
    assert rec["client"]["cleanStrategy"] == strategy and rec["server"]["idle_unload_seconds"] == idle


def test_invalid_progress_is_refused_and_a_damaged_file_does_not_break_the_app(tmp_path):
    with _start(tmp_path) as c:
        for body in ({"status": "done"}, {"step": "../x"}, {"track": "secret"}, {"welcome_seen": False}, {"api_key": "x"}, []):
            assert c.post("/api/onboarding", json=body).status_code == 422, body
        assert c.post("/api/onboarding/preconfig", json={"mode": "everything"}).status_code == 422
    (tmp_path / "data" / "onboarding.json").write_text("{not json", encoding="utf-8")
    with _start(tmp_path) as c:
        s = _state(c)
        assert s["show_welcome"] is False and s["preconfig"]["state"] == "skipped", "damaged file: no pop-up, nothing applied"


def test_tutorial_state_is_separate_from_the_provider_configuration(tmp_path):
    with _start(tmp_path) as c:
        c.post("/api/onboarding", json={"welcome_seen": True, "status": "completed", "track": "nvidia"})
    saved = json.loads((tmp_path / "data" / "onboarding.json").read_text(encoding="utf-8"))
    assert not any("key" in k.lower() for k in saved), "no key or provider field in the tutorial state"
    assert not (tmp_path / "data" / "translate-providers.json").exists()
