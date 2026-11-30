"""Authentication endpoints for pre-provisioned Bestie Clinical Sim accounts.

This router intentionally does not expose public registration or role assignment.
Protected production simulation and educator routes resolve these provisioned bearer
sessions; account onboarding and recovery remain trusted-operator responsibilities.
"""
from __future__ import annotations

import os
import sqlite3
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from identity import (
    ALLOWED_ROLES,
    INSTITUTION_SCOPED_ROLES,
    PASSWORD_ITERATIONS,
    ROLE_PERMISSIONS,
    _password_record,
    complete_password_reset,
    consume_institution_invitation,
    create_user,
    ensure_identity_schema,
    init_identity_schema,
    inspect_session,
    issue_session,
    resolve_session,
    revoke_session,
    verify_password,
    verify_password_with_status,
    write_audit_event,
)

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("CLINICAL_SIM_DB", str(ROOT / "clinical_sim.db")))
router = APIRouter(prefix="/api/auth", tags=["authentication"])


def _db() -> sqlite3.Connection:
    ensure_identity_schema(DB_PATH)
    db = sqlite3.connect(DB_PATH, timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def _public_user(row: Any, db: sqlite3.Connection | None = None) -> dict[str, Any]:
    keys = row.keys() if hasattr(row, "keys") else ()
    inst_id = row["institution_id"]
    inst_name = row["institution_name"] if "institution_name" in keys else None
    if inst_name is None and inst_id and db is not None:
        inst = db.execute("SELECT name FROM institutions WHERE institution_id=?", (inst_id,)).fetchone()
        inst_name = inst["name"] if inst else None
    return {
        "id": row["user_id"],
        "user_id": row["user_id"],
        "name": row["display_name"],
        "display_name": row["display_name"],
        "email": row["email_normalized"],
        "role": row["role"],
        "status": row["status"] if "status" in keys else "active",
        "institution_id": inst_id,
        "institution_name": inst_name,
        "permissions": sorted(ROLE_PERMISSIONS.get(row["role"], set())),
    }


def _bearer(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(401, "Bearer access token required.")
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "Bearer access token required.")
    return token.strip()


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


@router.post("/login")
def login(body: LoginRequest, request: Request = None):
    """Authenticate a provisioned account with per-account and per-client throttling."""
    from datetime import datetime, timedelta, timezone

    email = body.email.strip().casefold()
    now = datetime.now(timezone.utc)
    now_text = now.isoformat(timespec="seconds")
    cutoff = (now - timedelta(minutes=15)).isoformat(timespec="seconds")
    # The bundled reverse proxy overwrites X-Real-IP. The API must not be exposed
    # directly to the public network, otherwise this header is not trustworthy.
    client_key = (request.headers.get("X-Real-IP") or (request.client.host if request.client else "unknown")) if request is not None else "unknown"
    db = _db()
    try:
        client_attempts = db.execute(
            "SELECT COUNT(*) AS n FROM auth_login_attempts WHERE client_key=? AND attempted_at>=? AND succeeded=0",
            (client_key, cutoff),
        ).fetchone()["n"]
        if client_attempts >= 50:
            write_audit_event(db, actor_user_id=None, institution_id=None,
                              action="auth.login_throttled", resource_type="client",
                              resource_id=None, outcome="denied",
                              metadata_json='{"reason":"client_attempt_limit"}')
            db.commit()
            raise HTTPException(429, "Too many sign-in attempts from this network. Try again later.")

        user, verify_status = verify_password_with_status(db, email, body.password)
        # Serialize the final decision and attempt recording so concurrent failures
        # cannot all pass a stale count and exceed the account/network limits.
        db.execute("BEGIN IMMEDIATE")
        current_client_attempts = db.execute(
            "SELECT COUNT(*) AS n FROM auth_login_attempts WHERE client_key=? AND attempted_at>=? AND succeeded=0",
            (client_key, cutoff),
        ).fetchone()["n"]
        current_account_attempts = db.execute(
            "SELECT COUNT(*) AS n FROM auth_login_attempts WHERE email_normalized=? AND attempted_at>=? AND succeeded=0",
            (email, cutoff),
        ).fetchone()["n"]
        if current_client_attempts >= 50 or (not user and verify_status != "pending_approval" and current_account_attempts >= 10):
            reason = "client_attempt_limit" if current_client_attempts >= 50 else "account_attempt_limit"
            write_audit_event(db, actor_user_id=None, institution_id=None,
                              action="auth.login_throttled", resource_type="client" if reason == "client_attempt_limit" else "user",
                              resource_id=None, outcome="denied",
                              metadata_json='{"reason":"' + reason + '"}')
            db.commit()
            if reason == "client_attempt_limit":
                raise HTTPException(429, "Too many sign-in attempts from this network. Try again later.")
            raise HTTPException(429, "Too many sign-in attempts. Try again later.")
        if verify_status == "pending_approval":
            write_audit_event(db, actor_user_id=None, institution_id=None,
                              action="auth.login_pending_approval", resource_type="user",
                              resource_id=None, outcome="denied")
            db.commit()
            raise HTTPException(403, "Your account is pending approval by your institutional administrator.")
        db.execute(
            "INSERT INTO auth_login_attempts(email_normalized,attempted_at,succeeded,client_key) VALUES(?,?,?,?)",
            (email, now_text, 1 if user else 0, client_key),
        )
        # Retain only the recent window plus a small margin.
        db.execute("DELETE FROM auth_login_attempts WHERE attempted_at<?",
                   ((now - timedelta(days=2)).isoformat(timespec="seconds"),))
        if not user:
            write_audit_event(db, actor_user_id=None, institution_id=None,
                              action="auth.login_failed", resource_type="user",
                              resource_id=None, outcome="denied")
            db.commit()
            raise HTTPException(401, "Invalid email or password.")
        token = issue_session(db, user["user_id"], lifetime_hours=8)
        write_audit_event(db, actor_user_id=user["user_id"],
                          institution_id=user["institution_id"],
                          action="auth.login_succeeded", resource_type="auth_session",
                          resource_id=None, outcome="success")
        db.commit()
        return {"authenticated": True, "access_token": token, "token_type": "bearer",
                "expires_in": 28800, "user": _public_user(user, db)}
    finally:
        db.close()


PUBLIC_REGISTRATION_ROLES = {
    "medical_student",
    "nursing_student",
    "learner",
}


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=1024)
    display_name: str = Field(min_length=2, max_length=100)
    role: str = Field(default="medical_student")
    institution_id: str | None = Field(default=None, max_length=160)
    invite_code: str | None = Field(default=None, max_length=128)


@router.get("/institutions")
def list_registration_institutions():
    """Return existing active institutions open to learner onboarding (read-only; never creates tenants)."""
    db = _db()
    try:
        rows = db.execute(
            """SELECT institution_id, name, status, registration_policy
               FROM institutions
               WHERE status='active' AND registration_policy != 'closed'
               ORDER BY name ASC"""
        ).fetchall()
        return {
            "institutions": [
                {
                    "institution_id": r["institution_id"],
                    "name": r["name"],
                    "registration_policy": r["registration_policy"],
                    "requires_invite": r["registration_policy"] == "invite_only",
                    "requires_approval": r["registration_policy"] == "approval_required",
                }
                for r in rows
            ]
        }
    finally:
        db.close()


@router.post("/register")
def register(body: RegisterRequest, request: Request = None, response: Response = None):
    """Register a learner against an existing active institution under institutional onboarding controls."""
    email = body.email.strip().casefold()
    if "@" not in email or len(email) < 5 or not email.split("@", 1)[1]:
        raise HTTPException(400, "A valid institutional or personal email address is required.")

    role = body.role.strip().casefold()
    if role not in PUBLIC_REGISTRATION_ROLES:
        db = _db()
        try:
            write_audit_event(
                db,
                actor_user_id=None,
                institution_id=None,
                action="auth.register_role_escalation_blocked",
                resource_type="user",
                resource_id=None,
                outcome="denied",
            )
            db.commit()
        finally:
            db.close()
        raise HTTPException(
            400,
            f"Role '{role}' is not eligible for self-registration. Eligible roles: {', '.join(sorted(PUBLIC_REGISTRATION_ROLES))}. Clinical staff, faculty, and administrators must be provisioned by an institutional administrator.",
        )

    inst_id = (body.institution_id or "").strip()
    if not inst_id:
        raise HTTPException(400, "An existing active institution_id is required for learner registration.")

    db = _db()
    try:
        db.execute("BEGIN IMMEDIATE")
        existing_user = db.execute("SELECT user_id FROM users WHERE email_normalized=?", (email,)).fetchone()
        if existing_user:
            raise HTTPException(409, "An account with this email address already exists. Please sign in.")

        inst_row = db.execute(
            "SELECT institution_id, name, status, registration_policy, allowed_domains FROM institutions WHERE institution_id=?",
            (inst_id,),
        ).fetchone()
        if not inst_row:
            write_audit_event(
                db,
                actor_user_id=None,
                institution_id=None,
                action="auth.register_nonexistent_institution",
                resource_type="institution",
                resource_id=inst_id[:160],
                outcome="denied",
            )
            db.commit()
            raise HTTPException(
                400,
                "Selected institution does not exist. Institutions must be provisioned by an authorized administrator.",
            )
        if inst_row["status"] != "active":
            raise HTTPException(403, "Target institution is suspended or inactive.")

        policy = (inst_row["registration_policy"] or "approval_required").strip().casefold()
        if policy == "closed":
            raise HTTPException(
                403,
                "Self-registration is closed for this institution. Accounts must be provisioned by an institutional administrator.",
            )

        invite_raw = (body.invite_code or "").strip()
        allowed_domains = {
            d.strip().lstrip("@").casefold()
            for d in (inst_row["allowed_domains"] or "").split(",")
            if d.strip()
        }
        email_domain = email.split("@", 1)[1]

        if invite_raw:
            consumed = consume_institution_invitation(
                db,
                institution_id=inst_id,
                raw_code=invite_raw,
                requested_role=role,
            )
            if not consumed:
                write_audit_event(
                    db,
                    actor_user_id=None,
                    institution_id=inst_id,
                    action="auth.register_invalid_invite",
                    resource_type="institution_invitation",
                    resource_id=None,
                    outcome="denied",
                )
                db.commit()
                raise HTTPException(403, "Invalid, expired, or mismatched institutional invitation code.")
            initial_status = "active"
            verification_method = "invitation"
        elif policy == "invite_only":
            raise HTTPException(403, "An institutional invitation code is required to register for this institution.")
        elif allowed_domains and email_domain in allowed_domains and policy in {"domain_verified", "approval_required"}:
            initial_status = "active"
            verification_method = "verified_domain"
        elif policy == "domain_verified":
            write_audit_event(
                db,
                actor_user_id=None,
                institution_id=inst_id,
                action="auth.register_domain_rejected",
                resource_type="user",
                resource_id=None,
                outcome="denied",
            )
            db.commit()
            raise HTTPException(
                403,
                "Your email domain is not authorized for automatic registration at this institution. Use a verified institutional email or invitation code.",
            )
        else:
            initial_status = "pending_approval"
            verification_method = "pending_admin_approval"

        user_id = create_user(
            db,
            email=email,
            display_name=body.display_name.strip(),
            password=body.password,
            role=role,
            institution_id=inst_id,
            status=initial_status,
        )
        new_user = db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
        if initial_status == "pending_approval":
            write_audit_event(
                db,
                actor_user_id=user_id,
                institution_id=inst_id,
                action="auth.register_pending_approval",
                resource_type="user",
                resource_id=user_id,
                outcome="success",
            )
            db.commit()
            if response is not None:
                response.status_code = 202
            return {
                "authenticated": False,
                "access_token": None,
                "token_type": None,
                "approval_required": True,
                "status": "pending_approval",
                "verification_method": verification_method,
                "message": "Your learner registration has been submitted and is awaiting approval by your institutional administrator.",
                "user": _public_user(new_user, db),
            }

        token = issue_session(db, user_id, lifetime_hours=8)
        write_audit_event(
            db,
            actor_user_id=user_id,
            institution_id=inst_id,
            action="auth.register_succeeded",
            resource_type="user",
            resource_id=user_id,
            outcome="success",
        )
        db.commit()
        return {
            "authenticated": True,
            "access_token": token,
            "token_type": "bearer",
            "expires_in": 28800,
            "approval_required": False,
            "verification_method": verification_method,
            "user": _public_user(new_user, db),
        }
    finally:
        db.close()


class PasswordResetRequestBody(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class PasswordResetConfirmBody(BaseModel):
    reset_token: str = Field(min_length=12, max_length=512)
    new_password: str = Field(min_length=12, max_length=1024)


@router.post("/password-reset/request", status_code=202)
def request_password_reset(body: PasswordResetRequestBody):
    """Non-enumerating password reset request endpoint; institutional admins issue recovery tokens."""
    db = _db()
    try:
        write_audit_event(
            db,
            actor_user_id=None,
            institution_id=None,
            action="auth.password_reset_requested",
            resource_type="user",
            resource_id=None,
            outcome="success",
        )
        db.commit()
        return {
            "accepted": True,
            "message": "If an active account matches that email, contact your institutional administrator to receive a single-use recovery token.",
        }
    finally:
        db.close()


@router.post("/password-reset/confirm")
def confirm_password_reset(body: PasswordResetConfirmBody):
    """Reset an account password using a single-use recovery token and revoke all active sessions."""
    db = _db()
    try:
        db.execute("BEGIN IMMEDIATE")
        try:
            row = complete_password_reset(db, raw_token=body.reset_token, new_password=body.new_password)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        if not row:
            write_audit_event(
                db,
                actor_user_id=None,
                institution_id=None,
                action="auth.password_reset_failed",
                resource_type="password_reset_token",
                resource_id=None,
                outcome="denied",
            )
            db.commit()
            raise HTTPException(400, "Password reset token is invalid, expired, or already used.")
        db.commit()
        return {"status": "password_reset", "reauthentication_required": True}
    finally:
        db.close()


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=1024)


@router.post("/change-password")
def change_password(body: PasswordChangeRequest, authorization: str | None = Header(default=None)):
    """Change the authenticated user's password and revoke all existing sessions."""
    token = _bearer(authorization)
    db = _db()
    try:
        db.execute("BEGIN IMMEDIATE")
        session = resolve_session(db, token)
        if not session:
            raise HTTPException(401, "Session is invalid, expired, revoked, or account disabled.")
        user = db.execute("SELECT * FROM users WHERE user_id=?", (session["user_id"],)).fetchone()
        if not user or not verify_password(db, user["email_normalized"], body.current_password):
            write_audit_event(db, actor_user_id=session["user_id"],
                              institution_id=session["institution_id"],
                              action="auth.password_change_failed", resource_type="user",
                              resource_id=session["user_id"], outcome="denied")
            db.commit()
            raise HTTPException(403, "Current password is incorrect.")
        salt = secrets.token_bytes(16)
        password_hash = _password_record(body.new_password, salt, PASSWORD_ITERATIONS)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        db.execute(
            "UPDATE users SET password_salt=?,password_hash=?,password_iterations=?,updated_at=? WHERE user_id=?",
            (salt.hex(), password_hash, PASSWORD_ITERATIONS, now, session["user_id"]),
        )
        db.execute(
            "UPDATE auth_sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL",
            (now, session["user_id"]),
        )
        write_audit_event(db, actor_user_id=session["user_id"],
                          institution_id=session["institution_id"],
                          action="auth.password_changed", resource_type="user",
                          resource_id=session["user_id"], outcome="success")
        db.commit()
        return {"status": "password_changed", "reauthentication_required": True}
    finally:
        db.close()


@router.get("/me")
def current_user(authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    db = _db()
    try:
        user, status_reason = inspect_session(db, token)
        if not user:
            if status_reason == "expired":
                raise HTTPException(401, "Session has expired. Please sign in again.")
            if status_reason == "revoked":
                raise HTTPException(401, "Session has been revoked. Please sign in again.")
            raise HTTPException(401, "Session is invalid, expired, revoked, or account disabled.")
        db.commit()
        return {
            "authenticated": True,
            "user": _public_user(user, db),
        }
    finally:
        db.close()


@router.post("/logout")
def logout(authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    db = _db()
    try:
        user = resolve_session(db, token)
        if not user:
            raise HTTPException(401, "Session is invalid, expired, revoked, or account disabled.")
        revoke_session(db, token)
        write_audit_event(db, actor_user_id=user["user_id"],
                          institution_id=user["institution_id"],
                          action="auth.logout", resource_type="auth_session",
                          resource_id=None, outcome="success")
        db.commit()
        return {"logged_out": True}
    finally:
        db.close()
