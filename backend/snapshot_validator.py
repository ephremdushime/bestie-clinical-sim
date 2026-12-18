"""Centralized Fail-Closed Case & Rubric Snapshot Validation Service (WP-04 — P0 Critical).

Guarantees examination reproducibility and historical case integrity across every
REST endpoint and WebSocket handler.

Security & reproducibility invariants:
  1. Never falls back to live built-in `CASES` when a session's pinned case or
     rubric snapshot is unpinned, missing, corrupted, or hash-mismatched.
  2. Always fails closed with HTTP 409 (`SnapshotIntegrityError`).
  3. Marks affected persisted sessions with `integrity_status='investigation_required'`
     (alongside timestamp and reason) and records an audit event, while strictly
     preserving original encounter event history (`encounter_events`).
  4. Enforces exam-to-session ownership and version pin agreement in ALL
     environments (not only production).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
from typing import Any

from fastapi import HTTPException

from identity import utc_now, write_audit_event


class SnapshotIntegrityError(HTTPException):
    """Controlled HTTP 409 error raised whenever a pinned snapshot fails validation."""

    def __init__(self, detail: str, *, code: str = "snapshot_integrity_error", session_id: int | None = None):
        super().__init__(status_code=409, detail=detail)
        self.code = code
        self.session_id = session_id


def canonical_digest(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def init_snapshot_integrity_schema(db: sqlite3.Connection) -> None:
    """Safe additive migration adding investigation-flag columns to `sessions`."""
    cols = {row[1] for row in db.execute("PRAGMA table_info(sessions)").fetchall()}
    if not cols:
        return
    if "integrity_status" not in cols:
        db.execute("ALTER TABLE sessions ADD COLUMN integrity_status TEXT NOT NULL DEFAULT 'ok'")
    if "integrity_flagged_at" not in cols:
        db.execute("ALTER TABLE sessions ADD COLUMN integrity_flagged_at TEXT")
    if "integrity_reason" not in cols:
        db.execute("ALTER TABLE sessions ADD COLUMN integrity_reason TEXT")


def _as_dict(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    if isinstance(row, dict):
        return row
    return {k: row[k] for k in row.keys()}


def mark_session_requires_investigation(
    db: sqlite3.Connection,
    session_row: dict[str, Any],
    *,
    code: str,
    reason: str,
) -> None:
    """Flag persisted session for integrity investigation while preserving all event history."""
    sid = session_row.get("id")
    if sid is None:
        return
    try:
        init_snapshot_integrity_schema(db)
        ts = utc_now()
        db.execute(
            """UPDATE sessions
               SET integrity_status='investigation_required',
                   integrity_flagged_at=COALESCE(integrity_flagged_at, ?),
                   integrity_reason=?
               WHERE id=?""",
            (ts, reason[:500], sid),
        )
        try:
            write_audit_event(
                db,
                actor_user_id=session_row.get("owner_user_id"),
                institution_id=session_row.get("institution_id"),
                action="session.integrity_investigation_flagged",
                resource_type="session",
                resource_id=str(sid),
                outcome="denied",
                metadata_json=json.dumps(
                    {
                        "code": code,
                        "reason": reason,
                        "case_id": session_row.get("case_id"),
                        "case_version": session_row.get("case_version"),
                        "rubric_version": session_row.get("rubric_version"),
                        "mode": session_row.get("mode"),
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ),
            )
        except Exception:
            pass
        db.commit()
    except Exception:
        # Never swallow or replace the upstream fail-closed 409 error
        pass


def validate_exam_session_pins(db: sqlite3.Connection, session_row: sqlite3.Row | dict[str, Any]) -> None:
    """Verify exam-to-session case, rubric, and institution pins in ALL environments."""
    s = _as_dict(session_row)
    if s.get("mode") != "exam":
        return

    exam_id = s.get("exam_id")
    if not exam_id:
        reason = "Controlled examination session has no linked examination record."
        mark_session_requires_investigation(db, s, code="exam_pin_missing", reason=reason)
        raise SnapshotIntegrityError(reason, code="exam_pin_missing", session_id=s.get("id"))

    exam = db.execute(
        "SELECT case_id, case_version, rubric_version, institution_id FROM exams WHERE id=?",
        (exam_id,),
    ).fetchone()
    if not exam:
        reason = "Linked examination record is unavailable; assessment integrity cannot be verified."
        mark_session_requires_investigation(db, s, code="exam_record_missing", reason=reason)
        raise SnapshotIntegrityError(reason, code="exam_record_missing", session_id=s.get("id"))

    if (
        not exam["case_version"]
        or not exam["rubric_version"]
        or not exam["institution_id"]
        or exam["case_id"] != s.get("case_id")
        or exam["case_version"] != s.get("case_version")
        or exam["rubric_version"] != s.get("rubric_version")
        or exam["institution_id"] != s.get("institution_id")
    ):
        reason = "Examination and session ownership/version pins do not match; this attempt is blocked for integrity review."
        mark_session_requires_investigation(db, s, code="exam_pin_mismatch", reason=reason)
        raise SnapshotIntegrityError(reason, code="exam_pin_mismatch", session_id=s.get("id"))


def validate_snapshot_row(row: sqlite3.Row | None, kind: str) -> dict[str, Any]:
    """Validate a standalone case or rubric snapshot row and raise HTTP 409 on missing/corrupt/hash mismatch."""
    if not row:
        raise SnapshotIntegrityError(
            f"The pinned {kind} version is unavailable; refusing to substitute current content.",
            code=f"{kind}_snapshot_missing",
        )
    try:
        value = json.loads(row["payload"])
    except (TypeError, ValueError, json.JSONDecodeError):
        raise SnapshotIntegrityError(
            f"The pinned {kind} version is corrupt; this session is blocked for integrity review.",
            code=f"{kind}_snapshot_corrupt",
        )
    stored_hash = row["content_hash"]
    if not stored_hash or not hmac.compare_digest(str(stored_hash), canonical_digest(value)):
        raise SnapshotIntegrityError(
            f"The pinned {kind} version failed its integrity check; this session is blocked for review.",
            code=f"{kind}_snapshot_hash_mismatch",
        )
    return value


def _validate_snapshot_row(
    db: sqlite3.Connection,
    session_dict: dict[str, Any],
    row: sqlite3.Row | None,
    *,
    kind: str,
) -> dict[str, Any]:
    try:
        return validate_snapshot_row(row, kind)
    except SnapshotIntegrityError as exc:
        mark_session_requires_investigation(db, session_dict, code=exc.code, reason=str(exc.detail))
        raise SnapshotIntegrityError(str(exc.detail), code=exc.code, session_id=session_dict.get("id")) from exc


def get_validated_case_snapshot(db: sqlite3.Connection, session_row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    """Return the cryptographically verified pinned case snapshot for a session, failing closed with HTTP 409."""
    s = _as_dict(session_row)
    validate_exam_session_pins(db, s)
    version = s.get("case_version")
    case_id = s.get("case_id")
    if not version:
        reason = "This session has no pinned case version; historical case state cannot be reconstructed safely."
        mark_session_requires_investigation(db, s, code="case_snapshot_unpinned", reason=reason)
        raise SnapshotIntegrityError(reason, code="case_snapshot_unpinned", session_id=s.get("id"))

    row = db.execute(
        "SELECT payload, content_hash FROM case_versions WHERE case_id=? AND version=?",
        (case_id, version),
    ).fetchone()
    return _validate_snapshot_row(db, s, row, kind="case")


def get_validated_rubric_snapshot(db: sqlite3.Connection, session_row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    """Return the cryptographically verified pinned rubric snapshot for a session, failing closed with HTTP 409."""
    s = _as_dict(session_row)
    validate_exam_session_pins(db, s)
    case_id = s.get("case_id")
    case_version = s.get("case_version")
    rubric_version = s.get("rubric_version")
    if not case_version or not rubric_version:
        reason = "This session has no pinned rubric version; assessment integrity cannot be verified."
        mark_session_requires_investigation(db, s, code="rubric_snapshot_unpinned", reason=reason)
        raise SnapshotIntegrityError(reason, code="rubric_snapshot_unpinned", session_id=s.get("id"))

    row = db.execute(
        "SELECT payload, content_hash FROM rubric_versions WHERE case_id=? AND case_version=? AND rubric_version=?",
        (case_id, case_version, rubric_version),
    ).fetchone()
    return _validate_snapshot_row(db, s, row, kind="rubric")
