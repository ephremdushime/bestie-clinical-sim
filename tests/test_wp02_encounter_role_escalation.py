"""WP-02 Regression Tests — Eliminate Client-Controlled Encounter-Role Escalation (Issue #53).

Verifies every WP-02 requirement and acceptance criterion:
  1. Student accounts default to `student_clinician` (NEVER `doctor`).
  2. Student claiming `doctor`, `triage_nurse`, `nurse`, `pharmacist`, or `examiner` via
     ticket `role_claim` is rejected with 403 and logged in `audit_events`.
  3. Student modifying WebSocket messages (`set_role`, `role_claim`, `encounter_role`)
     cannot obtain doctor privileges and receives `role_escalation_forbidden`.
  4. Student cannot prescribe, administer medication, or authorize transfer over WebSocket.
  5. Only authorized educators (`educator`, `clinical_supervisor`) can assign encounter
     roles via `/api/sessions/{sid}/encounter-roles`, bounded by the account matrix,
     and every assignment is recorded in `audit_events`.
  6. System administrator (`platform_admin`) is mapped to `platform_admin_only` with ZERO
     clinical encounter authority and cannot join clinical encounter WebSockets.
  7. Deny-by-default: unknown account roles receive zero clinical capabilities.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import auth_routes
import encounter_roles
import main
from identity import create_user, init_identity_schema, issue_session


def _setup_wp02(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "wp02_roles.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "development")

    main.init_db()
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    init_identity_schema(db)

    now = "2026-01-01T00:00:00+00:00"
    db.execute("INSERT INTO institutions(institution_id, name, created_at) VALUES(?,?,?)", ("inst-a", "Hospital A", now))

    stu_a = create_user(db, email="stu@a.edu", display_name="Student A", password="long-secure-password-1", role="medical_student", institution_id="inst-a")
    stu_a2 = create_user(db, email="stu2@a.edu", display_name="Student A2", password="long-secure-password-1", role="nursing_student", institution_id="inst-a")
    edu_a = create_user(db, email="edu@a.edu", display_name="Educator A", password="long-secure-password-1", role="educator", institution_id="inst-a")
    admin_a = create_user(db, email="admin@a.edu", display_name="Hospital Admin A", password="long-secure-password-1", role="hospital_admin", institution_id="inst-a")
    sys_admin = create_user(db, email="sysadmin@platform.org", display_name="Platform Admin", password="long-secure-password-1", role="platform_admin", institution_id=None)

    tok = {
        "stu_a": issue_session(db, stu_a),
        "stu_a2": issue_session(db, stu_a2),
        "edu_a": issue_session(db, edu_a),
        "admin_a": issue_session(db, admin_a),
        "sys_admin": issue_session(db, sys_admin),
    }
    db.commit()
    db.close()

    return {
        "db_path": db_path,
        "uids": {"stu_a": stu_a, "stu_a2": stu_a2, "edu_a": edu_a, "admin_a": admin_a, "sys_admin": sys_admin},
        "hdr": {k: {"Authorization": f"Bearer {v}"} for k, v in tok.items()},
    }


def test_student_cannot_escalate_via_role_claim_or_websocket_messages(tmp_path, monkeypatch):
    env = _setup_wp02(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        start = client.post("/api/sessions", headers=env["hdr"]["stu_a"], json={"case_id": "respiratory-severe-001", "mode": "practice"})
        assert start.status_code == 200, start.text
        sid = int(start.json()["session_id"])

        # 1. Student trying to claim doctor, triage_nurse, pharmacist, or examiner on ticket issuance -> 403
        for forbidden_claim in ("doctor", "physician", "triage_nurse", "nurse", "pharmacist", "examiner", "authorized_supervisor"):
            res = client.post(
                f"/api/sessions/{sid}/ws-ticket",
                headers=env["hdr"]["stu_a"],
                json={"role_claim": forbidden_claim},
            )
            assert res.status_code == 403, f"Expected 403 for student claiming {forbidden_claim}, got {res.status_code}"

        # 2. Legitimate ticket (no role_claim) assigns server-derived `student_clinician` (NEVER `doctor`)
        t_res = client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["stu_a"], json={})
        assert t_res.status_code == 200, t_res.text
        assert t_res.json()["encounter_role"] == "student_clinician"

        with client.websocket_connect(f"/ws/session/{sid}?ticket={t_res.json()['ticket']}") as ws:
            joined = ws.receive_json()
            assert joined["type"] == "joined"
            assert joined["encounter_role"] == "student_clinician"

            # 3. Attempting role escalation via WebSocket message is blocked
            ws.send_json({"type": "set_role", "role_claim": "doctor"})
            esc_err = ws.receive_json()
            assert esc_err["type"] == "error"
            assert esc_err["code"] == "role_escalation_forbidden"

            ws.send_json({"type": "action", "action": "prescribe", "role_claim": "doctor", "payload": {"med_id": "ceftriaxone"}})
            esc_err2 = ws.receive_json()
            assert esc_err2["type"] == "error"
            assert esc_err2["code"] == "role_escalation_forbidden"

            # 4. Student cannot prescribe, administer medication, or transfer over WebSocket
            for blocked_action, payload in (
                ("prescribe", {"med_id": "iv-ceftriaxone", "indication": "CAP"}),
                ("administer", {"prescription_id": "rx-1"}),
                ("transfer", {"to_department": "icu", "reason_for_transfer": "deteriorating"}),
            ):
                ws.send_json({"type": "action", "action": blocked_action, "payload": payload})
                err = ws.receive_json()
                assert err["type"] == "error"
                assert err["code"] == "permission_denied", f"{blocked_action} should be denied: {err}"

    # Verify escalation attempts were audited
    with sqlite3.connect(env["db_path"]) as db:
        rows = db.execute("SELECT action, outcome FROM audit_events WHERE action='encounter.role_escalation_denied'").fetchall()
        assert len(rows) >= 2


def test_only_authorized_educators_can_assign_encounter_roles_and_assignments_are_audited(tmp_path, monkeypatch):
    env = _setup_wp02(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        start = client.post("/api/sessions", headers=env["hdr"]["stu_a"], json={"case_id": "respiratory-severe-001", "mode": "practice"})
        sid = int(start.json()["session_id"])

        # Student cannot assign encounter roles to themselves or peers
        assert client.post(
            f"/api/sessions/{sid}/encounter-roles",
            headers=env["hdr"]["stu_a"],
            json={"user_id": env["uids"]["stu_a"], "encounter_role": "doctor"},
        ).status_code == 403
        assert client.post(
            f"/api/sessions/{sid}/collaborators",
            headers=env["hdr"]["stu_a"],
            json={"user_id": env["uids"]["stu_a2"], "encounter_role": "triage_nurse"},
        ).status_code == 403

        # Even an educator cannot elevate a student into `doctor` or `triage_nurse` beyond the account matrix
        assert client.post(
            f"/api/sessions/{sid}/encounter-roles",
            headers=env["hdr"]["edu_a"],
            json={"user_id": env["uids"]["stu_a2"], "encounter_role": "doctor"},
        ).status_code == 403
        assert client.post(
            f"/api/sessions/{sid}/encounter-roles",
            headers=env["hdr"]["edu_a"],
            json={"user_id": env["uids"]["stu_a2"], "encounter_role": "triage_nurse"},
        ).status_code == 403

        # Educator CAN assign a permitted encounter role (`observer`) to Student A2 + add collaborator
        collab = client.post(
            f"/api/sessions/{sid}/collaborators",
            headers=env["hdr"]["edu_a"],
            json={"user_id": env["uids"]["stu_a2"], "encounter_role": "observer"},
        )
        assert collab.status_code == 200, collab.text
        assign = client.post(
            f"/api/sessions/{sid}/encounter-roles",
            headers=env["hdr"]["edu_a"],
            json={"user_id": env["uids"]["stu_a2"], "encounter_role": "observer", "rationale": "Peer scribe assignment"},
        )
        assert assign.status_code == 200, assign.text
        assert assign.json()["assignment"]["encounter_role"] == "observer"

        # Student A2 joins WebSocket and receives educator-assigned `observer` role
        t_res = client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["stu_a2"], json={})
        assert t_res.status_code == 200
        assert t_res.json()["encounter_role"] == "observer"

    # Confirm explicit role assignment is recorded in audit_events
    with sqlite3.connect(env["db_path"]) as db:
        assigned_rows = db.execute(
            "SELECT actor_user_id, action, outcome FROM audit_events WHERE action='encounter.role_assigned'"
        ).fetchall()
        assert len(assigned_rows) == 1
        assert assigned_rows[0][0] == env["uids"]["edu_a"]
        assert assigned_rows[0][2] == "success"


def test_role_matrix_and_system_admin_has_no_clinical_authority(tmp_path, monkeypatch):
    env = _setup_wp02(tmp_path, monkeypatch)

    # Verify explicit account role matrix & deny-by-default for unknown roles
    assert encounter_roles.default_encounter_role_for_account("learner") == "student_clinician"
    assert encounter_roles.default_encounter_role_for_account("medical_student") == "student_clinician"
    assert encounter_roles.default_encounter_role_for_account("educator") == "instructor_observer"
    assert encounter_roles.default_encounter_role_for_account("hospital_admin") == "authorized_supervisor"
    assert encounter_roles.default_encounter_role_for_account("platform_admin") == "platform_admin_only"
    assert encounter_roles.default_encounter_role_for_account("unknown_unmapped_role") == "platform_admin_only"

    allowed, _ = encounter_roles.can_perform_encounter_action("platform_admin_only", "examine", account_role="platform_admin")
    assert allowed is False
    allowed_unknown, _ = encounter_roles.can_perform_encounter_action("nonexistent", "chat")
    assert allowed_unknown is False

    with TestClient(main.app) as client:
        start = client.post("/api/sessions", headers=env["hdr"]["stu_a"], json={"case_id": "respiratory-severe-001", "mode": "practice"})
        sid = int(start.json()["session_id"])

        # Platform system administrator CANNOT join a clinical encounter WebSocket
        assert client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["sys_admin"], json={}).status_code == 403

        # Educator joining clinical WebSocket receives read-only `instructor_observer` and cannot mutate clinical state
        t_edu = client.post(f"/api/sessions/{sid}/ws-ticket", headers=env["hdr"]["edu_a"], json={})
        assert t_edu.status_code == 200, t_edu.text
        assert t_edu.json()["encounter_role"] == "instructor_observer"
        with client.websocket_connect(f"/ws/session/{sid}?ticket={t_edu.json()['ticket']}") as ws_edu:
            joined = ws_edu.receive_json()
            assert joined["encounter_role"] == "instructor_observer"
            ws_edu.send_json({"type": "action", "action": "intervene", "payload": {"action": "oxygen"}})
            denied = ws_edu.receive_json()
            assert denied["type"] == "error"
            assert denied["code"] == "permission_denied"
