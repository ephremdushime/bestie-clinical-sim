"""Server-Controlled Encounter Role Assignment & Capability Service (WP-02 — P0 Critical).

Eliminates client-controlled encounter-role escalation (`role_claim` spoofing) and
default elevation of learner or system-administrator accounts to `doctor`.

Security invariants:
  1. Deny-by-default: Unknown or unmapped account roles receive NO encounter permissions.
  2. Client-supplied `role_claim` values are NEVER trusted to grant privileges.
     Attempting to claim a role outside the account's permitted encounter roles is
     rejected and recorded in the security audit trail.
  3. Recommended WP-02 Role Matrix enforced server-side:
       - Student (`learner`, `medical_student`, `nursing_student`) -> `student_clinician` (or `observer` if assigned by educator)
       - Educator (`educator`) -> `instructor_observer` (read-only)
       - Clinical supervisor (`clinical_supervisor`) -> `authorized_supervisor` (read-only oversight)
       - Clinical / hospital / institution admin (`hospital_admin`, `institution_admin`) -> `authorized_supervisor` (non-prescribing oversight)
       - System administrator (`platform_admin`) -> `platform_admin_only` (ZERO clinical authority)
       - Credentialed clinical staff (`doctor`, `senior_doctor`) -> `doctor`; (`nurse`) -> `triage_nurse`; (`pharmacist`, `lab_scientist`, `radiologist`) -> `observer`
  4. Only authorized educators (`educator`, `clinical_supervisor`) within the same active
     institution may explicitly assign encounter roles, strictly bounded by the target
     account's permitted role set, and every assignment is recorded in `audit_events`.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from identity import EDUCATOR_ROLES, utc_now, write_audit_event

VALID_ENCOUNTER_ROLES: frozenset[str] = frozenset({
    "doctor",
    "triage_nurse",
    "student_clinician",
    "instructor_observer",
    "authorized_supervisor",
    "observer",
    "platform_admin_only",
})

# Explicit deny-by-default mapping: account_role -> (default_encounter_role, permitted_encounter_roles)
ACCOUNT_ROLE_MATRIX: dict[str, tuple[str, frozenset[str]]] = {
    # Students / learners: NEVER doctor, triage_nurse, pharmacist, or examiner
    "learner": ("student_clinician", frozenset({"student_clinician", "observer"})),
    "medical_student": ("student_clinician", frozenset({"student_clinician", "observer"})),
    "nursing_student": ("student_clinician", frozenset({"student_clinician", "observer"})),
    # Credentialed clinicians (in institutional team simulations)
    "doctor": ("doctor", frozenset({"doctor", "authorized_supervisor", "observer"})),
    "senior_doctor": ("doctor", frozenset({"doctor", "authorized_supervisor", "observer"})),
    "nurse": ("triage_nurse", frozenset({"triage_nurse", "observer"})),
    "pharmacist": ("observer", frozenset({"observer"})),
    "lab_scientist": ("observer", frozenset({"observer"})),
    "radiologist": ("observer", frozenset({"observer"})),
    # Educators & supervisors: read-only observation / supervisory guidance
    "educator": ("instructor_observer", frozenset({"instructor_observer", "observer"})),
    "clinical_supervisor": ("authorized_supervisor", frozenset({"authorized_supervisor", "instructor_observer", "observer"})),
    # Clinical / institutional administrators: supervisory visibility only, no clinical prescribing/mutating
    "hospital_admin": ("authorized_supervisor", frozenset({"authorized_supervisor", "observer"})),
    "institution_admin": ("authorized_supervisor", frozenset({"authorized_supervisor", "observer"})),
    # System administrator: platform administration ONLY — never translated into clinical authority
    "platform_admin": ("platform_admin_only", frozenset({"platform_admin_only"})),
}

# Explicit deny-by-default encounter capability matrix
ENCOUNTER_ROLE_CAPABILITIES: dict[str, frozenset[str]] = {
    "doctor": frozenset({
        "examine",
        "intervene",
        "prescribe",
        "order",
        "triage",
        "transfer",
        "sbar",
        "note",
        "device",
        "chat",
        "administer",
    }),
    "triage_nurse": frozenset({
        "examine",
        "intervene",
        "triage",
        "note",
        "device",
        "chat",
        "administer",
        "sbar",
    }),
    # Student clinician: bedside assessment, basic stabilization & documentation;
    # STRICTLY FORBIDDEN from independent prescribing, medication administration, or transfer authorization.
    "student_clinician": frozenset({
        "examine",
        "intervene",
        "order",
        "triage",
        "note",
        "sbar",
        "device",
        "chat",
    }),
    "instructor_observer": frozenset({"chat"}),
    "authorized_supervisor": frozenset({"chat"}),
    "observer": frozenset({"chat"}),
    # System administrator has ZERO clinical encounter capabilities
    "platform_admin_only": frozenset(),
}

# Nursing students cannot order diagnostic investigations even as student_clinician
ACCOUNT_ACTION_DENYLIST: dict[str, frozenset[str]] = {
    "nursing_student": frozenset({"order", "prescribe", "administer", "transfer"}),
    "learner": frozenset({"prescribe", "administer", "transfer"}),
    "medical_student": frozenset({"prescribe", "administer", "transfer"}),
    "platform_admin": frozenset({
        "examine", "intervene", "prescribe", "order", "triage",
        "transfer", "sbar", "note", "device", "chat", "administer",
    }),
}

ROLE_FORBIDDEN_RATIONALE: dict[str, dict[str, str]] = {
    "triage_nurse": {
        "prescribe": "Role 'triage_nurse' cannot initiate new prescriptions. Independent prescription requires physician order.",
        "transfer": "Role 'triage_nurse' cannot authorize patient transfer. Transfer requires physician handover.",
        "order": "Role 'triage_nurse' cannot independently order diagnostic investigations.",
    },
    "student_clinician": {
        "prescribe": "Role 'student_clinician' cannot independently prescribe medications. Qualified physician authorization is required.",
        "administer": "Role 'student_clinician' cannot independently administer medications through encounter escalation.",
        "transfer": "Role 'student_clinician' cannot independently authorize patient transfers.",
        "order": "Your student account role is not authorized to place diagnostic orders.",
    },
    "instructor_observer": {
        "examine": "Role 'instructor_observer' is read-only for instructional supervision.",
        "intervene": "Role 'instructor_observer' is read-only for instructional supervision.",
        "prescribe": "Role 'instructor_observer' is read-only for instructional supervision.",
        "administer": "Role 'instructor_observer' is read-only for instructional supervision.",
    },
    "authorized_supervisor": {
        "examine": "Role 'authorized_supervisor' provides supervisory oversight and cannot mutate active learner actions.",
        "intervene": "Role 'authorized_supervisor' provides supervisory oversight and cannot mutate active learner actions.",
        "prescribe": "Role 'authorized_supervisor' cannot prescribe medications without clinical physician authority.",
        "administer": "Role 'authorized_supervisor' cannot administer medications.",
    },
    "observer": {
        "examine": "Role 'observer' is read-only. Physical examination is reserved for active clinical leads.",
        "intervene": "Role 'observer' is read-only. Resuscitation interventions are reserved for the clinical team.",
        "prescribe": "Role 'observer' is read-only. Prescriptions require physician order.",
        "order": "Role 'observer' is read-only. Diagnostic investigations require clinician order.",
        "triage": "Role 'observer' is read-only. Triage assessment requires triage nurse or clinician.",
        "transfer": "Role 'observer' is read-only. Patient transfer requires physician handover.",
        "device": "Role 'observer' is read-only. Device telemetry actuation requires bedside clinician.",
        "administer": "Role 'observer' is read-only. Bedside eMAR administration requires nursing or medical credentials.",
        "note": "Role 'observer' is read-only. Formal clinical records require credentialed team members.",
    },
    "platform_admin_only": {
        "chat": "System administrators have platform administration privileges only, not clinical encounter authority.",
    },
}


def init_encounter_roles_schema(db: sqlite3.Connection) -> None:
    """Create explicit server-controlled encounter role assignment table."""
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS encounter_role_assignments (
            session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            institution_id TEXT NOT NULL REFERENCES institutions(institution_id),
            encounter_role TEXT NOT NULL,
            assigned_by_user_id TEXT NOT NULL REFERENCES users(user_id),
            rationale TEXT NOT NULL DEFAULT '',
            assigned_at TEXT NOT NULL,
            revoked_at TEXT,
            PRIMARY KEY (session_id, user_id)
        );
        CREATE INDEX IF NOT EXISTS idx_encounter_roles_session
            ON encounter_role_assignments(session_id, revoked_at);
        """
    )


def default_encounter_role_for_account(account_role: str | None) -> str:
    """Return the deny-by-default encounter role for a given account role."""
    key = str(account_role or "").strip().casefold()
    entry = ACCOUNT_ROLE_MATRIX.get(key)
    if not entry:
        return "platform_admin_only"
    return entry[0]


def permitted_encounter_roles_for_account(account_role: str | None) -> frozenset[str]:
    """Return the exact set of encounter roles an account role is permitted to hold."""
    key = str(account_role or "").strip().casefold()
    entry = ACCOUNT_ROLE_MATRIX.get(key)
    if not entry:
        return frozenset()
    return entry[1]


def is_role_permitted_for_account(account_role: str | None, encounter_role: str | None) -> bool:
    if not encounter_role:
        return False
    normalized = str(encounter_role).strip().casefold()
    if normalized not in VALID_ENCOUNTER_ROLES:
        return False
    return normalized in permitted_encounter_roles_for_account(account_role)


def check_client_role_claim_attempt(
    db: sqlite3.Connection,
    *,
    session_id: int | None,
    user: dict[str, Any],
    client_role_claim: str | None,
    resolved_role: str,
) -> tuple[bool, str | None]:
    """Validate whether a legacy client `role_claim` attempts unauthorized privilege escalation.

    Client claims are NEVER used to grant a role. If a client explicitly claims a role
    outside what their account is permitted to hold (or attempts to elevate above their
    server-assigned encounter role), reject immediately and write a security audit event.
    """
    if not client_role_claim or not str(client_role_claim).strip():
        return True, None

    claimed = str(client_role_claim).strip().casefold()
    account_role = str(user.get("role") or "").strip().casefold()
    permitted = permitted_encounter_roles_for_account(account_role)

    # Reject any claim not in the account's permitted matrix OR exceeding server-assigned role
    escalated = (claimed not in permitted) or (claimed != resolved_role and claimed != "observer")
    if escalated:
        write_audit_event(
            db,
            actor_user_id=user.get("user_id"),
            institution_id=user.get("institution_id"),
            action="encounter.role_escalation_denied",
            resource_type="session",
            resource_id=str(session_id) if session_id is not None else None,
            outcome="denied",
            metadata_json=json.dumps(
                {
                    "account_role": account_role,
                    "claimed_role": claimed,
                    "server_role": resolved_role,
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
        return (
            False,
            f"Client role claim '{client_role_claim}' is rejected. Encounter roles are server-controlled and your account role '{account_role}' cannot claim '{claimed}'.",
        )
    return True, None


def resolve_authoritative_encounter_role(
    db: sqlite3.Connection,
    *,
    session_id: int,
    user: dict[str, Any],
) -> str:
    """Resolve the authoritative encounter role strictly from server database state.

    Never reads or trusts any client-supplied `role_claim`.
    """
    init_encounter_roles_schema(db)

    uid = str(user.get("user_id") or "")
    # Always resolve live account role from DB when present
    row = db.execute("SELECT role, status, institution_id FROM users WHERE user_id=?", (uid,)).fetchone()
    if row is not None:
        if row["status"] != "active":
            raise PermissionError("User account is not active.")
        account_role = str(row["role"]).strip().casefold()
    else:
        account_role = str(user.get("role") or "").strip().casefold()

    permitted = permitted_encounter_roles_for_account(account_role)
    if not permitted:
        raise PermissionError(f"Account role '{account_role}' has no permitted clinical encounter role.")

    # Controlled exams restrict non-owners strictly to read-only observation
    sess = db.execute("SELECT mode, owner_user_id FROM sessions WHERE id=?", (session_id,)).fetchone()
    if sess and sess["mode"] == "exam" and sess["owner_user_id"] != uid:
        if account_role == "educator":
            return "instructor_observer"
        if account_role == "clinical_supervisor":
            return "authorized_supervisor"
        return "observer"

    # Check explicit educator-assigned encounter role in DB
    assigned = db.execute(
        """SELECT encounter_role FROM encounter_role_assignments
           WHERE session_id=? AND user_id=? AND revoked_at IS NULL""",
        (session_id, uid),
    ).fetchone()
    if assigned and assigned["encounter_role"] in permitted:
        return str(assigned["encounter_role"])

    # Fall back to session_collaborators educator-set role ONLY if permitted by account matrix
    try:
        collab = db.execute(
            """SELECT encounter_role FROM session_collaborators
               WHERE session_id=? AND user_id=? AND revoked_at IS NULL""",
            (session_id, uid),
        ).fetchone()
        if collab and collab["encounter_role"] in permitted:
            return str(collab["encounter_role"])
    except sqlite3.OperationalError:
        pass

    return default_encounter_role_for_account(account_role)


def assign_encounter_role(
    db: sqlite3.Connection,
    *,
    session_id: int,
    target_user_id: str,
    encounter_role: str,
    assigned_by: dict[str, Any],
    rationale: str = "",
) -> dict[str, Any]:
    """Explicitly assign an encounter role (authorized educators ONLY, audited, matrix-enforced)."""
    init_encounter_roles_schema(db)

    actor_role = str(assigned_by.get("role") or "").strip().casefold()
    actor_uid = str(assigned_by.get("user_id") or "")
    actor_inst = assigned_by.get("institution_id")

    if actor_role not in EDUCATOR_ROLES:
        write_audit_event(
            db,
            actor_user_id=actor_uid or None,
            institution_id=actor_inst,
            action="encounter.role_assignment_denied",
            resource_type="session",
            resource_id=str(session_id),
            outcome="denied",
            metadata_json=json.dumps(
                {"target_user_id": target_user_id, "requested_role": encounter_role, "actor_role": actor_role},
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
        raise PermissionError("Only authorized educators may assign encounter roles.")

    sess = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not sess:
        raise LookupError("Session not found.")
    if not sess["institution_id"] or sess["institution_id"] != actor_inst:
        raise PermissionError("You can only assign encounter roles within your own institution.")
    if sess["mode"] == "exam":
        raise PermissionError("Encounter roles cannot be reassigned during a controlled examination.")

    target = db.execute(
        "SELECT user_id, display_name, role, status, institution_id FROM users WHERE user_id=?",
        (target_user_id,),
    ).fetchone()
    if not target or target["status"] != "active":
        raise LookupError("Target user not found or inactive.")
    if target["institution_id"] != sess["institution_id"]:
        raise PermissionError("Target user must belong to the same institution as the session.")

    normalized_role = str(encounter_role or "").strip().casefold()
    if normalized_role not in VALID_ENCOUNTER_ROLES:
        raise ValueError(f"Unsupported encounter role: '{encounter_role}'.")

    target_account_role = str(target["role"]).strip().casefold()
    if not is_role_permitted_for_account(target_account_role, normalized_role):
        write_audit_event(
            db,
            actor_user_id=actor_uid,
            institution_id=sess["institution_id"],
            action="encounter.role_assignment_denied",
            resource_type="session",
            resource_id=str(session_id),
            outcome="denied",
            metadata_json=json.dumps(
                {
                    "target_user_id": target_user_id,
                    "target_account_role": target_account_role,
                    "requested_role": normalized_role,
                    "reason": "role_exceeds_account_matrix",
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
        raise PermissionError(
            f"Account role '{target_account_role}' is not permitted to hold encounter role '{normalized_role}'."
        )

    now = utc_now()
    db.execute(
        """INSERT INTO encounter_role_assignments(
               session_id, user_id, institution_id, encounter_role,
               assigned_by_user_id, rationale, assigned_at, revoked_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
           ON CONFLICT(session_id, user_id) DO UPDATE SET
               encounter_role = excluded.encounter_role,
               assigned_by_user_id = excluded.assigned_by_user_id,
               rationale = excluded.rationale,
               assigned_at = excluded.assigned_at,
               revoked_at = NULL""",
        (session_id, target_user_id, sess["institution_id"], normalized_role, actor_uid, rationale.strip(), now),
    )

    # Keep session_collaborators synchronized if target is already an authorized collaborator
    try:
        db.execute(
            """UPDATE session_collaborators
               SET encounter_role=?
               WHERE session_id=? AND user_id=? AND revoked_at IS NULL""",
            (normalized_role, session_id, target_user_id),
        )
    except sqlite3.OperationalError:
        pass

    write_audit_event(
        db,
        actor_user_id=actor_uid,
        institution_id=sess["institution_id"],
        action="encounter.role_assigned",
        resource_type="session",
        resource_id=str(session_id),
        outcome="success",
        metadata_json=json.dumps(
            {
                "target_user_id": target_user_id,
                "target_account_role": target_account_role,
                "encounter_role": normalized_role,
                "rationale": rationale.strip(),
            },
            sort_keys=True,
            separators=(",", ":"),
        ),
    )

    return {
        "session_id": session_id,
        "user_id": target_user_id,
        "display_name": target["display_name"],
        "account_role": target_account_role,
        "encounter_role": normalized_role,
        "assigned_by_user_id": actor_uid,
        "rationale": rationale.strip(),
        "assigned_at": now,
    }


def can_perform_encounter_action(
    encounter_role: str | None,
    action: str,
    *,
    account_role: str | None = None,
) -> tuple[bool, str | None]:
    """Deny-by-default capability check across both encounter role and underlying account role."""
    role_key = str(encounter_role or "").strip().casefold()
    action_key = str(action or "").strip().casefold()

    if role_key not in ENCOUNTER_ROLE_CAPABILITIES:
        return False, f"Unrecognized encounter role '{encounter_role}' denied by default."

    if account_role:
        acc_key = str(account_role).strip().casefold()
        if not is_role_permitted_for_account(acc_key, role_key):
            return (
                False,
                f"Account role '{acc_key}' is not authorized to act with encounter role '{role_key}'.",
            )
        if action_key in ACCOUNT_ACTION_DENYLIST.get(acc_key, frozenset()):
            rationale = (
                ROLE_FORBIDDEN_RATIONALE.get(role_key, {}).get(action_key)
                or f"Account role '{acc_key}' is not authorized to perform '{action_key}'."
            )
            return False, rationale

    allowed_actions = ENCOUNTER_ROLE_CAPABILITIES[role_key]
    if action_key in allowed_actions:
        return True, None

    rationale = (
        ROLE_FORBIDDEN_RATIONALE.get(role_key, {}).get(action_key)
        or f"Encounter role '{role_key}' is not authorized to perform action '{action_key}'."
    )
    return False, rationale
