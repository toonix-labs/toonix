"""Sign an update manifest with Ed25519 (M12a). Runs locally by whoever publishes a release; no CI job signs.

    python packaging/sign_manifest.py --genkey OUTDIR      # once, locally: writes OUTDIR/update-private.key
    python packaging/sign_manifest.py latest-stable.json   # key from env TOONIX_UPDATE_KEY (64 hex chars)
    python packaging/sign_manifest.py --protect KEYFILE [--delete-plain]
        encrypts KEYFILE (hex) at rest: asks a passphrase (twice, hidden), writes update-private.pem next to it
        (PKCS#8, scrypt + AES-256), checks it opens to the same key; --delete-plain then removes the plain file
    python packaging/sign_manifest.py latest-stable.json --key-file update-private.pem
        signs locally with the encrypted key (passphrase asked, or env TOONIX_UPDATE_KEY_PASSPHRASE)

Writes ``<manifest>.sig`` (base64). Never commit the private key; keep it outside the repository,
with restricted access. The key is never printed: only the public key and file paths are.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

_RAW = dict(encoding=serialization.Encoding.Raw)


def genkey(outdir: Path) -> str:
    outdir.mkdir(parents=True, exist_ok=True)
    target = outdir / "update-private.key"
    if target.exists():
        raise SystemExit(f"{target} já existe; não sobrescrevo uma chave.")
    key = Ed25519PrivateKey.generate()
    target.write_text(key.private_bytes(format=serialization.PrivateFormat.Raw,
                                        encryption_algorithm=serialization.NoEncryption(), **_RAW).hex())
    return key.public_key().public_bytes(format=serialization.PublicFormat.Raw, **_RAW).hex()


MIN_PASSPHRASE = 12


def _public_hex(key: Ed25519PrivateKey) -> str:
    return key.public_key().public_bytes(format=serialization.PublicFormat.Raw, **_RAW).hex()


def protect(plain: Path, passphrase: str, delete_plain: bool = False) -> tuple[Path, str]:
    """Encrypt the hex key file at rest (PKCS#8 PEM, best available encryption). Refuses to overwrite; the plain
    file is removed only after the encrypted one opened again to the same key. Returns (pem path, public hex)."""
    if len(passphrase) < MIN_PASSPHRASE:
        raise SystemExit(f"Frase-senha curta demais (mínimo {MIN_PASSPHRASE} caracteres).")
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(plain.read_text().strip()))
    pem = plain.with_name("update-private.pem")
    if pem.exists():
        raise SystemExit(f"{pem} já existe; não sobrescrevo uma chave.")
    pem.write_bytes(key.private_bytes(encoding=serialization.Encoding.PEM, format=serialization.PrivateFormat.PKCS8,
                                      encryption_algorithm=serialization.BestAvailableEncryption(passphrase.encode())))
    again = load_protected(pem, passphrase)
    if _public_hex(again) != _public_hex(key):
        pem.unlink()
        raise SystemExit("A cópia criptografada não confere; nada foi apagado.")
    if delete_plain:
        plain.write_bytes(os.urandom(len(plain.read_bytes())))     # best effort before removing the plain copy
        plain.unlink()
    return pem, _public_hex(key)


def load_protected(pem: Path, passphrase: str) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(pem.read_bytes(), password=passphrase.encode())
    if not isinstance(key, Ed25519PrivateKey):
        raise SystemExit("O arquivo não contém uma chave Ed25519.")
    return key


def _ask(confirm: bool) -> str:
    first = getpass.getpass("Frase-senha da chave de atualização: ")
    if confirm and getpass.getpass("Repita a frase-senha: ") != first:
        raise SystemExit("As frases-senha não conferem.")
    return first


def sign(manifest: Path, private_hex: str) -> Path:
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(private_hex.strip()))
    sig_path = manifest.with_name(manifest.name + ".sig")
    sig_path.write_text(base64.b64encode(key.sign(manifest.read_bytes())).decode("ascii"))
    return sig_path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("manifest", nargs="?", type=Path)
    ap.add_argument("--genkey", type=Path, metavar="OUTDIR")
    ap.add_argument("--protect", type=Path, metavar="KEYFILE")
    ap.add_argument("--delete-plain", action="store_true")
    ap.add_argument("--key-file", type=Path, metavar="PEM")
    args = ap.parse_args(argv)
    if args.protect:
        pem, public = protect(args.protect, _ask(confirm=True), args.delete_plain)
        print(f"Chave criptografada em {pem} (conferida). Pública: {public}")
        print("Arquivo em texto apagado." if args.delete_plain else
              f"O arquivo em texto {args.protect} continua lá: apague-o depois do backup (ou use --delete-plain).")
        return 0
    if args.genkey:
        print(f"Chave privada em {args.genkey / 'update-private.key'} (guarde fora do repositório; proteja com --protect).")
        print(f"Chave pública (PUBLIC_KEY_HEX em toonix/update.py): {genkey(args.genkey)}")
        return 0
    if not args.manifest:
        ap.error("informe o manifesto ou --genkey")
    if args.key_file:
        passphrase = os.environ.get("TOONIX_UPDATE_KEY_PASSPHRASE") or _ask(confirm=False)
        key = load_protected(args.key_file, passphrase)
        private_hex = key.private_bytes(encoding=serialization.Encoding.Raw, format=serialization.PrivateFormat.Raw,
                                        encryption_algorithm=serialization.NoEncryption()).hex()
        print(sign(args.manifest, private_hex))
        return 0
    private_hex = os.environ.get("TOONIX_UPDATE_KEY", "")
    if not private_hex:
        print("TOONIX_UPDATE_KEY não definido.", file=sys.stderr)
        return 2
    print(sign(args.manifest, private_hex))
    return 0


if __name__ == "__main__":
    sys.exit(main())
