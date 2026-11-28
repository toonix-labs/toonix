"""API keys of the translation providers (BYOK). Kept OUT of projects, logs and the browser.

Backends, best first:
  windows   Windows Credential Manager (advapi32 via ctypes: no extra package)
  keyring   the OS keyring through the `keyring` package (Linux Secret Service / KWallet, macOS Keychain)
  file      <data_dir>/secrets/api-keys.json with owner-only permissions (last resort, e.g. headless Linux)

TOONIX_SECRET_BACKEND=windows|keyring|file forces one (tests use "file" in a temp dir).
Nothing here ever logs a key.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
from pathlib import Path

log = logging.getLogger("toonix.secrets")
SERVICE = "Toonix"


class SecretStoreError(Exception):
    pass


class _WindowsCredentials:
    name = "windows"

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes as w

        class FILETIME(ctypes.Structure):
            _fields_ = [("lo", w.DWORD), ("hi", w.DWORD)]

        class CREDENTIAL(ctypes.Structure):
            _fields_ = [("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR), ("Comment", w.LPWSTR),
                        ("LastWritten", FILETIME), ("CredentialBlobSize", w.DWORD),
                        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", w.DWORD),
                        ("AttributeCount", w.DWORD), ("Attributes", ctypes.c_void_p), ("TargetAlias", w.LPWSTR),
                        ("UserName", w.LPWSTR)]

        self._ct, self._CRED = ctypes, CREDENTIAL
        api = ctypes.WinDLL("advapi32", use_last_error=True)
        self._write, self._read, self._delete, self._free = api.CredWriteW, api.CredReadW, api.CredDeleteW, api.CredFree
        self._write.argtypes, self._write.restype = [ctypes.POINTER(CREDENTIAL), w.DWORD], w.BOOL
        self._read.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIAL))]
        self._read.restype = w.BOOL
        self._delete.argtypes, self._delete.restype = [w.LPCWSTR, w.DWORD, w.DWORD], w.BOOL
        self._free.argtypes, self._free.restype = [ctypes.c_void_p], None

    @staticmethod
    def _target(key: str) -> str:
        return f"{SERVICE}/{key}"

    def get(self, key: str) -> str | None:
        ct = self._ct
        ptr = ct.POINTER(self._CRED)()
        if not self._read(self._target(key), 1, 0, ct.byref(ptr)):
            if ct.get_last_error() == 1168:            # ERROR_NOT_FOUND
                return None
            raise SecretStoreError(f"Windows Credential Manager read failed ({ct.get_last_error()}).")
        try:
            cred = ptr.contents
            return bytes(cred.CredentialBlob[:cred.CredentialBlobSize]).decode("utf-8")
        finally:
            self._free(ptr)

    def set(self, key: str, value: str) -> None:
        ct = self._ct
        blob = value.encode("utf-8")
        buf = (ct.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = self._CRED()
        cred.Type, cred.Persist = 1, 2                 # GENERIC, LOCAL_MACHINE (this Windows user only)
        cred.TargetName, cred.UserName = self._target(key), "toonix"
        cred.CredentialBlobSize, cred.CredentialBlob = len(blob), ct.cast(buf, ct.POINTER(ct.c_ubyte))
        if not self._write(ct.byref(cred), 0):
            raise SecretStoreError(f"Windows Credential Manager write failed ({ct.get_last_error()}).")

    def delete(self, key: str) -> None:
        if not self._delete(self._target(key), 1, 0) and self._ct.get_last_error() != 1168:
            raise SecretStoreError(f"Windows Credential Manager delete failed ({self._ct.get_last_error()}).")


class _Keyring:
    name = "keyring"

    def __init__(self) -> None:
        import keyring  # noqa: F401  (optional dependency)
        from keyring.backends import fail
        self._k = keyring
        if isinstance(keyring.get_keyring(), fail.Keyring):
            raise SecretStoreError("no OS keyring available")

    def get(self, key):
        return self._k.get_password(SERVICE, key)

    def set(self, key, value):
        self._k.set_password(SERVICE, key, value)

    def delete(self, key):
        try:
            self._k.delete_password(SERVICE, key)
        except self._k.errors.PasswordDeleteError:
            pass


class _FileStore:
    name = "file"

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.path.parent, 0o700)
        except OSError:
            pass
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def get(self, key):
        with self._lock:
            return self._load().get(key)

    def set(self, key, value):
        with self._lock:
            data = self._load()
            data[key] = value
            self._save(data)

    def delete(self, key):
        with self._lock:
            data = self._load()
            if data.pop(key, None) is not None:
                self._save(data)


class SecretStore:
    def __init__(self, data_dir: Path, backend: str | None = None) -> None:
        wanted = (backend or os.environ.get("TOONIX_SECRET_BACKEND") or "").strip().lower()
        file_store = _FileStore(Path(data_dir) / "secrets" / "api-keys.json")
        candidates = [wanted] if wanted else (["windows"] if sys.platform == "win32" else ["keyring"])
        self._impl = None
        for name in candidates:
            try:
                self._impl = {"windows": _WindowsCredentials, "keyring": _Keyring}.get(name, lambda: file_store)()
                break
            except Exception as exc:                     # backend not usable here: next one
                log.info("Secret backend %s unavailable (%s); using the next one", name, type(exc).__name__)
        self._impl = self._impl or file_store

    @property
    def backend(self) -> str:
        return self._impl.name

    def get(self, key: str) -> str | None:
        return self._impl.get(key)

    def set(self, key: str, value: str) -> None:
        self._impl.set(key, value)

    def delete(self, key: str) -> None:
        self._impl.delete(key)


def mask(key: str | None) -> str | None:
    """'sk-proj-abc…wxyz' style: never more than the last 4 characters."""
    if not key:
        return None
    return f"{key[:3]}…{key[-4:]}" if len(key) >= 12 else "…" + key[-2:]
