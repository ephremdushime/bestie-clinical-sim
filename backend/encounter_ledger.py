"""Append-only relational encounter event ledger with SHA-256 hash chaining.

Phase 1 Milestone 2 of the Bestie Virtual Teaching Hospital engineering protocol.

Design principles:
  * Every clinical encounter event is persisted as an immutable row in `encounter_events`
    with a strictly increasing per-session sequence number (`seq = 1..N`) and a
    cryptographic hash chain (`prev_hash` -> `event_hash`).
  * SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers forbid mutating or deleting
    recorded events (`encounter events are append-only`).
  * Corrections never overwrite historical events; `append_corrigendum` records a new
    `corrigendum` event referencing the original `event_id` via `corrigendum_of`.
  * To prevent lost updates when callers hold stale in-memory event lists, `append_event`
    always appends at `MAX(seq) + 1` in `encounter_events` and refreshes the legacy
    `sessions.events` JSON projection from the authoritative ledger.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from datetime import datetime, timezone
from typing import Any

GENESIS_HASH = "GENESIS"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical_payload(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_event_hash(
    *,
    session_id: int,
    seq: int,
    event_type: str,
    actor_user_id: str | None,
    actor_role: str | None,
    department: str | None,
    corrigendum_of: str | None,
    created_at: str,
    prev_hash: str,
    payload: dict[str, Any],
) -> str:
    material = (
        f"{session_id}|{seq}|{event_type}|{actor_user_id or ''}|{actor_role or ''}|"
        f"{department or ''}|{corrigendum_of or ''}|{created_at}|{prev_hash}|"
        f"{canonical_payload(payload)}"
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def init_encounter_ledger_schema(db: sqlite3.Connection) -> None:
    """Create the append-only encounter_events table and immutability triggers."""
    db.execute(
        """CREATE TABLE IF NOT EXISTS encounter_events (
             event_id TEXT PRIMARY KEY,
             session_id INTEGER NOT NULL,
             seq INTEGER NOT NULL,
             event_type TEXT NOT NULL,
             actor_user_id TEXT,
             actor_role TEXT,
             department TEXT,
             corrigendum_of TEXT REFERENCES encounter_events(event_id),
             payload_json TEXT NOT NULL,
             prev_hash TEXT NOT NULL,
             event_hash TEXT NOT NULL,
             created_at TEXT NOT NULL,
             UNIQUE(session_id, seq)
           )"""
    )
    db.execute(
        """CREATE INDEX IF NOT EXISTS idx_encounter_events_session_seq
           ON encounter_events(session_id, seq)"""
    )
    db.execute(
        """CREATE TRIGGER IF NOT EXISTS encounter_events_no_update
           BEFORE UPDATE ON encounter_events
           BEGIN SELECT RAISE(ABORT, 'encounter events are append-only'); END"""
    )
    db.execute(
        """CREATE TRIGGER IF NOT EXISTS encounter_events_no_delete
           BEFORE DELETE ON encounter_events
           BEGIN SELECT RAISE(ABORT, 'encounter events are append-only'); END"""
    )


def _insert_ledger_row(
    db: sqlite3.Connection,
    session_id: int,
    event: dict[str, Any],
    *,
    actor_user_id: str | None = None,
    actor_role: str | None = None,
    department: str | None = None,
    corrigendum_of: str | None = None,
) -> dict[str, Any]:
    tail = db.execute(
        "SELECT seq, event_hash FROM encounter_events WHERE session_id=? ORDER BY seq DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    next_seq = (int(tail[0]) + 1) if tail else 1
    prev_hash = str(tail[1]) if tail else GENESIS_HASH

    event_id = str(event.get("event_id") or ("ev-" + secrets.token_hex(8)))
    created_at = str(event.get("at") or utc_now())
    event_type = str(event.get("type") or "clinical_event").strip() or "clinical_event"
    eff_actor_uid = actor_user_id if actor_user_id is not None else event.get("actor_user_id")
    eff_actor_role = actor_role if actor_role is not None else event.get("actor_role")
    eff_dept = department if department is not None else event.get("department")
    eff_corr = corrigendum_of if corrigendum_of is not None else event.get("corrigendum_of")

    payload: dict[str, Any] = {
        "at": created_at,
        **event,
        "event_id": event_id,
        "seq": next_seq,
    }
    if eff_corr:
        payload["corrigendum_of"] = eff_corr

    event_hash = compute_event_hash(
        session_id=session_id,
        seq=next_seq,
        event_type=event_type,
        actor_user_id=eff_actor_uid,
        actor_role=eff_actor_role,
        department=eff_dept,
        corrigendum_of=eff_corr,
        created_at=created_at,
        prev_hash=prev_hash,
        payload=payload,
    )
    payload_json = canonical_payload(payload)
    db.execute(
        """INSERT INTO encounter_events(
             event_id, session_id, seq, event_type, actor_user_id, actor_role,
             department, corrigendum_of, payload_json, prev_hash, event_hash, created_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            event_id,
            session_id,
            next_seq,
            event_type,
            eff_actor_uid,
            eff_actor_role,
            eff_dept,
            eff_corr,
            payload_json,
            prev_hash,
            event_hash,
            created_at,
        ),
    )
    return {
        "event_id": event_id,
        "session_id": session_id,
        "seq": next_seq,
        "event_type": event_type,
        "actor_user_id": eff_actor_uid,
        "actor_role": eff_actor_role,
        "department": eff_dept,
        "corrigendum_of": eff_corr,
        "prev_hash": prev_hash,
        "event_hash": event_hash,
        "created_at": created_at,
        "payload": payload,
    }


def _has_sessions_table(db: sqlite3.Connection) -> bool:
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sessions'"
    ).fetchone()
    return row is not None


def _sync_session_events_column(db: sqlite3.Connection, session_id: int) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT payload_json FROM encounter_events WHERE session_id=? ORDER BY seq ASC",
        (session_id,),
    ).fetchall()
    events = [json.loads(r[0]) for r in rows]
    if _has_sessions_table(db):
        db.execute(
            "UPDATE sessions SET events=? WHERE id=?",
            (json.dumps(events), session_id),
        )
    return events


def _ensure_legacy_backfilled(db: sqlite3.Connection, session_id: int) -> None:
    """If a session has pre-existing JSON events in sessions.events but no ledger rows, backfill them."""
    count = db.execute(
        "SELECT COUNT(*) FROM encounter_events WHERE session_id=?",
        (session_id,),
    ).fetchone()[0]
    if count > 0 or not _has_sessions_table(db):
        return
    row = db.execute(
        "SELECT events FROM sessions WHERE id=?",
        (session_id,),
    ).fetchone()
    if not row or not row[0]:
        return
    try:
        legacy_events = json.loads(row[0] or "[]")
    except (TypeError, ValueError, json.JSONDecodeError):
        return
    if not isinstance(legacy_events, list) or not legacy_events:
        return
    for item in legacy_events:
        if isinstance(item, dict):
            _insert_ledger_row(db, session_id, item)
    _sync_session_events_column(db, session_id)


def append_event(
    db: sqlite3.Connection,
    session_id: int,
    event: dict[str, Any],
    *,
    actor_user_id: str | None = None,
    actor_role: str | None = None,
    department: str | None = None,
    corrigendum_of: str | None = None,
) -> dict[str, Any]:
    """Atomically append one event to the encounter ledger and refresh sessions.events."""
    init_encounter_ledger_schema(db)
    _ensure_legacy_backfilled(db, session_id)
    entry = _insert_ledger_row(
        db,
        session_id,
        event,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        department=department,
        corrigendum_of=corrigendum_of,
    )
    _sync_session_events_column(db, session_id)
    return entry


def get_events(db: sqlite3.Connection, session_id: int) -> list[dict[str, Any]]:
    """Return the ordered list of event payloads for a session from the authoritative ledger."""
    init_encounter_ledger_schema(db)
    _ensure_legacy_backfilled(db, session_id)
    rows = db.execute(
        "SELECT payload_json FROM encounter_events WHERE session_id=? ORDER BY seq ASC",
        (session_id,),
    ).fetchall()
    return [json.loads(r[0]) for r in rows]


def get_ledger_entries(db: sqlite3.Connection, session_id: int) -> list[dict[str, Any]]:
    """Return the full ordered ledger entries (including hashes and attribution) for a session."""
    init_encounter_ledger_schema(db)
    _ensure_legacy_backfilled(db, session_id)
    rows = db.execute(
        """SELECT event_id, session_id, seq, event_type, actor_user_id, actor_role,
                  department, corrigendum_of, payload_json, prev_hash, event_hash, created_at
           FROM encounter_events
           WHERE session_id=?
           ORDER BY seq ASC""",
        (session_id,),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "event_id": r[0],
                "session_id": r[1],
                "seq": r[2],
                "event_type": r[3],
                "actor_user_id": r[4],
                "actor_role": r[5],
                "department": r[6],
                "corrigendum_of": r[7],
                "payload": json.loads(r[8]),
                "prev_hash": r[9],
                "event_hash": r[10],
                "created_at": r[11],
            }
        )
    return out


def append_corrigendum(
    db: sqlite3.Connection,
    session_id: int,
    *,
    target_event_id: str,
    reason: str,
    corrected: dict[str, Any],
    actor_user_id: str | None = None,
    actor_role: str | None = None,
    department: str | None = None,
) -> dict[str, Any]:
    """Append a structured correction referencing an earlier event without overwriting it."""
    cleaned_reason = (reason or "").strip()
    if len(cleaned_reason) < 5:
        raise ValueError("Corrigendum reason must be at least 5 characters.")
    if not isinstance(corrected, dict) or not corrected:
        raise ValueError("Corrigendum requires a non-empty corrected payload dictionary.")

    init_encounter_ledger_schema(db)
    _ensure_legacy_backfilled(db, session_id)
    target = db.execute(
        "SELECT event_id, seq, event_type FROM encounter_events WHERE event_id=? AND session_id=?",
        (target_event_id, session_id),
    ).fetchone()
    if not target:
        raise LookupError(f"Target event '{target_event_id}' not found in session {session_id}.")

    corrigendum_event = {
        "type": "corrigendum",
        "corrigendum_of": target_event_id,
        "target_seq": int(target[1]),
        "target_event_type": str(target[2]),
        "reason": cleaned_reason,
        "corrected": corrected,
    }
    return append_event(
        db,
        session_id,
        corrigendum_event,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        department=department,
        corrigendum_of=target_event_id,
    )


def verify_encounter_ledger(db: sqlite3.Connection, session_id: int) -> dict[str, Any]:
    """Verify sequence continuity and SHA-256 hash chain integrity for a session's event ledger."""
    init_encounter_ledger_schema(db)
    _ensure_legacy_backfilled(db, session_id)
    rows = db.execute(
        """SELECT event_id, session_id, seq, event_type, actor_user_id, actor_role,
                  department, corrigendum_of, payload_json, prev_hash, event_hash, created_at
           FROM encounter_events
           WHERE session_id=?
           ORDER BY seq ASC""",
        (session_id,),
    ).fetchall()

    expected_seq = 1
    expected_prev = GENESIS_HASH
    for r in rows:
        seq = int(r[2])
        if seq != expected_seq:
            return {
                "valid": False,
                "session_id": session_id,
                "event_count": len(rows),
                "head_hash": expected_prev,
                "broken_at_seq": seq,
                "reason": f"Sequence gap or out-of-order event: expected seq {expected_seq}, found {seq}.",
            }
        prev_hash = str(r[9])
        if not hmac.compare_digest(prev_hash, expected_prev):
            return {
                "valid": False,
                "session_id": session_id,
                "event_count": len(rows),
                "head_hash": expected_prev,
                "broken_at_seq": seq,
                "reason": f"Broken prev_hash link at seq {seq}.",
            }
        try:
            payload = json.loads(r[8])
        except (TypeError, ValueError, json.JSONDecodeError):
            return {
                "valid": False,
                "session_id": session_id,
                "event_count": len(rows),
                "head_hash": expected_prev,
                "broken_at_seq": seq,
                "reason": f"Corrupt payload_json at seq {seq}.",
            }
        recomputed = compute_event_hash(
            session_id=int(r[1]),
            seq=seq,
            event_type=str(r[3]),
            actor_user_id=r[4],
            actor_role=r[5],
            department=r[6],
            corrigendum_of=r[7],
            created_at=str(r[11]),
            prev_hash=prev_hash,
            payload=payload,
        )
        stored_hash = str(r[10])
        if not hmac.compare_digest(recomputed, stored_hash):
            return {
                "valid": False,
                "session_id": session_id,
                "event_count": len(rows),
                "head_hash": expected_prev,
                "broken_at_seq": seq,
                "reason": f"Event hash mismatch at seq {seq}.",
            }
        expected_prev = stored_hash
        expected_seq += 1

    return {
        "valid": True,
        "session_id": session_id,
        "event_count": len(rows),
        "head_hash": expected_prev,
        "broken_at_seq": None,
        "reason": None,
    }
