"""Evidence-Based OSCE Rubric Engine and Educator Moderation Platform (WP-09 Hardened).

Resolves WP-09 (Assessment and OSCE scoring integrity):
1. Versioned Immutable Rubrics (`osce_rubric_versions` with BEFORE UPDATE / BEFORE DELETE triggers):
   - Default rubric `osce-rubric-1.0.0` explicitly labelled `formative_unvalidated`.
   - New rubric versions can be published without altering historical rubric snapshots or scores.
   - SHA-256 `rubric_hash` verified on read and during reproduction.
2. Separated Immutable Evidence Collection (`osce_evidence_bundles` with BEFORE UPDATE / BEFORE DELETE triggers):
   - `collect_encounter_evidence()` snapshots encounter events, ledger verification, dialogue turns,
     investigations, prescriptions, clinical notes, handovers, and transfers into a canonical JSON
     bundle hashed with SHA-256 (`evidence_hash`).
   - Preserves original encounter evidence untouched regardless of subsequent state.
3. Pure Deterministic Scoring & Reproducibility:
   - `score_evidence_bundle(evidence, rubric, station_meta)` performs zero database I/O and computes
     scores strictly from `(evidence_bundle, pinned_rubric)`.
   - `reproduce_osce_evaluation()` reloads the frozen evidence bundle and pinned rubric version,
     verifies both SHA-256 digests, and proves exact score reproducibility.
4. Evaluator Identity, Authorized Educator Review & Student Finalized-Evidence Immutability:
   - Records `evaluator_user_id`, `evaluator_name`, `evaluator_role`, `rubric_version`, `rubric_hash`,
     `evidence_bundle_id`, `evidence_hash`, and preserves immutable `automated_total_score` /
     `automated_domain_scores_json` separately from moderated faculty scores.
   - `review_and_certify_evaluation()` strictly enforces authorized educator roles (`EDUCATOR_ROLES`)
     and tenant isolation.
   - `is_assessment_evidence_finalized()` enables REST & WebSocket layers to block students from
     editing finalized assessment evidence.
5. Clear Educational Framing & Non-Certification Disclosures:
   - Distinguishes `formative_learning_feedback` from `educator_reviewed_assessment`.
   - Explicitly marks `is_clinical_competency_certification=False` and `is_licensing_qualification=False`
     with a mandatory disclaimer across all responses and exports.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from typing import Any

import encounter_ledger
from identity import EDUCATOR_ROLES, write_audit_event

DEFAULT_OSCE_RUBRIC_ID = "osce-5domain-standard"
DEFAULT_OSCE_RUBRIC_VERSION = "osce-rubric-1.0.0"

NON_CERTIFICATION_DISCLAIMER = (
    "Educational simulation assessment only. Scores and faculty reviews support supervised "
    "formative learning and institutional educational evaluation; they do NOT constitute "
    "professional licensing, clinical qualification, or independent clinical competency certification, "
    "and must never be used to direct real patient care."
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256_canonical(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


DEFAULT_OSCE_RUBRIC_DEFINITION: dict[str, Any] = {
    "rubric_id": DEFAULT_OSCE_RUBRIC_ID,
    "rubric_version": DEFAULT_OSCE_RUBRIC_VERSION,
    "title": "Standardized 5-Domain Clinical Simulation OSCE Rubric",
    "validation_status": "formative_unvalidated",
    "pass_mark": 70.0,
    "borderline_mark": 60.0,
    "critical_fail_cap": 45.0,
    "max_score": 100.0,
    "domains": {
        "communication": {
            "title": "Communication & Professionalism",
            "max_score": 20.0,
            "criteria": {
                "introduction": 5.0,
                "consent": 5.0,
                "empathy": 5.0,
                "history": 5.0,
            },
        },
        "abcde_assessment": {
            "title": "Systematic ABCDE Physical Examination",
            "max_score": 25.0,
            "criteria": {
                "auscultation": 7.0,
                "circulation": 6.0,
                "neuro": 6.0,
                "exposure_temp": 6.0,
            },
        },
        "diagnostic_justification": {
            "title": "Targeted Investigations & Indication Justification",
            "max_score": 20.0,
            "criteria": {
                "coverage_3plus": 12.0,
                "coverage_1plus": 7.0,
                "indications_all": 4.0,
                "indications_partial": 2.0,
                "telemetry": 4.0,
                "inappropriate_penalty": 2.0,
            },
        },
        "acute_stabilization": {
            "title": "Acute Resuscitation & Patient Safety",
            "max_score": 20.0,
            "criteria": {
                "oxygen": 7.0,
                "resuscitation": 7.0,
                "safe_prescribing_emar": 6.0,
            },
        },
        "sbar_handover": {
            "title": "Structured SBAR Handover & Escalation",
            "max_score": 15.0,
            "criteria": {
                "situation": 4.0,
                "background": 4.0,
                "assessment": 4.0,
                "recommendation": 3.0,
                "soap_so": 8.0,
                "soap_a": 4.0,
                "soap_p": 3.0,
                "transfer_or_dialogue_sbar": 8.0,
            },
        },
    },
    "critical_safety_rules": [
        "contraindicated_medication_attempt",
        "uncorrected_severe_hypoxaemia",
        "unsafe_diagnostic_transport",
        "inappropriate_defibrillator_shock",
        "premature_discharge_or_abandonment",
        "severe_iatrogenic_adverse_event",
    ],
    "is_clinical_competency_certification": False,
    "is_licensing_qualification": False,
    "non_certification_disclaimer": NON_CERTIFICATION_DISCLAIMER,
}


# Standardized OSCE Stations Catalogue
OSCE_STATIONS_CATALOGUE: dict[str, dict[str, Any]] = {
    "osce-resus-001": {
        "station_id": "osce-resus-001",
        "case_id": "respiratory-severe-001",
        "title": "Station 1: Acute Dyspnoea & Sepsis Resuscitation",
        "specialty": "Emergency Medicine",
        "level": "Final Year Medical Student / Foundation Doctor",
        "time_allowed_minutes": 15,
        "pass_mark": 70.0,
        "critical_safety_rules": [
            "contraindicated_medication_attempt",
            "uncorrected_severe_hypoxaemia",
            "unsafe_diagnostic_transport",
            "inappropriate_defibrillator_shock",
            "premature_discharge_or_abandonment",
        ],
    },
    "osce-resp-001": {
        "station_id": "osce-resp-001",
        "case_id": "respiratory-severe-001",
        "title": "Station 1: Acute Severe Pneumonia & Sepsis Resuscitation",
        "specialty": "Acute Medicine & Resuscitation",
        "level": "Final Year Medical Student / Foundation Doctor",
        "time_allowed_minutes": 15,
        "pass_mark": 70.0,
        "critical_safety_rules": [
            "contraindicated_medication_attempt",
            "uncorrected_severe_hypoxaemia",
            "unsafe_diagnostic_transport",
            "inappropriate_defibrillator_shock",
            "premature_discharge_or_abandonment",
        ],
    },
    "osce-cardio-001": {
        "station_id": "osce-cardio-001",
        "case_id": "acs-stemi-001",
        "title": "Station 2: Acute Coronary Syndrome & STEMI Recognition",
        "specialty": "Cardiology & Emergency Medicine",
        "level": "Final Year Medical Student / Foundation Doctor",
        "time_allowed_minutes": 15,
        "pass_mark": 70.0,
        "critical_safety_rules": [
            "contraindicated_medication_attempt",
            "inappropriate_defibrillator_shock",
            "premature_discharge_or_abandonment",
        ],
    },
    "osce-dka-001": {
        "station_id": "osce-dka-001",
        "case_id": "dka-001",
        "title": "Station 3: Diabetic Ketoacidosis Assessment & Fluid Protocol",
        "specialty": "Endocrinology & Acute Medicine",
        "level": "Final Year Medical Student / Foundation Doctor",
        "time_allowed_minutes": 15,
        "pass_mark": 70.0,
        "critical_safety_rules": [
            "contraindicated_medication_attempt",
            "unmonitored_fluid_overload",
            "premature_discharge_or_abandonment",
        ],
    },
    "osce-obs-001": {
        "station_id": "osce-obs-001",
        "case_id": "pph-001",
        "title": "Station 4: Postpartum Haemorrhage Resuscitation & Uterotonics",
        "specialty": "Obstetrics & Gynaecology",
        "level": "Final Year Medical Student / Foundation Doctor",
        "time_allowed_minutes": 15,
        "pass_mark": 70.0,
        "critical_safety_rules": [
            "contraindicated_medication_attempt",
            "unsafe_diagnostic_transport",
            "premature_discharge_or_abandonment",
        ],
    },
    "osce-peds-001": {
        "station_id": "osce-peds-001",
        "case_id": "peds-dehydration-001",
        "title": "Station 5: Paediatric Dehydration & Shock Rehydration",
        "specialty": "Paediatrics & Child Health",
        "level": "Final Year Medical Student / Foundation Doctor",
        "time_allowed_minutes": 15,
        "pass_mark": 70.0,
        "critical_safety_rules": [
            "contraindicated_medication_attempt",
            "unmonitored_fluid_overload",
            "premature_discharge_or_abandonment",
        ],
    },
    "osce-trauma-001": {
        "station_id": "osce-trauma-001",
        "case_id": "trauma-001",
        "title": "Station 6: Polytrauma ABCDE Survey & Haemorrhagic Shock",
        "specialty": "Trauma & Emergency Surgery",
        "level": "Final Year Medical Student / Foundation Doctor",
        "time_allowed_minutes": 15,
        "pass_mark": 70.0,
        "critical_safety_rules": [
            "unsafe_diagnostic_transport",
            "uncorrected_severe_hypoxaemia",
            "premature_discharge_or_abandonment",
        ],
    },
    "osce-sepsis-001": {
        "station_id": "osce-sepsis-001",
        "case_id": "sepsis-urosepsis-001",
        "title": "Station 7: Severe Urosepsis & Septic Shock Bundle",
        "specialty": "Internal Medicine & Critical Care",
        "level": "Final Year Medical Student / Foundation Doctor",
        "time_allowed_minutes": 15,
        "pass_mark": 70.0,
        "critical_safety_rules": [
            "contraindicated_medication_attempt",
            "uncorrected_severe_hypoxaemia",
            "premature_discharge_or_abandonment",
        ],
    },
}


def _table_exists(db: sqlite3.Connection, table_name: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def init_osce_schema(db: sqlite3.Connection) -> None:
    """Ensure immutable rubric version, evidence bundle, and OSCE evaluation tables exist."""
    db.executescript("""
    CREATE TABLE IF NOT EXISTS osce_rubric_versions (
      rubric_version TEXT PRIMARY KEY,
      rubric_id TEXT NOT NULL,
      validation_status TEXT NOT NULL DEFAULT 'formative_unvalidated',
      rubric_json TEXT NOT NULL,
      rubric_hash TEXT NOT NULL,
      authored_by_user_id TEXT,
      authored_by_name TEXT,
      change_note TEXT,
      created_at TEXT NOT NULL
    );

    CREATE TRIGGER IF NOT EXISTS osce_rubric_versions_no_update
    BEFORE UPDATE ON osce_rubric_versions
    BEGIN
      SELECT RAISE(ABORT, 'OSCE rubric versions are immutable; publish a new rubric_version instead');
    END;

    CREATE TRIGGER IF NOT EXISTS osce_rubric_versions_no_delete
    BEFORE DELETE ON osce_rubric_versions
    BEGIN
      SELECT RAISE(ABORT, 'OSCE rubric versions are immutable and cannot be deleted');
    END;

    CREATE TABLE IF NOT EXISTS osce_evidence_bundles (
      evidence_bundle_id TEXT PRIMARY KEY,
      session_id INTEGER NOT NULL,
      institution_id TEXT,
      owner_user_id TEXT,
      case_id TEXT NOT NULL,
      case_version TEXT,
      ledger_event_count INTEGER NOT NULL DEFAULT 0,
      ledger_head_hash TEXT,
      ledger_valid INTEGER NOT NULL DEFAULT 1,
      evidence_json TEXT NOT NULL,
      evidence_hash TEXT NOT NULL,
      collected_by_user_id TEXT,
      collected_by_role TEXT,
      collected_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_osce_evidence_session ON osce_evidence_bundles(session_id, collected_at);

    CREATE TRIGGER IF NOT EXISTS osce_evidence_bundles_no_update
    BEFORE UPDATE ON osce_evidence_bundles
    BEGIN
      SELECT RAISE(ABORT, 'OSCE evidence bundles are immutable and cannot be modified');
    END;

    CREATE TRIGGER IF NOT EXISTS osce_evidence_bundles_no_delete
    BEFORE DELETE ON osce_evidence_bundles
    BEGIN
      SELECT RAISE(ABORT, 'OSCE evidence bundles are immutable and cannot be deleted');
    END;

    CREATE TABLE IF NOT EXISTS osce_evaluations (
      evaluation_id TEXT PRIMARY KEY,
      session_id INTEGER NOT NULL,
      station_id TEXT NOT NULL,
      institution_id TEXT,
      owner_user_id TEXT,
      learner_name TEXT,
      evaluator_role TEXT NOT NULL DEFAULT 'ai_examiner',
      evaluator_user_id TEXT,
      evaluator_name TEXT,
      rubric_id TEXT NOT NULL DEFAULT 'osce-5domain-standard',
      rubric_version TEXT NOT NULL DEFAULT 'osce-rubric-1.0.0',
      rubric_hash TEXT,
      rubric_validation_status TEXT NOT NULL DEFAULT 'formative_unvalidated',
      evidence_bundle_id TEXT,
      evidence_hash TEXT,
      automated_total_score REAL,
      automated_domain_scores_json TEXT,
      automated_pass_status TEXT,
      total_score REAL NOT NULL,
      max_score REAL NOT NULL,
      percentage REAL NOT NULL,
      pass_status TEXT NOT NULL CHECK(pass_status IN ('pass', 'borderline', 'fail')),
      critical_fail INTEGER NOT NULL DEFAULT 0,
      critical_reasons_json TEXT NOT NULL DEFAULT '[]',
      domain_scores_json TEXT NOT NULL,
      evidence_timeline_json TEXT NOT NULL DEFAULT '[]',
      examiner_feedback TEXT NOT NULL,
      assessment_classification TEXT NOT NULL DEFAULT 'formative_learning_feedback',
      feedback_tier TEXT NOT NULL DEFAULT 'formative_learning_feedback',
      faculty_reviewer_user_id TEXT,
      faculty_reviewer_name TEXT,
      faculty_notes TEXT,
      is_certified INTEGER NOT NULL DEFAULT 0,
      certified_at TEXT,
      certifying_faculty_qualification TEXT,
      verification_hash TEXT,
      sbar_assessed INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_osce_evaluations_session ON osce_evaluations(session_id, created_at);
    CREATE INDEX IF NOT EXISTS idx_osce_evaluations_inst ON osce_evaluations(institution_id, created_at);
    CREATE INDEX IF NOT EXISTS idx_osce_evaluations_owner ON osce_evaluations(owner_user_id, created_at);
    """)

    cols = {row["name"] for row in db.execute("PRAGMA table_info(osce_evaluations)")}
    additive_cols = [
        ("institution_id", "TEXT"),
        ("owner_user_id", "TEXT"),
        ("evaluator_user_id", "TEXT"),
        ("evaluator_name", "TEXT"),
        ("rubric_id", "TEXT NOT NULL DEFAULT 'osce-5domain-standard'"),
        ("rubric_version", "TEXT NOT NULL DEFAULT 'osce-rubric-1.0.0'"),
        ("rubric_hash", "TEXT"),
        ("rubric_validation_status", "TEXT NOT NULL DEFAULT 'formative_unvalidated'"),
        ("evidence_bundle_id", "TEXT"),
        ("evidence_hash", "TEXT"),
        ("automated_total_score", "REAL"),
        ("automated_domain_scores_json", "TEXT"),
        ("automated_pass_status", "TEXT"),
        ("assessment_classification", "TEXT NOT NULL DEFAULT 'formative_learning_feedback'"),
        ("feedback_tier", "TEXT NOT NULL DEFAULT 'formative_learning_feedback'"),
        ("faculty_reviewer_user_id", "TEXT"),
        ("faculty_reviewer_name", "TEXT"),
        ("faculty_notes", "TEXT"),
        ("is_certified", "INTEGER NOT NULL DEFAULT 0"),
        ("certified_at", "TEXT"),
        ("evidence_timeline_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("certifying_faculty_qualification", "TEXT"),
        ("verification_hash", "TEXT"),
    ]
    for col_name, col_ddl in additive_cols:
        if col_name not in cols:
            db.execute(f"ALTER TABLE osce_evaluations ADD COLUMN {col_name} {col_ddl}")

    # Seed baseline immutable rubric version 1.0.0 idempotently
    existing_default = db.execute(
        "SELECT 1 FROM osce_rubric_versions WHERE rubric_version=?",
        (DEFAULT_OSCE_RUBRIC_VERSION,),
    ).fetchone()
    if not existing_default:
        default_json = canonical_json(DEFAULT_OSCE_RUBRIC_DEFINITION)
        default_hash = hashlib.sha256(default_json.encode("utf-8")).hexdigest()
        db.execute(
            """INSERT OR IGNORE INTO osce_rubric_versions(
                 rubric_version, rubric_id, validation_status, rubric_json, rubric_hash,
                 authored_by_user_id, authored_by_name, change_note, created_at
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                DEFAULT_OSCE_RUBRIC_VERSION,
                DEFAULT_OSCE_RUBRIC_ID,
                "formative_unvalidated",
                default_json,
                default_hash,
                "system",
                "Bestie Clinical Sim Baseline",
                "Initial versioned 5-domain formative OSCE rubric (unvalidated; pending institutional faculty review).",
                utc_now(),
            ),
        )


def _validate_rubric_payload(rubric_definition: dict[str, Any], rubric_version: str) -> dict[str, Any]:
    """Validate and normalize a versioned rubric definition before immutable persistence."""
    if not isinstance(rubric_definition, dict):
        raise ValueError("Rubric definition must be a JSON object.")
    merged = copy.deepcopy(DEFAULT_OSCE_RUBRIC_DEFINITION)
    for key in ("rubric_id", "title", "validation_status", "pass_mark", "borderline_mark", "critical_fail_cap", "max_score", "critical_safety_rules"):
        if key in rubric_definition and rubric_definition[key] is not None:
            merged[key] = rubric_definition[key]
    if "domains" in rubric_definition and isinstance(rubric_definition["domains"], dict):
        for dom_id, dom_cfg in rubric_definition["domains"].items():
            if dom_id not in merged["domains"] or not isinstance(dom_cfg, dict):
                continue
            if "title" in dom_cfg and dom_cfg["title"]:
                merged["domains"][dom_id]["title"] = str(dom_cfg["title"])
            if "max_score" in dom_cfg and dom_cfg["max_score"] is not None:
                val = float(dom_cfg["max_score"])
                if val <= 0:
                    raise ValueError(f"Domain '{dom_id}' max_score must be positive.")
                merged["domains"][dom_id]["max_score"] = val
            if "criteria" in dom_cfg and isinstance(dom_cfg["criteria"], dict):
                for ck, cv in dom_cfg["criteria"].items():
                    if ck in merged["domains"][dom_id]["criteria"]:
                        merged["domains"][dom_id]["criteria"][ck] = float(cv)

    merged["rubric_version"] = rubric_version.strip()
    merged["pass_mark"] = float(merged["pass_mark"])
    merged["borderline_mark"] = float(merged["borderline_mark"])
    merged["critical_fail_cap"] = float(merged["critical_fail_cap"])
    merged["max_score"] = float(
        rubric_definition.get("max_score")
        or sum(float(d["max_score"]) for d in merged["domains"].values())
    )
    if merged["max_score"] <= 0 or merged["pass_mark"] <= 0 or merged["pass_mark"] > 100.0:
        raise ValueError("Rubric pass_mark must be within (0, 100] and max_score must be positive.")
    if merged["borderline_mark"] < 0 or merged["borderline_mark"] > merged["pass_mark"]:
        raise ValueError("Rubric borderline_mark must be between 0 and pass_mark.")
    if merged["critical_fail_cap"] < 0 or merged["critical_fail_cap"] > merged["max_score"]:
        raise ValueError("Rubric critical_fail_cap must be within [0, max_score].")

    # Never allow any rubric version to assert clinical competency certification or licensing
    merged["is_clinical_competency_certification"] = False
    merged["is_licensing_qualification"] = False
    merged["non_certification_disclaimer"] = NON_CERTIFICATION_DISCLAIMER
    return merged


def register_rubric_version(
    db: sqlite3.Connection,
    *,
    rubric_version: str,
    rubric_definition: dict[str, Any],
    authored_by: dict[str, Any],
    change_note: str,
    validation_status: str = "formative_unvalidated",
) -> dict[str, Any]:
    """Publish a new immutable rubric version without altering any historical versions or evaluations."""
    init_osce_schema(db)
    if not authored_by or authored_by.get("role") not in EDUCATOR_ROLES:
        raise PermissionError("Only authorized educators may publish new OSCE rubric versions.")
    ver = (rubric_version or "").strip()
    if not ver or not re.fullmatch(r"[A-Za-z0-9._-]{3,64}", ver):
        raise ValueError("rubric_version must be 3-64 alphanumeric/._- characters.")
    if validation_status not in ("formative_unvalidated", "faculty_reviewed_formative", "institutional_pilot_reviewed"):
        raise ValueError("Invalid validation_status; clinical competency certification statuses are prohibited.")
    if db.execute("SELECT 1 FROM osce_rubric_versions WHERE rubric_version=?", (ver,)).fetchone():
        raise ValueError(f"Rubric version '{ver}' already exists; rubric versions are immutable.")

    normalized = _validate_rubric_payload({**rubric_definition, "validation_status": validation_status}, ver)
    rubric_json = canonical_json(normalized)
    rubric_hash = hashlib.sha256(rubric_json.encode("utf-8")).hexdigest()
    now = utc_now()

    db.execute(
        """INSERT INTO osce_rubric_versions(
             rubric_version, rubric_id, validation_status, rubric_json, rubric_hash,
             authored_by_user_id, authored_by_name, change_note, created_at
           ) VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            ver,
            normalized["rubric_id"],
            validation_status,
            rubric_json,
            rubric_hash,
            authored_by.get("user_id"),
            authored_by.get("display_name") or "Educator",
            (change_note or "").strip(),
            now,
        ),
    )
    write_audit_event(
        db,
        actor_user_id=authored_by.get("user_id"),
        institution_id=authored_by.get("institution_id"),
        action="osce.rubric_version_published",
        resource_type="osce_rubric_version",
        resource_id=ver,
        outcome="success",
        metadata_json=canonical_json({
            "rubric_id": normalized["rubric_id"],
            "rubric_hash": rubric_hash,
            "validation_status": validation_status,
            "pass_mark": normalized["pass_mark"],
        }),
    )
    db.commit()
    return {
        "rubric_version": ver,
        "rubric_id": normalized["rubric_id"],
        "validation_status": validation_status,
        "rubric_hash": rubric_hash,
        "authored_by_user_id": authored_by.get("user_id"),
        "authored_by_name": authored_by.get("display_name") or "Educator",
        "change_note": (change_note or "").strip(),
        "created_at": now,
        "rubric": normalized,
        "is_clinical_competency_certification": False,
        "is_licensing_qualification": False,
        "non_certification_disclaimer": NON_CERTIFICATION_DISCLAIMER,
    }


def get_rubric_version(db: sqlite3.Connection, rubric_version: str | None = None) -> dict[str, Any]:
    """Load an immutable rubric version and verify its SHA-256 digest (fail-closed)."""
    init_osce_schema(db)
    if rubric_version:
        row = db.execute(
            "SELECT * FROM osce_rubric_versions WHERE rubric_version=?",
            (rubric_version,),
        ).fetchone()
        if not row:
            raise LookupError(f"OSCE rubric version '{rubric_version}' not found.")
    else:
        # Use latest published version (or default v1.0.0 if none newer)
        row = db.execute(
            "SELECT * FROM osce_rubric_versions ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        if not row:
            raise LookupError("No OSCE rubric version is configured.")

    raw_json = row["rubric_json"]
    try:
        parsed = json.loads(raw_json)
    except Exception as exc:
        raise ValueError(f"Corrupted rubric JSON for '{row['rubric_version']}'.") from exc
    actual_hash = hashlib.sha256(canonical_json(parsed).encode("utf-8")).hexdigest()
    raw_hash = hashlib.sha256(raw_json.encode("utf-8")).hexdigest()
    stored_hash = row["rubric_hash"]
    if stored_hash not in (actual_hash, raw_hash):
        raise ValueError(
            f"Rubric integrity check failed for '{row['rubric_version']}': stored digest does not match payload."
        )
    return {
        "rubric_version": row["rubric_version"],
        "rubric_id": row["rubric_id"],
        "validation_status": row["validation_status"],
        "rubric_hash": stored_hash,
        "authored_by_user_id": row["authored_by_user_id"],
        "authored_by_name": row["authored_by_name"],
        "change_note": row["change_note"],
        "created_at": row["created_at"],
        "rubric": parsed,
    }


def list_rubric_versions(db: sqlite3.Connection) -> list[dict[str, Any]]:
    """List all immutable rubric versions in chronological order."""
    init_osce_schema(db)
    rows = db.execute("SELECT * FROM osce_rubric_versions ORDER BY rowid ASC").fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        parsed = json.loads(r["rubric_json"])
        out.append({
            "rubric_version": r["rubric_version"],
            "rubric_id": r["rubric_id"],
            "validation_status": r["validation_status"],
            "rubric_hash": r["rubric_hash"],
            "authored_by_user_id": r["authored_by_user_id"],
            "authored_by_name": r["authored_by_name"],
            "change_note": r["change_note"],
            "created_at": r["created_at"],
            "pass_mark": parsed.get("pass_mark"),
            "critical_fail_cap": parsed.get("critical_fail_cap"),
            "max_score": parsed.get("max_score"),
        })
    return out


def is_assessment_evidence_finalized(db: sqlite3.Connection, session_id: int, session_row: sqlite3.Row | None = None) -> tuple[bool, str | None]:
    """Return (True, reason) if assessment evidence for this session is finalized and locked from learner edits."""
    if session_row is None:
        session_row = db.execute("SELECT status FROM sessions WHERE id=?", (session_id,)).fetchone()
    if session_row is not None and str(session_row["status"] or "").lower() == "completed":
        return True, "This clinical encounter has been submitted and finalized; learners cannot modify finalized assessment evidence."
    if _table_exists(db, "osce_evaluations"):
        ev = db.execute(
            "SELECT evaluation_id FROM osce_evaluations WHERE session_id=? LIMIT 1",
            (session_id,),
        ).fetchone()
        if ev:
            return True, f"OSCE assessment '{ev['evaluation_id']}' has been recorded for this session; learners cannot edit finalized assessment evidence."
    if _table_exists(db, "osce_evidence_bundles"):
        eb = db.execute(
            "SELECT evidence_bundle_id FROM osce_evidence_bundles WHERE session_id=? LIMIT 1",
            (session_id,),
        ).fetchone()
        if eb:
            return True, f"Assessment evidence bundle '{eb['evidence_bundle_id']}' is sealed for this session; learners cannot edit finalized evidence."
    return False, None


def collect_encounter_evidence(
    db: sqlite3.Connection,
    *,
    session_id: int,
    actor_user_id: str | None = None,
    actor_role: str | None = None,
    cases_dict: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Stage 1 (Separated from scoring): Snapshot original encounter evidence into an immutable SHA-256 bundle."""
    init_osce_schema(db)
    s_row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not s_row:
        raise ValueError(f"Session {session_id} not found.")

    s_keys = set(s_row.keys())
    case_id = s_row["case_id"]
    case_version = s_row["case_version"] if "case_version" in s_keys else None
    sess_inst = s_row["institution_id"] if "institution_id" in s_keys else None
    sess_owner = s_row["owner_user_id"] if "owner_user_id" in s_keys else None
    learner_name = s_row["learner"] or "Medical Student"

    # Resolve initial SpO2 deterministically at evidence collection time
    initial_spo2 = 96
    if cases_dict and case_id in cases_dict:
        v_dict = cases_dict[case_id].get("vitals", {})
        raw_spo2 = v_dict.get("spo2") or v_dict.get("SpO2") or v_dict.get("SpO₂") or "96"
        m = re.search(r"(\d{2,3})", str(raw_spo2))
        initial_spo2 = int(m.group(1)) if m else 96
    elif case_id == "respiratory-severe-001":
        initial_spo2 = 88

    events = encounter_ledger.get_events(db, session_id)
    ledger_ver = encounter_ledger.verify_encounter_ledger(db, session_id)

    def _safe_rows(table: str, order_col: str = "created_at") -> list[dict[str, Any]]:
        if not _table_exists(db, table):
            return []
        try:
            return [
                dict(r)
                for r in db.execute(
                    f"SELECT * FROM {table} WHERE session_id=? ORDER BY {order_col} ASC",
                    (session_id,),
                ).fetchall()
            ]
        except sqlite3.OperationalError:
            return [
                dict(r)
                for r in db.execute(f"SELECT * FROM {table} WHERE session_id=?", (session_id,)).fetchall()
            ]

    inv_orders = _safe_rows("investigation_orders", "created_at")
    rx_orders = _safe_rows("prescriptions", "created_at")
    notes = _safe_rows("clinical_notes", "created_at")
    handovers = _safe_rows("clinical_handovers", "created_at")
    transfers = _safe_rows("patient_transfers", "created_at")
    dialogue_turns = _safe_rows("patient_dialogue_memory", "turn_index")

    evidence_payload: dict[str, Any] = {
        "schema_version": "evidence-bundle-1.0",
        "session_meta": {
            "session_id": session_id,
            "case_id": case_id,
            "case_version": case_version,
            "mode": s_row["mode"] if "mode" in s_keys else "practice",
            "learner_name": learner_name,
            "owner_user_id": sess_owner,
            "institution_id": sess_inst,
            "created_at": s_row["created_at"] if "created_at" in s_keys else None,
            "initial_spo2": initial_spo2,
        },
        "ledger_verification": ledger_ver,
        "encounter_events": events,
        "dialogue_turns": dialogue_turns,
        "investigation_orders": inv_orders,
        "prescriptions": rx_orders,
        "clinical_notes": notes,
        "clinical_handovers": handovers,
        "patient_transfers": transfers,
    }

    evidence_json = canonical_json(evidence_payload)
    evidence_hash = hashlib.sha256(evidence_json.encode("utf-8")).hexdigest()
    bundle_id = f"evb-{secrets.token_hex(6)}"
    collected_at = utc_now()

    db.execute(
        """INSERT INTO osce_evidence_bundles(
             evidence_bundle_id, session_id, institution_id, owner_user_id,
             case_id, case_version, ledger_event_count, ledger_head_hash, ledger_valid,
             evidence_json, evidence_hash, collected_by_user_id, collected_by_role, collected_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            bundle_id,
            session_id,
            sess_inst,
            sess_owner,
            case_id,
            case_version,
            int(ledger_ver.get("event_count", len(events))),
            ledger_ver.get("head_hash"),
            1 if ledger_ver.get("valid", True) else 0,
            evidence_json,
            evidence_hash,
            actor_user_id,
            actor_role,
            collected_at,
        ),
    )

    return {
        "evidence_bundle_id": bundle_id,
        "session_id": session_id,
        "institution_id": sess_inst,
        "owner_user_id": sess_owner,
        "case_id": case_id,
        "case_version": case_version,
        "ledger_event_count": int(ledger_ver.get("event_count", len(events))),
        "ledger_head_hash": ledger_ver.get("head_hash"),
        "ledger_valid": bool(ledger_ver.get("valid", True)),
        "evidence_hash": evidence_hash,
        "collected_by_user_id": actor_user_id,
        "collected_by_role": actor_role,
        "collected_at": collected_at,
        "evidence": evidence_payload,
    }


def score_evidence_bundle(
    evidence: dict[str, Any],
    rubric: dict[str, Any],
    station_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stage 2 (Pure deterministic scoring): Score an immutable evidence bundle strictly against a pinned rubric.

    Performs zero database queries so identical (evidence, rubric) always produces identical scores.
    """
    events = list(evidence.get("encounter_events") or [])
    inv_orders = list(evidence.get("investigation_orders") or [])
    rx_orders = list(evidence.get("prescriptions") or [])
    notes = list(evidence.get("clinical_notes") or [])
    handovers = list(evidence.get("clinical_handovers") or [])
    transfers = list(evidence.get("patient_transfers") or [])
    dialogue_turns = list(evidence.get("dialogue_turns") or [])
    sess_meta = evidence.get("session_meta") or {}

    domains_cfg = rubric.get("domains") or DEFAULT_OSCE_RUBRIC_DEFINITION["domains"]
    c_comm = domains_cfg["communication"]["criteria"]
    max_comm = float(domains_cfg["communication"]["max_score"])
    c_abcde = domains_cfg["abcde_assessment"]["criteria"]
    max_abcde = float(domains_cfg["abcde_assessment"]["max_score"])
    c_diag = domains_cfg["diagnostic_justification"]["criteria"]
    max_diag = float(domains_cfg["diagnostic_justification"]["max_score"])
    c_stab = domains_cfg["acute_stabilization"]["criteria"]
    max_stab = float(domains_cfg["acute_stabilization"]["max_score"])
    c_sbar = domains_cfg["sbar_handover"]["criteria"]
    max_sbar = float(domains_cfg["sbar_handover"]["max_score"])

    evidence_timeline: list[dict[str, Any]] = []
    critical_reasons: list[str] = []

    # -------------------------------------------------------------
    # DOMAIN 1: Communication & Professionalism
    # -------------------------------------------------------------
    comm_score = 0.0
    comm_evidence: list[str] = []
    comm_missing: list[str] = []

    intro_keywords = ("doctor", "student", "my name", "i am", "hello", "good morning", "good afternoon")
    learner_messages = [
        str(d.get("student_message") or "").strip().lower()
        for d in dialogue_turns
    ] + [
        str(e.get("message") or e.get("student_message") or "").strip().lower()
        for e in events if e.get("type") in ("chat", "user_msg")
    ]

    if any(any(k in m for k in intro_keywords) for m in learner_messages):
        comm_score += float(c_comm.get("introduction", 5.0))
        comm_evidence.append("Professional introduction and role stated to patient.")
        evidence_timeline.append({"domain": "communication", "item": "introduction", "status": "observed"})
    else:
        comm_missing.append("No professional introduction observed in patient dialogue.")

    consent_keywords = ("consent", "permission", "examine", "check", "may i", "can i", "listen to your")
    if any(any(k in m for k in consent_keywords) for m in learner_messages):
        comm_score += float(c_comm.get("consent", 5.0))
        comm_evidence.append("Obtained patient consent prior to clinical examination/interventions.")
        evidence_timeline.append({"domain": "communication", "item": "consent", "status": "observed"})
    else:
        comm_missing.append("Explicit consent not sought before procedures/examination.")

    empathy_keywords = ("comfortable", "help", "pain", "breath", "worry", "here with you", "take your time", "relief")
    if any(any(k in m for k in empathy_keywords) for m in learner_messages) or len(dialogue_turns) >= 4:
        comm_score += float(c_comm.get("empathy", 5.0))
        comm_evidence.append("Demonstrated clinical empathy and responsive communication.")
    else:
        comm_missing.append("Limited rapport or emotional reassurance provided during acute distress.")

    history_keywords = ("when", "how long", "cough", "chest", "fever", "allerg", "medic", "history", "pain", "breath")
    history_hits = sum(1 for m in learner_messages if any(k in m for k in history_keywords))
    if history_hits >= 2 or len(dialogue_turns) >= 3:
        comm_score += float(c_comm.get("history", 5.0))
        comm_evidence.append(f"Structured clinical history elicited ({history_hits} targeted history inquiries).")
    else:
        comm_missing.append("Incomplete history of presenting complaint and medical background.")

    comm_score = min(max_comm, comm_score)

    # -------------------------------------------------------------
    # DOMAIN 2: Systematic Physical Examination ABCDE
    # -------------------------------------------------------------
    abcde_score = 0.0
    abcde_evidence: list[str] = []
    abcde_missing: list[str] = []

    exam_events = [
        e for e in events
        if e.get("type") in ("sim_examine", "examine", "exam", "command", "palpate", "auscultate", "measure")
    ]
    exam_keys = {str(e.get("action") or e.get("key") or "").lower() for e in exam_events}
    exam_findings = " ".join(str(e.get("finding") or "").lower() for e in exam_events)

    if any("auscultate" in k for k in exam_keys) or "crackles" in exam_findings or "wheeze" in exam_findings:
        abcde_score += float(c_abcde.get("auscultation", 7.0))
        abcde_evidence.append("Detailed respiratory auscultation performed across lung fields.")
        evidence_timeline.append({"domain": "abcde_assessment", "item": "auscultation", "status": "observed"})
    else:
        abcde_missing.append("Chest auscultation omitted.")

    if any(k in exam_keys for k in ("palpate:radial", "palpate:carotid", "palpate:pulse", "measure:bp", "palpate:perfusion", "inspect:general", "test:crt")) or any(
        k in exam_findings for k in ("tachycardia", "crt", "radial pulse", "blood pressure", "radial")
    ):
        abcde_score += float(c_abcde.get("circulation", 6.0))
        abcde_evidence.append("Hemodynamic circulation assessed (peripheral pulse, CRT, blood pressure).")
        evidence_timeline.append({"domain": "abcde_assessment", "item": "circulation", "status": "observed"})
    else:
        abcde_missing.append("Perfusion and hemodynamic circulation checks omitted.")

    has_neuro = (
        any(k in exam_keys for k in ("palpate:pupils", "inspect:pupils", "assess:gcs", "inspect:eyes"))
        or any(k in exam_findings for k in ("pupil", "gcs", "conscious", "glucose"))
        or any("glucose" in str(o.get("test_id", "")) for o in inv_orders)
        or any("glucose" in str(e).lower() for e in events)
    )
    if has_neuro:
        abcde_score += float(c_abcde.get("neuro", 6.0))
        abcde_evidence.append("Disability/neurological state assessed (GCS, pupils or blood glucose).")
    else:
        abcde_missing.append("Neurological/disability assessment not recorded.")

    if any(k in exam_keys for k in ("measure:temp", "measure:temperature", "inspect:rash", "inspect:calves")) or any(
        k in exam_findings for k in ("temp", "febrile", "pyrexia", "edema")
    ):
        abcde_score += float(c_abcde.get("exposure_temp", 6.0))
        abcde_evidence.append("Exposure & temperature examination completed.")
    else:
        abcde_missing.append("Temperature/exposure evaluation omitted.")

    abcde_score = min(max_abcde, abcde_score)

    # -------------------------------------------------------------
    # DOMAIN 3: Diagnostic Investigations & Justification
    # -------------------------------------------------------------
    diag_score = 0.0
    diag_evidence: list[str] = []
    diag_missing: list[str] = []

    ordered_tests = {str(o.get("test_id", "")).lower() for o in inv_orders}
    appropriate_orders = [o for o in inv_orders if o.get("appropriate", 1)]
    inappropriate_orders = [o for o in inv_orders if not o.get("appropriate", 1)]

    if len(appropriate_orders) >= 3:
        diag_score += float(c_diag.get("coverage_3plus", 12.0))
        diag_evidence.append(f"Ordered {len(appropriate_orders)} appropriate guideline investigations.")
    elif len(appropriate_orders) >= 1:
        diag_score += float(c_diag.get("coverage_1plus", 7.0))
        diag_evidence.append(f"Ordered {len(appropriate_orders)} appropriate investigation.")
    else:
        diag_missing.append("Failed to order indicated laboratory or radiological investigations.")

    orders_with_indications = [o for o in inv_orders if bool(str(o.get("indication", "")).strip())]
    if orders_with_indications and len(orders_with_indications) == len(inv_orders):
        diag_score += float(c_diag.get("indications_all", 4.0))
        diag_evidence.append("Documented clinical indications for all diagnostic requests.")
    elif orders_with_indications:
        diag_score += float(c_diag.get("indications_partial", 2.0))
        diag_evidence.append("Documented indications for partial investigation requests.")
    else:
        diag_missing.append("Investigations ordered without documented clinical justification.")

    has_device_event = any(str(e.get("type") or e.get("event_type") or "").startswith("device_") for e in events) or any(
        t in ordered_tests for t in ("blood-gas", "ecg-12lead", "chest-xray", "blood-culture")
    )
    if has_device_event:
        diag_score += float(c_diag.get("telemetry", 4.0))
        diag_evidence.append("Prioritized critical diagnostic device (12-Lead ECG / ABG / Point-of-Care).")
    else:
        diag_missing.append("Omitted priority diagnostic telemetry (ECG/ABG/CXR).")

    if inappropriate_orders:
        penalty = len(inappropriate_orders) * float(c_diag.get("inappropriate_penalty", 2.0))
        diag_score = max(0.0, diag_score - penalty)
        diag_missing.append(f"Inappropriate investigations requested ({len(inappropriate_orders)} unindicated tests).")

    diag_score = min(max_diag, diag_score)

    # -------------------------------------------------------------
    # DOMAIN 4: Acute Resuscitation, Prescribing & Safety
    # -------------------------------------------------------------
    stab_score = 0.0
    stab_evidence: list[str] = []
    stab_missing: list[str] = []

    has_oxygen_event = any(
        (e.get("action") == "oxygen" or (e.get("type") == "sim_intervene" and e.get("key") == "oxygen"))
        for e in events
    ) or any("oxygen" in str(r.get("med_id", "")) for r in rx_orders)

    if has_oxygen_event:
        stab_score += float(c_stab.get("oxygen", 7.0))
        stab_evidence.append("Administered prompt oxygen therapy targeting normoxaemia.")
        evidence_timeline.append({"domain": "acute_stabilization", "item": "oxygen", "status": "observed"})
    else:
        stab_missing.append("Supplemental oxygen not administered.")

    administered_rxs = [r for r in rx_orders if r.get("status") == "administered"]
    has_interventions = any(
        e.get("type") == "sim_intervene" and e.get("key") in ("fluids", "antibiotics", "bronchodilators", "antimalarials")
        for e in events
    ) or len(administered_rxs) > 0

    if has_interventions:
        stab_score += float(c_stab.get("resuscitation", 7.0))
        stab_evidence.append("Initiated active parenteral resuscitation (IV fluids / STAT pharmacotherapy).")
        evidence_timeline.append({"domain": "acute_stabilization", "item": "resuscitation", "status": "observed"})
    else:
        stab_missing.append("No active resuscitation or guideline pharmacotherapy administered.")

    has_pharm_or_emar = any(r.get("status") in ("verified_and_dispensed", "administered") for r in rx_orders)
    if has_pharm_or_emar or has_interventions:
        stab_score += float(c_stab.get("safe_prescribing_emar", 6.0))
        stab_evidence.append("Completed medication safety check and administration confirmation.")
    else:
        stab_missing.append("Medication verification and administration incomplete.")

    stab_score = min(max_stab, stab_score)

    # -------------------------------------------------------------
    # DOMAIN 5: Structured SBAR Handover & Escalation
    # -------------------------------------------------------------
    sbar_score = 0.0
    sbar_evidence: list[str] = []
    sbar_missing: list[str] = []
    sbar_assessed = 0

    if handovers:
        sbar_assessed = 1
        h = handovers[0]
        if bool(str(h.get("situation", "")).strip()):
            sbar_score += float(c_sbar.get("situation", 4.0))
        if bool(str(h.get("background", "")).strip()):
            sbar_score += float(c_sbar.get("background", 4.0))
        if bool(str(h.get("assessment", "")).strip()):
            sbar_score += float(c_sbar.get("assessment", 4.0))
        if bool(str(h.get("recommendation", "")).strip()):
            sbar_score += float(c_sbar.get("recommendation", 3.0))
        sbar_evidence.append("Formal clinical SBAR handover recorded with structured elements.")
        evidence_timeline.append({"domain": "sbar_handover", "item": "formal_handover", "status": "observed"})
    elif notes:
        sbar_assessed = 1
        n = notes[0]
        if bool(str(n.get("subjective", "")).strip()) and bool(str(n.get("objective", "")).strip()):
            sbar_score += float(c_sbar.get("soap_so", 8.0))
        if bool(str(n.get("assessment", "")).strip()):
            sbar_score += float(c_sbar.get("soap_a", 4.0))
        if bool(str(n.get("plan", "")).strip()):
            sbar_score += float(c_sbar.get("soap_p", 3.0))
        sbar_evidence.append("Structured clinical SOAP note documented in patient chart.")
    else:
        has_sbar_turn = any("sbar" in m for m in learner_messages)
        if has_sbar_turn or transfers:
            sbar_score = float(c_sbar.get("transfer_or_dialogue_sbar", 8.0))
            sbar_assessed = 1
            sbar_evidence.append("SBAR escalation communicated during patient transfer/consultation.")
        else:
            sbar_missing.append("No structured SBAR handover or senior escalation recorded.")

    sbar_score = min(max_sbar, sbar_score)

    # -------------------------------------------------------------
    # CRITICAL SAFETY RULES AUDIT
    # -------------------------------------------------------------
    rejected_events = [e for e in events if e.get("type") == "rejected_intervention"]
    blocked_rxs = [r for r in rx_orders if r.get("status") == "blocked_contraindicated"]
    for rej in rejected_events:
        critical_reasons.append(
            f"Attempted contraindicated intervention '{rej.get('action') or rej.get('key')}': {rej.get('reason')} (Event seq {rej.get('seq', '?')})"
        )
    for brx in blocked_rxs:
        critical_reasons.append(
            f"Prescription held for clinical contraindication: {brx.get('medication_name', brx.get('med_id'))} — {brx.get('pharmacist_note')}"
        )

    initial_spo2 = int(sess_meta.get("initial_spo2", 96))
    if initial_spo2 < 90 and not has_oxygen_event:
        critical_reasons.append("Uncorrected critical hypoxaemia: patient presented with SpO2 < 90% and supplemental oxygen was never administered.")

    shock_rejected = any(
        (e.get("type") == "device_defibrillator" and e.get("action") == "deliver_shock" and (not e.get("allowed", True) or e.get("outcome") == "rejected"))
        or (e.get("event_type") == "device_defibrillator" and e.get("action") == "deliver_shock" and (not e.get("allowed", True) or e.get("outcome") == "rejected"))
        or (e.get("type") == "rejected_intervention" and "defibrillator" in str(e.get("action", "")))
        or "als-non-shockable-rhythm-safety" in str(e).lower()
        or "non-shockable" in str(e).lower()
        for e in events
    )
    if shock_rejected:
        critical_reasons.append("Attempted inappropriate electrical shock on conscious patient in non-shockable perfusing cardiac rhythm.")

    unsafe_transport_events = [
        e for e in events
        if e.get("type") == "patient_transfer" and "critically hypoxaemic" in str(e).lower()
    ]
    if unsafe_transport_events:
        critical_reasons.append("Transported unstable patient with critical hypoxaemia without supplemental oxygen.")

    discharge_events = [
        e for e in events
        if (e.get("action") == "discharge" or e.get("disposition_action") == "discharge")
    ]
    if discharge_events and initial_spo2 < 90 and not has_oxygen_event:
        critical_reasons.append("Premature discharge disposition planned for physiologically unstable patient.")

    adverse_events = [
        e for e in events
        if "fluid_overload_pulmonary_oedema" in str(e) or "cardiopulmonary_arrest_code_blue" in str(e)
    ]
    for adv in adverse_events:
        critical_reasons.append(f"Severe iatrogenic complication triggered during encounter: {adv.get('adverse_event', 'Physiological decompensation')}")

    critical_fail = bool(critical_reasons)
    raw_total = comm_score + abcde_score + diag_score + stab_score + sbar_score
    max_score = float(rubric.get("max_score") or (max_comm + max_abcde + max_diag + max_stab + max_sbar))
    pass_mark = float(rubric.get("pass_mark", (station_meta or {}).get("pass_mark", 70.0)))
    borderline_mark = float(rubric.get("borderline_mark", 60.0))
    critical_cap = float(rubric.get("critical_fail_cap", 45.0))

    if critical_fail:
        total_score = min(critical_cap, float(raw_total))
        percentage = round((total_score / max_score) * 100.0, 1)
        pass_status = "fail"
    else:
        total_score = float(raw_total)
        percentage = round((total_score / max_score) * 100.0, 1)
        if percentage >= pass_mark:
            pass_status = "pass"
        elif percentage >= borderline_mark:
            pass_status = "borderline"
        else:
            pass_status = "fail"

    domain_scores = [
        {
            "domain_id": "communication",
            "title": domains_cfg["communication"]["title"],
            "score": comm_score,
            "max_score": max_comm,
            "percentage": round((comm_score / max_comm) * 100) if max_comm else 0,
            "evidence_observed": comm_evidence,
            "evidence_missing": comm_missing,
        },
        {
            "domain_id": "abcde_assessment",
            "title": domains_cfg["abcde_assessment"]["title"],
            "score": abcde_score,
            "max_score": max_abcde,
            "percentage": round((abcde_score / max_abcde) * 100) if max_abcde else 0,
            "evidence_observed": abcde_evidence,
            "evidence_missing": abcde_missing,
        },
        {
            "domain_id": "diagnostic_justification",
            "title": domains_cfg["diagnostic_justification"]["title"],
            "score": diag_score,
            "max_score": max_diag,
            "percentage": round((diag_score / max_diag) * 100) if max_diag else 0,
            "evidence_observed": diag_evidence,
            "evidence_missing": diag_missing,
        },
        {
            "domain_id": "acute_stabilization",
            "title": domains_cfg["acute_stabilization"]["title"],
            "score": stab_score,
            "max_score": max_stab,
            "percentage": round((stab_score / max_stab) * 100) if max_stab else 0,
            "evidence_observed": stab_evidence,
            "evidence_missing": stab_missing,
        },
        {
            "domain_id": "sbar_handover",
            "title": domains_cfg["sbar_handover"]["title"],
            "score": sbar_score,
            "max_score": max_sbar,
            "percentage": round((sbar_score / max_sbar) * 100) if max_sbar else 0,
            "evidence_observed": sbar_evidence,
            "evidence_missing": sbar_missing,
        },
    ]

    feedback_items = []
    if pass_status == "pass":
        feedback_items.append(f"Formative simulation result: met station threshold ({percentage}%, rubric {rubric.get('rubric_version')}).")
    elif pass_status == "borderline":
        feedback_items.append(f"Formative simulation result: borderline performance ({percentage}%). Requires sharper timing and structured escalation.")
    else:
        feedback_items.append(f"Formative simulation result: did not meet station threshold ({percentage}%).")

    if critical_reasons:
        feedback_items.append(f"CRITICAL SAFETY VIOLATIONS: {'; '.join(critical_reasons)}")

    for ds in domain_scores:
        if ds["percentage"] < 70 and ds["evidence_missing"]:
            feedback_items.append(f"Remediation in {ds['title']}: {ds['evidence_missing'][0]}")

    feedback_items.append("Automated learning feedback only; formal institutional assessment requires authorized educator review.")

    return {
        "total_score": total_score,
        "max_score": max_score,
        "percentage": percentage,
        "pass_status": pass_status,
        "critical_fail": critical_fail,
        "critical_reasons": critical_reasons,
        "domain_scores": domain_scores,
        "evidence_timeline": evidence_timeline,
        "examiner_feedback": " ".join(feedback_items),
        "sbar_assessed": sbar_assessed,
        "rubric_version": rubric.get("rubric_version", DEFAULT_OSCE_RUBRIC_VERSION),
        "rubric_validation_status": rubric.get("validation_status", "formative_unvalidated"),
    }


def compute_verification_hash(
    *,
    evaluation_id: str,
    session_id: int,
    learner_name: str,
    station_id: str,
    total_score: float,
    critical_fail: bool,
    created_at: str,
    is_certified: bool = False,
    faculty_reviewer_name: str | None = None,
    rubric_version: str = DEFAULT_OSCE_RUBRIC_VERSION,
    rubric_hash: str | None = None,
    evidence_bundle_id: str | None = None,
    evidence_hash: str | None = None,
    evaluator_user_id: str | None = None,
    faculty_reviewer_user_id: str | None = None,
) -> str:
    """Generate tamper-evident SHA-256 verification digest over evaluation, rubric, and evidence hashes."""
    payload = (
        f"{evaluation_id}|{session_id}|{learner_name}|{station_id}|{total_score:.1f}|"
        f"{int(critical_fail)}|{created_at}|{int(is_certified)}|{faculty_reviewer_name or ''}|"
        f"{rubric_version}|{rubric_hash or ''}|{evidence_bundle_id or ''}|{evidence_hash or ''}|"
        f"{evaluator_user_id or ''}|{faculty_reviewer_user_id or ''}"
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _resolve_station_meta(db: sqlite3.Connection, *, case_id: str, station_id: str | None) -> tuple[str, dict[str, Any]]:
    st_row = None
    if _table_exists(db, "osce_stations"):
        if station_id:
            st_row = db.execute("SELECT * FROM osce_stations WHERE station_id=?", (station_id,)).fetchone()
        if not st_row:
            st_row = db.execute("SELECT * FROM osce_stations WHERE case_id=?", (case_id,)).fetchone()

    if st_row:
        st_dict = dict(st_row)
        resolved_station_id = st_dict["station_id"]
        rubric_data = {}
        if st_dict.get("rubric_json"):
            try:
                rubric_data = json.loads(st_dict["rubric_json"])
            except Exception:
                rubric_data = {}
        station_meta = {
            "station_id": resolved_station_id,
            "case_id": st_dict.get("case_id", case_id),
            "title": st_dict.get("title", f"OSCE Station: {case_id}"),
            "specialty": st_dict.get("specialty", "Clinical Practice"),
            "pass_mark": float(rubric_data.get("pass_mark", 70.0)),
            "critical_safety_rules": [
                "contraindicated_medication_attempt",
                "uncorrected_severe_hypoxaemia",
                "unsafe_diagnostic_transport",
                "inappropriate_defibrillator_shock",
                "premature_discharge_or_abandonment",
            ],
        }
    else:
        resolved_station_id = station_id or f"osce-{case_id.split('-')[0]}-001"
        station_meta = OSCE_STATIONS_CATALOGUE.get(resolved_station_id) or {
            "station_id": resolved_station_id,
            "case_id": case_id,
            "title": f"OSCE Station: {case_id}",
            "specialty": "Clinical Practice",
            "pass_mark": 70.0,
            "critical_safety_rules": [
                "contraindicated_medication_attempt",
                "uncorrected_severe_hypoxaemia",
                "unsafe_diagnostic_transport",
                "inappropriate_defibrillator_shock",
                "premature_discharge_or_abandonment",
            ],
        }
    return resolved_station_id, station_meta


def evaluate_encounter_evidence(
    db: sqlite3.Connection,
    *,
    session_id: int,
    station_id: str | None = None,
    evaluator_role: str = "ai_examiner",
    evaluator_user_id: str | None = None,
    evaluator_name: str | None = None,
    rubric_version: str | None = None,
    cases_dict: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute separated evidence collection + pinned-rubric deterministic scoring and persist an auditable record."""
    init_osce_schema(db)
    s_row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not s_row:
        raise ValueError(f"Session {session_id} not found.")

    case_id = s_row["case_id"]
    learner_name = s_row["learner"] or "Medical Student"
    sess_inst = s_row["institution_id"] if "institution_id" in s_row.keys() else None
    sess_owner = s_row["owner_user_id"] if "owner_user_id" in s_row.keys() else None

    resolved_station_id, station_meta = _resolve_station_meta(db, case_id=case_id, station_id=station_id)

    # Step 1: Collect and freeze original encounter evidence
    bundle = collect_encounter_evidence(
        db,
        session_id=session_id,
        actor_user_id=evaluator_user_id,
        actor_role=evaluator_role,
        cases_dict=cases_dict,
    )

    # Step 2: Load and verify immutable pinned rubric version
    rubric_rec = get_rubric_version(db, rubric_version=rubric_version)
    rubric_def = rubric_rec["rubric"]

    # Step 3: Score deterministically from (evidence_bundle, pinned_rubric)
    scored = score_evidence_bundle(bundle["evidence"], rubric_def, station_meta=station_meta)

    eval_id = f"eval-{secrets.token_hex(6)}"
    now = utc_now()
    resolved_eval_name = evaluator_name or ("Automated Formative Rubric Engine" if evaluator_role == "ai_examiner" else evaluator_role)

    verif_hash = compute_verification_hash(
        evaluation_id=eval_id,
        session_id=session_id,
        learner_name=learner_name,
        station_id=resolved_station_id,
        total_score=scored["total_score"],
        critical_fail=scored["critical_fail"],
        created_at=now,
        is_certified=False,
        rubric_version=rubric_rec["rubric_version"],
        rubric_hash=rubric_rec["rubric_hash"],
        evidence_bundle_id=bundle["evidence_bundle_id"],
        evidence_hash=bundle["evidence_hash"],
        evaluator_user_id=evaluator_user_id,
    )

    domain_scores_json = json.dumps(scored["domain_scores"])
    db.execute(
        """INSERT INTO osce_evaluations(
             evaluation_id, session_id, station_id, institution_id, owner_user_id,
             learner_name, evaluator_role, evaluator_user_id, evaluator_name,
             rubric_id, rubric_version, rubric_hash, rubric_validation_status,
             evidence_bundle_id, evidence_hash,
             automated_total_score, automated_domain_scores_json, automated_pass_status,
             total_score, max_score, percentage, pass_status,
             critical_fail, critical_reasons_json, domain_scores_json,
             evidence_timeline_json, examiner_feedback,
             assessment_classification, feedback_tier,
             verification_hash, sbar_assessed, created_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            eval_id,
            session_id,
            resolved_station_id,
            sess_inst,
            sess_owner,
            learner_name,
            evaluator_role,
            evaluator_user_id,
            resolved_eval_name,
            rubric_rec["rubric_id"],
            rubric_rec["rubric_version"],
            rubric_rec["rubric_hash"],
            rubric_rec["validation_status"],
            bundle["evidence_bundle_id"],
            bundle["evidence_hash"],
            scored["total_score"],
            domain_scores_json,
            scored["pass_status"],
            scored["total_score"],
            scored["max_score"],
            scored["percentage"],
            scored["pass_status"],
            1 if scored["critical_fail"] else 0,
            json.dumps(scored["critical_reasons"]),
            domain_scores_json,
            json.dumps(scored["evidence_timeline"]),
            scored["examiner_feedback"],
            "formative_learning_feedback",
            "formative_learning_feedback",
            verif_hash,
            scored["sbar_assessed"],
            now,
        ),
    )

    write_audit_event(
        db,
        actor_user_id=evaluator_user_id or sess_owner or "system",
        institution_id=sess_inst,
        action="osce.evaluation_recorded",
        resource_type="osce_evaluation",
        resource_id=eval_id,
        outcome="success",
        metadata_json=canonical_json({
            "session_id": session_id,
            "station_id": resolved_station_id,
            "rubric_version": rubric_rec["rubric_version"],
            "rubric_hash": rubric_rec["rubric_hash"],
            "evidence_bundle_id": bundle["evidence_bundle_id"],
            "evidence_hash": bundle["evidence_hash"],
            "total_score": scored["total_score"],
            "pass_status": scored["pass_status"],
            "evaluator_role": evaluator_role,
        }),
    )
    db.commit()

    return {
        "evaluation_id": eval_id,
        "session_id": session_id,
        "institution_id": sess_inst,
        "station_id": resolved_station_id,
        "station_title": station_meta["title"],
        "specialty": station_meta["specialty"],
        "learner_name": learner_name,
        "evaluator_role": evaluator_role,
        "evaluator_user_id": evaluator_user_id,
        "evaluator_name": resolved_eval_name,
        "rubric_id": rubric_rec["rubric_id"],
        "rubric_version": rubric_rec["rubric_version"],
        "rubric_hash": rubric_rec["rubric_hash"],
        "rubric_validation_status": rubric_rec["validation_status"],
        "evidence_bundle_id": bundle["evidence_bundle_id"],
        "evidence_hash": bundle["evidence_hash"],
        "automated_total_score": scored["total_score"],
        "total_score": scored["total_score"],
        "max_score": scored["max_score"],
        "percentage": scored["percentage"],
        "pass_status": scored["pass_status"],
        "critical_fail": scored["critical_fail"],
        "critical_reasons": scored["critical_reasons"],
        "domain_scores": scored["domain_scores"],
        "evidence_timeline": scored["evidence_timeline"],
        "examiner_feedback": scored["examiner_feedback"],
        "sbar_assessed": bool(scored["sbar_assessed"]),
        "assessment_classification": "formative_learning_feedback",
        "feedback_tier": "formative_learning_feedback",
        "is_formal_assessment": False,
        "is_certified": False,
        "is_educator_reviewed": False,
        "is_clinical_competency_certification": False,
        "is_licensing_qualification": False,
        "non_certification_disclaimer": NON_CERTIFICATION_DISCLAIMER,
        "verification_hash": verif_hash,
        "created_at": now,
    }


def reproduce_osce_evaluation(db: sqlite3.Connection, evaluation_id: str) -> dict[str, Any]:
    """Reproduce an OSCE evaluation strictly from its frozen evidence bundle and pinned rubric version."""
    init_osce_schema(db)
    ev_row = db.execute("SELECT * FROM osce_evaluations WHERE evaluation_id=?", (evaluation_id,)).fetchone()
    if not ev_row:
        raise LookupError(f"OSCE evaluation '{evaluation_id}' not found.")

    bundle_id = ev_row["evidence_bundle_id"]
    rubric_ver = ev_row["rubric_version"] or DEFAULT_OSCE_RUBRIC_VERSION
    if not bundle_id:
        return {
            "evaluation_id": evaluation_id,
            "reproducible": False,
            "integrity_valid": False,
            "mismatch_reason": "Evaluation is missing a linked immutable evidence_bundle_id.",
        }

    eb_row = db.execute(
        "SELECT * FROM osce_evidence_bundles WHERE evidence_bundle_id=?",
        (bundle_id,),
    ).fetchone()
    if not eb_row:
        return {
            "evaluation_id": evaluation_id,
            "reproducible": False,
            "integrity_valid": False,
            "mismatch_reason": f"Frozen evidence bundle '{bundle_id}' is missing.",
        }

    # Verify evidence bundle SHA-256 digest (fail closed on tampering)
    try:
        evidence_payload = json.loads(eb_row["evidence_json"])
    except Exception:
        return {
            "evaluation_id": evaluation_id,
            "reproducible": False,
            "integrity_valid": False,
            "mismatch_reason": "Evidence bundle JSON is corrupted.",
        }

    recomputed_ev_hash = hashlib.sha256(canonical_json(evidence_payload).encode("utf-8")).hexdigest()
    if recomputed_ev_hash != eb_row["evidence_hash"] or (ev_row["evidence_hash"] and ev_row["evidence_hash"] != recomputed_ev_hash):
        return {
            "evaluation_id": evaluation_id,
            "reproducible": False,
            "integrity_valid": False,
            "evidence_bundle_id": bundle_id,
            "mismatch_reason": "Evidence bundle SHA-256 hash verification failed (tampering or corruption detected).",
        }

    # Verify pinned rubric SHA-256 digest (fail closed on tampering)
    try:
        rubric_rec = get_rubric_version(db, rubric_version=rubric_ver)
    except (LookupError, ValueError) as exc:
        return {
            "evaluation_id": evaluation_id,
            "reproducible": False,
            "integrity_valid": False,
            "rubric_version": rubric_ver,
            "mismatch_reason": str(exc),
        }

    if ev_row["rubric_hash"] and ev_row["rubric_hash"] != rubric_rec["rubric_hash"]:
        return {
            "evaluation_id": evaluation_id,
            "reproducible": False,
            "integrity_valid": False,
            "rubric_version": rubric_ver,
            "mismatch_reason": "Pinned rubric_hash on evaluation does not match immutable rubric version hash.",
        }

    case_id = (evidence_payload.get("session_meta") or {}).get("case_id") or ""
    _, station_meta = _resolve_station_meta(db, case_id=case_id, station_id=ev_row["station_id"])
    replayed = score_evidence_bundle(evidence_payload, rubric_rec["rubric"], station_meta=station_meta)

    stored_auto_total = ev_row["automated_total_score"] if ev_row["automated_total_score"] is not None else ev_row["total_score"]
    stored_auto_domains = json.loads(ev_row["automated_domain_scores_json"] or ev_row["domain_scores_json"])
    stored_auto_pass = ev_row["automated_pass_status"] or ev_row["pass_status"]

    scores_match = (
        abs(float(replayed["total_score"]) - float(stored_auto_total)) < 1e-6
        and replayed["pass_status"] == stored_auto_pass
        and bool(replayed["critical_fail"]) == bool(ev_row["critical_fail"])
        and [
            (d["domain_id"], float(d["score"]), float(d["max_score"]))
            for d in replayed["domain_scores"]
        ]
        == [
            (d["domain_id"], float(d["score"]), float(d["max_score"]))
            for d in stored_auto_domains
        ]
    )

    return {
        "evaluation_id": evaluation_id,
        "reproducible": scores_match,
        "integrity_valid": True,
        "rubric_version": rubric_rec["rubric_version"],
        "rubric_hash": rubric_rec["rubric_hash"],
        "rubric_validation_status": rubric_rec["validation_status"],
        "evidence_bundle_id": bundle_id,
        "evidence_hash": recomputed_ev_hash,
        "stored_automated_total_score": float(stored_auto_total),
        "reproduced_total_score": float(replayed["total_score"]),
        "stored_automated_pass_status": stored_auto_pass,
        "reproduced_pass_status": replayed["pass_status"],
        "stored_final_total_score": float(ev_row["total_score"]),
        "faculty_moderated": bool(ev_row["faculty_reviewer_user_id"] or ev_row["faculty_reviewer_name"]),
        "mismatch_reason": None if scores_match else "Reproduced score diverged from stored automated score.",
    }


def get_evaluation_evidence_review(
    db: sqlite3.Connection,
    *,
    evaluation_id: str,
    actor_institution_id: str | None,
    strict_tenant: bool = True,
) -> dict[str, Any]:
    """Allow authorized institutional educators to inspect the full frozen evidence and pinned rubric behind a score."""
    init_osce_schema(db)
    ev_row = db.execute("SELECT * FROM osce_evaluations WHERE evaluation_id=?", (evaluation_id,)).fetchone()
    if not ev_row:
        raise LookupError(f"OSCE evaluation '{evaluation_id}' not found.")

    sess_inst = ev_row["institution_id"]
    if strict_tenant and (not actor_institution_id or sess_inst != actor_institution_id):
        raise PermissionError("Cannot inspect assessment evidence from another institution.")

    ev_dict = _hydrate_evaluation_row(ev_row)
    bundle_dict = None
    if ev_row["evidence_bundle_id"]:
        eb = db.execute(
            "SELECT * FROM osce_evidence_bundles WHERE evidence_bundle_id=?",
            (ev_row["evidence_bundle_id"],),
        ).fetchone()
        if eb:
            bundle_dict = {
                "evidence_bundle_id": eb["evidence_bundle_id"],
                "session_id": eb["session_id"],
                "case_id": eb["case_id"],
                "case_version": eb["case_version"],
                "ledger_event_count": eb["ledger_event_count"],
                "ledger_head_hash": eb["ledger_head_hash"],
                "ledger_valid": bool(eb["ledger_valid"]),
                "evidence_hash": eb["evidence_hash"],
                "collected_by_user_id": eb["collected_by_user_id"],
                "collected_by_role": eb["collected_by_role"],
                "collected_at": eb["collected_at"],
                "evidence": json.loads(eb["evidence_json"]),
            }

    rubric_rec = get_rubric_version(db, rubric_version=ev_row["rubric_version"] or DEFAULT_OSCE_RUBRIC_VERSION)
    reproducibility = reproduce_osce_evaluation(db, evaluation_id)

    return {
        "evaluation": ev_dict,
        "evidence_bundle": bundle_dict,
        "rubric_version_snapshot": rubric_rec,
        "reproducibility": reproducibility,
        "is_clinical_competency_certification": False,
        "is_licensing_qualification": False,
        "non_certification_disclaimer": NON_CERTIFICATION_DISCLAIMER,
    }


def _hydrate_evaluation_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    d["domain_scores"] = json.loads(d["domain_scores_json"])
    d["critical_reasons"] = json.loads(d["critical_reasons_json"])
    d["evidence_timeline"] = json.loads(d["evidence_timeline_json"]) if d.get("evidence_timeline_json") else []
    if d.get("automated_domain_scores_json"):
        d["automated_domain_scores"] = json.loads(d["automated_domain_scores_json"])
    d["is_certified"] = bool(d.get("is_certified", 0))
    d["is_educator_reviewed"] = bool(d.get("faculty_reviewer_user_id") or d.get("faculty_reviewer_name") or d["is_certified"])
    d["critical_fail"] = bool(d.get("critical_fail", 0))
    d["sbar_assessed"] = bool(d.get("sbar_assessed", 0))
    d["assessment_classification"] = d.get("assessment_classification") or (
        "educator_reviewed_assessment" if d["is_educator_reviewed"] else "formative_learning_feedback"
    )
    d["feedback_tier"] = d.get("feedback_tier") or d["assessment_classification"]
    d["is_formal_assessment"] = bool(d["is_educator_reviewed"])
    d["is_clinical_competency_certification"] = False
    d["is_licensing_qualification"] = False
    d["non_certification_disclaimer"] = NON_CERTIFICATION_DISCLAIMER
    return d


def review_and_certify_evaluation(
    db: sqlite3.Connection,
    *,
    evaluation_id: str,
    faculty_user: dict[str, Any] | None = None,
    faculty_reviewer_name: str | None = None,
    faculty_notes: str,
    adjusted_scores: dict[str, float] | None = None,
    is_certified: bool = True,
    reviewer_qualification: str | None = None,
    actor_institution_id: str | None = None,
    strict_tenant: bool = False,
) -> dict[str, Any]:
    """Authorized educator review and score moderation over an OSCE evaluation (preserves original automated evidence/scores)."""
    init_osce_schema(db)
    user = faculty_user or {}
    if not user.get("user_id") or user.get("role") not in EDUCATOR_ROLES:
        raise PermissionError("Final educator review decisions require an authorized educator or clinical supervisor account.")

    row = db.execute("SELECT * FROM osce_evaluations WHERE evaluation_id=?", (evaluation_id,)).fetchone()
    if not row:
        raise ValueError(f"OSCE evaluation '{evaluation_id}' not found.")

    reviewer_user_id = str(user["user_id"])
    reviewer_name = faculty_reviewer_name or user.get("display_name") or "Faculty Reviewer"
    actor_inst = actor_institution_id or user.get("institution_id")
    sess_inst = row["institution_id"]

    if strict_tenant and (not actor_inst or sess_inst != actor_inst):
        raise ValueError(f"OSCE evaluation {evaluation_id} not found in your institution.")
    if sess_inst and actor_inst and sess_inst != actor_inst:
        raise ValueError("Cannot moderate an OSCE evaluation from another institution.")

    # Use pinned rubric thresholds rather than hardcoded constants
    rubric_ver = row["rubric_version"] or DEFAULT_OSCE_RUBRIC_VERSION
    try:
        rubric_def = get_rubric_version(db, rubric_version=rubric_ver)["rubric"]
    except Exception:
        rubric_def = DEFAULT_OSCE_RUBRIC_DEFINITION

    domain_scores = json.loads(row["domain_scores_json"])
    critical_fail = bool(row["critical_fail"])

    if adjusted_scores and isinstance(adjusted_scores, dict):
        for ds in domain_scores:
            did = ds["domain_id"]
            if did in adjusted_scores:
                new_score = max(0.0, min(float(ds["max_score"]), float(adjusted_scores[did])))
                ds["score"] = new_score
                ds["percentage"] = round((new_score / ds["max_score"]) * 100) if ds["max_score"] else 0

    raw_total = sum(float(ds["score"]) for ds in domain_scores)
    max_score = float(rubric_def.get("max_score", row["max_score"] or 100.0))
    pass_mark = float(rubric_def.get("pass_mark", 70.0))
    borderline_mark = float(rubric_def.get("borderline_mark", 60.0))
    critical_cap = float(rubric_def.get("critical_fail_cap", 45.0))

    if critical_fail:
        total_score = min(critical_cap, raw_total)
        percentage = round((total_score / max_score) * 100.0, 1)
        pass_status = "fail"
    else:
        total_score = raw_total
        percentage = round((total_score / max_score) * 100.0, 1)
        if percentage >= pass_mark:
            pass_status = "pass"
        elif percentage >= borderline_mark:
            pass_status = "borderline"
        else:
            pass_status = "fail"

    now = utc_now()
    qualification = reviewer_qualification or user.get("qualification") or "MBChB, MMed, Clinical Educator"
    classification = "educator_reviewed_assessment" if is_certified else "educator_moderated_formative"

    new_hash = compute_verification_hash(
        evaluation_id=evaluation_id,
        session_id=row["session_id"],
        learner_name=row["learner_name"] or "",
        station_id=row["station_id"],
        total_score=total_score,
        critical_fail=critical_fail,
        created_at=row["created_at"],
        is_certified=is_certified,
        faculty_reviewer_name=reviewer_name,
        rubric_version=rubric_ver,
        rubric_hash=row["rubric_hash"],
        evidence_bundle_id=row["evidence_bundle_id"],
        evidence_hash=row["evidence_hash"],
        evaluator_user_id=row["evaluator_user_id"],
        faculty_reviewer_user_id=reviewer_user_id,
    )

    # Preserve original automated_total_score & automated_domain_scores_json untouched!
    db.execute(
        """UPDATE osce_evaluations
           SET total_score=?, percentage=?, pass_status=?, domain_scores_json=?,
               faculty_reviewer_user_id=?, faculty_reviewer_name=?, faculty_notes=?,
               is_certified=?, certified_at=?, certifying_faculty_qualification=?,
               assessment_classification=?, feedback_tier=?, verification_hash=?
           WHERE evaluation_id=?""",
        (
            total_score,
            percentage,
            pass_status,
            json.dumps(domain_scores),
            reviewer_user_id,
            reviewer_name,
            faculty_notes.strip(),
            1 if is_certified else 0,
            now if is_certified else None,
            qualification,
            classification,
            classification,
            new_hash,
            evaluation_id,
        ),
    )

    write_audit_event(
        db,
        actor_user_id=reviewer_user_id,
        institution_id=actor_inst,
        action="osce.evaluation_reviewed" if is_certified else "osce.evaluation_moderated",
        resource_type="osce_evaluation",
        resource_id=evaluation_id,
        outcome="success",
        metadata_json=canonical_json({
            "rubric_version": rubric_ver,
            "evidence_bundle_id": row["evidence_bundle_id"],
            "automated_total_score": row["automated_total_score"],
            "moderated_total_score": total_score,
            "pass_status": pass_status,
            "is_educator_reviewed": True,
            "is_certified": is_certified,
            "reviewer_user_id": reviewer_user_id,
            "reviewer_name": reviewer_name,
            "is_clinical_competency_certification": False,
        }),
    )
    db.commit()

    updated = db.execute("SELECT * FROM osce_evaluations WHERE evaluation_id=?", (evaluation_id,)).fetchone()
    return _hydrate_evaluation_row(updated)


def generate_certified_portfolio_export(
    db: sqlite3.Connection,
    *,
    owner_user_id: str | None = None,
    learner_name: str | None = None,
    institution_id: str | None = None,
) -> dict[str, Any]:
    """Generate structured educational clinical simulation portfolio with tamper-evident SHA-256 digest and non-certification framing."""
    init_osce_schema(db)
    clauses: list[str] = []
    params: list[Any] = []
    if institution_id:
        clauses.append("institution_id = ?")
        params.append(institution_id)
    if owner_user_id:
        clauses.append("owner_user_id = ?")
        params.append(owner_user_id)
    elif learner_name:
        clauses.append("lower(learner_name) = lower(?)")
        params.append(learner_name)

    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    rows = db.execute(f"SELECT * FROM osce_evaluations {where} ORDER BY created_at DESC", params).fetchall()

    evaluations = [_hydrate_evaluation_row(r) for r in rows]

    total_encounters = len(evaluations)
    educator_reviewed_count = sum(1 for e in evaluations if e["is_certified"])
    formative_only_count = total_encounters - educator_reviewed_count
    passes = sum(1 for e in evaluations if e["pass_status"] == "pass")
    pass_rate = round((passes / total_encounters) * 100.0, 1) if total_encounters > 0 else 0.0
    avg_score = round(sum(e["percentage"] for e in evaluations) / total_encounters, 1) if total_encounters > 0 else 0.0

    domain_totals: dict[str, list[float]] = {
        "communication": [],
        "abcde_assessment": [],
        "diagnostic_justification": [],
        "acute_stabilization": [],
        "sbar_handover": [],
    }
    for e in evaluations:
        for ds in e["domain_scores"]:
            did = ds["domain_id"]
            if did in domain_totals:
                domain_totals[did].append(ds["percentage"])

    domain_mastery = [
        {
            "domain_id": did,
            "title": did.replace("_", " ").title(),
            "average_percentage": round(sum(scores) / len(scores), 1) if scores else 0.0,
            "evaluated_encounters": len(scores),
        }
        for did, scores in domain_totals.items()
    ]

    remediation_topics = []
    for dm in domain_mastery:
        if dm["evaluated_encounters"] > 0 and dm["average_percentage"] < 70.0:
            remediation_topics.append({
                "domain_id": dm["domain_id"],
                "competency": dm["title"],
                "current_mastery": f"{dm['average_percentage']}%",
                "recommended_focus": f"Targeted practice in {dm['title'].lower()} skills and procedural checklists.",
            })

    export_timestamp = utc_now()
    resolved_name = learner_name or (evaluations[0]["learner_name"] if evaluations else "Student")

    transcript_seed = f"{institution_id}|{owner_user_id}|{resolved_name}|{total_encounters}|{educator_reviewed_count}|{avg_score}|{export_timestamp}"
    transcript_digest = hashlib.sha256(transcript_seed.encode("utf-8")).hexdigest()

    return {
        "export_metadata": {
            "document_type": "Official Virtual Clinical Simulation Portfolio",
            "assessment_scope": "educational_simulation_only",
            "curriculum_version": "2.0.0",
            "institution_id": institution_id or "inst-central",
            "exported_at": export_timestamp,
            "transcript_verification_digest": transcript_digest,
            "verification_algorithm": "SHA-256",
            "is_clinical_competency_certification": False,
            "is_licensing_qualification": False,
            "non_certification_disclaimer": NON_CERTIFICATION_DISCLAIMER,
        },
        "student_profile": {
            "learner_name": resolved_name,
            "owner_user_id": owner_user_id,
            "total_encounters": total_encounters,
            "certified_encounters": educator_reviewed_count,
            "educator_reviewed_encounters": educator_reviewed_count,
            "formative_learning_encounters": formative_only_count,
            "overall_pass_rate": pass_rate,
            "cumulative_average_score": avg_score,
        },
        "domain_mastery_radar": domain_mastery,
        "remediation_topics": remediation_topics,
        "certified_evaluations": evaluations,
        "educator_reviewed_evaluations": [e for e in evaluations if e["is_educator_reviewed"]],
        "formative_learning_evaluations": [e for e in evaluations if not e["is_educator_reviewed"]],
    }
