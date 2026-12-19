"""Centralized Examination Integrity & Server-Clock State Validator (WP-03 — P0 Critical).

Single authoritative validator enforced consistently across:
  - REST clinical endpoints (chat, examine, intervene, investigations, devices,
    triage, prescriptions, eMAR administration, notes, handover, transfers, corrigendum)
  - WebSocket ticket issuance, handshake, reconnection, and live clinical actions
  - Examination submission (`/finish`) — single-submit lock + late-submission flag
  - OSCE scoring & evaluation (`/osce-evaluate`) — prevents post-finalization tampering

Design invariants:
  1. The server UTC clock (`datetime.now(timezone.utc)`) is the sole authority.
     Client timestamps or reconnection events NEVER extend or reset an examination timer.
  2. Fail-closed on missing examination records, closed examinations, malformed start
     timestamps, or corrupted/unpinned case snapshots.
  3. Every rejected examination action (REST or WebSocket) is recorded in `audit_events`
     with `action='exam.action_rejected'` and structured diagnostic metadata.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from identity import EDUCATOR_ROLES, utc_now, write_audit_event

VALID_EXAM_STAGES = frozenset({
    "clinical_action",
    "submission",
    "scoring",
    "reconnect",
})


@dataclass(frozen=True)
class ExamValidationResult:
    allowed: bool
    status_code: int
    code: str
    reason: str
    is_exam: bool = False
    time_expired: bool = False
    started_at: str | None = None
    deadline_at: str | None = None
    remaining_seconds: int | None = None
    exam_status: str | None = None
    session_status: str | None = None


def _canonical_digest(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _parse_utc(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _record_exam_rejection(
    db: sqlite3.Connection,
    *,
    session_row: dict[str, Any],
    actor: dict[str, Any] | None,
    stage: str,
    channel: str,
    action_name: str,
    code: str,
    reason: str,
) -> None:
    """Persist an auditable rejection record whenever an examination action is blocked."""
    try:
        write_audit_event(
            db,
            actor_user_id=(actor or {}).get("user_id") or session_row.get("owner_user_id"),
            institution_id=session_row.get("institution_id") or (actor or {}).get("institution_id"),
            action="exam.action_rejected",
            resource_type="session",
            resource_id=str(session_row.get("id")),
            outcome="denied",
            metadata_json=json.dumps(
                {
                    "stage": stage,
                    "channel": channel,
                    "attempted_action": action_name,
                    "rejection_code": code,
                    "reason": reason,
                    "exam_id": session_row.get("exam_id"),
                    "session_status": session_row.get("status"),
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
    except Exception:
        # Audit logging failure must never turn a fail-closed rejection into an allow
        pass


def compute_exam_timer(
    db: sqlite3.Connection,
    session_row: sqlite3.Row | dict[str, Any],
    *,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Compute authoritative server-clock timer telemetry for an examination session."""
    s = dict(session_row) if not isinstance(session_row, dict) else session_row
    if s.get("mode") != "exam":
        return {
            "is_exam": False,
            "expired": False,
            "exam_status": None,
            "started_at": s.get("created_at"),
            "deadline_at": None,
            "remaining_seconds": None,
        }

    exam_id = s.get("exam_id")
    if not exam_id:
        return {
            "is_exam": True,
            "expired": True,
            "exam_status": "missing",
            "started_at": s.get("created_at"),
            "deadline_at": None,
            "remaining_seconds": 0,
        }

    exam = db.execute(
        "SELECT id, duration, status, case_id, case_version, rubric_version, institution_id FROM exams WHERE id=?",
        (exam_id,),
    ).fetchone()
    if not exam:
        return {
            "is_exam": True,
            "expired": True,
            "exam_status": "missing",
            "started_at": s.get("created_at"),
            "deadline_at": None,
            "remaining_seconds": 0,
        }

    started_dt = _parse_utc(s.get("created_at"))
    if started_dt is None:
        return {
            "is_exam": True,
            "expired": True,
            "exam_status": exam["status"],
            "started_at": s.get("created_at"),
            "deadline_at": None,
            "remaining_seconds": 0,
        }

    duration_min = int(exam["duration"] or 0)
    deadline_dt = started_dt + timedelta(minutes=duration_min)
    current = (now_dt or datetime.now(timezone.utc)).astimezone(timezone.utc)
    remaining = int((deadline_dt - current).total_seconds())
    expired = (remaining <= 0) or (exam["status"] not in ("open", "active"))

    return {
        "is_exam": True,
        "expired": expired,
        "exam_status": exam["status"],
        "started_at": started_dt.isoformat(timespec="seconds"),
        "deadline_at": deadline_dt.isoformat(timespec="seconds"),
        "remaining_seconds": max(0, remaining),
        "exam_row": dict(exam),
    }


def _check_case_snapshot_integrity(
    db: sqlite3.Connection,
    session_row: dict[str, Any],
    exam_row: dict[str, Any] | None = None,
) -> tuple[bool, str | None]:
    """Verify the pinned case snapshot exists, parses cleanly, matches hash, and matches exam pins."""
    case_id = session_row.get("case_id")
    case_version = session_row.get("case_version")
    if not case_version:
        return False, "Examination session has no pinned case version."

    if exam_row is not None:
        if (
            exam_row.get("case_id") != case_id
            or (exam_row.get("case_version") and exam_row.get("case_version") != case_version)
            or (exam_row.get("rubric_version") and session_row.get("rubric_version") != exam_row.get("rubric_version"))
            or (exam_row.get("institution_id") and session_row.get("institution_id") != exam_row.get("institution_id"))
        ):
            return (
                False,
                "Examination and session ownership/version pins do not match; this attempt is blocked for integrity review.",
            )

    row = db.execute(
        "SELECT payload, content_hash FROM case_versions WHERE case_id=? AND version=?",
        (case_id, case_version),
    ).fetchone()
    if not row:
        return False, "Pinned case snapshot is missing; examination attempt is blocked for integrity review."
    try:
        parsed = json.loads(row["payload"])
    except (TypeError, ValueError, json.JSONDecodeError):
        return False, "Pinned case snapshot is corrupted; examination attempt is blocked for integrity review."
    if not row["content_hash"] or not hmac.compare_digest(str(row["content_hash"]), _canonical_digest(parsed)):
        return False, "Pinned case snapshot failed cryptographic integrity verification."
    return True, None


def validate_examination_state(
    db: sqlite3.Connection,
    *,
    session_row: sqlite3.Row | dict[str, Any],
    actor: dict[str, Any] | None = None,
    stage: str = "clinical_action",
    channel: str = "rest",
    action_name: str = "clinical_action",
    record_rejection: bool = True,
    now_dt: datetime | None = None,
) -> ExamValidationResult:
    """Centralized examination-state validator across REST, WebSocket, submission, scoring & reconnect.

    Checks:
      1. Examination status (`exams.status`)
      2. Start time (`sessions.created_at`)
      3. Server-side expiry (authoritative UTC clock)
      4. Authorized participant (owner for examinee writes/submissions; educator read-only oversight)
      5. Case snapshot integrity (pinned version + SHA-256 content hash + exam pin consistency)
      6. Submission status (`sessions.status` + `report` finalization)
      7. Stage permission (`clinical_action`, `submission`, `scoring`, `reconnect`)
    """
    if stage not in VALID_EXAM_STAGES:
        raise ValueError(f"Unsupported examination validation stage: '{stage}'.")

    s = dict(session_row) if not isinstance(session_row, dict) else session_row
    sess_status = str(s.get("status") or "active")
    mode = str(s.get("mode") or "practice")

    def _deny(status_code: int, code: str, reason: str, *, timer: dict[str, Any] | None = None) -> ExamValidationResult:
        if record_rejection:
            _record_exam_rejection(
                db,
                session_row=s,
                actor=actor,
                stage=stage,
                channel=channel,
                action_name=action_name,
                code=code,
                reason=reason,
            )
        t = timer or {}
        return ExamValidationResult(
            allowed=False,
            status_code=status_code,
            code=code,
            reason=reason,
            is_exam=(mode == "exam"),
            time_expired=bool(t.get("expired", False)),
            started_at=t.get("started_at"),
            deadline_at=t.get("deadline_at"),
            remaining_seconds=t.get("remaining_seconds"),
            exam_status=t.get("exam_status"),
            session_status=sess_status,
        )

    # Non-exam practice sessions only enforce active-state / single-submit boundaries
    if mode != "exam":
        if stage in ("clinical_action", "reconnect") and sess_status != "active":
            return _deny(409, "session_inactive", "Session is no longer active.")
        if stage == "submission" and sess_status != "active":
            return _deny(409, "already_submitted", "Session has already been submitted.")
        return ExamValidationResult(
            allowed=True,
            status_code=200,
            code="ok",
            reason="Practice session state valid.",
            is_exam=False,
            session_status=sess_status,
        )

    # ---- Controlled Examination (`mode == 'exam'`) Validation ----
    timer = compute_exam_timer(db, s, now_dt=now_dt)
    exam_row = timer.get("exam_row")
    exam_status = timer.get("exam_status")

    # 1. Linked exam record must exist
    if exam_row is None or exam_status == "missing":
        return _deny(409, "exam_record_missing", "Linked examination record is missing; attempt cannot proceed.", timer=timer)

    # 2. Valid immutable start time
    if _parse_utc(s.get("created_at")) is None:
        return _deny(409, "exam_start_time_invalid", "Examination start timestamp is missing or corrupt.", timer=timer)

    # 3. Participant authorization for this examination stage
    if actor is not None:
        actor_uid = actor.get("user_id")
        actor_role = str(actor.get("role") or "")
        actor_inst = actor.get("institution_id")
        is_owner = bool(s.get("owner_user_id") and actor_uid == s.get("owner_user_id"))
        is_same_inst_educator = bool(actor_role in EDUCATOR_ROLES and actor_inst and actor_inst == s.get("institution_id"))

        if stage in ("clinical_action", "submission") and not is_owner:
            return _deny(
                403,
                "exam_participant_unauthorized",
                "Only the assigned examinee may execute actions or submit this controlled examination.",
                timer=timer,
            )
        if stage == "reconnect" and not (is_owner or is_same_inst_educator):
            return _deny(
                403,
                "exam_participant_unauthorized",
                "You are not an authorized participant for this controlled examination.",
                timer=timer,
            )
        if stage == "scoring" and not (is_owner or is_same_inst_educator):
            return _deny(
                403,
                "exam_scoring_unauthorized",
                "Only the examinee or an institutional educator may evaluate this examination.",
                timer=timer,
            )

    # 4. Case snapshot integrity check (fail closed!)
    snap_ok, snap_err = _check_case_snapshot_integrity(db, s, exam_row=exam_row)
    if not snap_ok:
        return _deny(409, "exam_snapshot_invalid", snap_err or "Pinned case snapshot invalid.", timer=timer)

    # 5. Stage-specific status & server-clock timer enforcement
    if stage == "submission":
        if sess_status != "active" or s.get("report"):
            return _deny(409, "already_submitted", "Examination has already been submitted and finalized.", timer=timer)
        # Note: A single late submission is permitted once when status == 'active' so learner work
        # is finalized cleanly with `time_expired = True`. No second submission is ever allowed.
        return ExamValidationResult(
            allowed=True,
            status_code=200,
            code="ok",
            reason="Examination submission permitted.",
            is_exam=True,
            time_expired=bool(timer["expired"]),
            started_at=timer["started_at"],
            deadline_at=timer["deadline_at"],
            remaining_seconds=timer["remaining_seconds"],
            exam_status=exam_status,
            session_status=sess_status,
        )

    if stage == "scoring":
        # Prevent learners from altering/re-running scoring on an already-finalized examination
        if actor and actor.get("role") not in EDUCATOR_ROLES:
            if sess_status != "active":
                existing_eval = None
                try:
                    existing_eval = db.execute(
                        "SELECT evaluation_id FROM osce_evaluations WHERE session_id=? LIMIT 1",
                        (s["id"],),
                    ).fetchone()
                except sqlite3.OperationalError:
                    existing_eval = None
                if existing_eval is not None:
                    return _deny(
                        409,
                        "exam_finalized",
                        "Finalized examination results cannot be altered or re-scored by the examinee.",
                        timer=timer,
                    )
            elif timer["expired"]:
                return _deny(
                    409,
                    "exam_expired",
                    "Examination time has expired. Submit your final examination rather than mutating scoring.",
                    timer=timer,
                )
        return ExamValidationResult(
            allowed=True,
            status_code=200,
            code="ok",
            reason="Examination scoring permitted.",
            is_exam=True,
            time_expired=bool(timer["expired"]),
            started_at=timer["started_at"],
            deadline_at=timer["deadline_at"],
            remaining_seconds=timer["remaining_seconds"],
            exam_status=exam_status,
            session_status=sess_status,
        )

    # stages: `clinical_action` and `reconnect`
    if sess_status != "active":
        return _deny(
            409,
            "exam_finalized",
            "Examination has already been submitted; late actions cannot alter finalized results.",
            timer=timer,
        )

    if exam_status not in ("open", "active"):
        return _deny(
            409,
            "exam_closed",
            "This examination has been closed by the educator. Submit your current work.",
            timer=timer,
        )

    if timer["expired"]:
        return _deny(
            409,
            "exam_expired",
            "Examination time has expired. Submit your current work.",
            timer=timer,
        )

    return ExamValidationResult(
        allowed=True,
        status_code=200,
        code="ok",
        reason="Examination active and within server-enforced time window.",
        is_exam=True,
        time_expired=False,
        started_at=timer["started_at"],
        deadline_at=timer["deadline_at"],
        remaining_seconds=timer["remaining_seconds"],
        exam_status=exam_status,
        session_status=sess_status,
    )
