"""Phase 1 Milestone 3 tests: Structured Clinical Case Factory, externalized built-in cases,
5-state governance lifecycle (Draft -> Clinical Review -> Approved -> Published -> Retired),
separation of duties, retirement session gate, and reproducible repeat practice attempts.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import auth_routes  # noqa: E402
import case_lifecycle  # noqa: E402
import main  # noqa: E402
from generator.medical_linter import lint_clinical_scenario  # noqa: E402
from identity import create_user, init_identity_schema, issue_session  # noqa: E402


def _valid_factory_case(case_id: str = "cap-lifecycle-001") -> dict:
    return {
        "id": case_id,
        "title": "Acute community-acquired pneumonia with sepsis",
        "specialty": "Internal medicine / Emergency medicine",
        "level": "Clinical-year student",
        "learning_objectives": [
            "Perform structured ABCDE assessment in acute hypoxaemia",
            "Select guideline-concordant antimicrobial therapy respecting drug allergies",
        ],
        "age": 52,
        "sex": "adult woman",
        "phenotype": "black-female",
        "allergies": "Penicillin (urticarial rash)",
        "appearance": "Adult woman sitting upright, tachypnoeic and febrile.",
        "opening": "Doctor, I have had a high fever, productive cough, and worsening shortness of breath for three days.",
        "diagnosis": "Severe community-acquired pneumonia with early sepsis",
        "vitals": {
            "Temperature": "38.9 °C",
            "Pulse": "118/min",
            "Respiratory rate": "30/min",
            "Blood pressure": "96/60 mmHg",
            "SpO₂": "89% room air",
        },
        "facts": {
            "onset": "Cough and fever started three days ago; breathlessness worsened today.",
            "symptoms": "Rust-coloured sputum and right-sided pleuritic chest pain.",
            "history": "Hypertension on amlodipine; documented penicillin allergy (urticarial rash).",
            "risk": "Tachypnoea 30/min and SpO2 89% on room air.",
            "exam": "Coarse inspiratory crepitations and bronchial breathing over the right lower zone.",
        },
        "investigations": {
            "chest-xray": {
                "name": "Chest X-ray",
                "result": "Dense right lower-lobe consolidation with air bronchograms; no effusion.",
                "interpretation": "Confirms right lower-lobe pneumonia in this clinical context.",
                "appropriate": True,
                "why": "Confirm lobar consolidation after initial oxygen stabilization.",
            },
            "fbc": {
                "name": "Full blood count (FBC)",
                "result": "WBC 17.4 ×10⁹/L (neutrophilia); Hb 12.6 g/dL; platelets 230 ×10⁹/L.",
                "interpretation": "Leukocytosis consistent with acute bacterial infection.",
                "appropriate": True,
                "why": "Assess systemic inflammatory response and baseline blood counts.",
            },
            "ct-head": {
                "name": "CT head",
                "result": "Not indicated; patient is alert with no focal neurological deficit.",
                "interpretation": "Unnecessary cranial imaging delays acute respiratory stabilization.",
                "appropriate": False,
                "why": "No neurological red flags.",
            },
        },
        "expected_differentials": [
            "severe community-acquired pneumonia",
            "pulmonary embolism",
            "sepsis secondary to lower respiratory tract infection",
        ],
        "expected_actions": [
            "ABCDE assessment and supplemental oxygen to target SpO2 >= 94%",
            "Blood cultures and non-penicillin empiric IV antimicrobials per guideline",
            "IV crystalloid fluid resuscitation and close hemodynamic monitoring",
        ],
        "critical_errors": [
            "Prescribing a penicillin-class beta-lactam to a patient with a documented penicillin allergy",
            "Failing to administer supplemental oxygen for acute hypoxaemia",
        ],
        "source_references": [
            "Rwanda Standard Treatment Guidelines for Internal Medicine — Community-Acquired Pneumonia",
            "BTS / NICE Pneumonia in Adults: Diagnosis and Management Guideline",
        ],
    }


# ------------------------------------------------------------------ pure unit & SQLite tests

def test_all_12_builtin_cases_load_from_external_json_and_pass_medical_linter():
    cases = case_lifecycle.load_builtin_cases()
    assert tuple(cases.keys()) == case_lifecycle.BUILTIN_CASE_ORDER
    assert len(cases) == 12
    for cid, c in cases.items():
        ok, issues = lint_clinical_scenario(c)
        assert ok is True, f"Built-in case {cid} failed medical linter: {issues}"


def test_schema_validator_rejects_placeholders_and_missing_factory_fields():
    valid_case = _valid_factory_case()
    ok, issues = case_lifecycle.validate_case_factory_schema(valid_case)
    assert ok is True, issues

    broken = dict(valid_case)
    broken["learning_objectives"] = []
    broken["expected_differentials"] = ["only-one"]
    broken["source_references"] = []
    broken["investigations"] = {
        "fbc": {
            "name": "FBC",
            "result": "Not configured; educator must supply a fixed result.",
            "interpretation": "Requires educator review.",
            "appropriate": True,
        },
        "cxr": {
            "name": "CXR",
            "result": "Opacity",
            "interpretation": "Pneumonia",
            "appropriate": True,
        },
    }
    ok2, issues2 = case_lifecycle.validate_case_factory_schema(broken)
    assert ok2 is False
    joined = " | ".join(issues2).lower()
    assert "learning_objectives" in joined
    assert "expected_differentials" in joined
    assert "source_references" in joined
    assert "placeholder" in joined


def _setup_sqlite_lifecycle_db():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    init_identity_schema(db)
    db.executescript(
        """
        CREATE TABLE approved_cases(case_id TEXT PRIMARY KEY, version TEXT, payload TEXT, approved_by TEXT, approved_at TEXT, institution_id TEXT);
        CREATE TABLE case_versions(case_id TEXT NOT NULL, version TEXT NOT NULL, payload TEXT NOT NULL, approved_by TEXT, approved_by_user_id TEXT, approved_at TEXT NOT NULL, change_note TEXT NOT NULL DEFAULT '', content_hash TEXT NOT NULL DEFAULT '', institution_id TEXT, PRIMARY KEY(case_id,version));
        CREATE TABLE rubric_versions(case_id TEXT NOT NULL, case_version TEXT NOT NULL, rubric_version TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL, content_hash TEXT NOT NULL DEFAULT '', PRIMARY KEY(case_id,case_version,rubric_version));
        """
    )
    case_lifecycle.init_case_lifecycle_schema(db)
    db.execute("INSERT INTO institutions(institution_id,name,created_at) VALUES('inst-1','UTH','2026-01-01T00:00:00+00:00')")
    return db


def test_full_5_state_lifecycle_draft_review_approved_published_retired_and_immutable_history():
    db = _setup_sqlite_lifecycle_db()
    author = {"user_id": "u-author", "display_name": "Dr. Author", "role": "educator", "institution_id": "inst-1"}
    reviewer = {"user_id": "u-rev", "display_name": "Prof. Reviewer", "role": "clinical_supervisor", "institution_id": "inst-1"}

    # 1. Draft
    rec = case_lifecycle.author_case_draft(db, actor=author, case_payload=_valid_factory_case(), change_notes="Initial authoring")
    assert rec["lifecycle_status"] == "draft"
    assert rec["schema_valid"] is True

    # 2. Draft -> Clinical Review
    rec = case_lifecycle.submit_for_clinical_review(db, actor=author, case_id="cap-lifecycle-001", submission_notes="Ready for peer review")
    assert rec["lifecycle_status"] == "clinical_review"

    # 3. Clinical Review -> Draft (request_changes)
    rec = case_lifecycle.clinical_review_decision(
        db,
        actor=reviewer,
        case_id="cap-lifecycle-001",
        decision="request_changes",
        reviewer_qualification="FRCP Internal Medicine",
        review_notes="Please clarify target oxygen saturation threshold in expected actions.",
    )
    assert rec["lifecycle_status"] == "draft"

    # 4. Draft -> Clinical Review -> Approved
    case_lifecycle.submit_for_clinical_review(db, actor=author, case_id="cap-lifecycle-001", submission_notes="Clarified SpO2 target")
    rec = case_lifecycle.clinical_review_decision(
        db,
        actor=reviewer,
        case_id="cap-lifecycle-001",
        decision="approve",
        reviewer_qualification="FRCP Internal Medicine",
        review_notes="Clinically accurate, hemodynamically consistent, and aligned with national CAP guidelines.",
        review_expiry_date="2027-11-19",
    )
    assert rec["lifecycle_status"] == "approved"
    assert rec["clinical_reviewer"]["qualification"] == "FRCP Internal Medicine"
    assert rec["clinical_reviewer"]["review_expiry_date"] == "2027-11-19"

    # 5. Approved -> Published
    rec = case_lifecycle.publish_case(
        db,
        actor=reviewer,
        case_id="cap-lifecycle-001",
        publication_notes="Published for Year 4 Internal Medicine rotation",
        next_version_fn=main.next_case_version,
        rubric_def_fn=main.rubric_definition,
        rubric_version=main.RUBRIC_VERSION,
    )
    assert rec["lifecycle_status"] == "published"
    assert rec["version"] == "1.0.0"
    assert case_lifecycle.is_case_retired(db, "cap-lifecycle-001", "inst-1") is False

    # 6. Published -> Retired
    rec = case_lifecycle.retire_case(
        db,
        actor=reviewer,
        case_id="cap-lifecycle-001",
        retirement_reason="Retired following updated antimicrobial resistance stewardship protocol.",
    )
    assert rec["lifecycle_status"] == "retired"
    assert case_lifecycle.is_case_retired(db, "cap-lifecycle-001", "inst-1") is True
    assert [h["to_status"] for h in rec["transition_history"]] == [
        "draft",
        "clinical_review",
        "draft",
        "clinical_review",
        "approved",
        "published",
        "retired",
    ]

    # Transition events are strictly append-only
    tid = rec["transition_history"][0]["transition_id"]
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("UPDATE case_lifecycle_events SET to_status='tampered' WHERE transition_id=?", (tid,))
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("DELETE FROM case_lifecycle_events WHERE transition_id=?", (tid,))


def test_separation_of_duties_prevents_author_from_reviewing_own_case():
    db = _setup_sqlite_lifecycle_db()
    author = {"user_id": "u-author", "display_name": "Dr. Author", "role": "educator", "institution_id": "inst-1"}
    case_lifecycle.author_case_draft(db, actor=author, case_payload=_valid_factory_case())
    case_lifecycle.submit_for_clinical_review(db, actor=author, case_id="cap-lifecycle-001")

    with pytest.raises(case_lifecycle.CasePermissionError, match="Separation of duties"):
        case_lifecycle.clinical_review_decision(
            db,
            actor=author,
            case_id="cap-lifecycle-001",
            decision="approve",
            reviewer_qualification="MD",
            review_notes="Attempting to approve my own case draft.",
        )

    with pytest.raises(case_lifecycle.CaseLifecycleError, match="Only 'approved' cases"):
        case_lifecycle.publish_case(
            db,
            actor=author,
            case_id="cap-lifecycle-001",
            publication_notes="Premature publish",
            next_version_fn=main.next_case_version,
            rubric_def_fn=main.rubric_definition,
            rubric_version=main.RUBRIC_VERSION,
        )


# ------------------------------------------------------------------ HTTP API integration tests

PW = "secure-hospital-password-123"


@pytest.fixture()
def lifecycle_api(tmp_path, monkeypatch):
    db_path = tmp_path / "case-lifecycle.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "development")
    monkeypatch.setenv("CORS_ORIGINS", "https://hospital.example.edu")
    main.init_db()
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        init_identity_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
            ("inst-cf", "Case Factory University Hospital", main.now()),
        )
        author_uid = create_user(
            db, email="author-cf@hospital.example.edu", display_name="Dr. Case Author",
            password=PW, role="educator", institution_id="inst-cf",
        )
        rev_uid = create_user(
            db, email="reviewer-cf@hospital.example.edu", display_name="Prof. Clinical Reviewer",
            password=PW, role="clinical_supervisor", institution_id="inst-cf",
        )
        stu_uid = create_user(
            db, email="student-cf@hospital.example.edu", display_name="Student CF",
            password=PW, role="medical_student", institution_id="inst-cf",
        )
        hdrs = {
            "author": {"Authorization": f"Bearer {issue_session(db, author_uid)}"},
            "reviewer": {"Authorization": f"Bearer {issue_session(db, rev_uid)}"},
            "student": {"Authorization": f"Bearer {issue_session(db, stu_uid)}"},
        }
        db.commit()
    with TestClient(main.app) as client:
        yield client, hdrs, db_path


def test_http_lifecycle_author_review_publish_session_and_retirement_gate(lifecycle_api):
    client, hdrs, _ = lifecycle_api
    auth_hdr, rev_hdr, stu_hdr = hdrs["author"], hdrs["reviewer"], hdrs["student"]

    # 1. Author draft
    c_res = client.post(
        "/api/educator/lifecycle/cases",
        headers=auth_hdr,
        json={"case": _valid_factory_case("cap-http-001"), "change_notes": "Initial draft"},
    )
    assert c_res.status_code == 200, c_res.text
    assert c_res.json()["lifecycle_status"] == "draft"

    # 2. Submit for clinical review
    sub_res = client.post(
        "/api/educator/lifecycle/cases/cap-http-001/submit-review",
        headers=auth_hdr,
        json={"submission_notes": "Submitted for clinical board review"},
    )
    assert sub_res.status_code == 200, sub_res.text
    assert sub_res.json()["lifecycle_status"] == "clinical_review"

    # 3. Author cannot self-approve (HTTP 403)
    self_rev = client.post(
        "/api/educator/lifecycle/cases/cap-http-001/clinical-review",
        headers=auth_hdr,
        json={
            "decision": "approve",
            "reviewer_qualification": "MD Internal Medicine",
            "review_notes": "Self review attempt should fail.",
        },
    )
    assert self_rev.status_code == 403

    # 4. Independent clinical supervisor approves
    app_res = client.post(
        "/api/educator/lifecycle/cases/cap-http-001/clinical-review",
        headers=rev_hdr,
        json={
            "decision": "approve",
            "reviewer_qualification": "FRCP / Consultant Pulmonologist",
            "review_notes": "Verified vitals, ABG/hemodynamics, allergy safety rules, and Rwanda CAP references.",
            "review_expiry_date": "2027-12-31",
        },
    )
    assert app_res.status_code == 200, app_res.text
    assert app_res.json()["lifecycle_status"] == "approved"

    # 5. Publish case
    pub_res = client.post(
        "/api/educator/lifecycle/cases/cap-http-001/publish",
        headers=rev_hdr,
        json={"publication_notes": "Approved for active student encounters"},
    )
    assert pub_res.status_code == 200, pub_res.text
    assert pub_res.json()["lifecycle_status"] == "published"
    assert pub_res.json()["version"] == "1.0.0"

    # 6. Learner sees published case in /api/cases, starts a session, and runs a reproducible repeat attempt
    avail_ids = [c["id"] for c in client.get("/api/cases", headers=stu_hdr).json()["cases"]]
    assert "cap-http-001" in avail_ids

    s1 = client.post("/api/sessions", headers=stu_hdr, json={"learner": "Student CF", "case_id": "cap-http-001", "mode": "practice"})
    assert s1.status_code == 200, s1.text
    sid1 = s1.json()["session_id"]

    rep = client.post(f"/api/sessions/{sid1}/repeat", headers=stu_hdr, json={"variation_seed": "cohort-seed-01"})
    assert rep.status_code == 200, rep.text
    rep_body = rep.json()
    assert rep_body["repeat_of_session_id"] == sid1
    assert rep_body["case_version"] == "1.0.0"
    assert rep_body["variation_seed"] == "cohort-seed-01"

    # 7. Retire case: removed from active catalogue and blocks new sessions, while active session sid1 remains playable
    ret_res = client.post(
        "/api/educator/lifecycle/cases/cap-http-001/retire",
        headers=rev_hdr,
        json={"retirement_reason": "Retired for annual curriculum revision"},
    )
    assert ret_res.status_code == 200, ret_res.text
    assert ret_res.json()["lifecycle_status"] == "retired"

    avail_after = [c["id"] for c in client.get("/api/cases", headers=stu_hdr).json()["cases"]]
    assert "cap-http-001" not in avail_after

    blocked_new = client.post("/api/sessions", headers=stu_hdr, json={"learner": "Student CF", "case_id": "cap-http-001", "mode": "practice"})
    assert blocked_new.status_code == 409
    assert "retired" in blocked_new.json()["detail"].lower()

    blocked_repeat = client.post(f"/api/sessions/{sid1}/repeat", headers=stu_hdr, json={})
    assert blocked_repeat.status_code == 409

    # Historical / in-progress session sid1 pinned to immutable snapshot 1.0.0 still works
    fin = client.post(
        f"/api/sessions/{sid1}/finish",
        headers=stu_hdr,
        json={"differential": ["pneumonia", "sepsis"], "final_diagnosis": "pneumonia", "management": ["oxygen", "refer"], "reflection": "ok"},
    )
    assert fin.status_code == 200, fin.text


def test_repeat_session_blocked_in_exam_mode(lifecycle_api):
    client, hdrs, _ = lifecycle_api
    auth_hdr, stu_hdr = hdrs["author"], hdrs["student"]

    ex = client.post("/api/educator/exams", headers=auth_hdr, json={"title": "Final OSCE", "case_id": "respiratory-severe-001", "duration": 20, "pass_mark": 70}).json()
    joined = client.post("/api/sessions", headers=stu_hdr, json={"learner": "Student CF", "case_id": "malaria-001", "mode": "exam", "exam_code": ex["code"]}).json()
    exam_sid = joined["session_id"]

    res = client.post(f"/api/sessions/{exam_sid}/repeat", headers=stu_hdr, json={})
    assert res.status_code == 403
    assert "do not permit repeat attempts" in res.json()["detail"].lower()
