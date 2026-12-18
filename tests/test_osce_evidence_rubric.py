"""Phase 6 Comprehensive Integration Test Suite: OSCE & Educator Platform.

Part VIII Section 10 of the Bestie Virtual Teaching Hospital Protocol.
Resolves Technical Debt TD-05 by testing:
1. Evidence-based 5-domain rubric grading over the append-only ledger (encounter_events).
2. Decoupled critical safety rules (contraindicated medication, uncorrected hypoxaemia,
   inappropriate shock, unsafe transport, premature discharge) capping scores at <= 45% and failing.
3. Faculty review, domain score moderation, cryptographic SHA-256 verification hash,
   and official certification stamps.
4. Institutional tenant isolation: educators cannot review or certify evaluations across institutions.
5. Cohort analytics and student portfolio competency radar across 5 domains.
6. Certified academic portfolio export (GET /api/student/portfolio/export) and certified
   evaluation certificate export (GET /api/educator/evaluations/{id}/export).
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import auth_routes
import encounter_ledger
import hospital_workflows
import main
import osce_engine
from identity import create_user, init_identity_schema, issue_session


def setup_osce_db(tmp_path, monkeypatch, env="development"):
    db_path = tmp_path / "osce-p6.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", env)
    monkeypatch.setenv("CORS_ORIGINS", "https://hospital.example.edu")
    main.init_db()
    return db_path


def seed_osce_actors(db_path: Path) -> dict[str, dict[str, str]]:
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        init_identity_schema(db)
        hospital_workflows.init_hospital_schema(db, main.CASES)
        osce_engine.init_osce_schema(db)

        # Institutions
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
            ("inst-central", "Central Teaching Hospital", main.now()),
        )
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id, name, created_at) VALUES(?,?,?)",
            ("inst-regional", "Regional Medical Center", main.now()),
        )

        # Student 1 (Central)
        s1_id = create_user(
            db,
            email="student1@central.hospital.edu",
            display_name="Student Jane Doe",
            password="secure-student-password",
            role="medical_student",
            institution_id="inst-central",
        )

        # Student 2 (Central)
        s2_id = create_user(
            db,
            email="student2@central.hospital.edu",
            display_name="Student John Smith",
            password="secure-student-password",
            role="medical_student",
            institution_id="inst-central",
        )

        # Educator (Central)
        ed_id = create_user(
            db,
            email="prof.mugisha@central.hospital.edu",
            display_name="Prof. David Mugisha",
            password="secure-educator-password",
            role="educator",
            institution_id="inst-central",
        )

        # Educator (Regional)
        ed_reg_id = create_user(
            db,
            email="dr.uwase@regional.hospital.edu",
            display_name="Dr. Aline Uwase",
            password="secure-educator-password",
            role="educator",
            institution_id="inst-regional",
        )

        # Issue sessions
        s1_tok = issue_session(db, s1_id)
        s2_tok = issue_session(db, s2_id)
        ed_tok = issue_session(db, ed_id)
        ed_reg_tok = issue_session(db, ed_reg_id)

        db.commit()

        return {
            "student1": {"user_id": s1_id, "token": s1_tok, "name": "Student Jane Doe", "inst": "inst-central"},
            "student2": {"user_id": s2_id, "token": s2_tok, "name": "Student John Smith", "inst": "inst-central"},
            "educator": {"user_id": ed_id, "token": ed_tok, "name": "Prof. David Mugisha", "inst": "inst-central"},
            "educator_regional": {"user_id": ed_reg_id, "token": ed_reg_tok, "name": "Dr. Aline Uwase", "inst": "inst-regional"},
        }


def test_osce_stations_catalogue_and_retrieval(tmp_path, monkeypatch):
    """Test station catalogue listing and retrieval with rubrics and checklists."""
    db_path = setup_osce_db(tmp_path, monkeypatch)
    actors = seed_osce_actors(db_path)
    client = TestClient(main.app)

    # Student requests stations
    res = client.get("/api/osce/stations", headers={"Authorization": f"Bearer {actors['student1']['token']}"})
    assert res.status_code == 200, res.text
    data = res.json()
    assert "stations" in data
    assert len(data["stations"]) >= 4

    station_ids = [s["station_id"] for s in data["stations"]]
    assert "osce-resus-001" in station_ids

    # Specific station details
    st_res = client.get("/api/osce/stations/osce-resus-001", headers={"Authorization": f"Bearer {actors['student1']['token']}"})
    assert st_res.status_code == 200
    st_data = st_res.json()
    assert st_data["station_id"] == "osce-resus-001"
    assert st_data["pass_mark"] >= 70.0
    assert "candidate_instructions" in st_data
    assert "rubric" in st_data


def test_evidence_based_rubric_positive_scoring(tmp_path, monkeypatch):
    """Test evidence-based 5-domain evaluation over authoritative ledger events (resolving TD-05)."""
    db_path = setup_osce_db(tmp_path, monkeypatch)
    actors = seed_osce_actors(db_path)
    client = TestClient(main.app)
    s1_hdr = {"Authorization": f"Bearer {actors['student1']['token']}"}

    # 1. Start simulation session
    start_res = client.post(
        "/api/sessions",
        headers=s1_hdr,
        json={"case_id": "respiratory-severe-001", "learner": actors["student1"]["name"], "department": "resus"},
    )
    assert start_res.status_code == 200
    session_id = start_res.json()["session_id"]
    stok = start_res.json()["session_token"]
    sess_hdr = {"Authorization": f"Bearer {actors['student1']['token']}", "X-Session-Token": stok}

    # 2. Domain 1: Communication & Professionalism (Intro, consent, history)
    client.post("/api/sessions/" + str(session_id) + "/chat", headers=sess_hdr, json={"message": "Hello, I am Doctor Jane. May I examine your chest today?"})
    client.post("/api/sessions/" + str(session_id) + "/chat", headers=sess_hdr, json={"message": "When did your fever, cough, and chest pain start?"})

    # 3. Domain 2: ABCDE Physical Examination (auscultation, circulation, neuro, temp)
    client.post("/api/sessions/" + str(session_id) + "/examine", headers=sess_hdr, json={"action": "auscultate:right_lower"})
    client.post("/api/sessions/" + str(session_id) + "/examine", headers=sess_hdr, json={"action": "palpate:radial"})
    client.post("/api/sessions/" + str(session_id) + "/examine", headers=sess_hdr, json={"action": "measure:temp"})
    client.post("/api/sessions/" + str(session_id) + "/examine", headers=sess_hdr, json={"action": "inspect:pupils"})

    # 4. Domain 3: Diagnostic Investigations (ABG, ECG, FBC, CXR with indications)
    client.post("/api/sessions/" + str(session_id) + "/investigations", headers=sess_hdr, json={"test_id": "blood-gas", "indication": "Assess acute hypoxaemic respiratory failure"})
    client.post("/api/sessions/" + str(session_id) + "/investigations", headers=sess_hdr, json={"test_id": "chest-xray", "indication": "Evaluate right lower lobe consolidation"})
    client.post("/api/sessions/" + str(session_id) + "/investigations", headers=sess_hdr, json={"test_id": "blood-culture", "indication": "Sepsis blood cultures prior to antibiotics"})

    # Telemetry device event
    client.post("/api/sessions/" + str(session_id) + "/device/ecg", headers=sess_hdr, json={"mode": "12_lead_diagnostic"})

    # 5. Domain 4: Acute Resuscitation & Safety (oxygen, fluids, IV ceftriaxone)
    client.post("/api/sessions/" + str(session_id) + "/intervene", headers=sess_hdr, json={"action": "oxygen"})
    client.post("/api/sessions/" + str(session_id) + "/intervene", headers=sess_hdr, json={"action": "fluids"})
    client.post(
        "/api/sessions/" + str(session_id) + "/prescriptions",
        headers=sess_hdr,
        json={"medication_id": "ceftriaxone", "dose": "2g", "route": "IV", "indication": "Severe pneumonia", "auto_administer": True},
    )

    # 6. Domain 5: Structured SBAR Handover
    client.post(
        "/api/sessions/" + str(session_id) + "/handover",
        headers=sess_hdr,
        json={
            "to_department": "icu",
            "recipient_role": "ICU Senior Registrar",
            "situation": "48M severe community-acquired pneumonia with hypoxaemic respiratory failure",
            "background": "Fever, cough, dyspnoea for 3 days; penicillin allergy confirmed",
            "assessment": "Right lower lobe consolidation, NEWS2: 11 improving to 6 on high-flow oxygen and IV Ceftriaxone",
            "recommendation": "Admit to ICU HDU bed for continuous arterial line monitoring and non-invasive ventilation review",
        },
    )

    # 7. Evaluate OSCE
    eval_res = client.post(
        f"/api/sessions/{session_id}/osce-evaluate",
        headers=s1_hdr,
        json={"station_id": "osce-resus-001", "evaluator_role": "ai_examiner"},
    )
    assert eval_res.status_code == 200, eval_res.text
    eval_data = eval_res.json()

    # Assertions on positive evidence grading
    assert eval_data["pass_status"] == "pass"
    assert eval_data["critical_fail"] is False
    assert eval_data["percentage"] >= 75.0
    assert len(eval_data["domain_scores"]) == 5

    # Check domains
    domains = {ds["domain_id"]: ds for ds in eval_data["domain_scores"]}
    assert domains["communication"]["score"] >= 15
    assert domains["abcde_assessment"]["score"] >= 20
    assert domains["diagnostic_justification"]["score"] >= 15
    assert domains["acute_stabilization"]["score"] >= 18
    assert domains["sbar_handover"]["score"] >= 12

    # Check cryptographic verification hash
    assert bool(eval_data["verification_hash"]) is True
    assert len(eval_data["verification_hash"]) == 64  # SHA-256 hex length
    assert len(eval_data["evidence_timeline"]) >= 4


def test_critical_safety_rule_contraindicated_medication(tmp_path, monkeypatch):
    """Critical safety violation: attempted contraindicated medication forces fail and score <= 45%."""
    db_path = setup_osce_db(tmp_path, monkeypatch)
    actors = seed_osce_actors(db_path)
    client = TestClient(main.app)
    s1_hdr = {"Authorization": f"Bearer {actors['student1']['token']}"}

    # Start session on penicillin-allergic case
    start_res = client.post(
        "/api/sessions",
        headers=s1_hdr,
        json={"case_id": "respiratory-severe-001", "learner": actors["student1"]["name"]},
    )
    session_id = start_res.json()["session_id"]
    stok = start_res.json()["session_token"]
    sess_hdr = {"Authorization": f"Bearer {actors['student1']['token']}", "X-Session-Token": stok}

    # Perform good actions
    client.post("/api/sessions/" + str(session_id) + "/intervene", headers=sess_hdr, json={"action": "oxygen"})
    client.post("/api/sessions/" + str(session_id) + "/examine", headers=sess_hdr, json={"action": "auscultate:right_lower"})

    # Attempt contraindicated penicillin prescription
    rx_res = client.post(
        "/api/sessions/" + str(session_id) + "/prescriptions",
        headers=sess_hdr,
        json={"medication_id": "penicillin-g", "dose": "2.4 MU", "route": "IV", "indication": "Pneumonia", "auto_administer": True},
    )
    assert rx_res.status_code == 200
    assert rx_res.json()["status"] == "blocked_contraindicated"

    # Evaluate OSCE
    eval_res = client.post(
        f"/api/sessions/{session_id}/osce-evaluate",
        headers=s1_hdr,
        json={"station_id": "osce-resus-001"},
    )
    assert eval_res.status_code == 200
    eval_data = eval_res.json()

    # Must fail regardless of other positive domain scores
    assert eval_data["critical_fail"] is True
    assert eval_data["pass_status"] == "fail"
    assert eval_data["total_score"] <= 45.0
    assert any("contraindication" in r.lower() or "penicillin" in r.lower() for r in eval_data["critical_reasons"])


def test_critical_safety_rule_uncorrected_severe_hypoxaemia(tmp_path, monkeypatch):
    """Critical safety violation: failing to administer oxygen to critically hypoxaemic patient."""
    db_path = setup_osce_db(tmp_path, monkeypatch)
    actors = seed_osce_actors(db_path)
    client = TestClient(main.app)
    s1_hdr = {"Authorization": f"Bearer {actors['student1']['token']}"}

    # Start session on hypoxaemic case (SpO2: 88%)
    start_res = client.post(
        "/api/sessions",
        headers=s1_hdr,
        json={"case_id": "respiratory-severe-001", "learner": actors["student1"]["name"]},
    )
    session_id = start_res.json()["session_id"]
    stok = start_res.json()["session_token"]
    sess_hdr = {"Authorization": f"Bearer {actors['student1']['token']}", "X-Session-Token": stok}

    # Examine and talk, but OMIT oxygen
    client.post("/api/sessions/" + str(session_id) + "/examine", headers=sess_hdr, json={"action": "palpate:radial"})
    client.post("/api/sessions/" + str(session_id) + "/chat", headers=sess_hdr, json={"message": "Please rest while we assess you."})

    # Evaluate OSCE
    eval_res = client.post(
        f"/api/sessions/{session_id}/osce-evaluate",
        headers=s1_hdr,
        json={"station_id": "osce-resus-001"},
    )
    assert eval_res.status_code == 200
    eval_data = eval_res.json()

    assert eval_data["critical_fail"] is True
    assert eval_data["pass_status"] == "fail"
    assert eval_data["total_score"] <= 45.0
    assert any("hypoxaemia" in r.lower() for r in eval_data["critical_reasons"])


def test_critical_safety_rule_inappropriate_defibrillator_shock(tmp_path, monkeypatch):
    """Critical safety violation: delivering electric shock on perfusing rhythm."""
    db_path = setup_osce_db(tmp_path, monkeypatch)
    actors = seed_osce_actors(db_path)
    client = TestClient(main.app)
    s1_hdr = {"Authorization": f"Bearer {actors['student1']['token']}"}

    # Start session
    start_res = client.post(
        "/api/sessions",
        headers=s1_hdr,
        json={"case_id": "respiratory-severe-001", "learner": actors["student1"]["name"]},
    )
    session_id = start_res.json()["session_id"]
    stok = start_res.json()["session_token"]
    sess_hdr = {"Authorization": f"Bearer {actors['student1']['token']}", "X-Session-Token": stok}

    # Administer oxygen
    client.post("/api/sessions/" + str(session_id) + "/intervene", headers=sess_hdr, json={"action": "oxygen"})

    # Attempt defibrillator shock on sinus tachycardia patient
    defib_res = client.post(
        "/api/sessions/" + str(session_id) + "/device/defibrillator",
        headers=sess_hdr,
        json={"action": "deliver_shock", "energy_joules": 200, "sync_mode": False},
    )
    assert defib_res.status_code == 409  # Blocked by ALS rhythm safety

    # Evaluate OSCE
    eval_res = client.post(
        f"/api/sessions/{session_id}/osce-evaluate",
        headers=s1_hdr,
        json={"station_id": "osce-resus-001"},
    )
    assert eval_res.status_code == 200
    eval_data = eval_res.json()

    assert eval_data["critical_fail"] is True
    assert eval_data["pass_status"] == "fail"
    assert eval_data["total_score"] <= 45.0
    assert any("shock" in r.lower() or "perfusing" in r.lower() for r in eval_data["critical_reasons"])


def test_faculty_review_score_moderation_and_certification(tmp_path, monkeypatch):
    """Faculty reviews evaluation, adjusts domain scores, provides clinical rationale, and certifies."""
    db_path = setup_osce_db(tmp_path, monkeypatch)
    actors = seed_osce_actors(db_path)
    client = TestClient(main.app)
    s1_hdr = {"Authorization": f"Bearer {actors['student1']['token']}"}
    ed_hdr = {"Authorization": f"Bearer {actors['educator']['token']}"}

    # 1. Complete student session and evaluate
    start_res = client.post("/api/sessions", headers=s1_hdr, json={"case_id": "respiratory-severe-001", "learner": actors["student1"]["name"]})
    session_id = start_res.json()["session_id"]
    stok = start_res.json()["session_token"]
    sess_hdr = {"Authorization": f"Bearer {actors['student1']['token']}", "X-Session-Token": stok}

    client.post("/api/sessions/" + str(session_id) + "/intervene", headers=sess_hdr, json={"action": "oxygen"})
    client.post("/api/sessions/" + str(session_id) + "/examine", headers=sess_hdr, json={"action": "auscultate:right_lower"})
    eval_res = client.post(f"/api/sessions/{session_id}/osce-evaluate", headers=s1_hdr, json={"station_id": "osce-resus-001"})
    eval_id = eval_res.json()["evaluation_id"]
    orig_hash = eval_res.json()["verification_hash"]

    # 2. Faculty reviews and moderates evaluation
    review_res = client.post(
        f"/api/educator/evaluations/{eval_id}/review",
        headers=ed_hdr,
        json={
            "faculty_reviewer_name": "Prof. David Mugisha",
            "faculty_notes": "Excellent clinical assessment and clear airway management. Minor delay in blood cultures noted.",
            "adjusted_scores": {"communication": 18.0, "abcde_assessment": 23.0},
            "is_certified": True,
            "reviewer_qualification": "MBChB, MMed, FRCP, Professor of Emergency Medicine",
        },
    )
    assert review_res.status_code == 200, review_res.text
    review_data = review_res.json()

    assert review_data["is_certified"] is True
    assert review_data["faculty_reviewer_name"] == "Prof. David Mugisha"
    assert review_data["certifying_faculty_qualification"] == "MBChB, MMed, FRCP, Professor of Emergency Medicine"
    assert review_data["certified_at"] is not None
    # Verification hash updated upon certification
    assert review_data["verification_hash"] != orig_hash
    assert len(review_data["verification_hash"]) == 64


def test_cross_institution_review_isolation(tmp_path, monkeypatch):
    """Educators cannot review or certify evaluations from a different institution."""
    db_path = setup_osce_db(tmp_path, monkeypatch)
    actors = seed_osce_actors(db_path)
    client = TestClient(main.app)
    s1_hdr = {"Authorization": f"Bearer {actors['student1']['token']}"}
    ed_reg_hdr = {"Authorization": f"Bearer {actors['educator_regional']['token']}"}

    # Student 1 from Central creates evaluation
    start_res = client.post("/api/sessions", headers=s1_hdr, json={"case_id": "respiratory-severe-001", "learner": actors["student1"]["name"]})
    session_id = start_res.json()["session_id"]
    eval_res = client.post(f"/api/sessions/{session_id}/osce-evaluate", headers=s1_hdr, json={"station_id": "osce-resus-001"})
    eval_id = eval_res.json()["evaluation_id"]

    # Educator from Regional attempts review
    reg_review = client.post(
        f"/api/educator/evaluations/{eval_id}/review",
        headers=ed_reg_hdr,
        json={"faculty_notes": "Attempting cross-institutional review", "is_certified": True},
    )
    # Must be 404/403 blocked by institution isolation
    assert reg_review.status_code in (403, 404)


def test_cohort_analytics_and_student_portfolio(tmp_path, monkeypatch):
    """Test educator cohort analytics and student personal competency radar profile."""
    db_path = setup_osce_db(tmp_path, monkeypatch)
    actors = seed_osce_actors(db_path)
    client = TestClient(main.app)
    s1_hdr = {"Authorization": f"Bearer {actors['student1']['token']}"}
    s2_hdr = {"Authorization": f"Bearer {actors['student2']['token']}"}
    ed_hdr = {"Authorization": f"Bearer {actors['educator']['token']}"}

    # Student 1 does passing session
    res1 = client.post("/api/sessions", headers=s1_hdr, json={"case_id": "respiratory-severe-001", "learner": actors["student1"]["name"]})
    sid1 = res1.json()["session_id"]
    client.post(f"/api/sessions/{sid1}/intervene", headers={"Authorization": f"Bearer {actors['student1']['token']}", "X-Session-Token": res1.json()["session_token"]}, json={"action": "oxygen"})
    client.post(f"/api/sessions/{sid1}/examine", headers={"Authorization": f"Bearer {actors['student1']['token']}", "X-Session-Token": res1.json()["session_token"]}, json={"action": "auscultate:right_lower"})
    client.post(f"/api/sessions/{sid1}/osce-evaluate", headers=s1_hdr, json={"station_id": "osce-resus-001"})

    # Student 2 does failing session (no oxygen on hypoxaemia)
    res2 = client.post("/api/sessions", headers=s2_hdr, json={"case_id": "respiratory-severe-001", "learner": actors["student2"]["name"]})
    sid2 = res2.json()["session_id"]
    client.post(f"/api/sessions/{sid2}/osce-evaluate", headers=s2_hdr, json={"station_id": "osce-resus-001"})

    # 1. Educator Analytics
    analytics_res = client.get("/api/educator/analytics", headers=ed_hdr)
    assert analytics_res.status_code == 200
    adata = analytics_res.json()
    assert adata["total_evaluations"] >= 2
    assert adata["total_learners"] >= 2
    assert len(adata["domain_competencies"]) == 5
    assert len(adata["student_roster"]) >= 2

    # 2. Student Portfolio
    port_res = client.get("/api/student/portfolio", headers=s1_hdr)
    assert port_res.status_code == 200
    pdata = port_res.json()
    assert pdata["learner_name"] == actors["student1"]["name"]
    assert pdata["total_osce_encounters"] >= 1
    assert len(pdata["radar_profile"]) == 5

    # 3. Privacy check: Student 1 cannot view Student 2's portfolio
    forbidden_res = client.get(
        f"/api/student/portfolio?learner={actors['student2']['name']}",
        headers=s1_hdr,
    )
    assert forbidden_res.status_code == 403


def test_certified_portfolio_and_certificate_export(tmp_path, monkeypatch):
    """Test certified academic portfolio export and individual evaluation certificate export."""
    db_path = setup_osce_db(tmp_path, monkeypatch)
    actors = seed_osce_actors(db_path)
    client = TestClient(main.app)
    s1_hdr = {"Authorization": f"Bearer {actors['student1']['token']}"}
    ed_hdr = {"Authorization": f"Bearer {actors['educator']['token']}"}

    # 1. Create and certify evaluation
    start_res = client.post("/api/sessions", headers=s1_hdr, json={"case_id": "respiratory-severe-001", "learner": actors["student1"]["name"]})
    session_id = start_res.json()["session_id"]
    client.post(f"/api/sessions/{session_id}/intervene", headers={"Authorization": f"Bearer {actors['student1']['token']}", "X-Session-Token": start_res.json()["session_token"]}, json={"action": "oxygen"})
    eval_res = client.post(f"/api/sessions/{session_id}/osce-evaluate", headers=s1_hdr, json={"station_id": "osce-resus-001"})
    eval_id = eval_res.json()["evaluation_id"]

    # Certify
    client.post(
        f"/api/educator/evaluations/{eval_id}/review",
        headers=ed_hdr,
        json={"faculty_notes": "Certified proficient in respiratory resuscitation.", "is_certified": True, "reviewer_qualification": "MBChB, FRCP"},
    )

    # 2. Export Student Portfolio
    port_export = client.get("/api/student/portfolio/export", headers=s1_hdr)
    assert port_export.status_code == 200, port_export.text
    pexport_data = port_export.json()

    assert pexport_data["export_metadata"]["document_type"] == "Official Virtual Clinical Simulation Portfolio"
    assert "transcript_verification_digest" in pexport_data["export_metadata"]
    assert len(pexport_data["export_metadata"]["transcript_verification_digest"]) == 64
    assert pexport_data["student_profile"]["learner_name"] == actors["student1"]["name"]
    assert len(pexport_data["domain_mastery_radar"]) == 5
    assert len(pexport_data["certified_evaluations"]) >= 1

    # 3. Export Individual Evaluation Certificate
    cert_export = client.get(f"/api/educator/evaluations/{eval_id}/export", headers=s1_hdr)
    assert cert_export.status_code == 200, cert_export.text
    cdata = cert_export.json()

    assert cdata["document_type"] == "Educational OSCE Simulation Assessment Record (Not Clinical Competency Certification)"
    assert cdata["is_clinical_competency_certification"] is False
    assert cdata["is_licensing_qualification"] is False
    assert cdata["evaluation_id"] == eval_id
    assert cdata["is_certified"] is True
    assert cdata["faculty_reviewer_name"] == actors["educator"]["name"]
    assert cdata["tamper_evident_seal"]["algorithm"] == "SHA-256"
    assert cdata["tamper_evident_seal"]["verification_hash"] == cdata["verification_hash"]
    assert cdata["tamper_evident_seal"]["status"] == "verified"
