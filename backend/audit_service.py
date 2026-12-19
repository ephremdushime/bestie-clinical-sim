"""Centralized tamper-evident audit logging and cryptographic verification service.

WP-05 Remediation:
- Single unified audit writer for both identity/authentication/clinical events and
  departmental/enterprise compliance events.
- Canonical JSON hash covering ALL protected audit fields (chain_seq, previous_event_hash,
  event_id, created_at, actor_user_id, actor_role, institution_id, tenant_key, department,
  session_id, client_ip, action, resource_type, resource_id, outcome, metadata_json,
  hash_algorithm).
- External signing secret separation via AUDIT_SIGNING_SECRET or AUDIT_SIGNING_KEY_FILE
  (never persisted in SQLite).
- Concurrency-safe chain sequencing using an atomic audit_chain_heads table + unique
  (tenant_key, chain_seq) constraint + SQLite write-lock-first ordering.
- Fail-closed chain verifier that NEVER ignores unhashed rows and detects modified,
  deleted (head, middle, or tail), unhashed, reordered, or algorithm-downgraded events.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GENESIS_HASH = "0" * 64
PLATFORM_TENANT_KEY = "__platform__"
ALG_SHA256 = "sha256-v1"
ALG_HMAC_SHA256 = "hmac-sha256-v1"
VALID_HASH_ALGORITHMS = {ALG_SHA256, ALG_HMAC_SHA256}
VALID_OUTCOMES = {"success", "denied", "failure"}

_AUDIT_WRITE_LOCK = threading.RLock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normalize_institution_id(institution_id: str | None) -> str | None:
    if institution_id is None:
        return None
    cleaned = str(institution_id).strip()
    return cleaned or None


def _tenant_key_for(institution_id: str | None) -> str:
    return _normalize_institution_id(institution_id) or PLATFORM_TENANT_KEY


def get_external_signing_key() -> bytes | None:
    """Load the external audit HMAC signing secret from env or secret file (never from DB)."""
    env_secret = os.getenv("AUDIT_SIGNING_SECRET")
    if env_secret is not None and env_secret.strip():
        return env_secret.strip().encode("utf-8")

    key_file = os.getenv("AUDIT_SIGNING_KEY_FILE")
    if key_file is not None and key_file.strip():
        key_path = Path(key_file.strip())
        if not key_path.is_file():
            raise RuntimeError(f"Configured AUDIT_SIGNING_KEY_FILE does not exist: {key_path}")
        content = key_path.read_text(encoding="utf-8").strip()
        if not content:
            raise RuntimeError(f"Configured AUDIT_SIGNING_KEY_FILE is empty: {key_path}")
        return content.encode("utf-8")

    return None


def _require_external_key_enabled() -> bool:
    return os.getenv("AUDIT_REQUIRE_SIGNING_SECRET", "").strip().lower() in {"1", "true", "yes"}


def _normalize_metadata_json(
    metadata: dict[str, Any] | None = None,
    metadata_json: str | None = None,
) -> str:
    if metadata is not None:
        return json.dumps(metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    if metadata_json is None:
        return "{}"
    raw = str(metadata_json)
    if not raw.strip():
        return "{}"
    try:
        parsed = json.loads(raw)
    except Exception:
        return raw
    return json.dumps(parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def init_audit_schema(db: sqlite3.Connection) -> None:
    """Create or migrate unified append-only cryptographic audit tables, indexes, and triggers."""
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS audit_events (
          event_id TEXT PRIMARY KEY,
          actor_user_id TEXT REFERENCES users(user_id),
          institution_id TEXT REFERENCES institutions(institution_id),
          action TEXT NOT NULL,
          resource_type TEXT NOT NULL,
          resource_id TEXT,
          outcome TEXT NOT NULL CHECK(outcome IN ('success','denied','failure')),
          metadata_json TEXT NOT NULL DEFAULT '{}',
          created_at TEXT NOT NULL,
          department TEXT,
          actor_role TEXT,
          session_id INTEGER,
          client_ip TEXT,
          tenant_key TEXT,
          chain_seq INTEGER,
          event_hash TEXT,
          previous_event_hash TEXT,
          hash_algorithm TEXT
        );

        CREATE TABLE IF NOT EXISTS audit_chain_heads (
          tenant_key TEXT PRIMARY KEY,
          last_seq INTEGER NOT NULL DEFAULT 0,
          last_hash TEXT NOT NULL,
          event_count INTEGER NOT NULL DEFAULT 0,
          updated_at TEXT NOT NULL
        );
        """
    )

    existing_cols = {row[1] for row in db.execute("PRAGMA table_info(audit_events)").fetchall()}
    migrations = (
        ("department", "TEXT"),
        ("actor_role", "TEXT"),
        ("session_id", "INTEGER"),
        ("client_ip", "TEXT"),
        ("tenant_key", "TEXT"),
        ("chain_seq", "INTEGER"),
        ("event_hash", "TEXT"),
        ("previous_event_hash", "TEXT"),
        ("hash_algorithm", "TEXT"),
    )
    for col_name, col_type in migrations:
        if col_name not in existing_cols:
            db.execute(f"ALTER TABLE audit_events ADD COLUMN {col_name} {col_type}")

    db.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_audit_institution_time
          ON audit_events(institution_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_audit_tenant_seq
          ON audit_events(tenant_key, chain_seq);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_audit_tenant_chain_seq_unique
          ON audit_events(tenant_key, chain_seq)
          WHERE chain_seq IS NOT NULL;

        CREATE TRIGGER IF NOT EXISTS audit_events_no_update
          BEFORE UPDATE ON audit_events
          BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END;
        CREATE TRIGGER IF NOT EXISTS audit_events_no_delete
          BEFORE DELETE ON audit_events
          BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END;

        CREATE TRIGGER IF NOT EXISTS audit_chain_heads_no_delete
          BEFORE DELETE ON audit_chain_heads
          BEGIN SELECT RAISE(ABORT, 'audit chain heads cannot be deleted'); END;
        CREATE TRIGGER IF NOT EXISTS audit_chain_heads_no_regress
          BEFORE UPDATE ON audit_chain_heads
          WHEN NEW.last_seq < OLD.last_seq OR NEW.event_count < OLD.event_count
          BEGIN SELECT RAISE(ABORT, 'audit chain head cannot regress'); END;
        """
    )


def compute_canonical_audit_hash(
    *,
    previous_event_hash: str,
    chain_seq: int,
    event_id: str,
    created_at: str,
    actor_user_id: str | None,
    actor_role: str | None,
    institution_id: str | None,
    tenant_key: str,
    department: str | None,
    session_id: int | None,
    client_ip: str | None,
    action: str,
    resource_type: str,
    resource_id: str | None,
    outcome: str,
    metadata_json: str,
    hash_algorithm: str = ALG_SHA256,
    signing_key: bytes | None = None,
) -> str:
    """Compute canonical cryptographic digest (HMAC-SHA256 or SHA-256) over all protected fields."""
    if hash_algorithm not in VALID_HASH_ALGORITHMS:
        raise ValueError(f"Unsupported audit hash algorithm: {hash_algorithm}")

    canonical_obj = {
        "v": 1,
        "hash_algorithm": hash_algorithm,
        "chain_seq": int(chain_seq),
        "previous_event_hash": previous_event_hash,
        "event_id": event_id,
        "created_at": created_at,
        "actor_user_id": actor_user_id,
        "actor_role": actor_role,
        "institution_id": institution_id,
        "tenant_key": tenant_key,
        "department": department,
        "session_id": session_id,
        "client_ip": client_ip,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "outcome": outcome,
        "metadata_json": metadata_json,
    }
    payload_bytes = json.dumps(
        canonical_obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")

    if hash_algorithm == ALG_HMAC_SHA256:
        if not signing_key:
            raise ValueError("External signing key is required for hmac-sha256-v1.")
        return hmac.new(signing_key, payload_bytes, hashlib.sha256).hexdigest()

    return hashlib.sha256(payload_bytes).hexdigest()


def _is_lock_error(exc: sqlite3.OperationalError) -> bool:
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


def write_unified_audit_event(
    db: sqlite3.Connection,
    *,
    actor_user_id: str | None,
    institution_id: str | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    outcome: str,
    metadata: dict[str, Any] | None = None,
    metadata_json: str | None = None,
    department: str | None = None,
    actor_role: str | None = None,
    session_id: int | None = None,
    client_ip: str | None = None,
) -> str:
    """Append a cryptographically hash-chained audit event under serialized sequence control.

    Do not put passwords, tokens, or real patient data in metadata.
    """
    if outcome not in VALID_OUTCOMES:
        raise ValueError(f"Invalid audit outcome: {outcome}")
    if not action or not action.strip() or not resource_type or not resource_type.strip():
        raise ValueError("Audit action and resource type are required.")

    signing_key = get_external_signing_key()
    if signing_key is None and _require_external_key_enabled():
        raise RuntimeError(
            "AUDIT_SIGNING_SECRET or AUDIT_SIGNING_KEY_FILE is required when AUDIT_REQUIRE_SIGNING_SECRET is enabled."
        )
    hash_algorithm = ALG_HMAC_SHA256 if signing_key is not None else ALG_SHA256

    norm_inst_id = _normalize_institution_id(institution_id)
    tenant_key = _tenant_key_for(norm_inst_id)
    canonical_metadata = _normalize_metadata_json(metadata=metadata, metadata_json=metadata_json)
    event_id = secrets.token_urlsafe(16)
    now = _utc_now()
    was_in_tx = bool(db.in_transaction)

    max_attempts = 40 if not was_in_tx else 5
    for attempt in range(1, max_attempts + 1):
        try:
            with _AUDIT_WRITE_LOCK:
                # Acquire SQLite's RESERVED write lock BEFORE reading the chain head so
                # concurrent connections never read a stale head and fork chain_seq.
                try:
                    db.execute(
                        """INSERT INTO audit_chain_heads (tenant_key, last_seq, last_hash, event_count, updated_at)
                           VALUES (?, 0, ?, 0, ?)
                           ON CONFLICT(tenant_key) DO UPDATE SET updated_at = excluded.updated_at""",
                        (tenant_key, GENESIS_HASH, now),
                    )
                except sqlite3.OperationalError as exc:
                    if "no such table" in str(exc).lower() or "no column named" in str(exc).lower():
                        init_audit_schema(db)
                        db.execute(
                            """INSERT INTO audit_chain_heads (tenant_key, last_seq, last_hash, event_count, updated_at)
                               VALUES (?, 0, ?, 0, ?)
                               ON CONFLICT(tenant_key) DO UPDATE SET updated_at = excluded.updated_at""",
                            (tenant_key, GENESIS_HASH, now),
                        )
                    else:
                        raise

                head_row = db.execute(
                    "SELECT last_seq, last_hash, event_count FROM audit_chain_heads WHERE tenant_key = ?",
                    (tenant_key,),
                ).fetchone()
                last_seq = int(head_row[0])
                prev_hash = str(head_row[1])
                event_count = int(head_row[2])

                next_seq = last_seq + 1
                next_count = event_count + 1

                event_hash = compute_canonical_audit_hash(
                    previous_event_hash=prev_hash,
                    chain_seq=next_seq,
                    event_id=event_id,
                    created_at=now,
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                    institution_id=norm_inst_id,
                    tenant_key=tenant_key,
                    department=department,
                    session_id=session_id,
                    client_ip=client_ip,
                    action=action,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    outcome=outcome,
                    metadata_json=canonical_metadata,
                    hash_algorithm=hash_algorithm,
                    signing_key=signing_key,
                )

                db.execute(
                    """INSERT INTO audit_events(
                        event_id, actor_user_id, institution_id, action, resource_type, resource_id,
                        outcome, metadata_json, created_at, department, actor_role, session_id,
                        client_ip, tenant_key, chain_seq, event_hash, previous_event_hash, hash_algorithm
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        event_id,
                        actor_user_id,
                        norm_inst_id,
                        action,
                        resource_type,
                        resource_id,
                        outcome,
                        canonical_metadata,
                        now,
                        department,
                        actor_role,
                        session_id,
                        client_ip,
                        tenant_key,
                        next_seq,
                        event_hash,
                        prev_hash,
                        hash_algorithm,
                    ),
                )

                db.execute(
                    """UPDATE audit_chain_heads
                       SET last_seq = ?, last_hash = ?, event_count = ?, updated_at = ?
                       WHERE tenant_key = ?""",
                    (next_seq, event_hash, next_count, now, tenant_key),
                )
                return event_id
        except sqlite3.OperationalError as exc:
            if _is_lock_error(exc) and attempt < max_attempts:
                if not was_in_tx and db.in_transaction:
                    try:
                        db.rollback()
                    except Exception:
                        pass
                time.sleep(min(0.05, 0.005 * attempt))
                continue
            raise

    raise RuntimeError("Unable to acquire audit chain write lock after retries.")


def _fetch_dict_rows(cursor: sqlite3.Cursor) -> list[dict[str, Any]]:
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _signing_metadata(signing_key: bytes | None) -> dict[str, Any]:
    return {
        "external_key_configured": signing_key is not None,
        "signing_mode": "hmac-sha256-external-key" if signing_key is not None else "sha256-unkeyed",
    }


def verify_single_tenant_chain(
    db: sqlite3.Connection,
    institution_id: str | None,
) -> dict[str, Any]:
    """Fail-closed cryptographic verification for one tenant (or platform) audit chain.

    Verifies EVERY event row without skipping unhashed rows, checks chain_seq continuity,
    previous_event_hash links, full-field canonical hashes, signing key validity, and
    head consistency against audit_chain_heads (detecting head, middle, and tail deletions).
    """
    signing_key = get_external_signing_key()
    signing_meta = _signing_metadata(signing_key)
    norm_inst_id = _normalize_institution_id(institution_id)
    tenant_key = _tenant_key_for(norm_inst_id)

    if norm_inst_id is not None:
        cur = db.execute(
            """SELECT rowid, event_id, actor_user_id, actor_role, institution_id, tenant_key,
                      department, session_id, client_ip, action, resource_type, resource_id,
                      outcome, metadata_json, created_at, chain_seq, event_hash,
                      previous_event_hash, hash_algorithm
               FROM audit_events
               WHERE institution_id = ? OR tenant_key = ?
               ORDER BY rowid ASC""",
            (norm_inst_id, tenant_key),
        )
    else:
        cur = db.execute(
            """SELECT rowid, event_id, actor_user_id, actor_role, institution_id, tenant_key,
                      department, session_id, client_ip, action, resource_type, resource_id,
                      outcome, metadata_json, created_at, chain_seq, event_hash,
                      previous_event_hash, hash_algorithm
               FROM audit_events
               WHERE institution_id IS NULL OR institution_id = '' OR tenant_key = ?
               ORDER BY rowid ASC""",
            (PLATFORM_TENANT_KEY,),
        )
    rows = _fetch_dict_rows(cur)

    head_row: dict[str, Any] | None = None
    try:
        head_cur = db.execute(
            "SELECT tenant_key, last_seq, last_hash, event_count FROM audit_chain_heads WHERE tenant_key = ?",
            (tenant_key,),
        )
        head_rows = _fetch_dict_rows(head_cur)
        head_row = head_rows[0] if head_rows else None
    except sqlite3.OperationalError:
        head_row = None

    if not rows:
        if head_row and (int(head_row["last_seq"]) > 0 or int(head_row["event_count"]) > 0):
            return {
                "is_valid": False,
                "tenant_key": tenant_key,
                "broken_at_event_id": None,
                "reason": (
                    f"Audit chain truncation detected for tenant '{tenant_key}': "
                    f"expected {head_row['event_count']} events (head seq {head_row['last_seq']}), found 0."
                ),
                "status": "verification_failed",
                "checked_at": _utc_now(),
                **signing_meta,
            }
        return {
            "is_valid": True,
            "tenant_key": tenant_key,
            "verified_events_count": 0,
            "chain_head_hash": GENESIS_HASH,
            "checked_at": _utc_now(),
            "status": "empty_chain",
            **signing_meta,
        }

    expected_prev = GENESIS_HASH
    expected_seq = 1

    for r in rows:
        event_id = r["event_id"]
        e_hash = r.get("event_hash")
        p_hash = r.get("previous_event_hash")
        c_seq = r.get("chain_seq")
        alg = r.get("hash_algorithm")
        row_tenant_key = r.get("tenant_key")
        row_inst_id = _normalize_institution_id(r.get("institution_id"))

        # 1. Fail closed on ANY unhashed or incomplete audit row (never ignore!).
        if not e_hash or not p_hash or c_seq is None or not alg:
            return {
                "is_valid": False,
                "tenant_key": tenant_key,
                "broken_at_event_id": event_id,
                "reason": (
                    f"Unhashed or incomplete audit event detected at event {event_id}: "
                    "every audit record must carry chain_seq, event_hash, previous_event_hash, and hash_algorithm."
                ),
                "status": "verification_failed",
                "checked_at": _utc_now(),
                **signing_meta,
            }

        # 2. Verify tenant scope binding has not been altered.
        expected_row_tenant = _tenant_key_for(row_inst_id)
        if row_tenant_key != tenant_key or expected_row_tenant != tenant_key:
            return {
                "is_valid": False,
                "tenant_key": tenant_key,
                "broken_at_event_id": event_id,
                "reason": (
                    f"Hash tampering detected at event {event_id}: tenant ownership mismatch "
                    f"(institution_id={row_inst_id!r}, tenant_key={row_tenant_key!r}, expected={tenant_key!r})."
                ),
                "status": "verification_failed",
                "checked_at": _utc_now(),
                **signing_meta,
            }

        # 3. Verify strict monotonic sequence continuity (catches gaps, deletions, reordering).
        if int(c_seq) != expected_seq:
            return {
                "is_valid": False,
                "tenant_key": tenant_key,
                "broken_at_event_id": event_id,
                "reason": (
                    f"Missing or reordered audit event detected at {event_id}: "
                    f"chain_seq {c_seq} != expected {expected_seq}."
                ),
                "status": "verification_failed",
                "checked_at": _utc_now(),
                **signing_meta,
            }

        # 4. Verify previous_event_hash link continuity.
        if not hmac.compare_digest(str(p_hash), expected_prev):
            return {
                "is_valid": False,
                "tenant_key": tenant_key,
                "broken_at_event_id": event_id,
                "reason": (
                    f"Hash chain broken at rowid {r['rowid']} (event {event_id}): "
                    f"previous hash {p_hash} != expected {expected_prev}"
                ),
                "status": "verification_failed",
                "checked_at": _utc_now(),
                **signing_meta,
            }

        # 5. Verify hash algorithm and external signing key policy.
        if alg not in VALID_HASH_ALGORITHMS:
            return {
                "is_valid": False,
                "tenant_key": tenant_key,
                "broken_at_event_id": event_id,
                "reason": f"Hash tampering detected at event {event_id}: unsupported hash_algorithm {alg!r}.",
                "status": "verification_failed",
                "checked_at": _utc_now(),
                **signing_meta,
            }
        if alg == ALG_HMAC_SHA256 and signing_key is None:
            return {
                "is_valid": False,
                "tenant_key": tenant_key,
                "broken_at_event_id": event_id,
                "reason": (
                    f"External audit signing key missing while verifying HMAC-signed event {event_id}."
                ),
                "status": "verification_failed",
                "checked_at": _utc_now(),
                **signing_meta,
            }
        if signing_key is not None and alg != ALG_HMAC_SHA256:
            return {
                "is_valid": False,
                "tenant_key": tenant_key,
                "broken_at_event_id": event_id,
                "reason": (
                    f"Hash tampering detected at event {event_id}: unkeyed hash_algorithm {alg!r} "
                    "rejected while external HMAC signing key is active."
                ),
                "status": "verification_failed",
                "checked_at": _utc_now(),
                **signing_meta,
            }

        # 6. Recompute canonical hash over ALL protected fields.
        recomputed = compute_canonical_audit_hash(
            previous_event_hash=str(p_hash),
            chain_seq=int(c_seq),
            event_id=str(event_id),
            created_at=str(r["created_at"]),
            actor_user_id=r["actor_user_id"],
            actor_role=r["actor_role"],
            institution_id=row_inst_id,
            tenant_key=str(row_tenant_key),
            department=r["department"],
            session_id=r["session_id"],
            client_ip=r["client_ip"],
            action=str(r["action"]),
            resource_type=str(r["resource_type"]),
            resource_id=r["resource_id"],
            outcome=str(r["outcome"]),
            metadata_json=str(r["metadata_json"]),
            hash_algorithm=str(alg),
            signing_key=signing_key if alg == ALG_HMAC_SHA256 else None,
        )
        if not hmac.compare_digest(recomputed, str(e_hash)):
            return {
                "is_valid": False,
                "tenant_key": tenant_key,
                "broken_at_event_id": event_id,
                "reason": f"Hash tampering detected at event {event_id}: stored {e_hash} != computed {recomputed}",
                "status": "verification_failed",
                "checked_at": _utc_now(),
                **signing_meta,
            }

        expected_prev = str(e_hash)
        expected_seq += 1

    # 7. Verify tail / head consistency against audit_chain_heads (catches tail deletion).
    actual_count = len(rows)
    actual_last_seq = int(rows[-1]["chain_seq"])
    actual_last_hash = str(rows[-1]["event_hash"])
    if head_row is not None:
        head_seq = int(head_row["last_seq"])
        head_count = int(head_row["event_count"])
        head_hash = str(head_row["last_hash"])
        if head_seq != actual_last_seq or head_count != actual_count or not hmac.compare_digest(head_hash, actual_last_hash):
            return {
                "is_valid": False,
                "tenant_key": tenant_key,
                "broken_at_event_id": rows[-1]["event_id"],
                "reason": (
                    f"Audit chain truncation or head mismatch detected for tenant '{tenant_key}': "
                    f"recorded head seq={head_seq} count={head_count} hash={head_hash}, "
                    f"observed seq={actual_last_seq} count={actual_count} hash={actual_last_hash}."
                ),
                "status": "verification_failed",
                "checked_at": _utc_now(),
                **signing_meta,
            }

    return {
        "is_valid": True,
        "tenant_key": tenant_key,
        "verified_events_count": actual_count,
        "chain_head_hash": actual_last_hash,
        "chain_head_seq": actual_last_seq,
        "checked_at": _utc_now(),
        "status": "cryptographically_verified",
        **signing_meta,
    }


def verify_audit_chain(
    db: sqlite3.Connection,
    institution_id: str | None = None,
) -> dict[str, Any]:
    """Verify cryptographic integrity across one tenant or ALL tenants (never skipping unhashed rows)."""
    if institution_id is not None and str(institution_id).strip():
        return verify_single_tenant_chain(db, institution_id)

    signing_key = get_external_signing_key()
    signing_meta = _signing_metadata(signing_key)

    tenant_keys: set[str] = set()
    for row in db.execute(
        "SELECT DISTINCT COALESCE(NULLIF(TRIM(institution_id), ''), ?) AS tk FROM audit_events",
        (PLATFORM_TENANT_KEY,),
    ).fetchall():
        tenant_keys.add(str(row[0]))

    # Include tenant_key column values as well (in case institution_id was tampered).
    audit_cols = {r[1] for r in db.execute("PRAGMA table_info(audit_events)").fetchall()}
    if "tenant_key" in audit_cols:
        for row in db.execute(
            "SELECT DISTINCT tenant_key FROM audit_events WHERE tenant_key IS NOT NULL AND TRIM(tenant_key) != ''"
        ).fetchall():
            tenant_keys.add(str(row[0]))

    # Include audit_chain_heads so deleting ALL rows of a tenant is still detected!
    try:
        for row in db.execute("SELECT tenant_key FROM audit_chain_heads").fetchall():
            tenant_keys.add(str(row[0]))
    except sqlite3.OperationalError:
        pass

    total_count = 0
    head_hashes: list[str] = []
    verified_tenants = 0
    for tk in sorted(tenant_keys):
        target_inst = None if tk == PLATFORM_TENANT_KEY else tk
        res = verify_single_tenant_chain(db, target_inst)
        if not res["is_valid"]:
            return res
        verified_tenants += 1
        total_count += int(res["verified_events_count"])
        if res["verified_events_count"] > 0:
            head_hashes.append(str(res["chain_head_hash"]))

    return {
        "is_valid": True,
        "verified_events_count": total_count,
        "verified_tenants_count": verified_tenants,
        "chain_head_hash": head_hashes[-1] if head_hashes else GENESIS_HASH,
        "checked_at": _utc_now(),
        "status": "cryptographically_verified",
        **signing_meta,
    }
