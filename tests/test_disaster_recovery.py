"""Regression test suite for automated disaster recovery and backup restoration drill.

Part VIII Section 13 (Phase 9) of the Master Engineering Protocol.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from scripts.disaster_recovery_check import run_disaster_recovery_drill
from backend.identity import init_identity_schema, create_user
from backend.hospital_workflows import init_hospital_schema
from backend.enterprise import init_enterprise_schema, create_institution
from backend.encounter_ledger import init_encounter_ledger_schema, append_event
import backend.case_lifecycle as case_lifecycle
import backend.main as main


from tests.test_case_lifecycle import _valid_factory_case


def test_disaster_recovery_drill_full_8_step_lifecycle(tmp_path: Path) -> None:
    source_db = tmp_path / "live_hospital.db"
    work_dir = tmp_path / "dr_work"
    work_dir.mkdir(parents=True, exist_ok=True)

    # Populate a rich live clinical database
    conn = sqlite3.connect(source_db)
    conn.row_factory = sqlite3.Row
    init_identity_schema(conn)
    init_hospital_schema(conn, {})
    init_enterprise_schema(conn)
    init_encounter_ledger_schema(conn)
    case_lifecycle.init_case_lifecycle_schema(conn)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sessions(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            learner TEXT,
            case_id TEXT,
            mode TEXT,
            exam_id TEXT,
            created_at TEXT,
            status TEXT DEFAULT 'active',
            events TEXT DEFAULT '[]',
            report TEXT,
            session_token_hash TEXT,
            owner_user_id TEXT,
            case_version TEXT,
            rubric_version TEXT,
            institution_id TEXT,
            current_department TEXT DEFAULT 'resus',
            current_room TEXT DEFAULT 'bay_04'
        );
        CREATE TABLE IF NOT EXISTS approved_cases(case_id TEXT PRIMARY KEY, version TEXT, payload TEXT, approved_by TEXT, approved_at TEXT, institution_id TEXT);
        CREATE TABLE IF NOT EXISTS case_versions(case_id TEXT NOT NULL, version TEXT NOT NULL, payload TEXT NOT NULL, approved_by TEXT, approved_by_user_id TEXT, approved_at TEXT NOT NULL, change_note TEXT NOT NULL DEFAULT '', content_hash TEXT NOT NULL DEFAULT '', institution_id TEXT, PRIMARY KEY(case_id,version));
        CREATE TABLE IF NOT EXISTS rubric_versions(case_id TEXT NOT NULL, case_version TEXT NOT NULL, rubric_version TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL, content_hash TEXT NOT NULL DEFAULT '', PRIMARY KEY(case_id,case_version,rubric_version));
        """
    )

    # 1. Create tenant and users
    create_institution(conn, name="Kigali Teaching Hospital (CHUK)", institution_id="inst-rw-01")
    u_author = create_user(conn, email="author@chuk.rw", password="Password123!", display_name="Dr. Author", role="educator", institution_id="inst-rw-01")
    u_reviewer = create_user(conn, email="reviewer@chuk.rw", password="Password123!", display_name="Dr. Reviewer", role="clinical_supervisor", institution_id="inst-rw-01")

    # 2. Create and publish a case with separation of duties
    raw_case = _valid_factory_case("case-dr-001")
    author_actor = {"user_id": u_author, "display_name": "Dr. Author", "role": "educator", "institution_id": "inst-rw-01"}
    reviewer_actor = {"user_id": u_reviewer, "display_name": "Dr. Reviewer", "role": "clinical_supervisor", "institution_id": "inst-rw-01"}

    case_lifecycle.author_case_draft(conn, actor=author_actor, case_payload=raw_case, change_notes="Initial authoring")
    case_lifecycle.submit_for_clinical_review(conn, actor=author_actor, case_id="case-dr-001", submission_notes="Ready for faculty review")
    case_lifecycle.clinical_review_decision(
        conn,
        actor=reviewer_actor,
        case_id="case-dr-001",
        decision="approve",
        reviewer_qualification="Senior Pulmonologist, MD, MMed, FRCP",
        review_notes="Meets clinical gold standards and resuscitation guidelines.",
        review_expiry_date="2027-11-22",
    )
    case_lifecycle.publish_case(
        conn,
        actor=reviewer_actor,
        case_id="case-dr-001",
        publication_notes="Published for Year 4 clinical rotation",
        next_version_fn=main.next_case_version,
        rubric_def_fn=main.rubric_definition,
        rubric_version="1.0.0",
    )

    # 3. Create a session with encounter ledger events
    conn.execute(
        """INSERT INTO sessions (id, learner, case_id, mode, status, institution_id, created_at, events)
           VALUES (101, 'Learner Mugisha', 'case-dr-001', 'practice', 'active', 'inst-rw-01', datetime('now'), '[]')"""
    )
    conn.commit()

    append_event(conn, 101, {"type": "triage", "acuity": "red", "notes": "Severe respiratory distress"}, actor_user_id="doc-1", actor_role="doctor", department="resus")
    append_event(conn, 101, {"type": "vitals", "hr": 124, "spo2": 88, "rr": 32}, actor_user_id="doc-1", actor_role="doctor", department="resus")
    append_event(conn, 101, {"type": "intervention", "action": "oxygen", "flow_rate": 15.0}, actor_user_id="doc-1", actor_role="doctor", department="resus")
    conn.commit()
    conn.close()

    # Run the comprehensive 8-step disaster recovery drill
    report = run_disaster_recovery_drill(source_db, work_dir)

    assert report["passed"] is True
    assert len(report["steps"]) == 8

    step_names = [s["name"] for s in report["steps"]]
    assert step_names == [
        "source_db_validation",
        "online_hot_backup",
        "restoration_integrity_check",
        "cryptographic_audit_chain_verification",
        "multi_tenant_state_verification",
        "encounter_event_ledger_verification",
        "case_lifecycle_and_pinning_verification",
        "historical_ownership_quarantine_verification",
    ]

    # Verify step details
    assert report["steps"][1]["backup_sha256"] is not None
    assert report["steps"][2]["integrity_check"] == "ok"
    assert report["steps"][2]["foreign_key_violations"] == 0
    assert report["steps"][3]["chain_valid"] is True
    assert report["steps"][4]["retained_institutions"] >= 1
    assert report["steps"][5]["verified_session_ledgers"] >= 1
    assert report["steps"][5]["total_ledger_events"] >= 3
    assert report["steps"][6]["verified_approved_published"] >= 1
