"""Focused tests for authentication endpoints, session lifecycle, institutional onboarding, and recovery."""
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import auth_routes
import enterprise_routes
import main
from auth_routes import LoginRequest, PasswordResetConfirmBody, PasswordResetRequestBody, RegisterRequest
from identity import (
    create_institution_invitation,
    create_user,
    init_identity_schema,
    issue_password_reset_token,
    issue_session,
)


def setup_auth_db(tmp_path, monkeypatch, *, policy="approval_required", allowed_domains=""):
    db_path = tmp_path / "auth-routes.db"
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    monkeypatch.setattr(enterprise_routes, "DB_PATH", db_path)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    init_identity_schema(db)
    db.execute(
        "INSERT INTO institutions(institution_id,name,status,registration_policy,allowed_domains,created_at) VALUES(?,?,?,?,?,?)",
        ("inst-1", "Test Institution", "active", policy, allowed_domains, "2026-01-01T00:00:00+00:00"),
    )
    user_id = create_user(
        db, email="learner@example.org", display_name="Test Learner",
        password="test-password-that-is-long", role="learner", institution_id="inst-1",
    )
    db.commit()
    db.close()
    return db_path, user_id


def test_login_me_logout_revokes_session(tmp_path, monkeypatch):
    setup_auth_db(tmp_path, monkeypatch)
    result = auth_routes.login(LoginRequest(
        email=" LEARNER@example.org ", password="test-password-that-is-long"
    ))
    assert result["authenticated"] is True
    assert result["token_type"] == "bearer"
    assert result["user"]["role"] == "learner"
    assert result["user"]["email"] == "learner@example.org"
    assert result["user"]["id"] == result["user"]["user_id"]
    assert result["user"]["name"] == "Test Learner"
    assert "password_hash" not in result["user"]
    assert "password_salt" not in result["user"]
    token = result["access_token"]

    current = auth_routes.current_user("Bearer " + token)
    assert current["authenticated"] is True
    assert current["user"]["id"] == result["user"]["user_id"]
    assert current["user"]["user_id"] == result["user"]["user_id"]
    assert current["user"]["name"] == "Test Learner"
    assert current["user"]["institution_id"] == "inst-1"
    assert "password_hash" not in current["user"]
    assert "password_salt" not in current["user"]

    assert auth_routes.logout("Bearer " + token) == {"logged_out": True}
    with pytest.raises(HTTPException) as exc:
        auth_routes.current_user("Bearer " + token)
    assert exc.value.status_code == 401
    assert "revoked" in exc.value.detail.lower()


def test_expired_session_rejected_with_401(tmp_path, monkeypatch):
    db_path, user_id = setup_auth_db(tmp_path, monkeypatch)
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        token = issue_session(db, user_id)
        past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="seconds")
        db.execute("UPDATE auth_sessions SET expires_at=?", (past,))
        db.commit()
    with pytest.raises(HTTPException) as exc:
        auth_routes.current_user("Bearer " + token)
    assert exc.value.status_code == 401
    assert "expired" in exc.value.detail.lower()


def test_invalid_credentials_are_generic_and_audited(tmp_path, monkeypatch):
    db_path, _ = setup_auth_db(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as exc:
        auth_routes.login(LoginRequest(
            email="learner@example.org", password="incorrect-password"
        ))
    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid email or password."
    with sqlite3.connect(db_path) as db:
        action = db.execute(
            "SELECT action FROM audit_events ORDER BY created_at DESC LIMIT 1"
        ).fetchone()[0]
        failed = db.execute(
            "SELECT COUNT(*) FROM auth_login_attempts WHERE succeeded=0"
        ).fetchone()[0]
    assert action == "auth.login_failed"
    assert failed == 1


def test_login_rate_limit_blocks_after_ten_failed_attempts(tmp_path, monkeypatch):
    db_path, _ = setup_auth_db(tmp_path, monkeypatch)
    for _ in range(10):
        with pytest.raises(HTTPException) as exc:
            auth_routes.login(LoginRequest(
                email="learner@example.org", password="incorrect-password"
            ))
        assert exc.value.status_code == 401
    with pytest.raises(HTTPException) as exc:
        auth_routes.login(LoginRequest(
            email="learner@example.org", password="incorrect-password"
        ))
    assert exc.value.status_code == 429
    with sqlite3.connect(db_path) as db:
        assert db.execute(
            "SELECT COUNT(*) FROM auth_login_attempts WHERE succeeded=0"
        ).fetchone()[0] == 10
        assert db.execute(
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.login_throttled'"
        ).fetchone()[0] == 1


def test_malformed_or_missing_bearer_token_is_rejected():
    for header in (None, "", "Basic abc", "Bearer "):
        with pytest.raises(HTTPException) as exc:
            auth_routes.current_user(header)
        assert exc.value.status_code == 401


def test_register_requires_existing_institution_and_never_creates_tenants(tmp_path, monkeypatch):
    db_path, _ = setup_auth_db(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as exc:
        auth_routes.register(RegisterRequest(
            email="new.student@hospital.edu",
            password="secure-student-password-123",
            display_name="Jane Doe",
            role="medical_student",
            institution_id="inst-nonexistent-spoof",
        ))
    assert exc.value.status_code == 400
    assert "does not exist" in exc.value.detail
    with sqlite3.connect(db_path) as db:
        count = db.execute("SELECT COUNT(*) FROM institutions").fetchone()[0]
    assert count == 1


def test_register_approval_required_blocks_login_until_admin_approves(tmp_path, monkeypatch):
    db_path, _ = setup_auth_db(tmp_path, monkeypatch, policy="approval_required")
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        admin_uid = create_user(
            db, email="admin@example.org", display_name="Inst Admin",
            password="admin-password-long-123", role="institution_admin", institution_id="inst-1",
        )
        admin_tok = issue_session(db, admin_uid)
        db.commit()

    with TestClient(main.app) as client:
        # Attempt to inject client-controlled status='active' must be ignored
        reg = client.post(
            "/api/auth/register",
            json={
                "email": "pending.student@gmail.com",
                "password": "secure-student-password-123",
                "display_name": "Pending Student",
                "role": "medical_student",
                "institution_id": "inst-1",
                "status": "active",
                "approved": True,
            },
        )
        assert reg.status_code == 202, reg.text
        data = reg.json()
        assert data["authenticated"] is False
        assert data["access_token"] is None
        assert data["approval_required"] is True
        assert data["user"]["status"] == "pending_approval"
        pending_uid = data["user"]["user_id"]

        # Wrong password returns generic 401 (no account enumeration)
        wrong_pw = client.post(
            "/api/auth/login",
            json={"email": "pending.student@gmail.com", "password": "wrong-password-123"},
        )
        assert wrong_pw.status_code == 401
        assert wrong_pw.json()["detail"] == "Invalid email or password."

        # Correct password before approval returns 403 pending approval (cannot bypass approval)
        bypass = client.post(
            "/api/auth/login",
            json={"email": "pending.student@gmail.com", "password": "secure-student-password-123"},
        )
        assert bypass.status_code == 403
        assert "pending approval" in bypass.json()["detail"].lower()

        # Institutional administrator approves learner
        approve = client.patch(
            f"/api/admin/users/{pending_uid}",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"status": "active"},
        )
        assert approve.status_code == 200, approve.text
        assert approve.json()["user"]["status"] == "active"

        # Learner can now sign in and verify /api/auth/me
        signed_in = client.post(
            "/api/auth/login",
            json={"email": "pending.student@gmail.com", "password": "secure-student-password-123"},
        )
        assert signed_in.status_code == 200, signed_in.text
        tok = signed_in.json()["access_token"]
        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert me.status_code == 200
        assert me.json()["authenticated"] is True
        assert me.json()["user"]["email"] == "pending.student@gmail.com"


def test_register_with_verified_domain_or_invite_activates_immediately(tmp_path, monkeypatch):
    db_path, _ = setup_auth_db(tmp_path, monkeypatch, policy="domain_verified", allowed_domains="hospital.edu")
    # Non-matching domain rejected under domain_verified policy
    with pytest.raises(HTTPException) as exc:
        auth_routes.register(RegisterRequest(
            email="outsider@gmail.com",
            password="secure-student-password-123",
            display_name="Outsider",
            role="medical_student",
            institution_id="inst-1",
        ))
    assert exc.value.status_code == 403

    # Verified institutional email domain succeeds immediately
    result = auth_routes.register(RegisterRequest(
        email="new.student@hospital.edu",
        password="secure-student-password-123",
        display_name="Jane Doe",
        role="medical_student",
        institution_id="inst-1",
    ))
    assert result["authenticated"] is True
    assert result["approval_required"] is False
    assert result["token_type"] == "bearer"
    assert result["user"]["email"] == "new.student@hospital.edu"
    assert result["user"]["role"] == "medical_student"
    current = auth_routes.current_user("Bearer " + result["access_token"])
    assert current["authenticated"] is True
    assert current["user"]["email"] == "new.student@hospital.edu"

    # Invitation code allows controlled onboarding even from external email domain
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        invite = create_institution_invitation(db, institution_id="inst-1", role="nursing_student", max_uses=1)
        db.commit()

    # Role mismatch with invitation code is rejected
    with pytest.raises(HTTPException) as mismatch_exc:
        auth_routes.register(RegisterRequest(
            email="invited.nurse@external.org",
            password="secure-student-password-123",
            display_name="Invited Nurse",
            role="medical_student",
            institution_id="inst-1",
            invite_code=invite["invite_code"],
        ))
    assert mismatch_exc.value.status_code == 403

    # Valid invite activates immediately and consumes single use
    invited = auth_routes.register(RegisterRequest(
        email="invited.nurse@external.org",
        password="secure-student-password-123",
        display_name="Invited Nurse",
        role="nursing_student",
        institution_id="inst-1",
        invite_code=invite["invite_code"],
    ))
    assert invited["authenticated"] is True
    assert invited["verification_method"] == "invitation"

    # Reusing exhausted single-use invite fails
    with pytest.raises(HTTPException) as reuse_exc:
        auth_routes.register(RegisterRequest(
            email="second.nurse@external.org",
            password="secure-student-password-123",
            display_name="Second Nurse",
            role="nursing_student",
            institution_id="inst-1",
            invite_code=invite["invite_code"],
        ))
    assert reuse_exc.value.status_code == 403


def test_register_duplicate_email_conflict(tmp_path, monkeypatch):
    setup_auth_db(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as exc:
        auth_routes.register(RegisterRequest(
            email="learner@example.org",
            password="another-long-password-321",
            display_name="Duplicate User",
            role="learner",
            institution_id="inst-1",
        ))
    assert exc.value.status_code == 409
    assert "already exists" in exc.value.detail


def test_register_invalid_or_escalated_role_rejected(tmp_path, monkeypatch):
    setup_auth_db(tmp_path, monkeypatch)
    for role in ("platform_admin", "institution_admin", "hospital_admin", "educator", "doctor"):
        with pytest.raises(HTTPException) as exc:
            auth_routes.register(RegisterRequest(
                email=f"hacker-{role}@hospital.edu",
                password="some-long-password-123",
                display_name="Admin Want-To-Be",
                role=role,
                institution_id="inst-1",
            ))
        assert exc.value.status_code == 400
        assert "not eligible" in exc.value.detail


def test_list_registration_institutions_is_read_only(tmp_path, monkeypatch):
    db_path, _ = setup_auth_db(tmp_path, monkeypatch)
    insts = auth_routes.list_registration_institutions()
    assert "institutions" in insts
    ids = [i["institution_id"] for i in insts["institutions"]]
    assert ids == ["inst-1"]
    assert "inst-teaching-hospital" not in ids
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM institutions").fetchone()[0] == 1


def test_password_reset_token_lifecycle_revokes_existing_sessions(tmp_path, monkeypatch):
    db_path, user_id = setup_auth_db(tmp_path, monkeypatch)
    login_res = auth_routes.login(LoginRequest(
        email="learner@example.org", password="test-password-that-is-long"
    ))
    old_token = login_res["access_token"]

    # Request endpoint is generic/non-enumerating
    req_res = auth_routes.request_password_reset(PasswordResetRequestBody(email="nonexistent@example.org"))
    assert req_res["accepted"] is True

    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        issued = issue_password_reset_token(db, user_id=user_id)
        db.commit()

    confirm = auth_routes.confirm_password_reset(PasswordResetConfirmBody(
        reset_token=issued["reset_token"],
        new_password="brand-new-strong-password-2026!",
    ))
    assert confirm == {"status": "password_reset", "reauthentication_required": True}

    # Old session must be revoked immediately
    with pytest.raises(HTTPException) as exc:
        auth_routes.current_user("Bearer " + old_token)
    assert exc.value.status_code == 401

    # Replay of single-use reset token must fail
    with pytest.raises(HTTPException) as replay_exc:
        auth_routes.confirm_password_reset(PasswordResetConfirmBody(
            reset_token=issued["reset_token"],
            new_password="another-strong-password-2026!",
        ))
    assert replay_exc.value.status_code == 400

    # New password works
    new_login = auth_routes.login(LoginRequest(
        email="learner@example.org", password="brand-new-strong-password-2026!"
    ))
    assert new_login["authenticated"] is True
