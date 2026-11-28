"""Signed updates: manifest format and verification (M12a), check and resumable download (M12b1), the checks
before installing (M12b3a; the platform launch itself comes in M12b3b/M12b3c).

A release publishes, per channel, ``latest-<channel>.json`` plus ``latest-<channel>.json.sig`` (base64 of the
Ed25519 signature of the exact JSON bytes). The private key stays outside the repository (signing is manual
and local, docs/UPDATES.md); the app embeds the public key. Every check fails closed: anything unexpected raises
UpdateError and nothing may be installed.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import http.client
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from toonix.errors import ToonixError

# Raw Ed25519 public key (64 hex chars) of the production signing key (generated 2026-11-20, docs/UPDATES.md).
# The private key never enters the repository; an empty value would reject every manifest.
PUBLIC_KEY_HEX = "3ebd8a4a211bb79de0673eac78ddfb46e61b901d568f0a030b9c5f0f2283b2fc"

CHANNELS = ("stable", "beta", "development")
# Which manifest channels a user on each channel may be offered: stable never sees beta/development builds.
ACCEPTS = {"stable": {"stable"}, "beta": {"stable", "beta"}, "development": set(CHANNELS)}
PLATFORMS = ("windows-x64", "linux-x64-appimage", "linux-x64-deb")
# Differential updates (toonix/patcher.py): only a program folder the user can write is patched file by file. The
# AppImage is one file and the .deb belongs to apt: both always get the full package.
PATCH_PLATFORMS = ("windows-x64",)
PATCH_MAX_RATIO = 0.6                 # a patch bigger than this share of the full package is not worth it
MAX_PATCHES = 20

_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.]+))?$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
ALLOWED_SCHEMES = ("https",)          # tests widen this to reach a local http server; the app never does
MAX_MANIFEST_BYTES = 256 * 1024
USER_AGENT = "Toonix-Updater"


class UpdateError(ToonixError):
    code, status = "update_rejected", 422


class UpdateUnavailableError(ToonixError):
    code, status = "update_unavailable", 503


def _require_scheme(url: str) -> None:
    if urllib.parse.urlsplit(url).scheme not in ALLOWED_SCHEMES:
        raise UpdateError("Endereço de atualização sem HTTPS; bloqueado.")


def _public_key(public_key: bytes | None) -> Ed25519PublicKey:
    raw = public_key if public_key is not None else bytes.fromhex(PUBLIC_KEY_HEX)
    if len(raw) != 32:
        raise UpdateError("Chave pública de atualização não configurada; atualização bloqueada.")
    return Ed25519PublicKey.from_public_bytes(raw)


def parse_version(text: str) -> tuple:
    m = _VERSION.match(text or "")
    if not m:
        raise UpdateError(f"Versão inválida: {text!r}")
    pre = m.group(4)
    # A release sorts after any prerelease of the same number (0.2.0-beta.1 < 0.2.0).
    tail = (1,) if pre is None else (0, *((0, int(p)) if p.isdigit() else (1, p) for p in pre.split(".")))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), tail)


def compare_versions(a: str, b: str) -> int:
    """-1 if a < b, 0 if equal, 1 if a > b."""
    va, vb = parse_version(a), parse_version(b)
    return (va > vb) - (va < vb)


def verify_manifest(data: bytes, signature: bytes | str, public_key: bytes | None = None) -> dict:
    """Check the Ed25519 signature over the exact bytes, then the structure. Returns the parsed manifest."""
    try:
        sig = base64.b64decode(signature, validate=True)
    except (binascii.Error, ValueError):
        raise UpdateError("Assinatura do manifesto ilegível; atualização bloqueada.") from None
    try:
        _public_key(public_key).verify(sig, data)
    except InvalidSignature:
        raise UpdateError("Assinatura do manifesto inválida; atualização bloqueada.") from None
    try:
        manifest = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise UpdateError("Manifesto assinado não é JSON válido.") from None
    _validate(manifest)
    return manifest


def _validate(m) -> None:
    if not isinstance(m, dict) or m.get("channel") not in CHANNELS:
        raise UpdateError("Manifesto sem canal válido.")
    parse_version(m.get("version"))
    platforms = m.get("platforms")
    if not isinstance(platforms, dict) or not platforms:
        raise UpdateError("Manifesto sem plataformas.")
    for name, entry in platforms.items():
        ok = (isinstance(entry, dict) and isinstance(entry.get("url"), str)
              and urllib.parse.urlsplit(entry["url"]).scheme in ALLOWED_SCHEMES
              and isinstance(entry.get("size"), int) and entry["size"] > 0
              and isinstance(entry.get("sha256"), str) and _SHA256.match(entry["sha256"]))
        if not ok:
            raise UpdateError(f"Entrada inválida para a plataforma {name!r}.")
        if "patches" in entry:
            _validate_patches(name, entry["patches"])


def _validate_patches(name: str, patches) -> None:
    """Optional "patches": [{"from": "<installed version>", "url", "size", "sha256"}] (older apps ignore it)."""
    if name not in PATCH_PLATFORMS or not isinstance(patches, list) or len(patches) > MAX_PATCHES:
        raise UpdateError(f"Lista de patches inválida para a plataforma {name!r}.")
    for p in patches:
        ok = (isinstance(p, dict) and isinstance(p.get("from"), str) and isinstance(p.get("url"), str)
              and urllib.parse.urlsplit(p["url"]).scheme in ALLOWED_SCHEMES
              and isinstance(p.get("size"), int) and p["size"] > 0
              and isinstance(p.get("sha256"), str) and _SHA256.match(p["sha256"]))
        if not ok:
            raise UpdateError(f"Patch inválido para a plataforma {name!r}.")
        parse_version(p["from"])


def pick_update(manifest: dict, channel: str, platform: str, current: str) -> dict | None:
    """The platform entry (plus version/notes) if this verified manifest offers a newer build to this user."""
    if channel not in ACCEPTS:
        raise UpdateError(f"Canal desconhecido: {channel!r}")
    if manifest["channel"] not in ACCEPTS[channel]:
        return None
    entry = manifest["platforms"].get(platform)
    if entry is None or compare_versions(manifest["version"], current) <= 0:
        return None
    patch = next((p for p in entry.get("patches", ()) if compare_versions(p["from"], current) == 0), None)
    full = {k: v for k, v in entry.items() if k != "patches"}
    return {**full, "version": manifest["version"], "notes": manifest.get("notes", ""),
            "channel": manifest["channel"], "patch": patch and {k: patch[k] for k in ("from", "url", "size", "sha256")}}


def verify_file(path: str | Path, sha256: str, size: int) -> None:
    """Size first (cheap), then SHA-256. Raises UpdateError on any mismatch."""
    path = Path(path)
    if path.stat().st_size != size:
        raise UpdateError("Tamanho do arquivo baixado não confere; atualização bloqueada.")
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    if h.hexdigest() != sha256.lower():
        raise UpdateError("SHA-256 do arquivo baixado não confere; atualização bloqueada.")


def installable(offer: dict, path: str | Path, dest_dir: str | Path, channel: str, current: str) -> Path:
    """Every check again, right before an installer runs; returns the resolved file. Raises UpdateError.

    The offer and the file come from the server's own state, never from the client. A file whose size or SHA-256
    no longer matches is deleted (it was changed after the download); any other refusal keeps it.
    """
    if channel not in ACCEPTS or offer.get("channel") not in ACCEPTS[channel]:
        raise UpdateError("O canal atual não aceita esta atualização; instalação bloqueada.")
    if compare_versions(offer["version"], current) <= 0:
        raise UpdateError("A atualização não é mais nova que a versão instalada; instalação bloqueada.")
    path, dest = Path(path), Path(dest_dir).resolve()
    if path.name.endswith(".part") or path.is_symlink() or not path.is_file():
        raise UpdateError("Instalador ausente ou incompleto; baixe de novo.")
    resolved = path.resolve()
    if resolved.parent != dest:
        raise UpdateError("Instalador fora da pasta de atualizações; instalação bloqueada.")
    try:
        verify_file(resolved, offer["sha256"], int(offer["size"]))
    except UpdateError:
        resolved.unlink(missing_ok=True)
        raise
    return resolved


# Inno Setup (packaging/toonix.iss): silent, keeps user data; waits for this process to exit (TOONIXPID) and
# reopens Toonix only after a successful install (TOONIXRELAUNCH).
INSTALLER_ARGS = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/TOONIXRELAUNCH=1")
INSTALLER_SETTLE_SECONDS = 2.0          # an installer that dies this fast did not start: Toonix stays open


def launch_installer(path: Path, offer: dict, platform: str) -> None:
    """Start the verified installer (only after update.installable). Windows: M12b3b. Linux: M12b3c."""
    if platform == "windows-x64":
        launch_windows(Path(path), offer)
    elif platform == "linux-x64-appimage":
        launch_appimage(Path(path), offer)
    elif platform == "linux-x64-deb":           # apt needs root: Toonix never asks for it, the user runs apt
        raise UpdateUnavailableError("Pacote .deb baixado e verificado. Para instalar, rode no terminal: "
                                     f"sudo apt install {shlex.quote(str(path))}")
    else:
        raise UpdateUnavailableError(f"Instalação automática não disponível ({platform}); nada foi alterado.")


def _open_locked(path: Path):
    """Open for reading while denying every other process write, rename and delete (Windows share mode)."""
    import ctypes
    import msvcrt
    import time
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    generic_read, file_share_read, open_existing, normal = 0x80000000, 0x1, 3, 0x80
    for _ in range(10):                  # an antivirus scan may hold the fresh copy for a moment
        handle = k32.CreateFileW(str(path), generic_read, file_share_read, None, open_existing, normal, None)
        if handle not in (None, 0, ctypes.c_void_p(-1).value):
            return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb")
        error = ctypes.get_last_error()
        time.sleep(0.2)
    raise OSError(error, ctypes.FormatError(error))


def _verify_open(f, sha256: str, size: int) -> None:
    h, total = hashlib.sha256(), 0
    for block in iter(lambda: f.read(1 << 20), b""):
        h.update(block)
        total += len(block)
    if total != size:
        raise UpdateError("Tamanho da cópia do instalador não confere; instalação bloqueada.")
    if h.hexdigest() != sha256.lower():
        raise UpdateError("SHA-256 da cópia do instalador não confere; instalação bloqueada.")


def launch_windows(path: Path, offer: dict, popen=subprocess.Popen, open_locked=None,
                   settle: float = INSTALLER_SETTLE_SECONDS) -> None:
    """Copy into a new private folder, lock the copy, verify THAT copy, run only it.

    The locked handle stays open until the installer process is running: from the hash to the launch nobody can
    change, rename or delete the copy. The original download is never executed. Any failure: folder removed,
    nothing run. Success: the folder stays (the installer reads itself); install-* folders are removed at the next
    start (UpdateService).
    """
    work = Path(tempfile.mkdtemp(prefix="install-", dir=path.parent))
    copy = work / "Toonix-Setup.exe"
    locked = None
    try:
        try:
            shutil.copyfile(path, copy)
            locked = (open_locked or _open_locked)(copy)
        except OSError as e:
            raise UpdateUnavailableError(f"Não foi possível preparar a cópia do instalador ({e}); nada foi alterado.") from None
        _verify_open(locked, offer["sha256"], int(offer["size"]))
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        args = [str(copy), *INSTALLER_ARGS, f"/TOONIXPID={os.getpid()}", f"/LOG={work / 'install.log'}"]
        try:
            process = popen(args, cwd=str(work), close_fds=True, creationflags=flags)
        except OSError as e:
            raise UpdateUnavailableError(f"O instalador não pôde ser iniciado ({e}); nada foi alterado.") from None
        try:
            code = process.wait(settle)
        except subprocess.TimeoutExpired:
            return                                      # running: Toonix may close now
        raise UpdateUnavailableError(f"O instalador fechou logo ao iniciar (código {code}); o Toonix continua como estava.")
    except BaseException:
        if locked is not None:
            locked.close()
            locked = None
        shutil.rmtree(work, ignore_errors=True)
        raise
    finally:
        if locked is not None:
            locked.close()


# Waits (up to 60 s) for Toonix to exit, then starts the new AppImage; gives up if Toonix is still running.
RELAUNCH_SCRIPT = ('i=0; while kill -0 "$1" 2>/dev/null && [ "$i" -lt 600 ]; do sleep 0.1; i=$((i+1)); done; '
                   'kill -0 "$1" 2>/dev/null && exit 0; exec "$2"')


def _child_env() -> dict:
    """Environment for the new Toonix without what this AppImage and PyInstaller set for the running one."""
    env = dict(os.environ)
    for key in ("APPIMAGE", "APPDIR", "ARGV0", "OWD"):
        env.pop(key, None)
    original = env.pop("LD_LIBRARY_PATH_ORIG", None)    # PyInstaller saves the user's value here
    if original is None:
        env.pop("LD_LIBRARY_PATH", None)
    else:
        env["LD_LIBRARY_PATH"] = original
    return env


def launch_appimage(path: Path, offer: dict, target: Path | None = None, popen=subprocess.Popen,
                    pid: int | None = None) -> None:
    """Replace the running AppImage with the verified download, keep the old one as <name>.previous, relaunch.

    The download is opened without following links and copied into a new file next to the AppImage while it is
    hashed: the bytes verified are the bytes written, and that copy is what os.replace (atomic) puts in place.
    The running Toonix keeps its mounted old file until it exits. Any failure before the replace: nothing changed.
    """
    target = Path(target or os.environ.get("APPIMAGE", ""))
    if not target.is_absolute() or target.is_symlink() or not target.is_file():
        raise UpdateUnavailableError("AppImage em uso não encontrado; atualize baixando o arquivo novo à mão.")
    tmp = None
    try:
        try:
            src = os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb")
        except OSError as e:
            raise UpdateUnavailableError(f"Não foi possível abrir o arquivo baixado ({e}); nada foi alterado.") from None
        with src:
            if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
                raise UpdateError("O arquivo baixado não é um arquivo comum; instalação bloqueada.")
            try:
                fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.new-", dir=target.parent)
            except OSError as e:
                raise UpdateUnavailableError(f"Sem permissão para gravar na pasta do AppImage ({e}); "
                                             "nada foi alterado.") from None
            with os.fdopen(fd, "wb") as dst:
                h, total = hashlib.sha256(), 0
                for block in iter(lambda: src.read(1 << 20), b""):
                    h.update(block)
                    total += len(block)
                    dst.write(block)
                dst.flush()
                os.fsync(dst.fileno())
        if total != int(offer["size"]) or h.hexdigest() != offer["sha256"].lower():
            raise UpdateError("A cópia do AppImage não confere (tamanho ou SHA-256); instalação bloqueada.")
        os.chmod(tmp, 0o755)
        previous = target.with_name(target.name + ".previous")
        previous.unlink(missing_ok=True)
        try:
            os.link(target, previous)
        except OSError:                                 # file system without hard links
            shutil.copy2(target, previous)
        os.replace(tmp, target)
        tmp = None
    except OSError as e:
        raise UpdateUnavailableError(f"Não foi possível trocar o AppImage ({e}); nada foi alterado.") from None
    finally:
        if tmp is not None:
            Path(tmp).unlink(missing_ok=True)
    try:
        popen(["/bin/sh", "-c", RELAUNCH_SCRIPT, "toonix-relaunch", str(pid or os.getpid()), str(target)],
              env=_child_env(), cwd=str(target.parent), start_new_session=True, close_fds=True,
              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        raise UpdateUnavailableError(f"A nova versão já foi instalada, mas não pôde ser aberta ({e}); feche e abra "
                                     "o Toonix.") from None


def install_root() -> Path | None:
    """The program folder a patch may change: the packaged Windows app's own folder (None anywhere else)."""
    if getattr(sys, "frozen", False) and sys.platform == "win32":
        return Path(sys.executable).resolve().parent
    return None


def can_write(folder: Path) -> bool:
    """A real probe (os.access says nothing useful about Program Files on Windows)."""
    try:
        fd, probe = tempfile.mkstemp(prefix=".toonix-write-", dir=folder)
        os.close(fd)
        os.unlink(probe)
        return True
    except OSError:
        return False


def relaunch_after_exit(exe: Path, popen=subprocess.Popen, pid: int | None = None) -> None:
    """Start the (patched) program again once this process has ended (launcher.py --wait-pid)."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        popen([str(exe), "--wait-pid", str(pid or os.getpid())], cwd=str(exe.parent), close_fds=True,
              creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        raise UpdateUnavailableError(f"A nova versão já foi instalada, mas não pôde ser aberta ({e}); abra o Toonix "
                                     "de novo.") from None


def current_platform() -> str | None:
    """Platform key of this install, or None when it cannot update itself (running from source)."""
    if not getattr(sys, "frozen", False):
        return None
    if sys.platform == "win32":
        return "windows-x64"
    if sys.platform.startswith("linux"):
        return "linux-x64-appimage" if os.environ.get("APPIMAGE") else "linux-x64-deb"
    return None


def _get(url: str, timeout: float, headers: dict | None = None):
    _require_scheme(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    return urllib.request.urlopen(request, timeout=timeout)


def _read_small(url: str, timeout: float) -> bytes | None:
    """Body of a small file; None if the server says it does not exist (404)."""
    try:
        with _get(url, timeout) as response:
            data = response.read(MAX_MANIFEST_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise UpdateUnavailableError(f"Servidor de atualizações respondeu {e.code}.") from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise UpdateUnavailableError(f"Sem conexão com o servidor de atualizações ({e}).") from None
    if len(data) > MAX_MANIFEST_BYTES:
        raise UpdateError("Manifesto grande demais; bloqueado.")
    return data


def check(base_url: str, channel: str, platform: str, current: str, public_key: bytes | None = None,
          timeout: float = 15) -> dict | None:
    """Newest verified offer among the channels this user accepts, or None. Any bad manifest blocks the check."""
    if channel not in ACCEPTS:
        raise UpdateError(f"Canal desconhecido: {channel!r}")
    base = base_url.rstrip("/") + "/"
    best = None
    for name in CHANNELS:
        if name not in ACCEPTS[channel]:
            continue
        data = _read_small(f"{base}latest-{name}.json", timeout)
        if data is None:
            continue                                   # this channel has no release yet
        sig = _read_small(f"{base}latest-{name}.json.sig", timeout)
        if sig is None:
            raise UpdateError(f"Manifesto do canal {name} sem assinatura; bloqueado.")
        manifest = verify_manifest(data, sig.strip(), public_key)
        if manifest["channel"] != name:
            raise UpdateError("Manifesto publicado no canal errado; bloqueado.")
        offer = pick_update(manifest, channel, platform, current)
        if offer and (best is None or compare_versions(offer["version"], best["version"]) > 0):
            best = offer
    return best


def _file_name(url: str) -> str:
    name = Path(urllib.parse.urlsplit(url).path).name
    return name if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}", name or "") else "toonix-update.bin"


def download(offer: dict, dest_dir: str | Path, progress=lambda done, total: None, timeout: float = 60) -> Path:
    """Fetch offer["url"] into dest_dir, resuming a previous partial file; verified before it is returned.

    The result only exists under its final name after size and SHA-256 matched; a bad file is deleted.
    """
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    final = dest_dir / _file_name(offer["url"])
    part = final.with_name(final.name + ".part")
    size, sha = int(offer["size"]), offer["sha256"]
    if final.exists():
        try:
            verify_file(final, sha, size)
            return final
        except UpdateError:
            final.unlink()
    have = part.stat().st_size if part.exists() else 0
    if have > size:
        part.unlink()
        have = 0
    if have < size:
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            with _get(offer["url"], timeout, headers) as response:
                resumed = response.status == 206
                if resumed and not (response.headers.get("Content-Range") or "").startswith(f"bytes {have}-"):
                    raise UpdateError("Servidor devolveu o trecho errado do arquivo; bloqueado.")
                if have and not resumed:
                    have = 0                                   # server ignored Range: start over
                with part.open("ab" if have else "wb") as out:
                    while True:
                        block = response.read(1 << 16)
                        if not block:
                            break
                        have += len(block)
                        if have > size:
                            raise UpdateError("Servidor enviou mais bytes que o anunciado; bloqueado.")
                        out.write(block)
                        progress(have, size)
        except UpdateError:
            part.unlink(missing_ok=True)
            raise
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:   # the part stays for a retry
            raise UpdateUnavailableError(f"Download interrompido ({e}); tente de novo para continuar.") from None
    if have < size:                                            # connection closed early: keep the part
        raise UpdateUnavailableError("Download incompleto; tente de novo para continuar.")
    try:
        verify_file(part, sha, size)
    except UpdateError:
        part.unlink(missing_ok=True)
        raise
    part.replace(final)
    return final
