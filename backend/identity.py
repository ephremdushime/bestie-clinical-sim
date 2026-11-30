"""Identity and session primitives for Bestie Clinical Sim.

Passwords are PBKDF2-hashed; raw bearer tokens are returned once and only their
hashes are persisted. Protected production HTTP routes resolve provisioned bearer
sessions through this module. WebSocket access uses separately issued, short-lived,
single-use room tickets. This is not a substitute for institutional SSO, MFA, or
external identity verification.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Iterable

PASSWORD_ITERATIONS = 310_000
TOKEN_BYTES = 32
ALLOWED_REGISTRATION_POLICIES = {
    "approval_required",
    "domain_verified",
    "invite_only",
    "closed",
}
ALLOWED_USER_STATUSES = {"active", "disabled", "locked", "pending_approval"}
_INITIALIZED_IDENTITY_DBS: set[tuple[str, int, int]] = set()
ALLOWED_ROLES = {
    "learner",
    "medical_student",
    "nursing_student",
    "educator",
    "clinical_supervisor",
    "nurse",
    "doctor",
    "senior_doctor",
    "lab_scientist",
    "radiologist",
    "pharmacist",
    "hospital_admin",
    "institution_admin",
    "platform_admin",
}
LEARNER_ROLES = {"learner", "medical_student", "nursing_student"}
EDUCATOR_ROLES = {"educator", "clinical_supervisor"}
CLINICAL_STAFF_ROLES = {"nurse", "doctor", "senior_doctor", "lab_scientist", "radiologist", "pharmacist"}
ADMIN_ROLES = {"hospital_admin", "institution_admin", "platform_admin"}
INSTITUTION_SCOPED_ROLES = ALLOWED_ROLES - {"platform_admin"}

ROLE_PERMISSIONS = {
    "learner": {"session:create", "session:read_own", "session:submit_own", "patient:assess", "investigation:order", "prescription:draft", "note:create", "osce:view", "portfolio:read_own", "ai:consult"},
    "medical_student": {"session:create", "session:read_own", "session:submit_own", "patient:assess", "investigation:order", "prescription:draft", "note:create", "osce:view", "portfolio:read_own", "ai:consult"},
    "nursing_student": {"session:create", "session:read_own", "session:submit_own", "patient:assess", "patient:observe", "note:create", "osce:view", "portfolio:read_own", "ai:consult"},
    "nurse": {"session:create", "session:read_own", "session:read_institution", "hospital:read_institution", "patient:register", "patient:triage", "patient:observe", "medication:administer", "note:create", "handover:participate", "ai:consult"},
    "doctor": {"session:create", "session:read_own", "session:read_institution", "hospital:read_institution", "patient:register", "patient:assess", "investigation:order", "prescription:create", "medication:administer", "note:create", "patient:admit", "patient:transfer", "patient:discharge", "handover:participate", "osce:view", "ai:consult"},
    "senior_doctor": {"session:create", "session:read_own", "session:read_institution", "hospital:read_institution", "hospital:manage_institution", "patient:register", "patient:assess", "investigation:order", "prescription:create", "prescription:approve", "medication:administer", "note:create", "patient:admit", "patient:transfer", "patient:discharge", "escalation:review", "case:review", "osce:view", "ai:consult"},
    "lab_scientist": {"hospital:read_institution", "investigation:read_institution", "investigation:process", "specimen:manage", "critical_result:alert"},
    "radiologist": {"hospital:read_institution", "investigation:read_institution", "imaging:report", "critical_result:alert"},
    "pharmacist": {"hospital:read_institution", "prescription:read_institution", "prescription:verify", "medication:dispense"},
    "educator": {"session:read_institution", "case:draft", "case:review", "exam:manage", "exam:close_institution", "assessment:grade", "osce:view", "portfolio:read_institution", "ai:inspect_institution"},
    "clinical_supervisor": {"session:read_institution", "case:draft", "case:review", "exam:manage", "exam:close_institution", "assessment:grade", "osce:view", "escalation:review", "portfolio:read_institution", "ai:inspect_institution"},
    "hospital_admin": {"user:manage_institution", "audit:read_institution", "hospital:read_institution", "hospital:manage_institution", "bed:manage_institution", "patient:register", "session:read_institution", "ai:inspect_institution"},
    "institution_admin": {"user:manage_institution", "audit:read_institution", "hospital:read_institution", "hospital:manage_institution", "bed:manage_institution", "patient:register", "exam:close_institution", "session:read_institution", "ai:inspect_institution"},
    "platform_admin": {"institution:manage", "user:manage_all", "audit:read_all", "hospital:manage_all", "session:read_all", "ai:inspect_all"},
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_identity_schema(db: sqlite3.Connection) -> None:
    """Create identity tables additively; caller owns connection/transaction."""
    db.executescript("""
    CREATE TABLE IF NOT EXISTS institutions (
      institution_id TEXT PRIMARY KEY,
      name TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','suspended')),
      registration_policy TEXT NOT NULL DEFAULT 'approval_required' CHECK(registration_policy IN ('approval_required','domain_verified','invite_only','closed')),
      allowed_domains TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS users (
      user_id TEXT PRIMARY KEY,
      institution_id TEXT REFERENCES institutions(institution_id),
      email_normalized TEXT NOT NULL UNIQUE,
      display_name TEXT NOT NULL,
      password_salt TEXT NOT NULL,
      password_hash TEXT NOT NULL,
      password_iterations INTEGER NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('learner','medical_student','nursing_student','educator','clinical_supervisor','nurse','doctor','senior_doctor','lab_scientist','radiologist','pharmacist','hospital_admin','institution_admin','platform_admin')),
      status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','disabled','locked','pending_approval')),
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );""")
    inst_cols = {row[1] for row in db.execute("PRAGMA table_info(institutions)").fetchall()}
    if "registration_policy" not in inst_cols:
        db.execute("ALTER TABLE institutions ADD COLUMN registration_policy TEXT NOT NULL DEFAULT 'approval_required'")
    if "allowed_domains" not in inst_cols:
        db.execute("ALTER TABLE institutions ADD COLUMN allowed_domains TEXT NOT NULL DEFAULT ''")
    row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
    if row and row[0] and ("medical_student" not in row[0] or "pending_approval" not in row[0]):
        db.executescript("""
        PRAGMA foreign_keys=OFF;
        CREATE TABLE users_new (
          user_id TEXT PRIMARY KEY,
          institution_id TEXT REFERENCES institutions(institution_id),
          email_normalized TEXT NOT NULL UNIQUE,
          display_name TEXT NOT NULL,
          password_salt TEXT NOT NULL,
          password_hash TEXT NOT NULL,
          password_iterations INTEGER NOT NULL,
          role TEXT NOT NULL CHECK(role IN ('learner','medical_student','nursing_student','educator','clinical_supervisor','nurse','doctor','senior_doctor','lab_scientist','radiologist','pharmacist','hospital_admin','institution_admin','platform_admin')),
          status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','disabled','locked','pending_approval')),
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        );
        INSERT INTO users_new SELECT * FROM users;
        DROP TABLE users;
        ALTER TABLE users_new RENAME TO users;
        PRAGMA foreign_keys=ON;
        """)
    db.executescript("""
    CREATE INDEX IF NOT EXISTS idx_users_institution_role
      ON users(institution_id, role, status);
    CREATE TABLE IF NOT EXISTS auth_sessions (
      token_hash TEXT PRIMARY KEY,
      user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
      created_at TEXT NOT NULL,
      expires_at TEXT NOT NULL,
      revoked_at TEXT,
      last_seen_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id);
    CREATE TABLE IF NOT EXISTS auth_login_attempts (
      attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
      email_normalized TEXT NOT NULL,
      attempted_at TEXT NOT NULL,
      succeeded INTEGER NOT NULL DEFAULT 0,
      client_key TEXT NOT NULL DEFAULT 'unknown'
    );
    CREATE TABLE IF NOT EXISTS institution_invitations (
      invite_id TEXT PRIMARY KEY,
      code_hash TEXT NOT NULL UNIQUE,
      institution_id TEXT NOT NULL REFERENCES institutions(institution_id) ON DELETE CASCADE,
      role TEXT NOT NULL CHECK(role IN ('learner','medical_student','nursing_student')),
      created_by_user_id TEXT REFERENCES users(user_id),
      max_uses INTEGER NOT NULL DEFAULT 1,
      uses_count INTEGER NOT NULL DEFAULT 0,
      expires_at TEXT NOT NULL,
      revoked_at TEXT,
      created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_invitations_inst ON institution_invitations(institution_id);
    CREATE TABLE IF NOT EXISTS password_reset_tokens (
      token_hash TEXT PRIMARY KEY,
      user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
      issued_by_user_id TEXT REFERENCES users(user_id),
      created_at TEXT NOT NULL,
      expires_at TEXT NOT NULL,
      used_at TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_password_reset_user ON password_reset_tokens(user_id);
    CREATE TABLE IF NOT EXISTS audit_events (
      event_id TEXT PRIMARY KEY,
      actor_user_id TEXT REFERENCES users(user_id),
      institution_id TEXT REFERENCES institutions(institution_id),
      action TEXT NOT NULL,
      resource_type TEXT NOT NULL,
      resource_id TEXT,
      outcome TEXT NOT NULL CHECK(outcome IN ('success','denied','failure')),
      metadata_json TEXT NOT NULL DEFAULT '{}',
      created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_audit_institution_time
      ON audit_events(institution_id, created_at);
    CREATE TRIGGER IF NOT EXISTS audit_events_no_update
      BEFORE UPDATE ON audit_events
      BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END;
    CREATE TRIGGER IF NOT EXISTS audit_events_no_delete
      BEFORE DELETE ON audit_events
      BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END;
    """)
    attempt_cols = {r[1] for r in db.execute("PRAGMA table_info(auth_login_attempts)").fetchall()}
    if "client_key" not in attempt_cols:
        db.execute("ALTER TABLE auth_login_attempts ADD COLUMN client_key TEXT NOT NULL DEFAULT 'unknown'")
    db.execute("CREATE INDEX IF NOT EXISTS idx_auth_login_attempts_email_time ON auth_login_attempts(email_normalized, attempted_at)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_auth_login_attempts_client_time ON auth_login_attempts(client_key, attempted_at)")


def _db_identity_key(db_path: Path | str) -> tuple[str, int, int] | None:
    resolved = Path(db_path).resolve()
    try:
        st = resolved.stat()
        return (str(resolved), st.st_dev, st.st_ino)
    except OSError:
        return None


def ensure_identity_schema(db_path: Path | str) -> None:
    """Initialize/migrate identity schema once per database file (startup / first touch)."""
    key = _db_identity_key(db_path)
    if key is not None and key in _INITIALIZED_IDENTITY_DBS:
        return
    db = sqlite3.connect(db_path, timeout=20)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        init_identity_schema(db)
        db.commit()
    finally:
        db.close()
    final_key = _db_identity_key(db_path)
    if final_key is not None:
        _INITIALIZED_IDENTITY_DBS.add(final_key)


def _password_record(password: str, salt: bytes, iterations: int = PASSWORD_ITERATIONS) -> str:
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters.")
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return derived.hex()


def create_user(
    db: sqlite3.Connection, *, email: str, display_name: str, password: str,
    role: str, institution_id: str | None = None, user_id: str | None = None,
    status: str = "active",
) -> str:
    """Create a user; administrative authorization must be checked by the caller."""
    email_normalized = email.strip().casefold()
    if not email_normalized or "@" not in email_normalized:
        raise ValueError("A valid email address is required.")
    if not display_name.strip():
        raise ValueError("Display name is required.")
    if role not in ALLOWED_ROLES:
        raise ValueError("Unsupported role.")
    if status not in {"active", "pending_approval"}:
        raise ValueError("Initial user status must be 'active' or 'pending_approval'.")
    if role in INSTITUTION_SCOPED_ROLES and not institution_id:
        raise ValueError("Institution-scoped roles require an institution.")
    if role == "platform_admin" and institution_id:
        raise ValueError("Platform administrators must not be institution-scoped.")
    salt = secrets.token_bytes(16)
    password_hash = _password_record(password, salt)
    uid = user_id or secrets.token_urlsafe(16)
    now = utc_now()
    db.execute(
        """INSERT INTO users(user_id,institution_id,email_normalized,display_name,
           password_salt,password_hash,password_iterations,role,status,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (uid, institution_id, email_normalized, display_name.strip(), salt.hex(),
         password_hash, PASSWORD_ITERATIONS, role, status, now, now),
    )
    return uid


def verify_password_with_status(
    db: sqlite3.Connection, email: str, password: str
) -> tuple[sqlite3.Row | None, str]:
    """Verify credentials with timing-leakage mitigation and distinguish pending_approval ONLY after valid password proof."""
    row = db.execute(
        "SELECT * FROM users WHERE email_normalized=?", (email.strip().casefold(),)
    ).fetchone()
    if not row:
        _password_record(password if len(password) >= 12 else "invalid-password-placeholder", b"\0" * 16)
        return None, "invalid"
    if row["role"] in INSTITUTION_SCOPED_ROLES and not row["institution_id"]:
        _password_record(password if len(password) >= 12 else "invalid-password-placeholder", b"\0" * 16)
        return None, "invalid"
    if row["institution_id"]:
        institution = db.execute(
            "SELECT status FROM institutions WHERE institution_id=?",
            (row["institution_id"],),
        ).fetchone()
        if not institution or institution["status"] != "active":
            _password_record(password if len(password) >= 12 else "invalid-password-placeholder", b"\0" * 16)
            return None, "invalid"
    try:
        candidate = _password_record(password, bytes.fromhex(row["password_salt"]), row["password_iterations"])
    except (ValueError, TypeError):
        return None, "invalid"
    if not hmac.compare_digest(candidate, row["password_hash"]):
        return None, "invalid"
    if row["status"] == "pending_approval":
        return None, "pending_approval"
    if row["status"] != "active":
        return None, "invalid"
    return row, "valid"


def verify_password(db: sqlite3.Connection, email: str, password: str) -> sqlite3.Row | None:
    """Return active user row on success; generic None for unknown/disabled/pending/wrong password."""
    row, status = verify_password_with_status(db, email, password)
    return row if status == "valid" else None


def issue_session(db: sqlite3.Connection, user_id: str, *, lifetime_hours: int = 8) -> str:
    """Issue a random bearer token; only its SHA-256 digest is persisted."""
    if not 1 <= lifetime_hours <= 24:
        raise ValueError("Session lifetime must be between 1 and 24 hours.")
    row = db.execute("SELECT status FROM users WHERE user_id=?", (user_id,)).fetchone()
    if not row or row["status"] != "active":
        raise ValueError("Cannot issue a session for an inactive or missing user.")
    token = secrets.token_urlsafe(TOKEN_BYTES)
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now_dt = datetime.now(timezone.utc)
    db.execute(
        "INSERT INTO auth_sessions(token_hash,user_id,created_at,expires_at,last_seen_at) VALUES(?,?,?,?,?)",
        (digest, user_id, now_dt.isoformat(timespec="seconds"),
         (now_dt + timedelta(hours=lifetime_hours)).isoformat(timespec="seconds"),
         now_dt.isoformat(timespec="seconds")),
    )
    return token


def inspect_session(db: sqlite3.Connection, token: str) -> tuple[sqlite3.Row | None, str]:
    """Resolve a bearer session and return (user_row, reason_code)."""
    if not token or len(token) > 512:
        return None, "invalid"
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    row = db.execute(
        """SELECT u.user_id,u.institution_id,u.email_normalized,u.display_name,u.role,
                  u.status,s.expires_at,s.revoked_at,i.status AS institution_status,
                  i.name AS institution_name
           FROM auth_sessions s JOIN users u ON u.user_id=s.user_id
           LEFT JOIN institutions i ON i.institution_id=u.institution_id
           WHERE s.token_hash=?""", (digest,)
    ).fetchone()
    if not row:
        return None, "invalid"
    if row["revoked_at"]:
        return None, "revoked"
    try:
        if datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
            return None, "expired"
    except ValueError:
        return None, "invalid"
    if row["status"] != "active":
        return None, "account_inactive"
    if row["role"] in INSTITUTION_SCOPED_ROLES and not row["institution_id"]:
        return None, "account_inactive"
    if row["institution_id"] and row["institution_status"] != "active":
        return None, "institution_suspended"
    db.execute("UPDATE auth_sessions SET last_seen_at=? WHERE token_hash=?", (utc_now(), digest))
    return row, "valid"


def resolve_session(db: sqlite3.Connection, token: str) -> sqlite3.Row | None:
    """Resolve a non-revoked, unexpired session for an active user."""
    row, status = inspect_session(db, token)
    return row if status == "valid" else None


def create_institution_invitation(
    db: sqlite3.Connection,
    *,
    institution_id: str,
    role: str = "medical_student",
    created_by_user_id: str | None = None,
    max_uses: int = 1,
    lifetime_hours: int = 168,
) -> dict:
    """Create a hashed institutional learner invitation code (returned once in plaintext)."""
    role_clean = role.strip().casefold()
    if role_clean not in LEARNER_ROLES:
        raise ValueError("Invitation codes may only grant learner roles (learner, medical_student, nursing_student).")
    if max_uses < 1 or max_uses > 500:
        raise ValueError("max_uses must be between 1 and 500.")
    if lifetime_hours < 1 or lifetime_hours > 24 * 90:
        raise ValueError("lifetime_hours must be between 1 and 2160.")
    inst = db.execute("SELECT status FROM institutions WHERE institution_id=?", (institution_id,)).fetchone()
    if not inst or inst["status"] != "active":
        raise ValueError("Target institution does not exist or is not active.")
    raw_code = "INV-" + secrets.token_urlsafe(12)
    code_hash = hashlib.sha256(raw_code.encode("utf-8")).hexdigest()
    invite_id = secrets.token_urlsafe(12)
    now_dt = datetime.now(timezone.utc)
    expires_at = (now_dt + timedelta(hours=lifetime_hours)).isoformat(timespec="seconds")
    db.execute(
        """INSERT INTO institution_invitations(
             invite_id, code_hash, institution_id, role, created_by_user_id,
             max_uses, uses_count, expires_at, created_at
           ) VALUES(?,?,?,?,?,?,0,?,?)""",
        (invite_id, code_hash, institution_id, role_clean, created_by_user_id,
         max_uses, expires_at, now_dt.isoformat(timespec="seconds")),
    )
    return {
        "invite_id": invite_id,
        "invite_code": raw_code,
        "institution_id": institution_id,
        "role": role_clean,
        "max_uses": max_uses,
        "expires_at": expires_at,
    }


def consume_institution_invitation(
    db: sqlite3.Connection,
    *,
    institution_id: str,
    raw_code: str,
    requested_role: str,
) -> sqlite3.Row | None:
    """Atomically validate and consume an institutional invitation code."""
    code = raw_code.strip()
    if not code:
        return None
    code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
    row = db.execute(
        "SELECT * FROM institution_invitations WHERE code_hash=?", (code_hash,)
    ).fetchone()
    if not row or row["revoked_at"]:
        return None
    if row["institution_id"] != institution_id:
        return None
    if row["role"] != requested_role:
        return None
    if row["uses_count"] >= row["max_uses"]:
        return None
    try:
        if datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
            return None
    except ValueError:
        return None
    cur = db.execute(
        """UPDATE institution_invitations
           SET uses_count = uses_count + 1
           WHERE invite_id=? AND uses_count < max_uses AND revoked_at IS NULL""",
        (row["invite_id"],),
    )
    return row if cur.rowcount == 1 else None


def issue_password_reset_token(
    db: sqlite3.Connection,
    *,
    user_id: str,
    issued_by_user_id: str | None = None,
    lifetime_minutes: int = 30,
) -> dict:
    """Issue a single-use SHA-256 hashed password recovery token for an active user."""
    if not 5 <= lifetime_minutes <= 1440:
        raise ValueError("Reset token lifetime must be between 5 and 1440 minutes.")
    user = db.execute("SELECT user_id, institution_id, status FROM users WHERE user_id=?", (user_id,)).fetchone()
    if not user or user["status"] != "active":
        raise ValueError("Cannot issue a password reset token for a missing or inactive account.")
    raw_token = "rst_" + secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now_dt = datetime.now(timezone.utc)
    expires_at = (now_dt + timedelta(minutes=lifetime_minutes)).isoformat(timespec="seconds")
    # Invalidate any prior unused reset tokens for this user
    db.execute(
        "UPDATE password_reset_tokens SET used_at=? WHERE user_id=? AND used_at IS NULL",
        (now_dt.isoformat(timespec="seconds"), user_id),
    )
    db.execute(
        """INSERT INTO password_reset_tokens(token_hash, user_id, issued_by_user_id, created_at, expires_at)
           VALUES(?,?,?,?,?)""",
        (token_hash, user_id, issued_by_user_id, now_dt.isoformat(timespec="seconds"), expires_at),
    )
    return {"reset_token": raw_token, "expires_at": expires_at, "user_id": user_id}


def complete_password_reset(
    db: sqlite3.Connection,
    *,
    raw_token: str,
    new_password: str,
) -> sqlite3.Row | None:
    """Validate a single-use reset token, update PBKDF2 hash, and revoke all existing sessions."""
    token = raw_token.strip()
    if not token or len(token) > 512:
        return None
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    row = db.execute(
        """SELECT t.token_hash, t.user_id, t.expires_at, t.used_at,
                  u.institution_id, u.status, u.email_normalized,
                  i.status AS institution_status
           FROM password_reset_tokens t
           JOIN users u ON u.user_id = t.user_id
           LEFT JOIN institutions i ON i.institution_id = u.institution_id
           WHERE t.token_hash=?""",
        (token_hash,),
    ).fetchone()
    if not row or row["used_at"] or row["status"] != "active":
        return None
    if row["institution_id"] and row["institution_status"] != "active":
        return None
    try:
        if datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
            return None
    except ValueError:
        return None
    salt = secrets.token_bytes(16)
    password_hash = _password_record(new_password, salt, PASSWORD_ITERATIONS)
    now = utc_now()
    cur = db.execute(
        "UPDATE password_reset_tokens SET used_at=? WHERE token_hash=? AND used_at IS NULL",
        (now, token_hash),
    )
    if cur.rowcount != 1:
        return None
    db.execute(
        "UPDATE users SET password_salt=?,password_hash=?,password_iterations=?,updated_at=? WHERE user_id=?",
        (salt.hex(), password_hash, PASSWORD_ITERATIONS, now, row["user_id"]),
    )
    db.execute(
        "UPDATE auth_sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL",
        (now, row["user_id"]),
    )
    write_audit_event(
        db,
        actor_user_id=row["user_id"],
        institution_id=row["institution_id"],
        action="auth.password_reset_completed",
        resource_type="user",
        resource_id=row["user_id"],
        outcome="success",
    )
    return row


def revoke_session(db: sqlite3.Connection, token: str) -> bool:
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    cur = db.execute(
        "UPDATE auth_sessions SET revoked_at=? WHERE token_hash=? AND revoked_at IS NULL",
        (utc_now(), digest),
    )
    return cur.rowcount == 1


def has_permission(user: sqlite3.Row | dict, permission: str, *, institution_id: str | None = None) -> bool:
    """Role + tenant guard. Platform admin permissions are intentionally explicit."""
    role = user["role"]
    if permission not in ROLE_PERMISSIONS.get(role, set()):
        return False
    if role != "platform_admin" and institution_id is not None:
        return user["institution_id"] == institution_id
    return True


def has_any_permission(user: sqlite3.Row | dict, permissions: Iterable[str], *, institution_id: str | None = None) -> bool:
    """True when the user holds at least one listed permission within institution scope."""
    return any(has_permission(user, perm, institution_id=institution_id) for perm in permissions)


def list_users_for_admin(
    db: sqlite3.Connection,
    *,
    institution_id: str | None = None,
    role: str | None = None,
    limit: int = 200,
) -> list[dict]:
    """List user accounts (without password secrets) scoped by institution when specified."""
    clauses: list[str] = []
    params: list = []
    if institution_id is not None:
        clauses.append("u.institution_id = ?")
        params.append(institution_id)
    if role:
        clauses.append("u.role = ?")
        params.append(role)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = db.execute(
        f"""SELECT u.user_id, u.institution_id, i.name AS institution_name,
                   u.email_normalized AS email, u.display_name, u.role, u.status,
                   u.created_at, u.updated_at
            FROM users u
            LEFT JOIN institutions i ON i.institution_id = u.institution_id
            {where}
            ORDER BY u.created_at DESC
            LIMIT ?""",
        params + [limit],
    ).fetchall()
    return [dict(r) for r in rows]


def update_user_by_admin(
    db: sqlite3.Connection,
    *,
    target_user_id: str,
    actor: sqlite3.Row | dict,
    role: str | None = None,
    status: str | None = None,
    display_name: str | None = None,
) -> dict:
    """Update role, status, or display_name for an existing user while enforcing tenant & escalation limits."""
    row = db.execute("SELECT * FROM users WHERE user_id=?", (target_user_id,)).fetchone()
    if not row:
        raise LookupError("User account not found.")

    actor_role = actor["role"]
    if actor_role != "platform_admin":
        if not has_permission(actor, "user:manage_institution", institution_id=row["institution_id"]):
            raise PermissionError("You cannot manage user accounts outside your institution.")
        if row["role"] == "platform_admin":
            raise PermissionError("Institution administrators cannot modify platform administrator accounts.")

    if target_user_id == actor["user_id"] and status and status != "active":
        raise ValueError("Administrators cannot disable their own active account.")

    new_role = row["role"]
    if role is not None:
        new_role = role.strip().casefold()
        if new_role not in ALLOWED_ROLES:
            raise ValueError("Unsupported role.")
        if new_role == "platform_admin" and actor_role != "platform_admin":
            raise PermissionError("Only platform administrators can assign the platform_admin role.")
        if new_role in INSTITUTION_SCOPED_ROLES and not row["institution_id"]:
            raise ValueError("Institution-scoped roles require an institution assignment.")
        if new_role == "platform_admin" and row["institution_id"]:
            raise ValueError("Platform administrators must not be bound to a single institution.")

    new_status = row["status"]
    if status is not None:
        new_status = status.strip().casefold()
        if new_status not in ALLOWED_USER_STATUSES:
            raise ValueError("Invalid account status.")

    new_name = row["display_name"]
    if display_name is not None:
        if not display_name.strip():
            raise ValueError("Display name cannot be empty.")
        new_name = display_name.strip()

    now = utc_now()
    db.execute(
        "UPDATE users SET role=?, status=?, display_name=?, updated_at=? WHERE user_id=?",
        (new_role, new_status, new_name, now, target_user_id),
    )
    if new_status != "active":
        db.execute(
            "UPDATE auth_sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL",
            (now, target_user_id),
        )

    audit_action = "admin.user_approved" if (row["status"] == "pending_approval" and new_status == "active") else "admin.user_updated"
    write_audit_event(
        db,
        actor_user_id=actor["user_id"],
        institution_id=row["institution_id"],
        action=audit_action,
        resource_type="user",
        resource_id=target_user_id,
        outcome="success",
    )
    updated = db.execute(
        """SELECT u.user_id, u.institution_id, i.name AS institution_name,
                  u.email_normalized AS email, u.display_name, u.role, u.status,
                  u.created_at, u.updated_at
           FROM users u LEFT JOIN institutions i ON i.institution_id = u.institution_id
           WHERE u.user_id=?""",
        (target_user_id,),
    ).fetchone()
    return dict(updated)


def write_audit_event(
    db: sqlite3.Connection, *, actor_user_id: str | None, institution_id: str | None,
    action: str, resource_type: str, resource_id: str | None, outcome: str,
    metadata_json: str = "{}",
) -> str:
    """Append-only application interface; do not put passwords, tokens, or patient data in metadata."""
    if outcome not in {"success", "denied", "failure"}:
        raise ValueError("Invalid audit outcome.")
    if not action.strip() or not resource_type.strip():
        raise ValueError("Audit action and resource type are required.")
    event_id = secrets.token_urlsafe(16)
    db.execute(
        """INSERT INTO audit_events(event_id,actor_user_id,institution_id,action,
           resource_type,resource_id,outcome,metadata_json,created_at)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (event_id, actor_user_id, institution_id, action, resource_type,
         resource_id, outcome, metadata_json, utc_now()),
    )
    return event_id
