import pytest


@pytest.fixture(autouse=True)
def _secrets_in_temp_files(monkeypatch, tmp_path_factory):
    """Tests never touch the real Windows Credential Manager / OS keyring."""
    monkeypatch.setenv("TOONIX_SECRET_BACKEND", "file")
    # never read/write the real models/translate (installed models change what the tests exercise)
    monkeypatch.setenv("TOONIX_TRANSLATE_MODELS_DIR", str(tmp_path_factory.mktemp("translate-models")))
    # never copy the real data/ into the real per-user folder (Settings.from_env migrates it, toonix/paths.py)
    user = tmp_path_factory.mktemp("user-folder")
    monkeypatch.setenv("TOONIX_DATA_DIR", str(user / "data"))
    monkeypatch.setenv("TOONIX_LOG_DIR", str(user / "logs"))
    monkeypatch.setenv("LOCALAPPDATA", str(user))
    monkeypatch.setenv("XDG_DATA_HOME", str(user))
