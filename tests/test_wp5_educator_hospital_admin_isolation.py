"""WP5 Educator, Hospital & Admin Role/Tenant Isolation and OSCE Auditability Regression Tests."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _bootstrap_two_tenants(tmp_path: Path):
    db_file = tmp_path / "wp5_isolation.sqlite"
    os.environ["CLINICAL_SIM_DB"] = str(db_file)
    os.environ["APP_ENV"] = "development"
    os.environ["CORS_ORIGINS"] = "http://127.0.0.1:4173"

    import identity
    import auth_routes
    import enterprise
    import enterprise_routes
    import main as main_mod

    identity._INITIALIZED_IDENTITY_DBS.clear()
    enterprise._INITIALIZED_ENTERPRISE_DBS.clear()

    auth_routes.DB_PATH = db_file
    enterprise_routes.DB_PATH = db_file
    main_mod.DB_PATH = db_file
    main_mod.init_db()
    main_mod.ensure_version_snapshots()

    db = auth_routes._db()
    tokens = {}
    uids = {}
    try:
        for inst_id, inst_name in (("inst-alpha", "Alpha Teaching Hospital"), ("inst-beta", "Beta Medical College")):
            db.execute(
                "INSERT OR IGNORE INTO institutions(institution_id,name,status,registration_policy,allowed_domains,created_at) VALUES(?,?,?,?,?,?)",
                (inst_id, inst_name, "active", "approval_required", "", "2026-01-01T00:00:00+00:00"),
            )
        specs = [
            ("student_a", "student.a@alpha.edu", "Student Alpha", "medical_student", "inst-alpha"),
            ("educator_a", "educator.a@alpha.edu", "Prof. Alpha", "educator", "inst-alpha"),
            ("doctor_a", "doctor.a@alpha.edu", "Dr. Alpha", "doctor", "inst-alpha"),
            ("admin_a", "admin.a@alpha.edu", "Admin Alpha", "institution_admin", "inst-alpha"),
            ("educator_b", "educator.b@beta.edu", "Prof. Beta", "educator", "inst-beta"),
            ("doctor_b", "doctor.b@beta.edu", "Dr. Beta", "doctor", "inst-beta"),
            ("admin_b", "admin.b@beta.edu", "Admin Beta", "institution_admin", "inst-beta"),
        ]
        for key, email, name, role, inst in specs:
            uid = identity.create_user(
                db, email=email, display_name=name, password="Wp5IsolationPassword2026!", role=role, institution_id=inst
            )
            uids[key] = uid
            tokens[key] = {"Authorization": f"Bearer {identity.issue_session(db, uid, lifetime_hours=8)}"}
        db.commit()
    finally:
        db.close()

    return main_mod, tokens, uids


def test_learners_blocked_from_educator_hospital_and_admin_endpoints(tmp_path: Path):
    main_mod, tokens, uids = _bootstrap_two_tenants(tmp_path)
    client = TestClient(main_mod.app)

    # Learner cannot view educator dashboard/analytics or create exams
    assert client.get("/api/educator/dashboard", headers=tokens["student_a"]).status_code == 403
    assert client.get("/api/educator/analytics", headers=tokens["student_a"]).status_code == 403
    assert client.post(
        "/api/educator/exams",
        headers=tokens["student_a"],
        json={"title": "Unauthorized Exam", "case_id": "respiratory-severe-001", "duration": 15, "pass_mark": 70},
    ).status_code == 403

    # Learner cannot register hospital intake patients or manage institution onboarding/invitations/reset
    assert client.post(
        "/api/hospital/patients",
        headers=tokens["student_a"],
        json={"full_name": "Fake Intake", "age": 40, "sex": "adult man", "case_id": "respiratory-severe-001", "chief_complaint": "Cough"},
    ).status_code == 403
    assert client.patch(
        "/api/admin/institutions/inst-alpha/onboarding",
        headers=tokens["student_a"],
        json={"registration_policy": "domain_verified", "allowed_domains": ["alpha.edu"]},
    ).status_code == 403
    assert client.post(
        "/api/admin/institutions/inst-alpha/invitations",
        headers=tokens["student_a"],
        json={"role": "medical_student", "max_uses": 5, "lifetime_hours": 24},
    ).status_code == 403
    assert client.post(
        f"/api/admin/users/{uids['educator_a']}/password-reset",
        headers=tokens["student_a"],
    ).status_code == 403


def test_cross_tenant_isolation_for_educator_osce_hospital_and_admin(tmp_path: Path):
    main_mod, tokens, uids = _bootstrap_two_tenants(tmp_path)
    client = TestClient(main_mod.app)

    # 1. Student Alpha completes respiratory encounter & triggers OSCE evaluation
    s_res = client.post(
        "/api/sessions",
        headers=tokens["student_a"],
        json={"case_id": "respiratory-severe-001", "mode": "practice"},
    )
    assert s_res.status_code == 200
    sid = s_res.json()["session_id"]
    s_headers = {**tokens["student_a"], "X-Session-Token": s_res.json()["session_token"]}
    assert client.post(f"/api/sessions/{sid}/intervene", headers=s_headers, json={"action": "oxygen"}).status_code == 200
    osce_res = client.post(f"/api/sessions/{sid}/osce-evaluate", headers=s_headers, json={"station_id": "osce-resp-001"})
    assert osce_res.status_code == 200
    eval_id = osce_res.json()["evaluation_id"]

    # Educator Alpha sees & certifies the evaluation with auditable SHA-256 verification hash
    alpha_evals = client.get("/api/educator/osce-evaluations", headers=tokens["educator_a"])
    assert alpha_evals.status_code == 200
    assert any(ev["evaluation_id"] == eval_id for ev in alpha_evals.json()["evaluations"])

    # Educator Beta (different institution) MUST NOT see or certify Alpha's OSCE evaluation
    beta_evals = client.get("/api/educator/osce-evaluations", headers=tokens["educator_b"])
    assert beta_evals.status_code == 200
    assert all(ev["evaluation_id"] != eval_id for ev in beta_evals.json()["evaluations"])

    cross_review = client.post(
        f"/api/educator/evaluations/{eval_id}/review",
        headers=tokens["educator_b"],
        json={"faculty_reviewer_name": "Prof. Beta", "faculty_notes": "Cross-tenant attempt", "is_certified": True},
    )
    assert cross_review.status_code in (403, 404)

    # Authorized Educator Alpha certification succeeds and seals verification hash
    ok_review = client.post(
        f"/api/educator/evaluations/{eval_id}/review",
        headers=tokens["educator_a"],
        json={"faculty_reviewer_name": "Prof. Alpha", "faculty_notes": "Verified OSCE oxygen stabilization.", "is_certified": True},
    )
    assert ok_review.status_code == 200
    reviewed = ok_review.json()
    assert reviewed["is_certified"] is True
    assert len(str(reviewed.get("verification_hash") or "")) == 64

    # 2. Hospital intake isolation: Doctor Alpha registers simulated patient; Doctor Beta cannot see it
    intake = client.post(
        "/api/hospital/patients",
        headers=tokens["doctor_a"],
        json={
            "full_name": "Simulated Alpha Patient",
            "age": 48,
            "sex": "adult man",
            "case_id": "respiratory-severe-001",
            "chief_complaint": "Acute dyspnoea",
            "triage_priority": "P1 - Immediate (Red)",
            "department": "resus",
        },
    )
    assert intake.status_code == 200

    alpha_hosp = client.get("/api/hospital/overview", headers=tokens["doctor_a"]).json()
    beta_hosp = client.get("/api/hospital/overview", headers=tokens["doctor_b"]).json()
    assert any(p["full_name"] == "Simulated Alpha Patient" for p in alpha_hosp["patients"])
    assert all(p["full_name"] != "Simulated Alpha Patient" for p in beta_hosp["patients"])

    # 3. Admin Beta cannot configure onboarding, issue invites, or reset passwords for Institution Alpha
    assert client.patch(
        "/api/admin/institutions/inst-alpha/onboarding",
        headers=tokens["admin_b"],
        json={"registration_policy": "invite_only", "allowed_domains": []},
    ).status_code == 403
    assert client.post(
        "/api/admin/institutions/inst-alpha/invitations",
        headers=tokens["admin_b"],
        json={"role": "medical_student", "max_uses": 1, "lifetime_hours": 24},
    ).status_code == 403
    assert client.post(
        f"/api/admin/users/{uids['student_a']}/password-reset",
        headers=tokens["admin_b"],
    ).status_code == 403
