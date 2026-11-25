"""Strict Role-Based Access Control (RBAC), Self-Registration Lockdown, and Multi-Tenant Isolation Tests."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import auth_routes
import enterprise_routes
import main
from enterprise import create_institution, init_enterprise_schema
from identity import create_user, init_identity_schema, issue_session


def _setup_multi_tenant_hospital(tmp_path, monkeypatch, env="development"):
    db_path = tmp_path / "strict-isolation.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(enterprise_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", env)
    monkeypatch.setenv("CORS_ORIGINS", "https://hospital.example.edu")
    main.init_db()

    roles_a = [
        ("medical_student", "stu_a", "Student A"),
        ("medical_student", "stu_a2", "Student A Two"),
        ("nursing_student", "ns_a", "Nursing Student A"),
        ("nurse", "nurse_a", "Nurse Amina"),
        ("doctor", "doc_a", "Dr. Mensah"),
        ("lab_scientist", "lab_a", "Lab Tech Osei"),
        ("radiologist", "rad_a", "Dr. Radiologist Nair"),
        ("pharmacist", "pharm_a", "Dr. Pharm Habimana"),
        ("educator", "edu_a", "Prof. Educator A"),
        ("institution_admin", "instadmin_a", "Inst Admin A"),
        ("hospital_admin", "hospadmin_a", "Hosp Admin A"),
    ]
    roles_b = [
        ("medical_student", "stu_b", "Student B"),
        ("educator", "edu_b", "Prof. Educator B"),
        ("institution_admin", "instadmin_b", "Inst Admin B"),
    ]

    tokens = {}
    uids = {}
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        init_identity_schema(db)
        init_enterprise_schema(db)
        create_institution(db, name="Hospital Alpha", institution_id="inst-alpha")
        create_institution(db, name="Hospital Beta", institution_id="inst-beta")

        for role, key, name in roles_a:
            uid = create_user(
                db,
                email=f"{key}@alpha.edu",
                display_name=name,
                password="secure-strict-password-2026",
                role=role,
                institution_id="inst-alpha",
            )
            uids[key] = uid
            tokens[key] = {"Authorization": f"Bearer {issue_session(db, uid)}"}

        for role, key, name in roles_b:
            uid = create_user(
                db,
                email=f"{key}@beta.edu",
                display_name=name,
                password="secure-strict-password-2026",
                role=role,
                institution_id="inst-beta",
            )
            uids[key] = uid
            tokens[key] = {"Authorization": f"Bearer {issue_session(db, uid)}"}

        p_uid = create_user(
            db,
            email="platform@sim.org",
            display_name="Platform Super Admin",
            password="secure-strict-password-2026",
            role="platform_admin",
            institution_id=None,
        )
        uids["platform"] = p_uid
        tokens["platform"] = {"Authorization": f"Bearer {issue_session(db, p_uid)}"}
        db.commit()

    return db_path, tokens, uids


def test_public_registration_restricted_strictly_to_learners(tmp_path, monkeypatch):
    _, tokens, _ = _setup_multi_tenant_hospital(tmp_path, monkeypatch, env="development")
    with TestClient(main.app) as client:
        for role in ("educator", "clinical_supervisor", "doctor", "senior_doctor", "nurse", "pharmacist", "lab_scientist", "hospital_admin", "platform_admin"):
            resp = client.post(
                "/api/auth/register",
                json={
                    "email": f"escalation-{role}@alpha.edu",
                    "password": "long-valid-password-123",
                    "display_name": f"Self {role}",
                    "role": role,
                    "institution_id": "inst-alpha",
                },
            )
            assert resp.status_code == 400, f"Role {role} should be blocked from self-registration: {resp.text}"
            assert "not eligible" in resp.json()["detail"]

        # Public registration against a nonexistent institution must be rejected (no self-created tenants)
        bad_inst = client.post(
            "/api/auth/register",
            json={
                "email": "spoof@fake-hospital.edu",
                "password": "long-valid-password-123",
                "display_name": "Spoof Tenant",
                "role": "medical_student",
                "institution_id": "inst-fake-self-created",
                "institution_name": "Fake Trusted Hospital",
            },
        )
        assert bad_inst.status_code == 400

        # Default approval_required policy creates pending_approval user without minting a session
        pending = client.post(
            "/api/auth/register",
            json={
                "email": "legit-nursing-student@alpha.edu",
                "password": "long-valid-password-123",
                "display_name": "Legit Nursing Student",
                "role": "nursing_student",
                "institution_id": "inst-alpha",
            },
        )
        assert pending.status_code == 202, pending.text
        assert pending.json()["authenticated"] is False
        assert pending.json()["access_token"] is None
        assert pending.json()["approval_required"] is True
        assert pending.json()["user"]["role"] == "nursing_student"
        assert pending.json()["user"]["status"] == "pending_approval"
        assert pending.json()["user"]["institution_name"] == "Hospital Alpha"
        pending_uid = pending.json()["user"]["user_id"]

        # Beta admin CANNOT approve Alpha's pending learner (cross-tenant approval bypass blocked)
        cross_approve = client.patch(
            f"/api/admin/users/{pending_uid}",
            headers=tokens["instadmin_b"],
            json={"status": "active"},
        )
        assert cross_approve.status_code == 403

        # Alpha admin approves Alpha's pending learner
        ok_approve = client.patch(
            f"/api/admin/users/{pending_uid}",
            headers=tokens["instadmin_a"],
            json={"status": "active"},
        )
        assert ok_approve.status_code == 200, ok_approve.text
        assert ok_approve.json()["user"]["status"] == "active"

        # Alpha admin CANNOT issue invitations or password reset tokens for Beta
        assert client.post(
            "/api/admin/institutions/inst-beta/invitations",
            headers=tokens["instadmin_a"],
            json={"role": "medical_student", "max_uses": 1},
        ).status_code == 403
        assert client.patch(
            "/api/admin/institutions/inst-beta/onboarding",
            headers=tokens["instadmin_a"],
            json={"registration_policy": "domain_verified", "allowed_domains": ["alpha.edu"]},
        ).status_code == 403


def test_unauthenticated_and_dev_token_bypass_blocked_everywhere(tmp_path, monkeypatch):
    _setup_multi_tenant_hospital(tmp_path, monkeypatch, env="development")
    with TestClient(main.app) as client:
        for method, path in [
            ("GET", "/api/cases"),
            ("GET", "/api/osce/stations"),
            ("GET", "/api/educator/dashboard"),
            ("GET", "/api/educator/analytics"),
            ("GET", "/api/hospital/overview"),
            ("GET", "/api/hospital/queue/investigations"),
            ("GET", "/api/hospital/queue/prescriptions"),
            ("GET", "/api/student/portfolio"),
            ("GET", "/api/admin/users"),
            ("GET", "/api/admin/institutions"),
        ]:
            res = client.request(method, path)
            assert res.status_code == 401, f"{method} {path} allowed anonymous access: {res.status_code}"

        # Legacy X-Educator-Token / X-Pilot-Token headers must NOT mint synthetic admin/educator privileges
        for path in ("/api/admin/institutions", "/api/admin/users", "/api/educator/dashboard"):
            spoof = client.get(path, headers={"X-Educator-Token": "dev-bypass", "X-Pilot-Token": "dev-bypass"})
            assert spoof.status_code == 401, f"{path} accepted spoofed dev header!"


def test_subrole_and_clinical_staff_boundaries_enforced(tmp_path, monkeypatch):
    _, tokens, _ = _setup_multi_tenant_hospital(tmp_path, monkeypatch, env="development")
    with TestClient(main.app) as client:
        # 1. Nursing student cannot order investigations or prescribe meds
        ns_sess = client.post("/api/sessions", headers=tokens["ns_a"], json={"case_id": "respiratory-severe-001", "mode": "practice"})
        assert ns_sess.status_code == 200
        ns_sid = ns_sess.json()["session_id"]
        assert client.post(f"/api/sessions/{ns_sid}/examine", headers=tokens["ns_a"], json={"action": "inspect:general"}).status_code == 200
        assert client.post(f"/api/sessions/{ns_sid}/investigations", headers=tokens["ns_a"], json={"test_id": "fbc", "indication": "Suspected sepsis"}).status_code == 403
        assert client.post(f"/api/sessions/{ns_sid}/prescriptions", headers=tokens["ns_a"], json={"med_id": "iv-ceftriaxone", "indication": "Sepsis"}).status_code == 403

        # 2. Doctor creates session, orders both lab (FBC) and imaging (CXR), and drafts un-administered Rx
        doc_sess = client.post("/api/sessions", headers=tokens["doc_a"], json={"case_id": "respiratory-severe-001", "mode": "practice"})
        assert doc_sess.status_code == 200
        doc_sid = doc_sess.json()["session_id"]
        assert client.post(f"/api/sessions/{doc_sid}/investigations", headers=tokens["doc_a"], json={"test_id": "fbc", "indication": "Fever leukocytosis check"}).status_code == 200
        assert client.post(f"/api/sessions/{doc_sid}/investigations", headers=tokens["doc_a"], json={"test_id": "chest-xray", "indication": "Right lower crackles"}).status_code == 200
        rx_res = client.post(f"/api/sessions/{doc_sid}/prescriptions", headers=tokens["doc_a"], json={"med_id": "iv-ceftriaxone", "indication": "Severe CAP", "auto_administer": False})
        assert rx_res.status_code == 200
        rx_id = rx_res.json()["prescription_id"]

        # 3. Lab scientist sees ONLY lab orders (never imaging), cannot process imaging or prescribe
        lab_q = client.get("/api/hospital/queue/investigations", headers=tokens["lab_a"])
        assert lab_q.status_code == 200
        orders = lab_q.json()["orders"]
        assert len(orders) == 1 and orders[0]["test_id"] == "fbc"
        assert client.post("/api/sessions", headers=tokens["lab_a"], json={"case_id": "malaria-001"}).status_code == 403
        assert client.get("/api/hospital/queue/prescriptions", headers=tokens["lab_a"]).status_code == 403

        # 4. Radiologist sees ONLY imaging orders
        rad_q = client.get("/api/hospital/queue/investigations", headers=tokens["rad_a"])
        assert rad_q.status_code == 200
        rad_orders = rad_q.json()["orders"]
        assert len(rad_orders) == 1 and rad_orders[0]["test_id"] == "chest-xray"
        # Radiologist cannot process lab scientist order
        assert client.post(f"/api/hospital/queue/investigations/{orders[0]['order_id']}/process", headers=tokens["rad_a"], json={"interpretation": "X"}).status_code == 403

        # 5. Pharmacist verifies Rx in their queue; cannot start patient sessions or enter lab queue
        pharm_q = client.get("/api/hospital/queue/prescriptions", headers=tokens["pharm_a"])
        assert pharm_q.status_code == 200 and len(pharm_q.json()["prescriptions"]) == 1
        assert client.post(f"/api/hospital/queue/prescriptions/{rx_id}/verify", headers=tokens["pharm_a"], json={"action": "verify", "pharmacist_note": "Renal dose verified safe"}).status_code == 200
        assert client.get("/api/hospital/queue/investigations", headers=tokens["pharm_a"]).status_code == 403

        # 6. Nurse administers eMAR Rx in same institution, blocked from prescribing or ordering labs
        assert client.post(f"/api/sessions/{doc_sid}/prescriptions/{rx_id}/administer", headers=tokens["nurse_a"]).status_code == 200
        assert client.post(f"/api/sessions/{doc_sid}/investigations", headers=tokens["nurse_a"], json={"test_id": "fbc", "indication": "Repeat check"}).status_code == 403
        assert client.post(f"/api/sessions/{doc_sid}/prescriptions", headers=tokens["nurse_a"], json={"med_id": "iv-nacl-500", "indication": "Bolus"}).status_code == 403


def test_cross_student_and_cross_tenant_osce_isolation(tmp_path, monkeypatch):
    _, tokens, _ = _setup_multi_tenant_hospital(tmp_path, monkeypatch, env="development")
    with TestClient(main.app) as client:
        # Student B (Beta) creates session and OSCE evaluation
        sb = client.post("/api/sessions", headers=tokens["stu_b"], json={"case_id": "respiratory-severe-001", "mode": "practice"})
        assert sb.status_code == 200
        sb_sid = sb.json()["session_id"]
        client.post(f"/api/sessions/{sb_sid}/chat", headers=tokens["stu_b"], json={"message": "Hello, I am a medical student"})
        eval_b = client.post(f"/api/sessions/{sb_sid}/osce-evaluate", headers=tokens["stu_b"], json={"station_id": "osce-resus-001"})
        assert eval_b.status_code == 200
        eval_b_id = eval_b.json()["evaluation_id"]

        # Student A (Alpha) & Student A2 (Alpha) CANNOT view Student B's or Student A's portfolio via ?learner= spoofing
        assert client.get("/api/student/portfolio?learner=Student%20B", headers=tokens["stu_a"]).status_code == 403
        assert client.get("/api/student/portfolio?learner=Student%20A", headers=tokens["stu_a2"]).status_code == 403
        assert client.get(f"/api/sessions/{sb_sid}/state", headers=tokens["stu_a"]).status_code == 403

        # Educator A (Alpha) sees zero Beta OSCE evaluations & zero Beta analytics & CANNOT review Beta evaluation
        ev_a = client.get("/api/educator/osce-evaluations", headers=tokens["edu_a"]).json()
        assert ev_a["total"] == 0
        an_a = client.get("/api/educator/analytics", headers=tokens["edu_a"]).json()
        assert an_a["total_evaluations"] == 0
        rev_cross = client.post(
            f"/api/educator/evaluations/{eval_b_id}/review",
            headers=tokens["edu_a"],
            json={"faculty_notes": "Cross-tenant tamper attempt", "is_certified": True},
        )
        assert rev_cross.status_code == 404

        # Educator B (Beta) CAN review Beta evaluation, and faculty_reviewer_name uses server identity (not forged JSON!)
        rev_ok = client.post(
            f"/api/educator/evaluations/{eval_b_id}/review",
            headers=tokens["edu_b"],
            json={"faculty_reviewer_name": "Forged Dean", "faculty_notes": "Solid Beta exam", "is_certified": True},
        )
        assert rev_ok.status_code == 200
        assert rev_ok.json()["faculty_reviewer_name"] == "Prof. Educator B"


def test_educator_admin_isolation_and_tenant_user_provisioning(tmp_path, monkeypatch):
    _, tokens, uids = _setup_multi_tenant_hospital(tmp_path, monkeypatch, env="development")
    with TestClient(main.app) as client:
        # Admins cannot enter Educator grading/case-authoring; Educators cannot enter Admin user/institution APIs
        for admin_key in ("hospadmin_a", "instadmin_a", "platform"):
            assert client.get("/api/educator/dashboard", headers=tokens[admin_key]).status_code == 403
            assert client.get("/api/educator/analytics", headers=tokens[admin_key]).status_code == 403
            assert client.get("/api/educator/osce-evaluations", headers=tokens[admin_key]).status_code == 403
        assert client.get("/api/admin/users", headers=tokens["edu_a"]).status_code == 403
        assert client.get("/api/audit/logs", headers=tokens["edu_a"]).status_code == 403

        # Hospital Admin Alpha sees ONLY Alpha users and provisions a new educator inside Alpha
        users_a = client.get("/api/admin/users", headers=tokens["hospadmin_a"])
        assert users_a.status_code == 200
        assert all(u["institution_id"] == "inst-alpha" for u in users_a.json()["users"])

        created = client.post(
            "/api/admin/users",
            headers=tokens["hospadmin_a"],
            json={
                "email": "new.faculty@alpha.edu",
                "display_name": "Dr. New Faculty",
                "password": "faculty-provisioned-pass-123",
                "role": "educator",
            },
        )
        assert created.status_code == 200, created.text
        assert created.json()["user"]["role"] == "educator"
        assert created.json()["user"]["institution_id"] == "inst-alpha"

        # Alpha Admin CANNOT provision platform_admin, create user in Beta, or suspend Beta user
        assert client.post(
            "/api/admin/users",
            headers=tokens["instadmin_a"],
            json={"email": "p@alpha.edu", "display_name": "Evil", "password": "faculty-provisioned-pass-123", "role": "platform_admin"},
        ).status_code == 403
        assert client.post(
            "/api/admin/users",
            headers=tokens["instadmin_a"],
            json={"email": "x@beta.edu", "display_name": "Cross", "password": "faculty-provisioned-pass-123", "role": "doctor", "institution_id": "inst-beta"},
        ).status_code == 403
        assert client.patch(
            f"/api/admin/users/{uids['edu_b']}",
            headers=tokens["instadmin_a"],
            json={"status": "disabled"},
        ).status_code == 403
