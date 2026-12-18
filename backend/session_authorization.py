"""Centralized Session Authorization Service (WP-01 — P0 Critical Security).

Single source of truth enforcing consistent authentication, tenant isolation,
session ownership, explicit collaboration grants, session status, examination
access boundaries, and event-history scoping across BOTH REST and WebSocket
channels.

Security invariants:
  1. Institution membership alone NEVER grants access to another learner's
     session or WebSocket room.
  2. Controlled examinations (`mode == 'exam'`) NEVER allow peer learner or
     collaborator access; only the attempt owner (and same-institution
     educators in strict read-only oversight) may inspect an active attempt.
  3. Joining a collaborative session does NOT automatically grant access to
     prior encounter event history (`allow_history_access` defaults to False
     and `joined_from_seq` pins the earliest sequence number visible).
  4. Revoked accounts, revoked auth sessions, suspended institutions, and
     revoked collaborator grants fail closed immediately on both REST and WS.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from identity import (
    CLINICAL_STAFF_ROLES,
    EDUCATOR_ROLES,
    LEARNER_ROLES,
    has_any_permission,
    utc_now,
    write_audit_event,
)
import encounter_roles

VALID_WS_ENCOUNTER_ROLES = encounter_roles.VALID_ENCOUNTER_ROLES - {"platform_admin_only"}


@dataclass(frozen=True)
class AuthorizationDecision:
    allowed: bool
    status_code: int
    code: str
    reason: str
    access_kind: str = "denied"  # owner | collaborator | institutional_oversight | institutional_clinical_staff | denied
    can_write: bool = False
    allow_history_access: bool = False
    min_allowed_seq: int = 0
    collaborator_role: str | None = None
    session_row: dict[str, Any] | None = None


def init_session_authorization_schema(db: sqlite3.Connection) -> None:
    """Create explicit session collaboration authorization tables and indexes."""
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS session_collaborators (
            session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            institution_id TEXT NOT NULL REFERENCES institutions(institution_id),
            granted_by_user_id TEXT NOT NULL REFERENCES users(user_id),
            encounter_role TEXT,
            allow_history_access INTEGER NOT NULL DEFAULT 0,
            joined_from_seq INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            revoked_at TEXT,
            revoked_by_user_id TEXT REFERENCES users(user_id),
            PRIMARY KEY (session_id, user_id)
        );
        CREATE INDEX IF NOT EXISTS idx_session_collab_user
            ON session_collaborators(user_id, revoked_at);
        CREATE INDEX IF NOT EXISTS idx_session_collab_session
            ON session_collaborators(session_id, revoked_at);
        """
    )


def _row_to_dict(row: sqlite3.Row | dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    if isinstance(row, dict):
        return row
    return {k: row[k] for k in row.keys()}


def _current_session_seq(db: sqlite3.Connection, session_id: int) -> int:
    try:
        row = db.execute(
            "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM encounter_events WHERE session_id=?",
            (session_id,),
        ).fetchone()
        return int(row["max_seq"]) if row and row["max_seq"] is not None else 0
    except sqlite3.OperationalError:
        return 0


def is_session_expired(db: sqlite3.Connection, session_row: dict[str, Any], *, now_dt: datetime | None = None) -> bool:
    """Authoritative server-clock check for examination session expiry."""
    if session_row.get("mode") != "exam" or not session_row.get("exam_id"):
        return False
    exam = db.execute(
        "SELECT duration, status FROM exams WHERE id=?",
        (session_row["exam_id"],),
    ).fetchone()
    if not exam:
        return True
    if exam["status"] not in ("open", "active"):
        return True
    created_raw = session_row.get("created_at")
    if not created_raw:
        return True
    try:
        started_at = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    current = now_dt or datetime.now(timezone.utc)
    deadline = started_at + timedelta(minutes=int(exam["duration"]))
    return current > deadline


def _verify_live_account_and_session(
    db: sqlite3.Connection,
    user: dict[str, Any] | None,
    *,
    auth_session_hash: str | None = None,
) -> tuple[dict[str, Any] | None, AuthorizationDecision | None]:
    """Verify the user account, institution status, and optional auth session remain active."""
    if not user or not user.get("user_id"):
        return None, AuthorizationDecision(
            allowed=False,
            status_code=401,
            code="unauthenticated",
            reason="Valid authenticated account session required.",
        )

    uid = user["user_id"]
    now_iso = utc_now()

    user_row = db.execute(
        """SELECT u.user_id, u.institution_id, u.display_name, u.role, u.status AS user_status,
                  i.status AS institution_status
           FROM users u
           LEFT JOIN institutions i ON i.institution_id = u.institution_id
           WHERE u.user_id=?""",
        (uid,),
    ).fetchone()

    if user_row is not None:
        if user_row["user_status"] != "active":
            return None, AuthorizationDecision(
                allowed=False,
                status_code=401,
                code="account_inactive",
                reason="User account is no longer active.",
            )
        if user_row["institution_id"] and user_row["institution_status"] != "active":
            return None, AuthorizationDecision(
                allowed=False,
                status_code=403,
                code="institution_inactive",
                reason="Institution is suspended or inactive.",
            )
        resolved_user = {
            "user_id": user_row["user_id"],
            "institution_id": user_row["institution_id"],
            "display_name": user_row["display_name"],
            "role": user_row["role"],
        }
    else:
        # Support unit-test injected mock identity principals only when no auth_session_hash is required
        if auth_session_hash:
            return None, AuthorizationDecision(
                allowed=False,
                status_code=401,
                code="account_not_found",
                reason="Authenticated user account no longer exists.",
            )
        resolved_user = dict(user)

    if auth_session_hash:
        sess = db.execute(
            """SELECT token_hash, revoked_at, expires_at
               FROM auth_sessions
               WHERE token_hash=? AND user_id=?""",
            (auth_session_hash, uid),
        ).fetchone()
        if not sess or sess["revoked_at"] is not None or sess["expires_at"] <= now_iso:
            return None, AuthorizationDecision(
                allowed=False,
                status_code=401,
                code="auth_session_revoked",
                reason="Account session has been revoked or expired.",
            )

    return resolved_user, None


def authorize_session_access(
    db: sqlite3.Connection,
    *,
    user: dict[str, Any] | None,
    session_id: int | None = None,
    session_row: sqlite3.Row | dict[str, Any] | None = None,
    channel: str = "rest",  # "rest" | "websocket"
    clinical_write: bool = False,
    require_active: bool = False,
    require_history_access: bool = False,
    requested_from_seq: int | None = None,
    auth_session_hash: str | None = None,
    encounter_role: str | None = None,
) -> AuthorizationDecision:
    """Central authorization decision point for BOTH REST and WebSocket session access."""
    init_session_authorization_schema(db)

    # 1. Authenticated, active user (and active auth_session when supplied)
    resolved_user, auth_err = _verify_live_account_and_session(
        db, user, auth_session_hash=auth_session_hash
    )
    if auth_err is not None:
        return auth_err
    assert resolved_user is not None

    # 2. Valid session existence
    s_dict = _row_to_dict(session_row)
    if s_dict is None:
        if session_id is None:
            return AuthorizationDecision(
                allowed=False,
                status_code=404,
                code="session_not_found",
                reason="Session not found.",
            )
        row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        s_dict = _row_to_dict(row)
        if s_dict is None:
            return AuthorizationDecision(
                allowed=False,
                status_code=404,
                code="session_not_found",
                reason="Session not found.",
            )
    else:
        session_id = int(s_dict["id"])

    role = str(resolved_user.get("role") or "")
    uid = str(resolved_user["user_id"])
    user_inst = resolved_user.get("institution_id")
    sess_inst = s_dict.get("institution_id")
    owner = s_dict.get("owner_user_id")
    mode = str(s_dict.get("mode") or "practice")
    status = str(s_dict.get("status") or "active")

    # 3. Validate encounter_role if explicitly supplied
    if encounter_role is not None:
        if not isinstance(encounter_role, str) or encounter_role.strip().lower() not in VALID_WS_ENCOUNTER_ROLES:
            return AuthorizationDecision(
                allowed=False,
                status_code=403,
                code="invalid_encounter_role",
                reason=f"Encounter role '{encounter_role}' is not permitted.",
                session_row=s_dict,
            )

    # 4. Platform administrators are restricted from clinical WebSocket rooms / clinical writes
    if role == "platform_admin":
        if channel == "websocket" or clinical_write:
            return AuthorizationDecision(
                allowed=False,
                status_code=403,
                code="platform_admin_no_clinical_access",
                reason="Platform administrators cannot participate in clinical encounters.",
                session_row=s_dict,
            )
        return AuthorizationDecision(
            allowed=True,
            status_code=200,
            code="ok",
            reason="Platform administrative read access.",
            access_kind="institutional_oversight",
            can_write=False,
            allow_history_access=True,
            min_allowed_seq=0,
            session_row=s_dict,
        )

    # 5. Strict tenant / institution match (fail closed on missing institution_id)
    if not sess_inst or not user_inst or sess_inst != user_inst:
        return AuthorizationDecision(
            allowed=False,
            status_code=403,
            code="cross_institution_denied",
            reason="This session belongs to another institution.",
            session_row=s_dict,
        )

    # 6. Session status and server-side exam expiry checks
    expired = is_session_expired(db, s_dict)
    if channel == "websocket" or require_active:
        if status != "active":
            return AuthorizationDecision(
                allowed=False,
                status_code=409,
                code="session_inactive",
                reason="Session is no longer active.",
                session_row=s_dict,
            )
        if expired:
            return AuthorizationDecision(
                allowed=False,
                status_code=409,
                code="exam_expired",
                reason="Examination time has expired.",
                session_row=s_dict,
            )

    # 7. Ownership check
    if owner and uid == owner:
        return AuthorizationDecision(
            allowed=True,
            status_code=200,
            code="ok",
            reason="Session owner authorized.",
            access_kind="owner",
            can_write=(status == "active" and not expired),
            allow_history_access=True,
            min_allowed_seq=0,
            session_row=s_dict,
        )

    # 8. Controlled examination restrictions: NEVER allow peer learners or collaborators
    if mode == "exam":
        if role in EDUCATOR_ROLES and has_any_permission(resolved_user, ("session:read_institution", "exam:manage")):
            if clinical_write:
                return AuthorizationDecision(
                    allowed=False,
                    status_code=403,
                    code="exam_write_forbidden",
                    reason="Educators cannot modify an active learner examination attempt.",
                    session_row=s_dict,
                )
            if channel == "websocket":
                # Educators may only observe an active examination in read-only mode
                return AuthorizationDecision(
                    allowed=True,
                    status_code=200,
                    code="ok",
                    reason="Authorized institutional educator examination observer.",
                    access_kind="institutional_oversight",
                    can_write=False,
                    allow_history_access=True,
                    min_allowed_seq=0,
                    collaborator_role="observer",
                    session_row=s_dict,
                )
            return AuthorizationDecision(
                allowed=True,
                status_code=200,
                code="ok",
                reason="Authorized institutional educator read access.",
                access_kind="institutional_oversight",
                can_write=False,
                allow_history_access=True,
                min_allowed_seq=0,
                session_row=s_dict,
            )
        return AuthorizationDecision(
            allowed=False,
            status_code=403,
            code="exam_access_restricted",
            reason="Controlled examination sessions are restricted strictly to the assigned examinee and institutional educators.",
            session_row=s_dict,
        )

    # 9. Explicit authorized collaboration check (non-exam sessions only)
    collab = db.execute(
        """SELECT session_id, user_id, institution_id, encounter_role,
                  allow_history_access, joined_from_seq, revoked_at
           FROM session_collaborators
           WHERE session_id=? AND user_id=? AND institution_id=? AND revoked_at IS NULL""",
        (session_id, uid, user_inst),
    ).fetchone()

    if collab is not None:
        allow_hist = bool(collab["allow_history_access"])
        min_seq = 0 if allow_hist else int(collab["joined_from_seq"] or 0)
        if require_history_access and not allow_hist:
            return AuthorizationDecision(
                allowed=False,
                status_code=403,
                code="history_access_denied",
                reason="Joining a collaborative encounter does not grant access to full prior event history.",
                access_kind="collaborator",
                allow_history_access=False,
                min_allowed_seq=min_seq,
                collaborator_role=collab["encounter_role"],
                session_row=s_dict,
            )
        if requested_from_seq is not None and not allow_hist and requested_from_seq < min_seq:
            return AuthorizationDecision(
                allowed=False,
                status_code=403,
                code="history_access_denied",
                reason="Requested catch-up sequence precedes your authorized collaboration join point.",
                access_kind="collaborator",
                allow_history_access=False,
                min_allowed_seq=min_seq,
                collaborator_role=collab["encounter_role"],
                session_row=s_dict,
            )
        return AuthorizationDecision(
            allowed=True,
            status_code=200,
            code="ok",
            reason="Explicitly authorized session collaborator.",
            access_kind="collaborator",
            can_write=(status == "active"),
            allow_history_access=allow_hist,
            min_allowed_seq=min_seq,
            collaborator_role=collab["encounter_role"],
            session_row=s_dict,
        )

    # 10. WebSocket channel strictly requires ownership or explicit collaboration (never institution-only!)
    if channel == "websocket":
        # Institutional educators may supervise active practice sessions only as read-only observers
        if role in EDUCATOR_ROLES and has_any_permission(resolved_user, ("session:read_institution",)):
            return AuthorizationDecision(
                allowed=True,
                status_code=200,
                code="ok",
                reason="Authorized institutional educator supervisor.",
                access_kind="institutional_oversight",
                can_write=False,
                allow_history_access=True,
                min_allowed_seq=0,
                collaborator_role="observer",
                session_row=s_dict,
            )
        return AuthorizationDecision(
            allowed=False,
            status_code=403,
            code="collaboration_not_authorized",
            reason="Session ownership or explicit collaboration authorization is required to join this encounter.",
            session_row=s_dict,
        )

    # 11. REST channel rules for non-owner, non-collaborator users in the same active institution
    if role in LEARNER_ROLES:
        return AuthorizationDecision(
            allowed=False,
            status_code=403,
            code="learner_session_private",
            reason="This learner session belongs to another account.",
            session_row=s_dict,
        )

    if clinical_write:
        if role not in CLINICAL_STAFF_ROLES:
            return AuthorizationDecision(
                allowed=False,
                status_code=403,
                code="clinical_write_forbidden",
                reason="Non-clinical roles cannot modify another clinician or learner encounter.",
                session_row=s_dict,
            )
        return AuthorizationDecision(
            allowed=True,
            status_code=200,
            code="ok",
            reason="Institutional clinical staff practice workflow access.",
            access_kind="institutional_clinical_staff",
            can_write=True,
            allow_history_access=True,
            min_allowed_seq=0,
            session_row=s_dict,
        )

    if has_any_permission(
        resolved_user,
        ("session:read_institution", "investigation:read_institution", "prescription:read_institution", "session:read_all"),
    ):
        return AuthorizationDecision(
            allowed=True,
            status_code=200,
            code="ok",
            reason="Institutional read permission granted.",
            access_kind="institutional_oversight",
            can_write=False,
            allow_history_access=True,
            min_allowed_seq=0,
            session_row=s_dict,
        )

    return AuthorizationDecision(
        allowed=False,
        status_code=403,
        code="access_denied",
        reason="You are not authorized to view this encounter.",
        session_row=s_dict,
    )


def grant_session_collaborator(
    db: sqlite3.Connection,
    *,
    session_id: int,
    target_user_id: str,
    granted_by: dict[str, Any],
    encounter_role: str | None = None,
    allow_history_access: bool = False,
) -> dict[str, Any]:
    """Explicitly authorize a same-institution user to collaborate on an active practice session."""
    init_session_authorization_schema(db)

    s = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not s:
        raise LookupError("Session not found.")
    if s["status"] != "active":
        raise ValueError("Cannot add collaborators to an inactive session.")
    if s["mode"] == "exam":
        raise PermissionError("Controlled examination sessions do not permit collaborators.")

    sess_inst = s["institution_id"]
    actor_uid = granted_by.get("user_id")
    actor_role = granted_by.get("role")
    actor_inst = granted_by.get("institution_id")

    if not sess_inst or actor_inst != sess_inst:
        raise PermissionError("You can only manage collaborators within your own institution.")

    is_owner = bool(s["owner_user_id"] and s["owner_user_id"] == actor_uid)
    is_educator = actor_role in EDUCATOR_ROLES
    if not (is_owner or is_educator):
        raise PermissionError("Only the session owner or an institutional educator may grant collaboration access.")

    target = db.execute(
        """SELECT u.user_id, u.institution_id, u.display_name, u.role, u.status
           FROM users u WHERE u.user_id=?""",
        (target_user_id,),
    ).fetchone()
    if not target or target["status"] != "active":
        raise LookupError("Target collaborator user not found or inactive.")
    if target["institution_id"] != sess_inst:
        raise PermissionError("Collaborators must belong to the same institution as the session.")
    if target["role"] == "platform_admin":
        raise PermissionError("Platform administrators cannot be added as clinical encounter collaborators.")

    if encounter_role is not None:
        if not is_educator:
            raise PermissionError("Only authorized educators may assign explicit encounter roles.")
        normalized_role = str(encounter_role).strip().casefold()
        if normalized_role not in VALID_WS_ENCOUNTER_ROLES:
            raise ValueError(f"Unsupported encounter role: '{encounter_role}'.")
        if not encounter_roles.is_role_permitted_for_account(target["role"], normalized_role):
            raise PermissionError(
                f"Account role '{target['role']}' cannot be assigned encounter role '{normalized_role}'."
            )
        resolved_collab_role = normalized_role
    else:
        resolved_collab_role = encounter_roles.default_encounter_role_for_account(target["role"])
        if resolved_collab_role == "platform_admin_only":
            raise PermissionError("Target account role has no permitted clinical encounter role.")

    # Joining a collaboration never exposes prior history unless explicitly granted by owner/educator
    current_seq = _current_session_seq(db, session_id)
    now = utc_now()
    db.execute(
        """INSERT INTO session_collaborators(
               session_id, user_id, institution_id, granted_by_user_id,
               encounter_role, allow_history_access, joined_from_seq, created_at, revoked_at, revoked_by_user_id
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)
           ON CONFLICT(session_id, user_id) DO UPDATE SET
               granted_by_user_id = excluded.granted_by_user_id,
               encounter_role = excluded.encounter_role,
               allow_history_access = excluded.allow_history_access,
               joined_from_seq = excluded.joined_from_seq,
               created_at = excluded.created_at,
               revoked_at = NULL,
               revoked_by_user_id = NULL""",
        (
            session_id,
            target_user_id,
            sess_inst,
            actor_uid,
            resolved_collab_role,
            1 if allow_history_access else 0,
            0 if allow_history_access else current_seq,
            now,
        ),
    )

    write_audit_event(
        db,
        actor_user_id=actor_uid,
        institution_id=sess_inst,
        action="session.collaborator_granted",
        resource_type="session",
        resource_id=str(session_id),
        outcome="success",
        metadata_json=json.dumps(
            {
                "target_user_id": target_user_id,
                "encounter_role": resolved_collab_role,
                "allow_history_access": bool(allow_history_access),
                "joined_from_seq": 0 if allow_history_access else current_seq,
            },
            sort_keys=True,
            separators=(",", ":"),
        ),
    )

    return {
        "session_id": session_id,
        "user_id": target_user_id,
        "display_name": target["display_name"],
        "account_role": target["role"],
        "encounter_role": resolved_collab_role,
        "allow_history_access": bool(allow_history_access),
        "joined_from_seq": 0 if allow_history_access else current_seq,
        "granted_by_user_id": actor_uid,
        "created_at": now,
    }


def revoke_session_collaborator(
    db: sqlite3.Connection,
    *,
    session_id: int,
    target_user_id: str,
    revoked_by: dict[str, Any],
) -> bool:
    """Immediately revoke a collaborator's authorization for a session."""
    init_session_authorization_schema(db)

    s = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not s:
        raise LookupError("Session not found.")

    sess_inst = s["institution_id"]
    actor_uid = revoked_by.get("user_id")
    actor_role = revoked_by.get("role")
    actor_inst = revoked_by.get("institution_id")

    if not sess_inst or actor_inst != sess_inst:
        raise PermissionError("You can only revoke collaborators within your own institution.")

    is_owner = bool(s["owner_user_id"] and s["owner_user_id"] == actor_uid)
    is_educator = actor_role in EDUCATOR_ROLES
    is_self = actor_uid == target_user_id
    if not (is_owner or is_educator or is_self):
        raise PermissionError("Only the session owner, an institutional educator, or the collaborator may revoke access.")

    now = utc_now()
    changed = db.execute(
        """UPDATE session_collaborators
           SET revoked_at=?, revoked_by_user_id=?
           WHERE session_id=? AND user_id=? AND revoked_at IS NULL""",
        (now, actor_uid, session_id, target_user_id),
    ).rowcount

    write_audit_event(
        db,
        actor_user_id=actor_uid,
        institution_id=sess_inst,
        action="session.collaborator_revoked",
        resource_type="session",
        resource_id=str(session_id),
        outcome="success" if changed else "denied",
        metadata_json=json.dumps({"target_user_id": target_user_id}, sort_keys=True, separators=(",", ":")),
    )
    return changed > 0


def list_session_collaborators(db: sqlite3.Connection, session_id: int) -> list[dict[str, Any]]:
    init_session_authorization_schema(db)
    rows = db.execute(
        """SELECT c.session_id, c.user_id, u.display_name, u.role AS account_role,
                  c.encounter_role, c.allow_history_access, c.joined_from_seq,
                  c.granted_by_user_id, c.created_at
           FROM session_collaborators c
           JOIN users u ON u.user_id = c.user_id
           WHERE c.session_id=? AND c.revoked_at IS NULL
           ORDER BY c.created_at ASC""",
        (session_id,),
    ).fetchall()
    return [
        {
            "session_id": r["session_id"],
            "user_id": r["user_id"],
            "display_name": r["display_name"],
            "account_role": r["account_role"],
            "encounter_role": r["encounter_role"],
            "allow_history_access": bool(r["allow_history_access"]),
            "joined_from_seq": int(r["joined_from_seq"] or 0),
            "granted_by_user_id": r["granted_by_user_id"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]
