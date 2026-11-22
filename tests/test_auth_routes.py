"""Focused tests for the new authentication endpoints, isolated from the app database."""
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import auth_routes
from auth_routes import LoginRequest, RegisterRequest
from identity import create_user


def setup_auth_db(tmp_path, monkeypatch):
    db_path = tmp_path / "auth-routes.db"
    monkeypatch.setattr(auth_routes, "DB_PATH", db_path)
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    auth_routes.init_identity_schema(db)
    db.execute(
        "INSERT INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
        ("inst-1", "Test Institution", "2026-01-01T00:00:00+00:00"),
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
    assert result["token_type"] == "bearer"
    assert result["user"]["role"] == "learner"
    assert result["user"]["email"] == "learner@example.org"
    token = result["access_token"]

    current = auth_routes.current_user("Bearer " + token)
    assert current["user"]["user_id"] == result["user"]["user_id"]

    assert auth_routes.logout("Bearer " + token) == {"logged_out": True}
    with pytest.raises(HTTPException) as exc:
        auth_routes.current_user("Bearer " + token)
    assert exc.value.status_code == 401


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
        # The blocked 11th request is audited but is not recorded as a credential attempt.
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


def test_register_new_learner_success(tmp_path, monkeypatch):
    setup_auth_db(tmp_path, monkeypatch)
    result = auth_routes.register(RegisterRequest(
        email="new.student@hospital.edu",
        password="secure-student-password-123",
        display_name="Dr. Jane Doe",
        role="medical_student",
    ))
    assert result["token_type"] == "bearer"
    assert result["user"]["email"] == "new.student@hospital.edu"
    assert result["user"]["role"] == "medical_student"
    assert result["user"]["display_name"] == "Dr. Jane Doe"
    assert "access_token" in result

    # Verify user can access /me with the issued access token
    current = auth_routes.current_user("Bearer " + result["access_token"])
    assert current["user"]["email"] == "new.student@hospital.edu"


def test_register_duplicate_email_conflict(tmp_path, monkeypatch):
    setup_auth_db(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as exc:
        auth_routes.register(RegisterRequest(
            email="learner@example.org",
            password="another-long-password-321",
            display_name="Duplicate User",
            role="learner",
        ))
    assert exc.value.status_code == 409
    assert "already exists" in exc.value.detail


def test_register_invalid_or_escalated_role_rejected(tmp_path, monkeypatch):
    setup_auth_db(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as exc:
        auth_routes.register(RegisterRequest(
            email="hacker@hospital.edu",
            password="some-long-password-123",
            display_name="Admin Want-To-Be",
            role="platform_admin",
        ))
    assert exc.value.status_code == 400
    assert "not eligible" in exc.value.detail


def test_list_registration_institutions(tmp_path, monkeypatch):
    setup_auth_db(tmp_path, monkeypatch)
    insts = auth_routes.list_registration_institutions()
    assert "institutions" in insts
    assert len(insts["institutions"]) >= 1
    ids = [i["institution_id"] for i in insts["institutions"]]
    assert "inst-1" in ids or "inst-teaching-hospital" in ids
