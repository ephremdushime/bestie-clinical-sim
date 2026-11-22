"""Structured Clinical Case Factory and 5-State Governance Lifecycle.

Phase 1 Milestone 3 of the Bestie Virtual Teaching Hospital engineering protocol.

Implements:
  * Externalized built-in seed case loader (`backend/cases/*.json`).
  * Full Section 12 Clinical Case Factory schema validation + deterministic medical linting.
  * 5-state case governance lifecycle:
      Draft -> Clinical Review -> Approved -> Published -> Retired
  * Strict separation of duties (case author cannot perform the independent clinical review),
    mandatory clinical reviewer qualification, review date & expiry, version tracking,
    immutable SHA-256 snapshot pinning on publication, and retirement enforcement that blocks
    new learner sessions while preserving historical pinned encounter records.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from generator.medical_linter import lint_clinical_scenario
from identity import write_audit_event

CASES_DIR = Path(__file__).resolve().parent / "cases"

BUILTIN_CASE_ORDER: tuple[str, ...] = (
    "malaria-001",
    "respiratory-severe-001",
    "burn-001",
    "trauma-001",
    "pregnancy-001",
    "pediatric-001",
    "acs-stemi-001",
    "dka-001",
    "peds-dehydration-001",
    "pph-001",
    "surgical-abdomen-001",
    "sepsis-urosepsis-001",
)

LIFECYCLE_STATES: tuple[str, ...] = (
    "draft",
    "clinical_review",
    "approved",
    "published",
    "retired",
)

PLACEHOLDER_MARKERS: tuple[str, ...] = (
    "not configured",
    "educator must",
    "requires case-specific",
    "requires educator",
    "educator to specify",
    "not completed",
    "requires review",
)


class CaseLifecycleError(ValueError):
    """Raised when a case fails schema/lint validation or an invalid lifecycle transition is requested."""


class CasePermissionError(PermissionError):
    """Raised when separation of duties is violated during clinical review or approval."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical_json(value: dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_digest(value: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def load_builtin_cases(directory: Path = CASES_DIR) -> dict[str, dict[str, Any]]:
    """Load built-in fictional teaching cases from backend/cases/*.json in canonical order."""
    raw: dict[str, dict[str, Any]] = {}
    for p in sorted(directory.glob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        cid = data.get("id") or p.stem
        raw[str(cid)] = data
    ordered: dict[str, dict[str, Any]] = {}
    for cid in BUILTIN_CASE_ORDER:
        if cid in raw:
            ordered[cid] = raw.pop(cid)
    for cid in sorted(raw):
        ordered[cid] = raw[cid]
    return ordered


def init_case_lifecycle_schema(db: sqlite3.Connection) -> None:
    """Create the clinical_cases lifecycle table, append-only transition log, and approved_cases status column."""
    db.execute(
        """CREATE TABLE IF NOT EXISTS clinical_cases (
             case_id TEXT NOT NULL,
             institution_id TEXT NOT NULL,
             version TEXT NOT NULL,
             lifecycle_status TEXT NOT NULL CHECK(lifecycle_status IN ('draft','clinical_review','approved','published','retired')),
             title TEXT NOT NULL,
             specialty TEXT NOT NULL,
             learner_level TEXT NOT NULL,
             payload_json TEXT NOT NULL,
             content_hash TEXT NOT NULL,
             author_user_id TEXT NOT NULL,
             author_name TEXT NOT NULL,
             reviewer_user_id TEXT,
             reviewer_name TEXT,
             reviewer_qualification TEXT,
             review_notes TEXT,
             reviewed_at TEXT,
             review_expiry_date TEXT,
             published_by_user_id TEXT,
             published_by_name TEXT,
             published_at TEXT,
             retired_by_user_id TEXT,
             retired_at TEXT,
             retirement_reason TEXT,
             created_at TEXT NOT NULL,
             updated_at TEXT NOT NULL,
             PRIMARY KEY (case_id, institution_id)
           )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS case_lifecycle_events (
             transition_id TEXT PRIMARY KEY,
             case_id TEXT NOT NULL,
             institution_id TEXT NOT NULL,
             from_status TEXT,
             to_status TEXT NOT NULL,
             version TEXT NOT NULL,
             actor_user_id TEXT NOT NULL,
             actor_name TEXT NOT NULL,
             actor_role TEXT NOT NULL,
             notes TEXT NOT NULL DEFAULT '',
             metadata_json TEXT NOT NULL DEFAULT '{}',
             created_at TEXT NOT NULL
           )"""
    )
    db.execute(
        """CREATE INDEX IF NOT EXISTS idx_case_lifecycle_events_case
           ON case_lifecycle_events(case_id, institution_id, created_at)"""
    )
    db.execute(
        """CREATE TRIGGER IF NOT EXISTS case_lifecycle_events_no_update
           BEFORE UPDATE ON case_lifecycle_events
           BEGIN SELECT RAISE(ABORT, 'case lifecycle events are append-only'); END"""
    )
    db.execute(
        """CREATE TRIGGER IF NOT EXISTS case_lifecycle_events_no_delete
           BEFORE DELETE ON case_lifecycle_events
           BEGIN SELECT RAISE(ABORT, 'case lifecycle events are append-only'); END"""
    )
    has_approved = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='approved_cases'"
    ).fetchone()
    if has_approved:
        cols = {row[1] for row in db.execute("PRAGMA table_info(approved_cases)").fetchall()}
        if "lifecycle_status" not in cols:
            db.execute("ALTER TABLE approved_cases ADD COLUMN lifecycle_status TEXT NOT NULL DEFAULT 'published'")


def validate_case_factory_schema(case: dict[str, Any]) -> tuple[bool, list[str]]:
    """Validate a case against all Section 12 Clinical Case Factory requirements and medical_linter."""
    issues: list[str] = []
    ok_lint, lint_issues = lint_clinical_scenario(case)
    if not ok_lint:
        issues.extend(lint_issues)

    # Learning objectives
    objectives = case.get("learning_objectives")
    if not isinstance(objectives, list) or not any(str(x).strip() for x in objectives):
        issues.append("Case must include at least one structured learning objective ('learning_objectives').")

    # Learner level
    level = str(case.get("level") or case.get("learner_level") or "").strip()
    if not level:
        issues.append("Case must specify a target learner level ('level').")

    # Differentials, treatment rules, critical safety rules
    diffs = case.get("expected_differentials")
    if not isinstance(diffs, list) or len([x for x in diffs if str(x).strip()]) < 2:
        issues.append("Case must include at least 2 expected differential diagnoses ('expected_differentials').")

    actions = case.get("expected_actions")
    if not isinstance(actions, list) or len([x for x in actions if str(x).strip()]) < 2:
        issues.append("Case must include at least 2 expected clinical treatment/management actions ('expected_actions').")

    crit = case.get("critical_errors")
    if not isinstance(crit, list) or len([x for x in crit if str(x).strip()]) < 1:
        issues.append("Case must define at least 1 critical safety rule ('critical_errors').")

    # References
    refs = case.get("source_references") or case.get("references") or case.get("guidelines_referenced")
    if not isinstance(refs, list) or not any(str(x).strip() for x in refs):
        issues.append("Case must include at least 1 clinical reference or guideline ('source_references').")

    # Placeholder check on investigations, appearance, opening, facts
    invs = case.get("investigations")
    if isinstance(invs, dict):
        for iid, test in invs.items():
            if not isinstance(test, dict):
                continue
            for field in ("result", "interpretation"):
                val = str(test.get(field, "")).lower()
                if any(p in val for p in PLACEHOLDER_MARKERS):
                    issues.append(f"Investigation '{iid}' field '{field}' contains uncompleted placeholder text.")

    for top_field in ("appearance", "opening", "diagnosis"):
        val = str(case.get(top_field, "")).lower()
        if any(p in val for p in PLACEHOLDER_MARKERS):
            issues.append(f"Field '{top_field}' contains uncompleted placeholder text.")

    return (len(issues) == 0, issues)


def _record_lifecycle_event(
    db: sqlite3.Connection,
    *,
    case_id: str,
    institution_id: str,
    from_status: str | None,
    to_status: str,
    version: str,
    actor: dict[str, Any],
    notes: str = "",
    metadata: dict[str, Any] | None = None,
) -> str:
    tid = "clt-" + secrets.token_hex(8)
    now = utc_now()
    db.execute(
        """INSERT INTO case_lifecycle_events(
             transition_id, case_id, institution_id, from_status, to_status,
             version, actor_user_id, actor_name, actor_role, notes, metadata_json, created_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            tid,
            case_id,
            institution_id,
            from_status,
            to_status,
            version,
            str(actor.get("user_id") or "unknown"),
            str(actor.get("display_name") or actor.get("user_id") or "Educator"),
            str(actor.get("role") or "educator"),
            notes.strip(),
            canonical_json(metadata or {}),
            now,
        ),
    )
    return tid


def author_case_draft(
    db: sqlite3.Connection,
    *,
    actor: dict[str, Any],
    case_payload: dict[str, Any],
    change_notes: str = "",
) -> dict[str, Any]:
    """Create a new case draft or revise an existing case in Draft status for the actor's institution."""
    init_case_lifecycle_schema(db)
    inst_id = actor.get("institution_id")
    if not inst_id:
        raise CasePermissionError("An institution assignment is required to author clinical cases.")

    cid = str(case_payload.get("id") or ("case-" + secrets.token_hex(4))).strip().lower()
    if not cid:
        raise CaseLifecycleError("A valid case_id ('id') is required.")

    existing = db.execute(
        "SELECT * FROM clinical_cases WHERE case_id=? AND institution_id=?",
        (cid, inst_id),
    ).fetchone()
    prev_status = existing["lifecycle_status"] if existing else None

    now = utc_now()
    author_uid = str(actor.get("user_id") or "")
    author_name = str(actor.get("display_name") or "Educator")
    version = str(case_payload.get("version") or (existing["version"] if existing else "0.1.0-draft"))
    title = str(case_payload.get("title") or "").strip()
    specialty = str(case_payload.get("specialty") or "General medicine").strip()
    level = str(case_payload.get("level") or case_payload.get("learner_level") or "Clinical-year student").strip()
    if not title:
        raise CaseLifecycleError("Case title ('title') is required.")

    normalized = {
        **case_payload,
        "id": cid,
        "version": version,
        "title": title,
        "specialty": specialty,
        "level": level,
        "lifecycle_status": "draft",
        "author": {
            "user_id": author_uid,
            "display_name": author_name,
        },
        "updated_at": now,
    }
    p_json = canonical_json(normalized)
    c_hash = content_digest(normalized)

    if existing:
        db.execute(
            """UPDATE clinical_cases
               SET version=?, lifecycle_status='draft', title=?, specialty=?, learner_level=?,
                   payload_json=?, content_hash=?, author_user_id=?, author_name=?,
                   reviewer_user_id=NULL, reviewer_name=NULL, reviewer_qualification=NULL,
                   review_notes=NULL, reviewed_at=NULL, review_expiry_date=NULL,
                   updated_at=?
               WHERE case_id=? AND institution_id=?""",
            (version, title, specialty, level, p_json, c_hash, author_uid, author_name, now, cid, inst_id),
        )
    else:
        db.execute(
            """INSERT INTO clinical_cases(
                 case_id, institution_id, version, lifecycle_status, title, specialty, learner_level,
                 payload_json, content_hash, author_user_id, author_name, created_at, updated_at
               ) VALUES(?,?,?,'draft',?,?,?,?,?,?,?,?,?)""",
            (cid, inst_id, version, title, specialty, level, p_json, c_hash, author_uid, author_name, now, now),
        )

    _record_lifecycle_event(
        db,
        case_id=cid,
        institution_id=inst_id,
        from_status=prev_status,
        to_status="draft",
        version=version,
        actor=actor,
        notes=change_notes or ("Revised case to draft" if existing else "Created initial case draft"),
        metadata={"content_hash": c_hash},
    )
    write_audit_event(
        db,
        actor_user_id=author_uid or None,
        institution_id=inst_id,
        action="case.lifecycle.draft_saved",
        resource_type="case",
        resource_id=cid,
        outcome="success",
        metadata_json=canonical_json({"version": version, "from_status": prev_status}),
    )
    return get_case_lifecycle_record(db, case_id=cid, institution_id=inst_id)


def submit_for_clinical_review(
    db: sqlite3.Connection,
    *,
    actor: dict[str, Any],
    case_id: str,
    submission_notes: str = "",
) -> dict[str, Any]:
    """Validate schema + medical linter and transition a case from Draft -> Clinical Review."""
    init_case_lifecycle_schema(db)
    inst_id = actor.get("institution_id")
    row = db.execute(
        "SELECT * FROM clinical_cases WHERE case_id=? AND institution_id=?",
        (case_id, inst_id),
    ).fetchone()
    if not row:
        raise LookupError(f"Case '{case_id}' not found in this institution.")
    if row["lifecycle_status"] != "draft":
        raise CaseLifecycleError(
            f"Only cases in 'draft' status can be submitted for clinical review (current status: '{row['lifecycle_status']}')."
        )

    case_dict = json.loads(row["payload_json"])
    valid, issues = validate_case_factory_schema(case_dict)
    if not valid:
        raise CaseLifecycleError(
            "Case failed Clinical Case Factory schema/medical linter validation and cannot enter Clinical Review: "
            + "; ".join(issues)
        )

    now = utc_now()
    case_dict["lifecycle_status"] = "clinical_review"
    p_json = canonical_json(case_dict)
    c_hash = content_digest(case_dict)
    db.execute(
        """UPDATE clinical_cases
           SET lifecycle_status='clinical_review', payload_json=?, content_hash=?, updated_at=?
           WHERE case_id=? AND institution_id=?""",
        (p_json, c_hash, now, case_id, inst_id),
    )
    _record_lifecycle_event(
        db,
        case_id=case_id,
        institution_id=inst_id,
        from_status="draft",
        to_status="clinical_review",
        version=row["version"],
        actor=actor,
        notes=submission_notes or "Submitted for independent clinical review.",
        metadata={"content_hash": c_hash},
    )
    write_audit_event(
        db,
        actor_user_id=actor.get("user_id"),
        institution_id=inst_id,
        action="case.lifecycle.submitted_for_review",
        resource_type="case",
        resource_id=case_id,
        outcome="success",
        metadata_json=canonical_json({"version": row["version"]}),
    )
    return get_case_lifecycle_record(db, case_id=case_id, institution_id=inst_id)


def clinical_review_decision(
    db: sqlite3.Connection,
    *,
    actor: dict[str, Any],
    case_id: str,
    decision: str,
    reviewer_qualification: str,
    review_notes: str,
    review_expiry_date: str | None = None,
) -> dict[str, Any]:
    """Record an independent clinician's review decision (Clinical Review -> Approved or -> Draft)."""
    init_case_lifecycle_schema(db)
    inst_id = actor.get("institution_id")
    row = db.execute(
        "SELECT * FROM clinical_cases WHERE case_id=? AND institution_id=?",
        (case_id, inst_id),
    ).fetchone()
    if not row:
        raise LookupError(f"Case '{case_id}' not found in this institution.")
    if row["lifecycle_status"] != "clinical_review":
        raise CaseLifecycleError(
            f"Case must be in 'clinical_review' status to record a clinical review decision (current: '{row['lifecycle_status']}')."
        )

    reviewer_uid = str(actor.get("user_id") or "")
    if not reviewer_uid or reviewer_uid == row["author_user_id"]:
        raise CasePermissionError(
            "Separation of duties required: a qualified clinician different from the case author must perform clinical review."
        )
    qual = (reviewer_qualification or "").strip()
    if len(qual) < 3:
        raise CaseLifecycleError("Clinical reviewer qualification ('reviewer_qualification') is required.")
    notes = (review_notes or "").strip()
    if len(notes) < 10:
        raise CaseLifecycleError("Substantive clinical review notes ('review_notes', at least 10 characters) are required.")
    if decision not in ("approve", "request_changes"):
        raise CaseLifecycleError("Decision must be 'approve' or 'request_changes'.")

    now = utc_now()
    expiry = review_expiry_date or (datetime.now(timezone.utc) + timedelta(days=365)).date().isoformat()
    case_dict = json.loads(row["payload_json"])

    if decision == "request_changes":
        target_status = "draft"
        case_dict["lifecycle_status"] = "draft"
        case_dict["last_review_feedback"] = {
            "reviewer_user_id": reviewer_uid,
            "reviewer_name": actor.get("display_name"),
            "reviewer_qualification": qual,
            "review_notes": notes,
            "reviewed_at": now,
            "decision": "request_changes",
        }
        p_json = canonical_json(case_dict)
        c_hash = content_digest(case_dict)
        db.execute(
            """UPDATE clinical_cases
               SET lifecycle_status='draft', reviewer_user_id=?, reviewer_name=?,
                   reviewer_qualification=?, review_notes=?, reviewed_at=?,
                   payload_json=?, content_hash=?, updated_at=?
               WHERE case_id=? AND institution_id=?""",
            (reviewer_uid, actor.get("display_name"), qual, notes, now, p_json, c_hash, now, case_id, inst_id),
        )
    else:
        valid, issues = validate_case_factory_schema(case_dict)
        if not valid:
            raise CaseLifecycleError("Case cannot be approved due to validation errors: " + "; ".join(issues))
        target_status = "approved"
        case_dict["lifecycle_status"] = "approved"
        case_dict["clinical_review"] = {
            "reviewer_user_id": reviewer_uid,
            "reviewer_name": actor.get("display_name"),
            "reviewer_qualification": qual,
            "review_notes": notes,
            "reviewed_at": now,
            "review_expiry_date": expiry,
            "approval_status": "clinically_reviewed_and_approved",
        }
        p_json = canonical_json(case_dict)
        c_hash = content_digest(case_dict)
        db.execute(
            """UPDATE clinical_cases
               SET lifecycle_status='approved', reviewer_user_id=?, reviewer_name=?,
                   reviewer_qualification=?, review_notes=?, reviewed_at=?, review_expiry_date=?,
                   payload_json=?, content_hash=?, updated_at=?
               WHERE case_id=? AND institution_id=?""",
            (reviewer_uid, actor.get("display_name"), qual, notes, now, expiry, p_json, c_hash, now, case_id, inst_id),
        )

    _record_lifecycle_event(
        db,
        case_id=case_id,
        institution_id=inst_id,
        from_status="clinical_review",
        to_status=target_status,
        version=row["version"],
        actor=actor,
        notes=notes,
        metadata={"decision": decision, "reviewer_qualification": qual, "review_expiry_date": expiry},
    )
    write_audit_event(
        db,
        actor_user_id=reviewer_uid,
        institution_id=inst_id,
        action=f"case.lifecycle.{target_status}",
        resource_type="case",
        resource_id=case_id,
        outcome="success",
        metadata_json=canonical_json({"decision": decision, "reviewer_qualification": qual}),
    )
    return get_case_lifecycle_record(db, case_id=case_id, institution_id=inst_id)


def publish_case(
    db: sqlite3.Connection,
    *,
    actor: dict[str, Any],
    case_id: str,
    publication_notes: str,
    next_version_fn: Callable[[sqlite3.Connection, str], str],
    rubric_def_fn: Callable[[], dict[str, Any]],
    rubric_version: str,
) -> dict[str, Any]:
    """Transition an Approved case to Published, creating immutable SHA-256 case_versions and rubric_versions snapshots."""
    init_case_lifecycle_schema(db)
    inst_id = actor.get("institution_id")
    if not inst_id:
        raise CasePermissionError("An institution assignment is required to publish cases.")

    row = db.execute(
        "SELECT * FROM clinical_cases WHERE case_id=? AND institution_id=?",
        (case_id, inst_id),
    ).fetchone()
    if not row:
        raise LookupError(f"Case '{case_id}' not found in this institution.")
    if row["lifecycle_status"] != "approved":
        raise CaseLifecycleError(
            f"Only 'approved' cases that have passed independent clinical review can be published (current: '{row['lifecycle_status']}')."
        )
    if not row["reviewer_user_id"] or not row["reviewer_qualification"]:
        raise CaseLifecycleError("Missing clinical reviewer attribution or qualification.")
    if row["reviewer_user_id"] == row["author_user_id"]:
        raise CasePermissionError("Author and clinical reviewer cannot be the same user.")

    inst_row = db.execute("SELECT status FROM institutions WHERE institution_id=?", (inst_id,)).fetchone()
    if not inst_row or inst_row["status"] != "active":
        raise CaseLifecycleError("Case publication requires an active institution.")

    now = utc_now()
    new_version = next_version_fn(db, case_id)
    case_dict = json.loads(row["payload_json"])
    case_dict["version"] = new_version
    case_dict["lifecycle_status"] = "published"
    case_dict["status"] = "educator_approved"
    case_dict["approved_by"] = actor.get("display_name")
    case_dict["approved_by_user_id"] = actor.get("user_id")
    case_dict["approved_at"] = now
    case_dict["review_notes"] = (publication_notes or row["review_notes"] or "").strip()

    p_json = canonical_json(case_dict)
    c_hash = content_digest(case_dict)
    rubric = rubric_def_fn()
    r_json = canonical_json(rubric)
    r_hash = content_digest(rubric)

    db.execute(
        """INSERT INTO case_versions(
             case_id, version, payload, approved_by, approved_by_user_id,
             approved_at, change_note, content_hash, institution_id
           ) VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            case_id,
            new_version,
            p_json,
            actor.get("display_name"),
            actor.get("user_id"),
            now,
            case_dict["review_notes"],
            c_hash,
            inst_id,
        ),
    )
    db.execute(
        """INSERT OR REPLACE INTO rubric_versions(
             case_id, case_version, rubric_version, payload, created_at, content_hash
           ) VALUES(?,?,?,?,?,?)""",
        (case_id, new_version, rubric_version, r_json, now, r_hash),
    )
    db.execute(
        """INSERT OR REPLACE INTO approved_cases(
             case_id, version, payload, approved_by, approved_at, institution_id, lifecycle_status
           ) VALUES(?,?,?,?,?,?,'published')""",
        (case_id, new_version, p_json, actor.get("display_name"), now, inst_id),
    )
    db.execute(
        """UPDATE clinical_cases
           SET version=?, lifecycle_status='published', payload_json=?, content_hash=?,
               published_by_user_id=?, published_by_name=?, published_at=?,
               retired_by_user_id=NULL, retired_at=NULL, retirement_reason=NULL, updated_at=?
           WHERE case_id=? AND institution_id=?""",
        (
            new_version,
            p_json,
            c_hash,
            actor.get("user_id"),
            actor.get("display_name"),
            now,
            now,
            case_id,
            inst_id,
        ),
    )
    _record_lifecycle_event(
        db,
        case_id=case_id,
        institution_id=inst_id,
        from_status="approved",
        to_status="published",
        version=new_version,
        actor=actor,
        notes=case_dict["review_notes"],
        metadata={"content_hash": c_hash, "rubric_version": rubric_version},
    )
    write_audit_event(
        db,
        actor_user_id=actor.get("user_id"),
        institution_id=inst_id,
        action="case.lifecycle.published",
        resource_type="case",
        resource_id=case_id,
        outcome="success",
        metadata_json=canonical_json({"version": new_version, "reviewer_user_id": row["reviewer_user_id"]}),
    )
    return get_case_lifecycle_record(db, case_id=case_id, institution_id=inst_id)


def retire_case(
    db: sqlite3.Connection,
    *,
    actor: dict[str, Any],
    case_id: str,
    retirement_reason: str,
) -> dict[str, Any]:
    """Transition a case to Retired, preventing new learner sessions while preserving historical pinned snapshots."""
    init_case_lifecycle_schema(db)
    inst_id = actor.get("institution_id")
    if not inst_id:
        raise CasePermissionError("An institution assignment is required to retire cases.")

    reason = (retirement_reason or "").strip()
    if len(reason) < 5:
        raise CaseLifecycleError("A substantive retirement reason ('retirement_reason', at least 5 characters) is required.")

    row = db.execute(
        "SELECT * FROM clinical_cases WHERE case_id=? AND institution_id=?",
        (case_id, inst_id),
    ).fetchone()
    if not row:
        raise LookupError(f"Case '{case_id}' not found in this institution.")
    prev_status = row["lifecycle_status"]
    if prev_status == "retired":
        raise CaseLifecycleError(f"Case '{case_id}' is already retired.")

    now = utc_now()
    case_dict = json.loads(row["payload_json"])
    case_dict["lifecycle_status"] = "retired"
    case_dict["retired_at"] = now
    case_dict["retirement_reason"] = reason
    p_json = canonical_json(case_dict)
    c_hash = content_digest(case_dict)

    db.execute(
        """UPDATE clinical_cases
           SET lifecycle_status='retired', payload_json=?, content_hash=?,
               retired_by_user_id=?, retired_at=?, retirement_reason=?, updated_at=?
           WHERE case_id=? AND institution_id=?""",
        (p_json, c_hash, actor.get("user_id"), now, reason, now, case_id, inst_id),
    )
    db.execute(
        "UPDATE approved_cases SET lifecycle_status='retired' WHERE case_id=? AND institution_id=?",
        (case_id, inst_id),
    )
    _record_lifecycle_event(
        db,
        case_id=case_id,
        institution_id=inst_id,
        from_status=prev_status,
        to_status="retired",
        version=row["version"],
        actor=actor,
        notes=reason,
    )
    write_audit_event(
        db,
        actor_user_id=actor.get("user_id"),
        institution_id=inst_id,
        action="case.lifecycle.retired",
        resource_type="case",
        resource_id=case_id,
        outcome="success",
        metadata_json=canonical_json({"version": row["version"], "from_status": prev_status, "reason": reason}),
    )
    return get_case_lifecycle_record(db, case_id=case_id, institution_id=inst_id)


def is_case_retired(db: sqlite3.Connection, case_id: str, institution_id: str | None) -> bool:
    """Return True if the case has been retired for the given institution."""
    init_case_lifecycle_schema(db)
    if not institution_id:
        return False
    row = db.execute(
        "SELECT lifecycle_status FROM clinical_cases WHERE case_id=? AND institution_id=?",
        (case_id, institution_id),
    ).fetchone()
    if row and row[0] == "retired":
        return True
    app_row = db.execute(
        "SELECT lifecycle_status FROM approved_cases WHERE case_id=? AND institution_id=?",
        (case_id, institution_id),
    ).fetchone()
    return bool(app_row and app_row[0] == "retired")


def get_case_lifecycle_record(
    db: sqlite3.Connection,
    *,
    case_id: str,
    institution_id: str,
) -> dict[str, Any]:
    """Return the full lifecycle record and transition history for a managed case."""
    init_case_lifecycle_schema(db)
    row = db.execute(
        "SELECT * FROM clinical_cases WHERE case_id=? AND institution_id=?",
        (case_id, institution_id),
    ).fetchone()
    if not row:
        raise LookupError(f"Case '{case_id}' not found in institution '{institution_id}'.")

    history = [
        {
            "transition_id": r["transition_id"],
            "from_status": r["from_status"],
            "to_status": r["to_status"],
            "version": r["version"],
            "actor_user_id": r["actor_user_id"],
            "actor_name": r["actor_name"],
            "actor_role": r["actor_role"],
            "notes": r["notes"],
            "metadata": json.loads(r["metadata_json"] or "{}"),
            "created_at": r["created_at"],
        }
        for r in db.execute(
            "SELECT * FROM case_lifecycle_events WHERE case_id=? AND institution_id=? ORDER BY created_at ASC, rowid ASC",
            (case_id, institution_id),
        ).fetchall()
    ]
    case_dict = json.loads(row["payload_json"])
    valid, issues = validate_case_factory_schema(case_dict)
    return {
        "case_id": row["case_id"],
        "institution_id": row["institution_id"],
        "version": row["version"],
        "lifecycle_status": row["lifecycle_status"],
        "title": row["title"],
        "specialty": row["specialty"],
        "learner_level": row["learner_level"],
        "content_hash": row["content_hash"],
        "author": {
            "user_id": row["author_user_id"],
            "display_name": row["author_name"],
        },
        "clinical_reviewer": (
            {
                "user_id": row["reviewer_user_id"],
                "display_name": row["reviewer_name"],
                "qualification": row["reviewer_qualification"],
                "review_notes": row["review_notes"],
                "reviewed_at": row["reviewed_at"],
                "review_expiry_date": row["review_expiry_date"],
            }
            if row["reviewer_user_id"]
            else None
        ),
        "publication": (
            {
                "published_by_user_id": row["published_by_user_id"],
                "published_by_name": row["published_by_name"],
                "published_at": row["published_at"],
            }
            if row["published_at"]
            else None
        ),
        "retirement": (
            {
                "retired_by_user_id": row["retired_by_user_id"],
                "retired_at": row["retired_at"],
                "reason": row["retirement_reason"],
            }
            if row["retired_at"]
            else None
        ),
        "schema_valid": valid,
        "schema_issues": issues,
        "case": case_dict,
        "transition_history": history,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_managed_cases(db: sqlite3.Connection, *, institution_id: str) -> list[dict[str, Any]]:
    """List all managed clinical cases across all 5 lifecycle statuses for an institution."""
    init_case_lifecycle_schema(db)
    rows = db.execute(
        "SELECT case_id FROM clinical_cases WHERE institution_id=? ORDER BY updated_at DESC",
        (institution_id,),
    ).fetchall()
    return [get_case_lifecycle_record(db, case_id=r[0], institution_id=institution_id) for r in rows]
