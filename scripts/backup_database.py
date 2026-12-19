#!/usr/bin/env python3
"""Create, encrypt, verify, and restore consistent SQLite backups (WP-12 hardened).

Security & Reliability Guarantees:
- Uses SQLite's online backup API (`source.backup(destination)`) for point-in-time consistency.
- Supports authenticated encryption at rest (`AES-256-GCM` when `cryptography` is installed, or
  `PBKDF2-HMAC-SHA256-CTR-ETM` Encrypt-then-MAC using Python standard library) keyed solely from
  external credentials (`BACKUP_ENCRYPTION_KEY` env var or `--key-file`, never hardcoded).
- Production (`APP_ENV=production`) fails closed if encryption key material is absent.
- Produces a companion JSON integrity manifest (plaintext SHA-256, ciphertext SHA-256, algorithm,
  timestamp) with zero key material.
- Supports clean-environment restoration (`--restore <file.enc> --target-db <path>`) with
  authenticated decryption, manifest digest verification, `PRAGMA integrity_check`,
  `PRAGMA foreign_key_check`, and `0600` file permissions.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import struct
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MAGIC = b"BCSBKUP1"
FORMAT_VERSION = 1
ALG_AES_256_GCM = 1
ALG_PBKDF2_CTR_ETM = 2
PBKDF2_ITERATIONS = 200_000
_PLACEHOLDER_MARKERS = ("replace_with", "changeme", "your_secret", "example_key", "default_key")


class BackupSecurityError(RuntimeError):
    """Raised when backup encryption, decryption, key validation, or integrity verification fails."""


def _validate_key_material(raw_key: str | bytes | None) -> bytes:
    if raw_key is None:
        raise BackupSecurityError(
            "Backup encryption key required via BACKUP_ENCRYPTION_KEY environment variable or --key-file."
        )
    key_str = raw_key.decode("utf-8") if isinstance(raw_key, bytes) else str(raw_key)
    key_str = key_str.strip()
    if len(key_str) < 16:
        raise BackupSecurityError("Backup encryption key must be at least 16 characters long.")
    low = key_str.lower()
    if any(marker in low for marker in _PLACEHOLDER_MARKERS):
        raise BackupSecurityError("Placeholder backup encryption key rejected; supply a high-entropy secret.")
    return key_str.encode("utf-8")


def load_key_material(*, key_file: Path | None = None, env_var: str = "BACKUP_ENCRYPTION_KEY") -> bytes:
    """Load backup key material strictly from external file or environment variable."""
    if key_file is not None:
        if not key_file.is_file():
            raise BackupSecurityError(f"Backup key file not found: {key_file}")
        return _validate_key_material(key_file.read_text(encoding="utf-8"))
    return _validate_key_material(os.getenv(env_var))


def _derive_keys(key_bytes: bytes, salt: bytes) -> tuple[bytes, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", key_bytes, salt, PBKDF2_ITERATIONS, dklen=64)
    return dk[:32], dk[32:]


def _xor_hmac_ctr(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
    """Pure-stdlib CTR keystream derived via HMAC-SHA256(enc_key, nonce || counter_be64)."""
    out = bytearray(len(data))
    block_size = 32
    counter = 0
    for offset in range(0, len(data), block_size):
        ks = hmac.new(enc_key, nonce + struct.pack(">Q", counter), hashlib.sha256).digest()
        chunk = data[offset : offset + block_size]
        for i, b in enumerate(chunk):
            out[offset + i] = b ^ ks[i]
        counter += 1
    return bytes(out)


def encrypt_backup_bytes(plaintext: bytes, key_material: str | bytes) -> tuple[bytes, str]:
    """Encrypt backup bytes with authenticated encryption; returns (encrypted_blob, algorithm_name)."""
    key_bytes = _validate_key_material(key_material)
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(16)
    enc_key, mac_key = _derive_keys(key_bytes, salt)

    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # type: ignore

        header = MAGIC + bytes([FORMAT_VERSION, ALG_AES_256_GCM]) + salt + nonce
        ciphertext = AESGCM(enc_key).encrypt(nonce[:12], plaintext, header)
        return header + ciphertext, "AES-256-GCM"
    except ImportError:
        header = MAGIC + bytes([FORMAT_VERSION, ALG_PBKDF2_CTR_ETM]) + salt + nonce
        ciphertext = _xor_hmac_ctr(enc_key, nonce, plaintext)
        tag = hmac.new(mac_key, header + ciphertext, hashlib.sha256).digest()
        return header + ciphertext + tag, "PBKDF2-HMAC-SHA256-CTR-ETM"


def decrypt_backup_bytes(encrypted_blob: bytes, key_material: str | bytes) -> bytes:
    """Authenticate and decrypt an encrypted backup archive; fails closed on wrong key or tampering."""
    key_bytes = _validate_key_material(key_material)
    header_len = len(MAGIC) + 2 + 16 + 16
    if len(encrypted_blob) < header_len + 16:
        raise BackupSecurityError("Backup archive is truncated or corrupted.")
    if encrypted_blob[: len(MAGIC)] != MAGIC:
        raise BackupSecurityError("Invalid backup archive magic header.")
    ver = encrypted_blob[len(MAGIC)]
    alg_id = encrypted_blob[len(MAGIC) + 1]
    if ver != FORMAT_VERSION:
        raise BackupSecurityError(f"Unsupported backup format version: {ver}")

    header = encrypted_blob[:header_len]
    salt = encrypted_blob[len(MAGIC) + 2 : len(MAGIC) + 18]
    nonce = encrypted_blob[len(MAGIC) + 18 : header_len]
    body = encrypted_blob[header_len:]
    enc_key, mac_key = _derive_keys(key_bytes, salt)

    if alg_id == ALG_AES_256_GCM:
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # type: ignore

            return AESGCM(enc_key).decrypt(nonce[:12], body, header)
        except Exception as exc:
            raise BackupSecurityError("AES-256-GCM authentication/decryption failed (wrong key or tampered backup).") from exc

    if alg_id == ALG_PBKDF2_CTR_ETM:
        if len(body) < 32:
            raise BackupSecurityError("Encrypted backup missing HMAC authentication tag.")
        ciphertext = body[:-32]
        provided_tag = body[-32:]
        expected_tag = hmac.new(mac_key, header + ciphertext, hashlib.sha256).digest()
        if not hmac.compare_digest(provided_tag, expected_tag):
            raise BackupSecurityError("Backup HMAC authentication failed (wrong key or tampered archive).")
        return _xor_hmac_ctr(enc_key, nonce, ciphertext)

    raise BackupSecurityError(f"Unknown backup encryption algorithm ID: {alg_id}")


def _consistent_sqlite_copy(source_path: Path, target_path: Path) -> str:
    """Create a consistent SQLite snapshot and verify PRAGMA integrity_check."""
    source_uri = source_path.resolve().as_uri() + "?mode=ro"
    source = sqlite3.connect(source_uri, uri=True, timeout=30)
    destination = sqlite3.connect(target_path, timeout=30)
    try:
        source.backup(destination, pages=256, sleep=0.05)
        destination.commit()
        integrity = destination.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Backup integrity check failed: {integrity}")
        return integrity
    finally:
        destination.close()
        source.close()


def create_encrypted_backup(
    source_path: Path,
    output_dir: Path,
    *,
    key_material: str | bytes,
) -> dict[str, Any]:
    """Create an online consistent SQLite backup, encrypt it at rest, and write a companion manifest."""
    if not source_path.is_file():
        raise FileNotFoundError(f"Database file does not exist: {source_path}")
    output_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    encrypted_path = output_dir / f"clinical_sim_{timestamp}.sqlite3.enc"
    manifest_path = output_dir / f"clinical_sim_{timestamp}.manifest.json"

    fd, tmp_plain_name = tempfile.mkstemp(prefix=".clinical_sim_plain_", suffix=".tmp", dir=output_dir)
    os.close(fd)
    tmp_plain = Path(tmp_plain_name)

    fd_enc, tmp_enc_name = tempfile.mkstemp(prefix=".clinical_sim_enc_", suffix=".tmp", dir=output_dir)
    os.close(fd_enc)
    tmp_enc = Path(tmp_enc_name)

    try:
        integrity = _consistent_sqlite_copy(source_path, tmp_plain)
        plaintext = tmp_plain.read_bytes()
        plaintext_sha256 = hashlib.sha256(plaintext).hexdigest()

        encrypted_blob, alg_name = encrypt_backup_bytes(plaintext, key_material)
        ciphertext_sha256 = hashlib.sha256(encrypted_blob).hexdigest()

        tmp_enc.write_bytes(encrypted_blob)
        os.chmod(tmp_enc, 0o600)
        os.replace(tmp_enc, encrypted_path)

        manifest = {
            "schema_version": "wp12-backup-1.0",
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "encrypted_file": encrypted_path.name,
            "encryption_algorithm": alg_name,
            "plaintext_size_bytes": len(plaintext),
            "ciphertext_size_bytes": len(encrypted_blob),
            "plaintext_sha256": plaintext_sha256,
            "ciphertext_sha256": ciphertext_sha256,
            "source_integrity_check": integrity,
        }
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        os.chmod(manifest_path, 0o600)

        return {
            "encrypted_path": encrypted_path,
            "manifest_path": manifest_path,
            "manifest": manifest,
        }
    finally:
        for p in (tmp_plain, tmp_enc):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass


def restore_encrypted_backup(
    encrypted_path: Path,
    target_db_path: Path,
    *,
    key_material: str | bytes,
    manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Decrypt and restore an encrypted SQLite backup into a clean target path with full verification."""
    if not encrypted_path.is_file():
        raise FileNotFoundError(f"Encrypted backup archive not found: {encrypted_path}")

    encrypted_blob = encrypted_path.read_bytes()
    actual_cipher_sha = hashlib.sha256(encrypted_blob).hexdigest()

    manifest: dict[str, Any] | None = None
    if manifest_path is not None:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("ciphertext_sha256") and manifest["ciphertext_sha256"] != actual_cipher_sha:
            raise BackupSecurityError("Encrypted backup ciphertext SHA-256 does not match manifest.")

    plaintext = decrypt_backup_bytes(encrypted_blob, key_material)
    actual_plain_sha = hashlib.sha256(plaintext).hexdigest()
    if manifest and manifest.get("plaintext_sha256") and manifest["plaintext_sha256"] != actual_plain_sha:
        raise BackupSecurityError("Decrypted database SHA-256 does not match manifest.")

    target_db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".clinical_sim_restore_", suffix=".tmp", dir=target_db_path.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_bytes(plaintext)
        os.chmod(tmp_path, 0o600)

        conn = sqlite3.connect(tmp_path, timeout=30)
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
            if integrity != "ok":
                raise BackupSecurityError(f"Restored database failed PRAGMA integrity_check: {integrity}")
            if fk_errors:
                raise BackupSecurityError(f"Restored database has {len(fk_errors)} foreign key violation(s).")
        finally:
            conn.close()

        os.replace(tmp_path, target_db_path)
        os.chmod(target_db_path, 0o600)
        return {
            "restored_db_path": str(target_db_path),
            "plaintext_sha256": actual_plain_sha,
            "ciphertext_sha256": actual_cipher_sha,
            "integrity_check": "ok",
            "foreign_key_violations": 0,
        }
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create, encrypt, and restore consistent SQLite database backups.")
    parser.add_argument("--output-dir", help="Restricted durable backup directory (backup mode).")
    parser.add_argument("--encrypt", action="store_true", help="Encrypt the backup using BACKUP_ENCRYPTION_KEY or --key-file.")
    parser.add_argument("--restore", help="Path to an encrypted .sqlite3.enc backup to restore.")
    parser.add_argument("--target-db", help="Clean destination path for restored SQLite database.")
    parser.add_argument("--manifest", help="Optional companion .manifest.json to verify during restore.")
    parser.add_argument("--key-file", help="Path to restricted 0600 file containing backup encryption key.")
    return parser.parse_args()


def main_cli() -> int:
    args = parse_args()
    key_file = Path(args.key_file) if args.key_file else None

    if args.restore:
        if not args.target_db:
            raise SystemExit("--target-db is required with --restore.")
        key_bytes = load_key_material(key_file=key_file)
        res = restore_encrypted_backup(
            Path(args.restore),
            Path(args.target_db),
            key_material=key_bytes,
            manifest_path=Path(args.manifest) if args.manifest else None,
        )
        print(f"Restore verified: {res['restored_db_path']}")
        print(f"Plaintext SHA-256: {res['plaintext_sha256']}")
        return 0

    if not args.output_dir:
        raise SystemExit("--output-dir is required for backup mode (or use --restore).")

    source_path = Path(os.getenv("CLINICAL_SIM_DB", str(Path(__file__).resolve().parents[1] / "backend" / "clinical_sim.db")))
    if not source_path.is_file():
        raise SystemExit(f"Database file does not exist: {source_path}")
    output_dir = Path(args.output_dir)

    app_env = os.getenv("APP_ENV", "development").strip().lower()
    has_key = bool(key_file or (os.getenv("BACKUP_ENCRYPTION_KEY") or "").strip())
    if args.encrypt or has_key or app_env == "production":
        key_bytes = load_key_material(key_file=key_file)
        res = create_encrypted_backup(source_path, output_dir, key_material=key_bytes)
        print(f"Encrypted backup verified: {res['encrypted_path']}")
        print(f"Manifest: {res['manifest_path']}")
        print(f"Algorithm: {res['manifest']['encryption_algorithm']}")
        print(f"SHA-256: {res['manifest']['ciphertext_sha256']}")
        return 0

    # Local non-production compatibility mode (warns loudly that encryption is required for pilot/prod)
    output_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    final_path = output_dir / f"clinical_sim_{timestamp}.sqlite3"
    if final_path.exists():
        raise SystemExit(f"Backup destination already exists: {final_path}")

    fd, temporary_name = tempfile.mkstemp(prefix=".clinical_sim_backup_", suffix=".tmp", dir=output_dir)
    os.close(fd)
    temporary_path = Path(temporary_name)
    try:
        _consistent_sqlite_copy(source_path, temporary_path)
        os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, final_path)
        with final_path.open("rb") as backup_file:
            digest = hashlib.file_digest(backup_file, "sha256").hexdigest()
        print(f"Backup verified: {final_path}")
        print(f"SHA-256: {digest}")
        print("WARNING: Unencrypted local backup mode. Pass --encrypt / BACKUP_ENCRYPTION_KEY for pilot or production.")
        return 0
    except BaseException:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


if __name__ == "__main__":
    raise SystemExit(main_cli())
