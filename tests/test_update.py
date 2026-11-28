"""M12a: signed update manifest - everything unexpected is blocked."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from toonix import update
from toonix.update import UpdateError

_spec = importlib.util.spec_from_file_location(
    "sign_manifest", Path(__file__).resolve().parents[1] / "packaging" / "sign_manifest.py")
sign_manifest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sign_manifest)

PAYLOAD = b"fake installer bytes" * 100


def _manifest(channel="stable", version="0.2.0"):
    return {"channel": channel, "version": version, "date": "2026-11-14", "notes": "Notas",
            "platforms": {"windows-x64": {"url": "https://example.invalid/Toonix-Setup.exe",
                                          "size": len(PAYLOAD), "sha256": hashlib.sha256(PAYLOAD).hexdigest()}}}


def _keypair(tmp_path, name="k"):
    pub = bytes.fromhex(sign_manifest.genkey(tmp_path / name))
    return pub, (tmp_path / name / "update-private.key").read_text()


def _signed(tmp_path, manifest, private_hex):
    path = tmp_path / f"latest-{manifest['channel']}.json"
    path.write_bytes(json.dumps(manifest).encode())
    return path.read_bytes(), sign_manifest.sign(path, private_hex).read_text()


def test_valid_signature_passes_and_offers_update(tmp_path):
    pub, priv = _keypair(tmp_path)
    data, sig = _signed(tmp_path, _manifest(), priv)
    m = update.verify_manifest(data, sig, pub)
    offer = update.pick_update(m, "stable", "windows-x64", "0.1.0")
    assert offer["version"] == "0.2.0" and offer["size"] == len(PAYLOAD)
    assert update.pick_update(m, "stable", "windows-x64", "0.2.0") is None      # not newer
    assert update.pick_update(m, "stable", "windows-x64", "0.3.0") is None      # downgrade refused
    assert update.pick_update(m, "stable", "linux-x64-deb", "0.1.0") is None    # no build for platform


def test_one_changed_byte_is_blocked(tmp_path):
    pub, priv = _keypair(tmp_path)
    data, sig = _signed(tmp_path, _manifest(), priv)
    tampered = data.replace(b"0.2.0", b"0.3.0")
    with pytest.raises(UpdateError, match="inválida"):
        update.verify_manifest(tampered, sig, pub)


def test_signature_from_another_key_is_blocked(tmp_path):
    pub, _ = _keypair(tmp_path, "real")
    _, other = _keypair(tmp_path, "attacker")
    data, sig = _signed(tmp_path, _manifest(), other)
    with pytest.raises(UpdateError):
        update.verify_manifest(data, sig, pub)


def test_garbage_signature_and_missing_public_key_are_blocked(tmp_path, monkeypatch):
    pub, priv = _keypair(tmp_path)
    data, sig = _signed(tmp_path, _manifest(), priv)
    with pytest.raises(UpdateError):
        update.verify_manifest(data, "not base64!!", pub)
    monkeypatch.setattr(update, "PUBLIC_KEY_HEX", "")
    with pytest.raises(UpdateError, match="não configurada"):
        update.verify_manifest(data, sig)


def test_signed_but_malformed_manifest_is_blocked(tmp_path):
    pub, priv = _keypair(tmp_path)
    bad = _manifest()
    bad["platforms"]["windows-x64"]["url"] = "http://example.invalid/x.exe"     # not https
    data, sig = _signed(tmp_path, bad, priv)
    with pytest.raises(UpdateError, match="plataforma"):
        update.verify_manifest(data, sig, pub)


def test_beta_is_not_offered_to_stable_users(tmp_path):
    pub, priv = _keypair(tmp_path)
    data, sig = _signed(tmp_path, _manifest("beta", "0.2.0-beta.1"), priv)
    m = update.verify_manifest(data, sig, pub)
    assert update.pick_update(m, "stable", "windows-x64", "0.1.0") is None
    assert update.pick_update(m, "beta", "windows-x64", "0.1.0")["channel"] == "beta"
    assert update.pick_update(m, "development", "windows-x64", "0.1.0") is not None


def test_version_order():
    assert update.compare_versions("0.2.0-beta.1", "0.2.0") == -1
    assert update.compare_versions("0.2.0-beta.2", "0.2.0-beta.10") == -1
    assert update.compare_versions("0.10.0", "0.9.9") == 1
    assert update.compare_versions("1.0.0", "1.0.0") == 0
    with pytest.raises(UpdateError):
        update.parse_version("1.0")


def test_verify_file_checks_size_and_hash(tmp_path):
    f = tmp_path / "setup.exe"
    f.write_bytes(PAYLOAD)
    digest = hashlib.sha256(PAYLOAD).hexdigest()
    update.verify_file(f, digest, len(PAYLOAD))
    with pytest.raises(UpdateError, match="Tamanho"):
        update.verify_file(f, digest, len(PAYLOAD) + 1)
    with pytest.raises(UpdateError, match="SHA-256"):
        update.verify_file(f, "0" * 64, len(PAYLOAD))


def test_genkey_never_overwrites(tmp_path):
    _keypair(tmp_path)
    with pytest.raises(SystemExit):
        sign_manifest.genkey(tmp_path / "k")


def test_production_key_and_default_source():
    from toonix import update
    from toonix.config import Settings
    assert len(bytes.fromhex(update.PUBLIC_KEY_HEX)) == 32                       # real key embedded
    update._public_key(None)                                                      # loads as an Ed25519 key
    assert Settings().update_url == "https://github.com/toonix-labs/toonix-releases/releases/download/channels/"


def test_private_key_is_encrypted_at_rest_without_losing_it(tmp_path, monkeypatch):
    public = sign_manifest.genkey(tmp_path / "k")
    plain = tmp_path / "k" / "update-private.key"
    with pytest.raises(SystemExit):
        sign_manifest.protect(plain, "short")                                     # weak passphrase refused
    pem, pub = sign_manifest.protect(plain, "correct horse battery", delete_plain=False)
    assert pub == public and plain.exists() and b"ENCRYPTED PRIVATE KEY" in pem.read_bytes()
    assert bytes.fromhex(plain.read_text().strip()) not in pem.read_bytes()      # not stored in clear
    with pytest.raises(SystemExit):
        sign_manifest.protect(plain, "correct horse battery")                    # never overwrites the .pem
    with pytest.raises(ValueError):
        sign_manifest.load_protected(pem, "wrong passphrase!!")
    pem.unlink()
    sign_manifest.protect(plain, "correct horse battery", delete_plain=True)
    assert not plain.exists()                                                     # removed after the check
    manifest = tmp_path / "latest-stable.json"
    manifest.write_bytes(b'{"x": 1}')
    monkeypatch.setenv("TOONIX_UPDATE_KEY_PASSPHRASE", "correct horse battery")
    assert sign_manifest.main([str(manifest), "--key-file", str(pem)]) == 0
    import base64
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(public)).verify(
        base64.b64decode(manifest.with_name("latest-stable.json.sig").read_text()), manifest.read_bytes())
