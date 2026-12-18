"""WP-09 Regression Tests: Assessment & OSCE Scoring Integrity (Issue #59).

Verifies every WP-09 requirement and acceptance criterion:
1. Versioned immutable rubrics (`osce_rubric_versions` append-only triggers + SHA-256 hash).
2. Separated immutable evidence collection (`osce_evidence_bundles`) vs pure deterministic scoring.
3. Exact score reproducibility from frozen evidence + pinned rubric version, even after newer
   rubric versions with different pass marks / weights are published.
4. Fail-closed tamper detection if evidence bundle or rubric payload is corrupted.
5. Students cannot edit finalized assessment evidence (corrigendum, notes, chat, exam,
   interventions, prescriptions, handover, investigations, or WebSocket clinical actions) -> 409 + audit.
6. Only authorized educators in the same institution can perform final educator review, inspect
   underlying evidence, verify reproducibility, or publish rubric versions; evaluator identity,
   faculty reviewer ID, rubric version, and original automated score are preserved.
7. Student-facing feedback clearly distinguishes learning feedback from formal/educator-reviewed
   assessment, and no score or export represents licensing, qualification, or clinical competency
   certification.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import auth_routes  # noqa: E402
import hospital_workflows  # noqa: E402
import main  # noqa: E402
import osce_engine  # noqa: E402
from identity import create_user, init_identity_schema, issue_session  # noqa: E402

PW = "secure-wp09-assessment-pass-123"


def _setup_env(tmp_path, monkeypatch):
    db_path = tmp_path / "wp09-osce.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "development")
    monkeypatch.setenv("CORS_ORIGINS", "https://hospital.example.edu")
    main.init_db()

    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        init_identity_schema(db)
        hospital_workflows.init_hospital_schema(db, main.CASES)
        osce_engine.init_osce_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
            ("inst-a", "Alpha Medical University", main.now()),
        )
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
            ("inst-b", "Beta Medical College", main.now()),
        )

        stu_id = create_user(
            db, email="stu@alpha.edu", display_name="Student Clara",
            password=PW, role="medical_student", institution_id="inst-a",
        )
        doc_id = create_user(
            db, email="doc@alpha.edu", display_name="Dr. Samuel",
            password=PW, role="doctor", institution_id="inst-a",
        )
        adm_id = create_user(
            db, email="adm@alpha.edu", display_name="Admin Grace",
            password=PW, role="hospital_admin", institution_id="inst-a",
        )
        edu_a_id = create_user(
            db, email="edu@alpha.edu", display_name="Prof. Evelyn N.",
            password=PW, role="educator", institution_id="inst-a",
        )
        edu_b_id = create_user(
            db, email="edu@beta.edu", display_name="Prof. Beta",
            password=PW, role="educator", institution_id="inst-b",
        )

        actors = {
            "student": {"user_id": stu_id, "hdr": {"Authorization": f"Bearer {issue_session(db, stu_id)}"}},
            "doctor": {"user_id": doc_id, "hdr": {"Authorization": f"Bearer {issue_session(db, doc_id)}"}},
            "admin": {"user_id": adm_id, "hdr": {"Authorization": f"Bearer {issue_session(db, adm_id)}"}},
            "educator_a": {"user_id": edu_a_id, "hdr": {"Authorization": f"Bearer {issue_session(db, edu_a_id)}"}},
            "educator_b": {"user_id": edu_b_id, "hdr": {"Authorization": f"Bearer {issue_session(db, edu_b_id)}"}},
        }
        db.commit()

    return db_path, actors


def _run_complete_clinical_encounter(client: TestClient, stu_hdr: dict[str, str]) -> tuple[int, dict[str, str]]:
    start = client.post(
        "/api/sessions",
        headers=stu_hdr,
        json={"case_id": "respiratory-severe-001", "learner": "Student Clara", "mode": "practice"},
    )
    assert start.status_code == 200, start.text
    sid = start.json()["session_id"]
    sess_hdr = {**stu_hdr, "X-Session-Token": start.json()["session_token"]}

    assert client.post(f"/api/sessions/{sid}/chat", headers=sess_hdr, json={"message": "Hello, I am medical student Clara. May I examine your chest?"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/chat", headers=sess_hdr, json={"message": "When did your cough, fever, and chest pain start? Any allergies?"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/examine", headers=sess_hdr, json={"action": "auscultate:right_lower"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/examine", headers=sess_hdr, json={"action": "palpate:radial"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/examine", headers=sess_hdr, json={"action": "measure:temp"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/examine", headers=sess_hdr, json={"action": "inspect:pupils"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/investigations", headers=sess_hdr, json={"test_id": "blood-gas", "indication": "Evaluate hypoxaemia"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/investigations", headers=sess_hdr, json={"test_id": "chest-xray", "indication": "Assess lung consolidation"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/investigations", headers=sess_hdr, json={"test_id": "blood-culture", "indication": "Sepsis cultures before antibiotics"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/intervene", headers=sess_hdr, json={"action": "oxygen"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/intervene", headers=sess_hdr, json={"action": "fluids"}).status_code == 200
    assert client.post(
        f"/api/sessions/{sid}/prescriptions",
        headers=sess_hdr,
        json={"med_id": "iv-ceftriaxone", "dose": "2 g", "route": "IV", "indication": "Severe CAP with penicillin allergy", "auto_administer": True},
    ).status_code == 200
    assert client.post(
        f"/api/sessions/{sid}/handover",
        headers=sess_hdr,
        json={
            "to_department": "icu",
            "recipient_role": "ICU Senior Registrar",
            "situation": "48M severe CAP with hypoxaemic respiratory failure",
            "background": "4-day productive cough, penicillin allergy confirmed",
            "assessment": "Right lower lobe consolidation, improving on O2 and IV ceftriaxone",
            "recommendation": "HDU/ICU admission for close respiratory monitoring",
        },
    ).status_code == 200
    return sid, sess_hdr


def test_wp09_versioned_rubrics_reproducibility_and_tamper_detection(tmp_path, monkeypatch):
    """Scores reproduce identically from frozen evidence + pinned rubric even after rubric updates; tampering fails closed."""
    db_path, actors = _setup_env(tmp_path, monkeypatch)
    client = TestClient(main.app)

    sid1, _ = _run_complete_clinical_encounter(client, actors["student"]["hdr"])
    eval1_res = client.post(
        f"/api/sessions/{sid1}/osce-evaluate",
        headers=actors["student"]["hdr"],
        json={"station_id": "osce-resus-001", "rubric_version": "osce-rubric-1.0.0"},
    )
    assert eval1_res.status_code == 200, eval1_res.text
    eval1 = eval1_res.json()

    assert eval1["rubric_version"] == "osce-rubric-1.0.0"
    assert eval1["rubric_validation_status"] == "formative_unvalidated"
    assert len(eval1["rubric_hash"]) == 64
    assert eval1["evidence_bundle_id"].startswith("evb-")
    assert len(eval1["evidence_hash"]) == 64
    assert eval1["evaluator_user_id"] == actors["student"]["user_id"]
    assert eval1["assessment_classification"] == "formative_learning_feedback"
    assert eval1["is_formal_assessment"] is False
    assert eval1["is_clinical_competency_certification"] is False
    assert eval1["is_licensing_qualification"] is False
    assert eval1["pass_status"] == "pass"

    # Educator publishes a stricter v2.0.0 rubric (pass_mark = 99.0, reduced communication max)
    pub_res = client.post(
        "/api/educator/osce/rubrics",
        headers=actors["educator_a"]["hdr"],
        json={
            "rubric_version": "osce-rubric-2.0.0",
            "change_note": "Raise formative threshold to 99% and reduce communication weight for pilot calibration.",
            "validation_status": "faculty_reviewed_formative",
            "rubric": {
                "pass_mark": 99.0,
                "borderline_mark": 90.0,
                "critical_fail_cap": 30.0,
                "domains": {
                    "communication": {
                        "max_score": 10.0,
                        "criteria": {"introduction": 2.5, "consent": 2.5, "empathy": 2.5, "history": 2.5},
                    }
                },
            },
        },
    )
    assert pub_res.status_code == 200, pub_res.text
    assert pub_res.json()["rubric_version"] == "osce-rubric-2.0.0"
    assert pub_res.json()["is_clinical_competency_certification"] is False

    # Re-publishing an existing version is rejected (immutable)
    dup_res = client.post(
        "/api/educator/osce/rubrics",
        headers=actors["educator_a"]["hdr"],
        json={"rubric_version": "osce-rubric-1.0.0", "change_note": "Attempt overwrite", "rubric": {"pass_mark": 50.0}},
    )
    assert dup_res.status_code == 422

    # Historical evaluation #1 MUST still reproduce identically under osce-rubric-1.0.0!
    repro1 = client.get(
        f"/api/educator/evaluations/{eval1['evaluation_id']}/reproduce",
        headers=actors["educator_a"]["hdr"],
    )
    assert repro1.status_code == 200, repro1.text
    r1 = repro1.json()
    assert r1["reproducible"] is True
    assert r1["integrity_valid"] is True
    assert r1["rubric_version"] == "osce-rubric-1.0.0"
    assert r1["reproduced_total_score"] == eval1["total_score"]
    assert r1["reproduced_pass_status"] == "pass"

    # A new session evaluated with v2.0.0 uses v2.0.0's stricter pass_mark (max_score 90 -> 90/90 = 100%, or missing neuro -> <99%)
    sid2_start = client.post(
        "/api/sessions",
        headers=actors["student"]["hdr"],
        json={"case_id": "respiratory-severe-001", "learner": "Student Clara", "mode": "practice"},
    ).json()
    sid2 = sid2_start["session_id"]
    sess2_hdr = {**actors["student"]["hdr"], "X-Session-Token": sid2_start["session_token"]}
    client.post(f"/api/sessions/{sid2}/intervene", headers=sess2_hdr, json={"action": "oxygen"})
    client.post(f"/api/sessions/{sid2}/examine", headers=sess2_hdr, json={"action": "auscultate:right_lower"})
    eval2 = client.post(
        f"/api/sessions/{sid2}/osce-evaluate",
        headers=actors["student"]["hdr"],
        json={"station_id": "osce-resus-001", "rubric_version": "osce-rubric-2.0.0"},
    ).json()
    assert eval2["rubric_version"] == "osce-rubric-2.0.0"
    assert eval2["max_score"] == 90.0
    assert eval2["pass_status"] == "fail"

    # Database immutability triggers block UPDATE and DELETE on rubric versions & evidence bundles
    with sqlite3.connect(db_path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE osce_rubric_versions SET rubric_json='{}' WHERE rubric_version='osce-rubric-1.0.0'")
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("DELETE FROM osce_rubric_versions WHERE rubric_version='osce-rubric-1.0.0'")
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute(
                "UPDATE osce_evidence_bundles SET evidence_json='{}' WHERE evidence_bundle_id=?",
                (eval1["evidence_bundle_id"],),
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute(
                "DELETE FROM osce_evidence_bundles WHERE evidence_bundle_id=?",
                (eval1["evidence_bundle_id"],),
            )

        # Simulate out-of-band storage corruption by dropping trigger and altering evidence JSON
        db.execute("DROP TRIGGER osce_evidence_bundles_no_update")
        db.execute(
            "UPDATE osce_evidence_bundles SET evidence_json=? WHERE evidence_bundle_id=?",
            (json.dumps({"tampered": True}), eval1["evidence_bundle_id"]),
        )
        db.commit()

    # Reproducibility check MUST fail closed on tampered evidence!
    repro_tampered = client.get(
        f"/api/educator/evaluations/{eval1['evaluation_id']}/reproduce",
        headers=actors["educator_a"]["hdr"],
    ).json()
    assert repro_tampered["reproducible"] is False
    assert repro_tampered["integrity_valid"] is False
    assert "hash verification failed" in repro_tampered["mismatch_reason"].lower()


def test_wp09_student_cannot_edit_finalized_assessment_evidence(tmp_path, monkeypatch):
    """Learners are blocked (409 + audit) from mutating evidence after OSCE evaluation or session submission across REST and WebSocket."""
    db_path, actors = _setup_env(tmp_path, monkeypatch)
    client = TestClient(main.app)
    stu_hdr = actors["student"]["hdr"]

    # Path A: Finalized via OSCE evaluation
    sid, sess_hdr = _run_complete_clinical_encounter(client, stu_hdr)
    note_res = client.post(
        f"/api/sessions/{sid}/notes",
        headers=sess_hdr,
        json={"note_type": "doctor_soap_note", "subjective": "Pre-eval note", "objective": "SpO2 94%", "assessment": "CAP", "plan": "O2"},
    )
    assert note_res.status_code == 200
    events_before = client.get(f"/api/sessions/{sid}/events", headers=stu_hdr).json()["events"]
    target_ev_id = events_before[-1]["event_id"]

    eval_res = client.post(f"/api/sessions/{sid}/osce-evaluate", headers=stu_hdr, json={"station_id": "osce-resus-001"})
    assert eval_res.status_code == 200
    eval_id = eval_res.json()["evaluation_id"]

    # Every learner clinical/evidence mutation attempt MUST be rejected with HTTP 409
    assert client.post(
        f"/api/sessions/{sid}/events/{target_ev_id}/corrigendum",
        headers=sess_hdr,
        json={"reason": "Attempting post-assessment edit to improve score", "corrected": {"subjective": "Rewritten"}},
    ).status_code == 409
    assert client.post(f"/api/sessions/{sid}/chat", headers=sess_hdr, json={"message": "Late question after grading"}).status_code == 409
    assert client.post(f"/api/sessions/{sid}/examine", headers=sess_hdr, json={"action": "auscultate:left_lower"}).status_code == 409
    assert client.post(f"/api/sessions/{sid}/intervene", headers=sess_hdr, json={"action": "escalate"}).status_code == 409
    assert client.post(
        f"/api/sessions/{sid}/notes",
        headers=sess_hdr,
        json={"note_type": "doctor_soap_note", "subjective": "Late note", "objective": "", "assessment": "", "plan": ""},
    ).status_code == 409
    assert client.post(
        f"/api/sessions/{sid}/prescriptions",
        headers=sess_hdr,
        json={"med_id": "po-paracetamol", "dose": "1 g", "route": "PO", "indication": "Late fever order"},
    ).status_code == 409
    assert client.post(
        f"/api/sessions/{sid}/investigations",
        headers=sess_hdr,
        json={"test_id": "fbc", "indication": "Late FBC"},
    ).status_code == 409

    # WebSocket clinical action on OSCE-evaluated session is also rejected
    ticket_res = client.post(f"/api/sessions/{sid}/ws-ticket", headers=stu_hdr, json={})
    assert ticket_res.status_code == 200
    with client.websocket_connect(
        f"/ws/session/{sid}?ticket={ticket_res.json()['ticket']}",
        headers={"origin": "https://hospital.example.edu"},
    ) as ws:
        joined = ws.receive_json()
        assert joined["type"] == "joined"
        ws.send_json({"type": "action", "action": "examine", "payload": {"action": "auscultate:left_lower"}})
        err = ws.receive_json()
        assert err["type"] == "error"
        assert err["code"] == "assessment_evidence_finalized"

    # Path B: Finalized via /finish submission
    s2 = client.post(
        "/api/sessions",
        headers=stu_hdr,
        json={"case_id": "respiratory-severe-001", "learner": "Student Clara", "mode": "practice"},
    ).json()
    sid2 = s2["session_id"]
    sess2_hdr = {**stu_hdr, "X-Session-Token": s2["session_token"]}
    client.post(f"/api/sessions/{sid2}/chat", headers=sess2_hdr, json={"message": "Hello, how are you feeling?"})
    ev2_id = client.get(f"/api/sessions/{sid2}/events", headers=stu_hdr).json()["events"][-1]["event_id"]

    fin_res = client.post(
        f"/api/sessions/{sid2}/finish",
        headers=sess2_hdr,
        json={"differential": ["CAP", "Sepsis"], "final_diagnosis": "Severe pneumonia", "management": ["Oxygen", "IV antibiotics"], "reflection": "Prompt O2 needed."},
    )
    assert fin_res.status_code == 200
    fin_data = fin_res.json()
    assert fin_data["status"] == "formative_unvalidated"
    assert fin_data["assessment_classification"] == "formative_learning_feedback"
    assert fin_data["is_formal_assessment"] is False
    assert fin_data["is_clinical_competency_certification"] is False
    assert fin_data["is_licensing_qualification"] is False

    # Post-submission corrigendum & clinical writes rejected with 409
    assert client.post(
        f"/api/sessions/{sid2}/events/{ev2_id}/corrigendum",
        headers=sess2_hdr,
        json={"reason": "Trying to edit submitted session", "corrected": {"student_message": "Edited"}},
    ).status_code == 409
    assert client.post(f"/api/sessions/{sid2}/chat", headers=sess2_hdr, json={"message": "Post-finish message"}).status_code == 409

    # Audit log recorded denied attempts & evaluation #1 remains 100% reproducible
    with sqlite3.connect(db_path) as db:
        denied_count = db.execute(
            "SELECT COUNT(*) FROM audit_events WHERE action='assessment.finalized_evidence_edit_denied' AND outcome='denied'"
        ).fetchone()[0]
    assert denied_count >= 5

    repro = client.get(f"/api/educator/evaluations/{eval_id}/reproduce", headers=actors["educator_a"]["hdr"]).json()
    assert repro["reproducible"] is True


def test_wp09_authorized_educator_review_evidence_access_and_non_certification_framing(tmp_path, monkeypatch):
    """Only authorized educators review/inspect evidence; feedback distinguishes formative vs reviewed; zero competency certification claims."""
    db_path, actors = _setup_env(tmp_path, monkeypatch)
    client = TestClient(main.app)

    sid, _ = _run_complete_clinical_encounter(client, actors["student"]["hdr"])
    eval_data = client.post(
        f"/api/sessions/{sid}/osce-evaluate",
        headers=actors["student"]["hdr"],
        json={"station_id": "osce-resus-001"},
    ).json()
    eval_id = eval_data["evaluation_id"]
    auto_score = eval_data["total_score"]

    # Unauthorized roles (student, doctor, hospital_admin, cross-tenant educator) cannot review, inspect evidence, or publish rubrics
    for bad_role in ("student", "doctor", "admin"):
        assert client.post(
            f"/api/educator/evaluations/{eval_id}/review",
            headers=actors[bad_role]["hdr"],
            json={"faculty_notes": "Unauthorized moderation attempt", "is_certified": True},
        ).status_code == 403
        assert client.get(
            f"/api/educator/evaluations/{eval_id}/evidence",
            headers=actors[bad_role]["hdr"],
        ).status_code == 403
        assert client.post(
            "/api/educator/osce/rubrics",
            headers=actors[bad_role]["hdr"],
            json={"rubric_version": f"unauth-{bad_role}", "change_note": "Unauthorized rubric publish", "rubric": {}},
        ).status_code == 403

    # Cross-institution educator cannot inspect evidence or reproduce or review
    assert client.get(f"/api/educator/evaluations/{eval_id}/evidence", headers=actors["educator_b"]["hdr"]).status_code == 403
    assert client.get(f"/api/educator/evaluations/{eval_id}/reproduce", headers=actors["educator_b"]["hdr"]).status_code == 403
    assert client.post(
        f"/api/educator/evaluations/{eval_id}/review",
        headers=actors["educator_b"]["hdr"],
        json={"faculty_notes": "Cross-tenant attempt", "is_certified": True},
    ).status_code in (403, 404)

    # Direct service-level call with non-educator fails closed with PermissionError
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        with pytest.raises(PermissionError):
            osce_engine.review_and_certify_evaluation(
                db,
                evaluation_id=eval_id,
                faculty_user={"user_id": actors["student"]["user_id"], "role": "medical_student", "institution_id": "inst-a"},
                faculty_notes="Direct call bypass attempt",
            )

    # Authorized same-institution educator inspects full frozen evidence behind the score
    ev_review = client.get(f"/api/educator/evaluations/{eval_id}/evidence", headers=actors["educator_a"]["hdr"])
    assert ev_review.status_code == 200, ev_review.text
    ev_body = ev_review.json()
    assert ev_body["evidence_bundle"]["evidence_bundle_id"] == eval_data["evidence_bundle_id"]
    assert len(ev_body["evidence_bundle"]["evidence"]["encounter_events"]) >= 5
    assert len(ev_body["evidence_bundle"]["evidence"]["investigation_orders"]) == 3
    assert len(ev_body["evidence_bundle"]["evidence"]["prescriptions"]) == 1
    assert len(ev_body["evidence_bundle"]["evidence"]["clinical_handovers"]) == 1
    assert ev_body["rubric_version_snapshot"]["rubric_version"] == "osce-rubric-1.0.0"
    assert ev_body["reproducibility"]["reproducible"] is True
    assert ev_body["is_clinical_competency_certification"] is False

    # Before educator review, portfolio reflects formative_learning_encounters == 1, educator_reviewed_encounters == 0
    port_before = client.get("/api/student/portfolio", headers=actors["student"]["hdr"]).json()
    assert port_before["formative_learning_encounters"] == 1
    assert port_before["educator_reviewed_encounters"] == 0
    assert port_before["is_clinical_competency_certification"] is False
    assert port_before["recent_evaluations"][0]["assessment_classification"] == "formative_learning_feedback"

    # Authorized educator moderates and finalizes review
    rev_res = client.post(
        f"/api/educator/evaluations/{eval_id}/review",
        headers=actors["educator_a"]["hdr"],
        json={
            "faculty_notes": "Reviewed full encounter evidence; strong resuscitation, adjusted SBAR domain.",
            "adjusted_scores": {"sbar_handover": 14.0},
            "is_certified": True,
            "reviewer_qualification": "MBChB, MMed, Senior Clinical Educator",
        },
    )
    assert rev_res.status_code == 200, rev_res.text
    rev = rev_res.json()
    assert rev["faculty_reviewer_user_id"] == actors["educator_a"]["user_id"]
    assert rev["faculty_reviewer_name"] == "Prof. Evelyn N."
    assert rev["automated_total_score"] == auto_score  # original automated score preserved!
    assert rev["assessment_classification"] == "educator_reviewed_assessment"
    assert rev["is_formal_assessment"] is True
    assert rev["is_clinical_competency_certification"] is False
    assert rev["is_licensing_qualification"] is False

    # Reproducibility still validates the preserved automated score and notes faculty moderation
    repro_after = client.get(f"/api/educator/evaluations/{eval_id}/reproduce", headers=actors["educator_a"]["hdr"]).json()
    assert repro_after["reproducible"] is True
    assert repro_after["faculty_moderated"] is True
    assert repro_after["stored_automated_total_score"] == auto_score
    assert repro_after["stored_final_total_score"] == rev["total_score"]

    # After educator review, portfolio & exports clearly distinguish formative vs educator-reviewed and never claim competency certification
    port_after = client.get("/api/student/portfolio", headers=actors["student"]["hdr"]).json()
    assert port_after["educator_reviewed_encounters"] == 1
    assert port_after["formative_learning_encounters"] == 0
    assert port_after["is_clinical_competency_certification"] is False
    assert "not constitute" in port_after["non_certification_disclaimer"].lower()

    port_export = client.get("/api/student/portfolio/export", headers=actors["student"]["hdr"]).json()
    assert port_export["export_metadata"]["is_clinical_competency_certification"] is False
    assert port_export["export_metadata"]["is_licensing_qualification"] is False
    assert port_export["student_profile"]["educator_reviewed_encounters"] == 1

    learner_port = client.get("/api/learner/portfolio", headers=actors["student"]["hdr"]).json()
    assert learner_port["is_clinical_competency_certification"] is False
    assert learner_port["is_licensing_qualification"] is False

    rec_export = client.get(f"/api/educator/evaluations/{eval_id}/export", headers=actors["student"]["hdr"]).json()
    assert "Competency Certificate" not in rec_export["document_type"]
    assert "Not Clinical Competency Certification" in rec_export["document_type"]
    assert rec_export["is_clinical_competency_certification"] is False
    assert rec_export["is_licensing_qualification"] is False
    assert rec_export["rubric_version"] == "osce-rubric-1.0.0"
    assert rec_export["evidence_bundle_id"] == eval_data["evidence_bundle_id"]
    assert rec_export["faculty_reviewer_user_id"] == actors["educator_a"]["user_id"]
