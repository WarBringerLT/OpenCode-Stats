"""Explicit, local-file-only owner recovery. Never expose the code in logs or HTTP."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import sqlite3

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


CONFIG_AAD = b"opencode-stats-config-v1"
RECOVERY_AAD = b"opencode-stats-recovery-v1"


def stage_recovery(data_dir: Path) -> Path:
    """Remove the old account atomically after preserving its encrypted config."""
    root = Path(data_dir)
    db_path = root / "stats.sqlite3"
    code_path = root / "recovery-code.txt"
    secret = (root / "secret.key").read_bytes()
    if len(secret) != 32 or not db_path.is_file():
        raise ValueError("App database and matching secret.key are required.")
    if code_path.exists():
        raise ValueError("Recovery is already staged. Do not overwrite the code.")
    db = sqlite3.connect(db_path, timeout=5)
    code_created = False
    try:
        db.execute("BEGIN IMMEDIATE")
        account = db.execute("SELECT verifier FROM account WHERE id=1").fetchone()
        if account is None:
            raise ValueError("No owner account to reset.")
        row = db.execute("SELECT nonce, ciphertext FROM encrypted_config WHERE id=1").fetchone()
        if row is None:
            raise ValueError("Encrypted configuration is missing; refusing to reset.")
        key = hmac.digest(secret, b"config:" + account[0], "sha256")
        plain = AESGCM(key).decrypt(row[0], row[1], CONFIG_AAD)
        code = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")
        nonce = secrets.token_bytes(12)
        ciphertext = AESGCM(secret).encrypt(nonce, plain, RECOVERY_AAD)
        with code_path.open("x", encoding="ascii") as handle:
            handle.write(code + "\n")
        code_created = True
        os.chmod(code_path, 0o600)
        db.execute("CREATE TABLE IF NOT EXISTS recovery ("
                   "id INTEGER PRIMARY KEY CHECK(id=1), code_hash BLOB NOT NULL, "
                   "nonce BLOB NOT NULL, ciphertext BLOB NOT NULL)")
        db.execute("INSERT INTO recovery VALUES (1,?,?,?)",
                   (hashlib.sha256(code.encode()).digest(), nonce, ciphertext))
        db.execute("DELETE FROM encrypted_config WHERE id=1")
        db.execute("DELETE FROM account WHERE id=1")
        # Persisted sessions belong to the outgoing account; a reset must
        # revoke them (the table is absent only on pre-session-storage builds).
        if db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='sessions'").fetchone():
            db.execute("DELETE FROM sessions")
        if db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='trusted_devices'").fetchone():
            db.execute("DELETE FROM trusted_devices")
        db.commit()
        return code_path
    except Exception:
        db.rollback()
        if code_created:
            code_path.unlink(missing_ok=True)
        raise
    finally:
        db.close()
